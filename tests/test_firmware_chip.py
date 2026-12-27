"""The program of our own device on an emulated STM32F405, talked to like a real one: over Modbus, by the workbench tool and by the
real site collector. Needs QEMU and the ARM compiler; set CROSS and QEMU_ARM if they are not on the path."""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time

import pytest

from adapters.registry import DECODERS, DeviceContext, profiles, register_reads
from collector.bus import Bus
from tests.test_firmware import ROOT, tool

CROSS, QEMU = os.environ.get("CROSS", "arm-none-eabi-"), os.environ.get("QEMU_ARM", "qemu-system-arm")
pytestmark = pytest.mark.skipif(not (shutil.which(CROSS + "gcc") and shutil.which(QEMU)), reason="needs QEMU and the ARM compiler")


class Bench:
    """In the place of a person with a current source. The input of this unit shows 1% too much, plus a little."""

    reference = "emulator"

    def __init__(self, port):
        self.line = socket.create_connection(("127.0.0.1", port))

    def say(self, what, value):
        for c in f"{what} {value}\n":  # as slowly as a real line: the chip has room for one character
            self.line.sendall(c.encode())
            time.sleep(0.003)

    def current(self, ua):
        self.say("L", round(ua * 1.01) + 25 if ua else 0)
        return ua

    def pulses(self, meter, n):
        self.say(meter.upper(), n)

    def leak(self, state):
        self.say("K", {"dry": 100_000, "wet": 4_000, "broken": 9_000_000}[state])

    def supply(self):
        self.say("V", 23_800)
        time.sleep(0.2)
        return 24.0

    def jumper(self, on):
        self.say("S", int(on))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def chip(tmp_path_factory):
    folder = tmp_path_factory.mktemp("chip")
    tool.new_key(str(folder / "device"))
    subprocess.run(["make", "-s", "board", "emulator", f"CROSS={CROSS}", f"KEY={folder / 'device.pub'}"], cwd=ROOT, check=True)
    bench, modbus = free_port(), free_port()
    qemu = subprocess.Popen([QEMU, "-M", "olimex-stm32-h405", "-nographic", "-monitor", "none", "-kernel", str(ROOT / "build/emulator/boot.elf"),
                             "-serial", f"tcp:127.0.0.1:{bench},server,nowait", "-serial", f"tcp:127.0.0.1:{modbus},server,nowait"])
    try:
        time.sleep(1)
        key = (folder / "device.key").read_bytes()
        yield {"image": lambda name, version: tool.signed((ROOT / f"build/emulator/{name}.bin").read_bytes(), version, key),
               "bench": Bench(bench), "port": modbus, "folder": folder}
    finally:
        qemu.kill()
        qemu.wait()


@pytest.fixture
def node(chip):
    n = tool.Node(f"127.0.0.1:{chip['port']}")
    yield n
    n.close()


def finished(r):
    return "recovery" not in r["status"] and "new program on trial" not in r["status"]


def test_an_empty_chip_waits_for_a_program_and_takes_ours(chip, node):
    first = node.wait(10)
    assert "recovery" in first["status"] and first["version"] == "0.0"
    node.update(chip["image"]("app", "1.0.0"))
    r = node.wait(40, finished)
    assert (r["version"], r["update"]) == ("1.0", "installed")
    assert r["status"] == ["not calibrated", "no serial number"]


def test_the_factory_test_ends_with_a_serial_number_and_a_report(chip, node):
    chip["bench"].jumper(True)
    report = tool.factory(node, chip["bench"], 100_001, chip["folder"] / "reports")
    assert report["passed"], json.dumps(report["steps"], indent=1)
    r = node.readings()
    assert (r["serial"], r["status"], r["calibrated"]) == (100_001, ["service jumper"], 1)
    assert len(list((chip["folder"] / "reports").glob("100001-*.json"))) == 1
    with pytest.raises(SystemExit):
        tool.factory(node, chip["bench"], 100_002, chip["folder"] / "reports")  # this unit has its number


def collect(port):
    profile = profiles()[("own_meter_node", 1)]

    async def read():
        bus = Bus({"transport": "rtu_tcp", "host": "127.0.0.1", "port": port, "timeout_ms": 1500})
        try:
            return await bus.read({"unit": 1, "reads": register_reads(profile)})
        finally:
            bus.close()
    return {(m.name, m.channel): (m.value, m.quality) for m in DECODERS["registers"](profile, asyncio.run(read()), DeviceContext())}


def test_the_site_collector_reads_it(chip, node):
    node.set(per_pulse_a=100, low_mm=0, high_mm=3000)
    node.dial("a", 1_234_567)
    node.close()
    chip["bench"].pulses("a", 3)
    chip["bench"].current(12_000)
    time.sleep(5)
    seen = collect(chip["port"])
    assert seen["water_volume_m3", "A"] == (1234.597, "good") and seen["water_volume_m3", "B"] == (0, "good")
    assert abs(seen["level_m", ""][0] - 1.5) < 0.01 and seen["leak_detected", ""][0] == 0 and seen["equipment_fault", ""][0] == 0
    chip["bench"].leak("wet")
    chip["bench"].current(0)
    time.sleep(5)
    seen = collect(chip["port"])
    assert seen["leak_detected", ""][0] == 1 and seen["equipment_fault", ""][0] == 1 and ("level_m", "") not in seen
    chip["bench"].leak("dry")
    chip["bench"].current(12_000)


def test_an_update_that_crashes_is_undone_and_a_good_one_stays(chip, node):
    before = node.readings()
    node.update(chip["image"]("broken", "1.1.0"))
    time.sleep(3)
    r = node.wait(40, finished)
    assert (r["version"], r["update"]) == ("1.0", "failed, went back to the old one")
    chip["bench"].jumper(True)  # the emulator forgets its inputs at a restart
    node.update(chip["image"]("app", "1.2.0"))
    r = node.wait(40, lambda r: finished(r) and r["version"] == "1.2")
    assert r["update"] == "installed" and (r["litres_a"], r["serial"]) == (before["litres_a"], 100_001)


def test_a_changed_program_is_refused(chip, node):
    image = bytearray(chip["image"]("app", "1.3.0"))
    image[2000] ^= 1
    chip["bench"].jumper(True)
    node.update(bytes(image))
    r = node.wait(40, lambda r: r["update"] != "installed" and finished(r))
    assert (r["version"], r["update"]) == ("1.2", "refused: not signed by us")
