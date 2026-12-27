"""For the workbench: signing keys, signed programs, settings, updates, calibration and the factory test.

  python tools/node.py new-key keys/device                    makes keys/device.key (secret) and keys/device.pub
  python tools/node.py sign build/board/app.bin 1.0.0 keys/device.key node-1.0.0.img
  python tools/node.py --port COM5 show                       every reading and setting
  python tools/node.py --port COM5 set per_pulse_a=100 low_mm=0 high_mm=3000
  python tools/node.py --port COM5 dial a 12345678            the meter's own dial now, in litres
  python tools/node.py --port COM5 update node-1.0.0.img
  python tools/node.py --port COM5 calibrate                  asks for 4 mA and 20 mA from a reference
  python tools/node.py --port COM5 factory 100001 --reports reports/

--port is a serial port, or host:port of a converter that passes RS-485 through. Everything that changes the device needs its
service jumper.
"""

import argparse
import csv
import hashlib
import json
import os
import struct
import sys
import time
import zlib
from datetime import datetime
from pathlib import Path

from pymodbus.client import ModbusSerialClient, ModbusTcpClient
from pymodbus.exceptions import ModbusException
from pymodbus.framer import FramerType

SETTINGS = ["unit", "baud_100", "per_pulse_a", "per_pulse_b", "low_mm", "high_mm"]
STATUS = ["loop broken", "loop too high", "not calibrated", "storage failed", "new program on trial", "service jumper", "recovery",
          "leak cable broken", "no serial number"]
RESULTS = ["none", "installed", "refused: not signed by us", "refused: not newer", "failed, went back to the old one"]
REFUSED = {1: "not allowed: is the service jumper in place?", 2: "unknown register", 3: "value not accepted", 4: "the device could not store it"}
CLOSE_UA = 40  # 0.2% of 20 mA


class Refused(Exception):
    pass


# Programs -----------------------------------------------------------------------------------------------------------------


def new_key(path: str) -> None:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key = Ed25519PrivateKey.generate()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(os.open(f"{path}.key", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(key.private_bytes_raw())
    Path(f"{path}.pub").write_bytes(key.public_key().public_bytes_raw())


def number(version: str) -> int:
    major, minor, patch = map(int, version.split("."))
    return major << 24 | minor << 16 | patch


def signed(program: bytes, version: str, secret: bytes, hardware: int = 1) -> bytes:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    program += b"\xff" * (-len(program) % 4)
    head = struct.pack("<IHHII", 0x45444F4E, 1, hardware, number(version), len(program)).ljust(64, b"\0")
    mark = Ed25519PrivateKey.from_private_bytes(secret).sign(b"iot-node image 1" + hashlib.sha512(head + program).digest())
    return (head + mark).ljust(512, b"\xff") + program


# The device -----------------------------------------------------------------------------------------------------------------


class Node:
    def __init__(self, port: str, unit: int = 1, baud: int = 9600):
        if ":" in port:
            host, number_ = port.rsplit(":", 1)
            self.client = ModbusTcpClient(host, port=int(number_), framer=FramerType.RTU, timeout=3, retries=2)
        else:
            self.client = ModbusSerialClient(port, baudrate=baud, timeout=3, retries=2)
        self.unit = unit

    def _ask(self, how: str, *args, **kw):
        if not self.client.connected and not self.client.connect():
            raise ConnectionError("The port could not be opened.")
        reply = getattr(self.client, how)(*args, device_id=self.unit, **kw)
        if reply.isError():
            raise Refused(REFUSED.get(getattr(reply, "exception_code", 0), str(reply)))
        return reply

    def write(self, at: int, *values: int) -> None:
        self._ask("write_registers", at, [v & 0xFFFF for v in values])

    def readings(self) -> dict:
        r = self._ask("read_input_registers", 0, count=23).registers
        wide = lambda i: r[i] << 16 | r[i + 1]
        return {"version": f"{r[0] >> 8}.{r[0] & 255}", "status": [s for i, s in enumerate(STATUS) if r[1] >> i & 1], "litres_a": wide(2),
                "litres_b": wide(4), "loop_ua": r[6], "level_mm": None if r[7] == 0xFFFF else r[7], "leak": bool(r[8]),
                "leak_cable_broken": bool(r[9]), "supply_v": r[10] / 100, "board_c": (r[11] ^ 0x8000) / 10 - 3276.8, "uptime_s": wide(12),
                "starts": r[14], "restart_reason": r[15], "serial": wide(16), "calibrated": r[18], "update": RESULTS[r[19]], "made": wide(21)}

    def settings(self) -> dict:
        return dict(zip(SETTINGS, self._ask("read_holding_registers", 0, count=6).registers, strict=True))

    def set(self, **changes: int) -> None:
        self.write(0, *(self.settings() | changes).values())
        self.unit = changes.get("unit", self.unit)

    def dial(self, meter: str, litres: int) -> None:
        self.write({"a": 10, "b": 12}[meter], litres >> 16, litres)

    def restart(self) -> None:
        self.write(20, 1)

    def update(self, image: bytes, tell=lambda part: None) -> None:
        check = zlib.crc32(image)
        self.write(100, len(image) >> 16, len(image), check >> 16, check)
        words = struct.unpack(f">{len(image) // 2}H", image)
        for at in range(0, len(words), 64):
            self.write(110, at // 2 >> 16, at // 2, *words[at:at + 64])
            tell(at / len(words))
        self.write(104, 1)

    def wait(self, seconds: float, until=lambda r: True) -> dict:
        """The readings, once the device answers and they are as wanted."""
        end = time.monotonic() + seconds
        while True:
            try:
                r = self.readings()
                if until(r):
                    return r
            except (ModbusException, ConnectionError, OSError):
                r = None
                self.client.close()
            if time.monotonic() > end:
                raise TimeoutError(f"The device did not get there in {seconds:.0f} s. Last answer: {r}")
            time.sleep(0.3)

    def close(self) -> None:
        self.client.close()


# Calibration and factory test ---------------------------------------------------------------------------------------------


class Person:
    """The bench is a person with a calibrated current source, a test box and a meter. The tests use a program instead."""

    def __init__(self):
        self.reference = input("Current source used as reference (maker, serial number, calibrated until): ")

    def _do(self, text: str) -> None:
        input(f"  {text}, then press Enter. ")

    def current(self, ua: int) -> int:
        given = input(f"  Set the current source to {ua / 1000:.3f} mA. What does it show, in mA? [{ua / 1000:.3f}] ").strip()
        return round(float(given) * 1000) if given else ua

    def pulses(self, meter: str, n: int) -> None:
        self._do(f"Give {n} pulses on input {meter.upper()}")

    def leak(self, state: str) -> None:
        self._do({"dry": "Connect the dry leak cable", "wet": "Put the leak cable in water", "broken": "Unplug the leak cable"}[state])

    def supply(self) -> float:
        return float(input("  Supply voltage on the meter, in V: "))

    def jumper(self, on: bool) -> None:
        self._do("Put the service jumper in" if on else "Take the service jumper out")


def settle() -> None:
    time.sleep(5)


def calibrate(node: Node, bench) -> list[dict]:
    """Two points set the correction. Three points, one of them new, show whether it is right."""
    for register, ua in ((30, 4000), (31, 20000)):
        truth = bench.current(ua)
        settle()
        node.write(register, truth)
    points = []
    for ua in (20000, 12000, 4000):
        truth = bench.current(ua)
        settle()
        shown = node.readings()["loop_ua"]
        points.append({"true_ua": truth, "shown_ua": shown, "error_ua": shown - truth, "ok": abs(shown - truth) <= CLOSE_UA})
    return points


def factory(node: Node, bench, serial: int, folder: Path, say=print) -> dict:
    """Every step is done even after one fails, so that one report shows all that is wrong. The serial number comes last: a unit
    has one only if everything passed."""
    folder.mkdir(parents=True, exist_ok=True)
    book = folder / "units.csv"
    known = list(csv.DictReader(book.open(encoding="utf-8"))) if book.exists() else []
    if any(int(u["serial"]) == serial and u["passed"] == "True" for u in known):
        raise SystemExit(f"Serial number {serial} has been given to another unit.")
    steps, start = [], node.readings()
    if start["serial"]:
        raise SystemExit(f"This unit already has serial number {start['serial']}.")

    def step(name: str, what) -> None:
        try:
            ok, detail = what()
        except (Refused, ModbusException, TimeoutError, OSError) as exc:
            ok, detail = False, str(exc)
        steps.append({"step": name, "ok": bool(ok), "detail": detail})
        say(f"{'pass' if ok else 'FAIL'}  {name}: {detail}")

    def supply():
        true, shown = bench.supply(), node.readings()["supply_v"]
        return abs(true - shown) <= true * 0.03, f"{shown:.2f} V shown, {true:.2f} V measured"

    def pulses(meter: str):
        other = "b" if meter == "a" else "a"
        before, each = node.readings(), node.settings()[f"per_pulse_{meter}"]
        bench.pulses(meter, 20)
        time.sleep(1)
        after = node.readings()
        got = after[f"litres_{meter}"] - before[f"litres_{meter}"]
        stray = after[f"litres_{other}"] - before[f"litres_{other}"]
        return got == 20 * each // 10 and not stray, f"20 pulses gave {got} litres of {20 * each // 10}, the other input {stray}"

    def leak(state: str):
        bench.leak(state)
        time.sleep(1)
        r = node.readings()
        return (r["leak"], r["leak_cable_broken"]) == (state == "wet", state == "broken"), f"leak {r['leak']}, cable broken {r['leak_cable_broken']}"

    def loop_open():
        bench.current(0)
        settle()
        r = node.readings()
        return "loop broken" in r["status"] and r["level_mm"] is None, f"{r['loop_ua']} microampere, level {r['level_mm']}"

    def restart():
        before = node.readings()
        node.restart()
        after = node.wait(30, lambda r: r["starts"] != before["starts"])
        return (after["litres_a"], after["litres_b"]) == (before["litres_a"], before["litres_b"]), "counts kept" if after else ""

    def locked():
        bench.jumper(False)
        time.sleep(0.5)
        try:
            node.set(unit=node.unit)
            return False, "a setting was changed without the service jumper"
        except Refused:
            return True, "refused without the service jumper"
        finally:
            bench.jumper(True)
            time.sleep(0.5)

    points: list[dict] = []

    def calibration():
        points.extend(calibrate(node, bench))
        return all(p["ok"] for p in points), "largest error " + str(max(abs(p["error_ua"]) for p in points)) + f" microampere, allowed {CLOSE_UA}"

    step("supply voltage", supply)
    step("calibration", calibration)
    step("open current loop is noticed", loop_open)
    for state in ("dry", "wet", "broken", "dry"):
        step(f"leak cable {state}", lambda state=state: leak(state))
    for meter in "ab":
        step(f"pulse input {meter.upper()}", lambda meter=meter: pulses(meter))
    step("restart", restart)
    step("settings are locked", locked)
    passed, now = all(s["ok"] for s in steps), datetime.now()
    if passed:
        def name():
            made = int(f"{now:%Y%m%d}")
            node.write(40, serial >> 16, serial, made >> 16, made)
            for meter in "ab":
                node.dial(meter, 0)
            return node.readings()["serial"] == serial, f"{serial}"
        step("serial number", name)
        passed = steps[-1]["ok"]
    report = {"serial": serial, "passed": passed, "at": now.isoformat(timespec="seconds"), "program": start["version"],
              "reference": getattr(bench, "reference", ""), "steps": steps, "calibration": points}
    file = folder / f"{serial}-{now:%Y%m%dT%H%M%S}.json"
    file.write_text(json.dumps(report, indent=1), encoding="utf-8")
    fresh = not book.exists()
    with book.open("a", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        if fresh:
            out.writerow(["serial", "passed", "at", "program", "report"])
        out.writerow([serial, passed, report["at"], report["program"], file.name])
    say(f"{'PASSED' if passed else 'FAILED'}. Report: {file}")
    return report


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port")
    p.add_argument("--unit", type=int, default=1)
    p.add_argument("--baud", type=int, default=9600)
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("new-key").add_argument("name")
    c = sub.add_parser("sign")
    for name in ("program", "version", "key", "out"):
        c.add_argument(name)
    sub.add_parser("show")
    sub.add_parser("set").add_argument("change", nargs="+")
    c = sub.add_parser("dial")
    c.add_argument("meter", choices=["a", "b"])
    c.add_argument("litres", type=int)
    sub.add_parser("update").add_argument("image")
    sub.add_parser("calibrate")
    c = sub.add_parser("factory")
    c.add_argument("serial", type=int)
    c.add_argument("--reports", type=Path, default=Path("reports"))
    a = p.parse_args()
    if a.do == "new-key":
        new_key(a.name)
        return print(f"Keep {a.name}.key secret and in two safe places. Without it, devices in the field can never be updated again.")
    if a.do == "sign":
        image = signed(Path(a.program).read_bytes(), a.version, Path(a.key).read_bytes())
        Path(a.out).write_bytes(image)
        return print(f"{a.out}: version {a.version}, {len(image)} bytes")
    if not a.port:
        p.error("--port is missing")
    node = Node(a.port, a.unit, a.baud)
    try:
        if a.do == "show":
            for k, v in (node.readings() | node.settings()).items():
                print(f"{k:18} {v}")
        elif a.do == "set":
            node.set(**{k: int(v) for k, v in (c.split("=") for c in a.change)})
        elif a.do == "dial":
            node.dial(a.meter, a.litres)
        elif a.do == "update":
            node.update(Path(a.image).read_bytes(), lambda part: print(f"\r{part:.0%}", end="", flush=True))
            print("\rSent. The device checks and installs it now.")
            print("Result:", node.wait(90, lambda r: "recovery" not in r["status"] and "new program on trial" not in r["status"])["update"])
        elif a.do == "calibrate":
            for point in calibrate(node, Person()):
                print(point)
        elif not factory(node, Person(), a.serial, a.reports)["passed"]:
            sys.exit(1)
    except (Refused, ConnectionError, ModbusException, TimeoutError) as exc:
        sys.exit(str(exc))
    finally:
        node.close()


if __name__ == "__main__":
    main()
