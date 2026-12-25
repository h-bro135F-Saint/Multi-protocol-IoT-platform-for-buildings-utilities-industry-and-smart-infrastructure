"""One Modbus connection: a TCP address or a serial line. Reads only; there is no code here that writes."""

import asyncio

from pymodbus.client import AsyncModbusSerialClient, AsyncModbusTcpClient
from pymodbus.exceptions import ConnectionException, ModbusException
from pymodbus.framer import FramerType

READERS = {1: "read_coils", 2: "read_discrete_inputs", 3: "read_holding_registers", 4: "read_input_registers"}


# What the device's own error numbers mean for the person reading them. Any other number is a refusal.
EXCEPTIONS = {5: "busy", 6: "busy", 10: "no_answer", 11: "no_answer"}


class ReadError(Exception):
    """Why a device could not be read. The code is what the platform explains to people."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


class Bus:
    def __init__(self, c: dict):
        timeout = c["timeout_ms"] / 1000
        # One retry: a dead device must not hold up the others on the same line for long.
        shared = {"timeout": timeout, "retries": 1, "reconnect_delay": 0}
        if c["transport"] == "serial":
            self.client = AsyncModbusSerialClient(c["serial_port"], baudrate=c["baud"], parity=c["parity"],
                                                  stopbits=c["stop_bits"], bytesize=8, **shared)
        else:
            framer = FramerType.RTU if c["transport"] == "rtu_tcp" else FramerType.SOCKET
            self.client = AsyncModbusTcpClient(c["host"], port=c["port"], framer=framer, **shared)
        self.connect_limit = max(3.0, timeout)

    async def read(self, spec: dict) -> dict:
        """Every block of one device, or an error. Never part of a device, so its values belong together."""
        if not self.client.connected:
            try:
                connected = await asyncio.wait_for(self.client.connect(), self.connect_limit)
            except (OSError, TimeoutError, ModbusException) as exc:
                raise ReadError("no_connection", str(exc)) from exc
            if not connected:
                raise ReadError("no_connection")
        return {"blocks": [await self._block(spec["unit"], r["function"], r["start"], r["count"]) for r in spec["reads"]]}

    async def _block(self, unit: int, function: int, start: int, count: int) -> dict:
        try:
            reply = await getattr(self.client, READERS[function])(start, count=count, device_id=unit)
        except ConnectionException as exc:
            raise ReadError("no_connection", str(exc)) from exc
        except (ModbusException, TimeoutError, OSError) as exc:
            # A new connection next time: a network path can die without either end being told.
            self.client.close()
            raise ReadError("no_answer") from exc
        if reply.isError():
            number = getattr(reply, "exception_code", 0)
            raise ReadError(EXCEPTIONS.get(number, "refused"), f"exception {number} at {start}, count {count}")
        values = [int(b) for b in reply.bits[:count]] if function < 3 else list(reply.registers)
        if len(values) != count:
            raise ReadError("bad_reply", f"asked for {count} values, got {len(values)}")
        return {"function": function, "start": start, "registers": values}

    def close(self) -> None:
        self.client.close()
