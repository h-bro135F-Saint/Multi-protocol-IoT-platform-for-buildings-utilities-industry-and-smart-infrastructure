"""A small Modbus server for the simulated meters, written from the protocol specification.

It shares no code with the collector's Modbus library, so a mistake on one side shows up. It answers Modbus TCP and
RTU frames carried over TCP, as an RS-485 to Ethernet converter does.
"""

import asyncio
import logging
import random
import struct
from collections.abc import Callable

log = logging.getLogger("modbus")
# Returns the value of one register or input, or None when the unit has nothing there.
Lookup = Callable[[int, int, int], int | None]


def crc16(data: bytes) -> bytes:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0xA001 if crc & 1 else 0)
    return crc.to_bytes(2, "little")


def answer(pdu: bytes, look: Callable[[int, int], int | None]) -> bytes:
    """The reply to one request. Only the four reading functions exist, so a write is refused."""
    function = pdu[0]
    if function not in (1, 2, 3, 4) or len(pdu) != 5:
        return bytes([function | 0x80, 1])
    start, count = struct.unpack(">HH", pdu[1:])
    if not 1 <= count <= (125 if function > 2 else 2000):
        return bytes([function | 0x80, 3])
    values = [look(function, start + i) for i in range(count)]
    if None in values:
        return bytes([function | 0x80, 2])
    if function > 2:
        body = b"".join(v.to_bytes(2, "big") for v in values)
    else:
        body = bytearray((count + 7) // 8)
        for i, bit in enumerate(values):
            body[i // 8] |= bool(bit) << i % 8
    return bytes([function, len(body)]) + bytes(body)


class ModbusServer:
    def __init__(self, units: dict[int, Callable[[int, int], int | None]], rtu: bool, fault_rate: float = 0.0):
        self.units, self.rtu, self.fault_rate = units, rtu, fault_rate

    def reply(self, unit: int, pdu: bytes) -> bytes | None:
        """None is silence: nobody has this unit number, or the device missed the question."""
        if unit not in self.units:
            return None
        roll = random.random()
        if roll < self.fault_rate:
            log.info("fault: unit %s does not answer", unit)
            return None
        if roll < self.fault_rate * 1.5:
            log.info("fault: unit %s says it is busy", unit)
            return bytes([pdu[0] | 0x80, 6])
        return answer(pdu, self.units[unit])

    async def client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            while True:
                if self.rtu:
                    frame = await reader.readexactly(8)
                    if crc16(frame[:-2]) != frame[-2:]:
                        log.warning("damaged request")
                        return
                    pdu = self.reply(frame[0], frame[1:-2])
                    out = pdu and frame[:1] + pdu + crc16(frame[:1] + pdu)
                else:
                    transaction, protocol, length, unit = struct.unpack(">HHHB", await reader.readexactly(7))
                    if protocol or not 2 <= length <= 254:
                        return
                    pdu = self.reply(unit, await reader.readexactly(length - 1))
                    out = pdu and struct.pack(">HHHB", transaction, 0, len(pdu) + 1, unit) + pdu
                if out:
                    writer.write(out)
                    await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    async def start(self, port: int, host: str = "0.0.0.0") -> asyncio.Server:
        return await asyncio.start_server(self.client, host, port)


def registers(profile: dict, values: dict) -> dict[tuple[int, int], int]:
    """A device's memory: (function, address) -> register, laid out as the profile says."""
    from simulator.encode import field_bytes, field_value  # here because encode needs this module

    first = (profile.get("reads") or [{"function": profile.get("unit_function")}])[0]["function"]
    memory = {}
    for f in profile["fields"]:
        raw = field_bytes(f, field_value(values, f))
        words = [int.from_bytes(raw[i:i + 2], "big") for i in range(0, len(raw), 2)]
        if f.get("word_order", profile.get("word_order", "high_first")) == "low_first":
            words.reverse()
        memory |= {(f.get("function", first), f["address"] + i): w for i, w in enumerate(words)}
    return memory
