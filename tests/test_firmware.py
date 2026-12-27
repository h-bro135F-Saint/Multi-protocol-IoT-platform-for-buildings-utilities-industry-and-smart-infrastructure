"""The program of our own device, compiled for this computer. The same code on the emulated chip: test_firmware_chip.py."""

import ctypes
import importlib.util
import os
import random
import shutil
import struct
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).parent.parent / "firmware"
spec = importlib.util.spec_from_file_location("node", ROOT / "tools/node.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
pytestmark = pytest.mark.skipif(not shutil.which("cc"), reason="needs a C compiler")
STORE_A, STORE_B, ACTIVE, STAGED, PREVIOUS = range(5)
SETTINGS, CALIBRATION, IDENTITY, COUNTERS, UPDATE = range(1, 6)
NONE, INSTALLED, REFUSED, OLDER, WENT_BACK = range(5)
KEY = Ed25519PrivateKey.generate()


class Inputs(ctypes.Structure):
    _fields_ = [("pulses", ctypes.c_uint16 * 2), ("loop_ua", ctypes.c_uint16), ("leak_ohm", ctypes.c_uint32), ("supply_mv", ctypes.c_uint16),
                ("board_dc", ctypes.c_int16), ("service", ctypes.c_bool)]


@pytest.fixture(scope="session")
def library():
    subprocess.run(["make", "-s", "host"], cwd=ROOT, check=True)
    lib = ctypes.CDLL(str(ROOT / "build/host.so"))
    lib.host_flash.restype = ctypes.POINTER(ctypes.c_uint8)
    lib.node_answer.restype = ctypes.c_size_t
    return lib


class Device:
    def __init__(self, lib):
        self.lib, self.inputs = lib, Inputs.in_dll(lib, "host_in")
        lib.host_new()
        (ctypes.c_uint8 * 32).in_dll(lib, "host_key")[:] = KEY.public_key().public_bytes_raw()
        self.inputs.pulses[:] = [0, 0]
        self.inputs.loop_ua, self.inputs.leak_ohm, self.inputs.supply_mv, self.inputs.board_dc, self.inputs.service = 12000, 100000, 24000, 300, True

    def start(self, recovery=0):
        self.lib.host_start(recovery)
        self.run(3000)

    def run(self, ms):
        self.lib.host_run(ms)

    def ask(self, *pdu, unit=1):
        frame = bytes([unit, *pdu])
        frame += self.lib.crc16(frame, len(frame)).to_bytes(2, "little")
        out = ctypes.create_string_buffer(256)
        n = self.lib.node_answer(frame, len(frame), out)
        reply = out.raw[:n]
        assert not n or self.lib.crc16(reply, n) == 0
        return reply[1:-2]

    def write(self, at, *values):
        reply = self.ask(16, *struct.pack(">HHB", at, len(values), 2 * len(values)), *struct.pack(f">{len(values)}H", *[v & 0xFFFF for v in values]))
        return reply[1] if reply[0] & 0x80 else 0

    def read(self, at, n=1):
        reply = self.ask(4, *struct.pack(">HH", at, n))
        values = struct.unpack(f">{n}H", reply[2:])
        return values[0] if n == 1 else values[0] << 16 | values[1]

    def load(self, area, data):
        self.lib.host_load(area, data, len(data))

    def area(self, area, size):
        return bytes(self.lib.host_flash(area)[:size])

    def state(self):
        out = ctypes.create_string_buffer(4)
        self.lib.host_state(out)
        return tuple(out.raw[:3])  # state, tries, result


@pytest.fixture
def device(library):
    return Device(library)


def image(version, size=1200, key=KEY, **kw):
    return tool.signed(random.Random(version).randbytes(size), version, key.private_bytes_raw(), **kw)


# Readings -----------------------------------------------------------------------------------------------------------------


def test_pulses_become_litres_and_survive_a_restart(device):
    device.inputs.pulses[:] = [65530, 5]
    device.start()
    assert device.write(2, 100, 5) == 0  # 10 litres and half a litre for each pulse
    assert device.write(10, *divmod(12_345_678, 65536)) == 0
    device.inputs.pulses[:] = [4, 8]  # the first has wrapped
    device.run(20)
    assert (device.read(2, 2), device.read(4, 2)) == (12_345_778, 1)
    device.run(600_000)
    device.start()
    assert (device.read(2, 2), device.read(4, 2)) == (12_345_778, 1)


def test_counts_are_saved_when_the_supply_fails(device):
    device.start()
    device.inputs.pulses[0] = 7
    device.run(20)
    device.inputs.supply_mv = 7000
    device.run(10)
    device.start()
    assert device.read(2, 2) == 7


def test_saving_for_years_does_not_wear_out_the_flash(device):
    """Each area of the real chip lasts at least 10,000 erases and is 32 times the size of the one here."""
    device.start()
    erases, last = 0, device.area(STORE_A, 8) + device.area(STORE_B, 8)
    for _ in range(144 * 7):
        device.inputs.pulses[0] = (device.inputs.pulses[0] + 1) % 65536
        device.lib.host_jump(600_000)
        head = device.area(STORE_A, 8) + device.area(STORE_B, 8)
        erases, last = erases + (head != last), head
    per_year = erases / 7 * 365 / 32 / 2
    assert 0 < per_year < 10_000 / 20


def test_level_and_broken_wire(device):
    device.start()
    assert device.write(4, 0, 3000) == 0
    assert (device.read(6), device.read(7)) == (12000, 1500)
    for ua, bit in ((3500, 1), (21500, 2)):
        device.inputs.loop_ua = ua
        device.run(10_000)
        assert device.read(7) == 0xFFFF and device.read(1) & bit and device.read(20)
    device.inputs.loop_ua = 3900  # a little below 4 mA is an empty tank, not a fault
    device.run(10_000)
    assert device.read(7) == 0


def test_a_single_spike_is_not_seen(device):
    device.start()
    device.inputs.loop_ua = 60000
    device.run(10)
    device.inputs.loop_ua = 12000
    device.run(100)
    assert device.read(6) == 12000


def test_calibration_corrects_and_refuses_nonsense(device):
    wrong = lambda ua: round(ua * 0.985 + 60)
    device.start()

    def at(ua):
        device.inputs.loop_ua = wrong(ua)
        device.run(10_000)
    at(4000)
    assert device.write(31, 4000) == 3  # the high point needs the low one first
    assert device.write(30, 9000) == 3  # the reference says something else entirely
    assert device.write(30, 4000) == 0
    assert device.write(31, 4000) == 3  # both points at the same current
    at(20000)
    assert device.write(31, 20000) == 0
    for ua in (4000, 7000, 12000, 20000):
        at(ua)
        assert abs(device.read(6) - ua) <= 3
    device.start()
    assert abs(device.read(6) - 20000) <= 3 and device.read(18) == 1 and not device.read(1) & 4


def test_leak_cable(device):
    device.start()

    def seen(ohm):
        device.inputs.leak_ohm = ohm
        device.run(20)
        return device.read(8), device.read(9)
    assert [seen(o) for o in (100_000, 15_000, 25_000, 35_000, 25_000, 1_000_000)] == [(0, 0), (1, 0), (1, 0), (0, 0), (0, 0), (0, 1)]


# Modbus and settings --------------------------------------------------------------------------------------------------------


def test_what_modbus_must_not_do(device):
    device.start()
    assert device.ask(4, 0, 0, 0, 1, unit=2) == b""
    assert device.ask(4, 0, 23, 0, 1) == b"\x84\x02" and device.ask(4, 0, 0, 0, 0) == b"\x84\x03" and device.ask(1, 0, 0, 0, 1) == b"\x81\x01"
    out = ctypes.create_string_buffer(256)
    assert device.lib.node_answer(b"\x01\x04\x00\x00\x00\x01\x00\x00", 8, out) == 0  # wrong check
    rng = random.Random(1)
    for _ in range(20_000):
        device.ask(*rng.randbytes(rng.randint(1, 250)))
        device.ask(rng.choice((3, 4, 6, 16)), *struct.pack(">HH", rng.randint(0, 130), rng.randint(0, 130)), *rng.randbytes(rng.choice((0, 0, 1, 9))))


def test_nothing_changes_without_someone_at_the_device(device):
    device.inputs.service = False
    device.start()
    for at, values in ((0, [5]), (10, [0, 1]), (20, [1]), (30, [4000]), (40, [0, 1, 0, 1]), (100, [0, 1712, 0, 0]), (104, [1]), (110, [0, 0, 1, 1])):
        assert device.write(at, *values) == 1
    device.inputs.service = True
    device.run(20)
    assert device.write(0, 5) == 0
    device.run(900_000)  # forgotten in place
    assert device.ask(3, 0, 0, 0, 1, unit=5) == b"\x03\x02\x00\x05"
    device.inputs.service = False
    device.run(20)
    assert device.ask(6, 0, 0, 0, 1, unit=5) == b"\x86\x01"


def test_the_jumper_counts_for_fifteen_minutes(device):
    device.start()
    device.run(890_000)
    assert device.write(4, 1) == 0
    device.run(20_000)
    assert device.write(4, 2) == 1


def test_bad_settings_change_nothing(device):
    device.start()
    for at, values in ((0, [0]), (0, [248]), (1, [100]), (2, [0]), (4, [5, 5]), (0, [2, 96, 0]), (5, [1, 1])):
        assert device.write(at, *values)
    assert device.ask(3, 0, 0, 0, 6)[2:] == struct.pack(">6H", 1, 96, 10, 10, 0, 5000)


def test_the_serial_number_is_given_once(device):
    device.start()
    assert device.write(40, 0, 0, 0, 1) == 3
    assert device.write(40, 1, 7, *divmod(20270131, 65536)) == 0
    assert device.write(40, 1, 8, 0, 1) == 3
    device.start()
    assert device.read(16, 2) == 65543 and device.read(21, 2) == 20270131


# Storage ---------------------------------------------------------------------------------------------------------------------


def test_a_power_cut_while_saving_loses_at_most_that_record(device):
    lib = device.lib
    rng = random.Random(3)
    assert lib.host_boot(0) == 0
    kept = {}
    for n in range(4000):
        kind = rng.choice((SETTINGS, CALIBRATION, COUNTERS))
        size = {SETTINGS: 12, CALIBRATION: 12, COUNTERS: 24}[kind]
        data = struct.pack("<I", n) * (size // 4)
        done = lib.host_put(kind, data, size, rng.choice((0, rng.randint(1, 40))))
        assert done in (1, -1)
        for k, (old, length) in ({kind: (kept.get(kind, (b"", size))[0], size)} | {k: v for k, v in kept.items() if k != kind}).items():
            out = ctypes.create_string_buffer(length)
            found = out.raw if lib.host_get(k, out, length) else b""
            assert found in ({data} if done == 1 else {data, old}) if k == kind else found == old
            if k == kind:
                kept[k] = (found, length)


# Updates ---------------------------------------------------------------------------------------------------------------------


def send(device, data, damage=False):
    crc = tool.zlib.crc32(data)
    answers = [device.write(100, *divmod(len(data), 65536), *divmod(crc, 65536))]
    words = struct.unpack(f">{len(data) // 2}H", data)
    for at in range(0, len(words), 64):
        part = list(words[at:at + 64])
        if damage and at == 128:
            part[0] ^= 1
        answers.append(device.write(110, *divmod(at // 2, 65536), *part))
        answers.append(device.write(110, *divmod(at // 2, 65536), *part))  # an answer was lost, so it comes twice
    return [a for a in answers if a], device.write(104, 1)


def test_an_update_from_the_wire_to_running(device):
    old, new = image("1.0.0"), image("1.1.0")
    device.load(ACTIVE, old)
    assert device.lib.host_boot(0) == 1
    device.start()
    assert send(device, new, damage=True) == ([], 3)
    assert send(device, new) == ([], 0) and device.lib.host_restart_wanted()
    assert device.lib.host_boot(0) == 1
    assert device.area(ACTIVE, len(new)) == new and device.area(PREVIOUS, len(old)) == old and device.state() == (4, 1, 0)
    device.start()
    assert device.read(1) & 16
    device.run(3000)
    assert device.state() == (0, 0, INSTALLED) and device.read(19) == INSTALLED and device.read(0) == 0x0101


def test_a_program_that_does_not_prove_itself_goes_away(device):
    old, new = image("1.0.0"), image("1.1.0")
    device.load(ACTIVE, old)
    device.load(STAGED, new)
    device.lib.host_boot(0)
    assert device.lib.host_stage()
    for _ in range(3):
        assert device.lib.host_boot(0) == 1 and device.area(ACTIVE, len(new)) == new
    assert device.lib.host_boot(0) == 1 and device.area(ACTIVE, len(old)) == old and device.state() == (0, 0, WENT_BACK)


def test_a_new_program_nobody_talks_to_does_not_stay(device):
    device.load(ACTIVE, image("1.0.0"))
    device.load(STAGED, image("1.1.0"))
    device.lib.host_boot(0)
    device.lib.host_stage()
    device.lib.host_boot(0)
    device.lib.host_start(0)
    device.run(599_000)
    assert not device.lib.host_restart_wanted() and device.state()[0] == 4
    device.run(2_000)
    assert device.lib.host_restart_wanted()


@pytest.mark.parametrize("bad, result", [
    (image("2.0.0", key=Ed25519PrivateKey.generate()), REFUSED), (image("2.0.0")[:-4] + b"\0\0\0\0", REFUSED), (image("1.0.0"), OLDER), (image("0.9.9"), OLDER)])
def test_what_is_never_installed(device, bad, result):
    old = image("1.0.0")
    device.load(ACTIVE, old)
    device.load(STAGED, bad)
    device.lib.host_boot(0)
    assert device.lib.host_stage()
    assert device.lib.host_boot(0) == 1 and device.area(ACTIVE, len(old)) == old and device.state() == (0, 0, result)


def test_a_program_for_other_hardware_is_not_even_staged(device):
    device.load(STAGED, image("2.0.0", hardware=2))
    device.lib.host_boot(0)
    assert not device.lib.host_stage()


def test_without_a_good_program_recovery_takes_a_signed_one(device):
    device.inputs.service = False
    assert device.lib.host_boot(0) == 0
    device.start(recovery=1)
    assert device.read(1) & 64 and device.write(0, 5) == 1
    assert send(device, image("1.0.0")) == ([], 0)
    assert device.lib.host_boot(0) == 1


def test_a_failed_first_program_leads_back_to_recovery(device):
    device.lib.host_boot(0)
    device.load(STAGED, image("1.0.0"))
    device.lib.host_stage()
    assert [device.lib.host_boot(0) for _ in range(5)] == [1, 1, 1, 0, 0]


def test_power_may_go_at_any_moment_of_an_update(device):
    """At every single step, and once more while recovering from it. There is always a whole, signed program at the end."""
    lib = device.lib
    old, new = image("1.0.0", 256), image("1.1.0", 256)

    def ready():
        lib.host_new()
        device.load(ACTIVE, old)
        device.load(STAGED, new)
        assert lib.host_boot(0) == 1 and lib.host_stage()
    ready()
    assert lib.host_boot(0) == 1
    total = lib.host_steps()
    assert total > 350
    for first in range(1, total + 1):
        ready()
        assert lib.host_boot(first) == (-1 if first <= total else 1)
        second = lib.host_boot(1 + first * 7 % total)
        assert second in (-1, 1)
        assert lib.host_boot(0) == 1 and device.area(ACTIVE, len(new)) == new, first
        tries = device.state()[1]
        assert 1 <= tries <= 3
    # The way back too.
    for first in range(1, 200, 3):
        ready()
        for _ in range(3):
            lib.host_boot(0)
        lib.host_boot(first)
        assert lib.host_boot(0) == 1 and device.area(ACTIVE, len(old)) == old, first


def test_the_secret_key_is_for_its_owner_only(tmp_path):
    tool.new_key(str(tmp_path / "keys/device"))
    assert os.stat(tmp_path / "keys/device.key").st_mode & 0o77 == 0
    with pytest.raises(FileExistsError):
        tool.new_key(str(tmp_path / "keys/device"))
