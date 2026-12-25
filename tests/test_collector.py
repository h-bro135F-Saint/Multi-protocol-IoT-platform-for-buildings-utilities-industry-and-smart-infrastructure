"""The site collector by itself: reading real Modbus frames and keeping readings on disk."""

import asyncio
import json
import os
import threading
import tty

import pytest

from collector.buffer import Buffer
from collector.bus import READERS, Bus, ReadError
from collector.poller import Poller
from simulator.modbus import ModbusServer, answer, crc16

READS = [{"function": 3, "start": 100, "count": 2}, {"function": 2, "start": 10, "count": 9}]
MEMORY = {(3, 100): 0xFA24, (3, 101): 7, **{(2, 10 + i): int(i in (0, 8)) for i in range(9)}}
BLOCKS = [{"function": 3, "start": 100, "registers": [0xFA24, 7]},
          {"function": 2, "start": 10, "registers": [1, 0, 0, 0, 0, 0, 0, 0, 1]}]


def look(function, address):
    return MEMORY.get((function, address))


def line(port, transport="tcp", timeout_ms=200, devices=()):
    return {"id": "c1", "name": "Panel", "transport": transport, "host": "127.0.0.1", "port": port,
            "timeout_ms": timeout_ms, "devices": list(devices)}


def device(name="m1", unit=1, interval=0.05, reads=READS):
    return {"id": name, "unit": unit, "interval_s": interval, "reads": reads}


async def served(units, rtu=False):
    server = await ModbusServer(units, rtu).start(0, "127.0.0.1")
    return server, server.sockets[0].getsockname()[1]


def test_simulated_meter_speaks_by_the_book():
    assert crc16(bytes.fromhex("01030000000a")).hex() == "c5cd"  # the example in the Modbus serial line guide
    assert answer(bytes.fromhex("0300640002"), look).hex() == "0304fa240007"
    assert answer(bytes.fromhex("02000a0009"), look).hex() == "02020101"
    assert answer(bytes.fromhex("0300660001"), look).hex() == "8302"  # no such address
    assert answer(bytes.fromhex("0600640001"), look).hex() == "8601"  # writing is refused


def test_collector_has_only_reading_functions():
    assert set(READERS) == {1, 2, 3, 4} and all(name.startswith("read_") for name in READERS.values())


@pytest.mark.parametrize("transport", ["tcp", "rtu_tcp"])
def test_reads_over_the_network(transport):
    async def go():
        server, port = await served({7: look}, rtu=transport == "rtu_tcp")
        bus = Bus(line(port, transport))
        assert await bus.read({"unit": 7, "reads": READS}) == {"blocks": BLOCKS}
        with pytest.raises(ReadError) as silent:
            await bus.read({"unit": 8, "reads": READS})
        assert silent.value.code == "no_answer"
        with pytest.raises(ReadError) as refused:
            await bus.read({"unit": 7, "reads": [{"function": 3, "start": 500, "count": 1}]})
        assert refused.value.code == "refused" and "exception 2" in refused.value.detail
        assert await bus.read({"unit": 7, "reads": READS}) == {"blocks": BLOCKS}  # still usable after errors
        bus.close()
        server.close()
        gone = Bus(line(port, transport))
        with pytest.raises(ReadError) as unreachable:
            await gone.read({"unit": 7, "reads": READS})
        assert unreachable.value.code == "no_connection"
    asyncio.run(go())


def test_a_connection_that_died_silently_is_replaced():
    """The first connection swallows everything, as after a router restart. The next one works."""
    async def go():
        _real, port = await served({7: look})
        opened = []

        async def swallow_the_first(reader, writer):
            opened.append(writer)
            if len(opened) == 1:
                return
            to, back = (await asyncio.open_connection("127.0.0.1", port))[::-1]

            async def copy(source, target):
                while data := await source.read(300):
                    target.write(data)
            await asyncio.gather(copy(reader, to), copy(back, writer))
        front = await asyncio.start_server(swallow_the_first, "127.0.0.1", 0)
        bus = Bus(line(front.sockets[0].getsockname()[1]))
        with pytest.raises(ReadError):
            await bus.read({"unit": 7, "reads": READS})
        assert await bus.read({"unit": 7, "reads": READS}) == {"blocks": BLOCKS} and len(opened) == 2
        bus.close()
    asyncio.run(go())


def test_reads_over_a_serial_line():
    """A pseudo-terminal stands in for the RS-485 adapter, so the operating system's serial driver is used."""
    ours, theirs = os.openpty()
    tty.setraw(ours)
    tty.setraw(theirs)

    def meter():
        while True:
            frame = b""
            while len(frame) < 8:
                try:
                    frame += os.read(ours, 8 - len(frame))
                except OSError:
                    return
            assert crc16(frame[:-2]) == frame[-2:]
            reply = frame[:1] + answer(frame[1:-2], look)
            os.write(ours, reply + crc16(reply))
    threading.Thread(target=meter, daemon=True).start()

    async def go():
        bus = Bus({"transport": "serial", "serial_port": os.ttyname(theirs), "baud": 9600, "parity": "N", "stop_bits": 1,
                   "timeout_ms": 1000})
        assert await bus.read({"unit": 7, "reads": READS}) == {"blocks": BLOCKS}
        bus.close()
    asyncio.run(go())


def test_buffer_keeps_order_and_survives_a_restart(tmp_path):
    path = str(tmp_path / "b.sqlite3")
    buffer = Buffer(path)
    for i in range(5):
        buffer.put(f"m{i}", str(i), f"2026-01-01T00:00:0{i}Z")
    buffer.write("settings", {"revision": "r"})
    first = buffer.after(0, 2)
    assert [row[1:] for row in first] == [("m0", "0"), ("m1", "1")]
    buffer.delivered(first[0][0])
    again = Buffer(path)  # as after a power cut: the first one was never closed
    assert (again.waiting, again.oldest(), again.read("settings")) == (4, "2026-01-01T00:00:01Z", {"revision": "r"})


def test_full_buffer_drops_the_oldest_and_counts_it(tmp_path):
    buffer = Buffer(str(tmp_path / "b.sqlite3"), limit=3)
    for i in range(5):
        buffer.put("m", str(i), "t")
    assert [row[2] for row in buffer.after(0, 10)] == ["2", "3", "4"] and buffer.dropped() == 2


def poll(tmp_path, units, connections, seconds, then=None):
    """Runs the poller against a simulated line and returns what it buffered."""
    async def go():
        server, port = await served(units)
        buffer = Buffer(str(tmp_path / "b.sqlite3"))
        poller = Poller(buffer)
        await poller.apply({"revision": "1", "connections": [c | {"port": port} for c in connections]})
        await asyncio.sleep(seconds)
        extra = await then(poller) if then else None
        await poller.stop()
        server.close()
        rows = [(name, json.loads(body)) for _, name, body in buffer.after(0, 1000)]
        return rows, {h["id"]: h for h in poller.health()}, extra
    return asyncio.run(go())


def test_dead_device_does_not_hold_up_its_neighbour(tmp_path):
    rows, health, _ = poll(tmp_path, {1: look}, [line(0, timeout_ms=100, devices=[device(), device("dead", unit=2)])], 2)
    assert {name for name, _ in rows} == {"m1"} and len(rows) >= 15
    assert rows[0][1]["blocks"] == BLOCKS and len({body["event_id"] for _, body in rows}) == len(rows)
    assert (health["dead"]["problem"], health["dead"]["ok"], health["dead"]["failed"]) == ("no_answer", 0, 3)


def test_partly_refused_device_sends_nothing(tmp_path):
    reads = [READS[0], {"function": 3, "start": 900, "count": 1}]
    rows, health, _ = poll(tmp_path, {1: look}, [line(0, devices=[device(reads=reads)])], 0.3)
    assert rows == [] and health["m1"]["problem"] == "refused"


def test_new_settings_replace_the_old_and_checks_are_answered(tmp_path):
    async def then(poller):
        good, unknown = await poller.check("m1"), await poller.check("nobody")
        await poller.apply({"revision": "2", "connections": []})
        return good, unknown, await poller.check("m1")
    _, health, (good, unknown, gone) = poll(tmp_path, {1: look}, [line(0, devices=[device(interval=60)])], 0.2, then)
    assert good["blocks"] == BLOCKS and unknown["error"] == gone["error"] == "not_configured" and health == {}
