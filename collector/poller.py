"""Decides what to read when. Each connection is served by one task, because a serial line carries one question at a time."""

import asyncio
import json
import logging
import time
import uuid
from datetime import UTC, datetime

from collector.buffer import Buffer
from collector.bus import Bus, ReadError

log = logging.getLogger("poller")
# After this many failures in a row, a device is asked less often so it does not slow down its neighbours.
GIVE_WAY_AFTER = 3
GIVE_WAY_S = 30


class Device:
    def __init__(self, spec: dict):
        self.spec, self.id = spec, spec["id"]
        self.due = time.monotonic()
        self.ok = self.failed = self.failures_in_row = 0
        self.ok_at = self.problem_at = self.problem = self.detail = self.response_ms = None

    def health(self) -> dict:
        return {"id": self.id, "ok": self.ok, "failed": self.failed, "ok_at": self.ok_at,
                "response_ms": self.response_ms, "problem": self.problem, "problem_detail": self.detail,
                "problem_at": self.problem_at}


class Poller:
    def __init__(self, buffer: Buffer):
        self.buffer = buffer
        self.revision: str | None = None
        self.devices: dict[str, tuple[Device, asyncio.Queue]] = {}
        self.tasks: list[asyncio.Task] = []

    async def apply(self, settings: dict) -> None:
        """Replaces the whole plan. Counters of devices that stay are kept."""
        if settings.get("revision") == self.revision:
            return
        await self.stop()
        before, self.devices, self.tasks = self.devices, {}, []
        for connection in settings.get("connections", []):
            checks: asyncio.Queue = asyncio.Queue()
            devices = []
            for spec in connection["devices"]:
                device = before[spec["id"]][0] if spec["id"] in before else Device(spec)
                device.spec, device.due = spec, time.monotonic()
                devices.append(device)
                self.devices[device.id] = (device, checks)
            self.tasks.append(asyncio.create_task(self._serve(connection, devices, checks)))
        self.revision = settings.get("revision")
        log.info("settings %s: %s devices on %s connections", self.revision, len(self.devices), len(self.tasks))

    async def stop(self) -> None:
        for task in self.tasks:
            task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def _serve(self, connection: dict, devices: list[Device], checks: asyncio.Queue) -> None:
        bus = Bus(connection)
        try:
            while True:
                device = min(devices, key=lambda d: d.due, default=None)
                wait = max(0.0, device.due - time.monotonic()) if device else None
                try:
                    asked, answer = await asyncio.wait_for(checks.get(), wait)
                except TimeoutError:
                    await self._poll(bus, connection, device)
                    continue
                if not answer.done():
                    answer.set_result(await self._read(bus, asked))
        finally:
            bus.close()

    async def _read(self, bus: Bus, device: Device) -> dict:
        started = time.monotonic()
        try:
            blocks = await bus.read(device.spec["unit"], device.spec["reads"])
        except ReadError as exc:
            device.failed += 1
            device.failures_in_row += 1
            if device.failures_in_row == 1:
                log.warning("%s: %s %s", device.id, exc.code, exc.detail)
            device.problem, device.detail, device.problem_at = exc.code, exc.detail[:300], now()
            return {"observed_at": device.problem_at, "error": exc.code, "detail": device.detail}
        if device.failures_in_row:
            log.info("%s answers again", device.id)
        device.ok += 1
        device.failures_in_row = 0
        device.ok_at, device.response_ms = now(), round((time.monotonic() - started) * 1000)
        return {"observed_at": device.ok_at, "blocks": blocks}

    async def _poll(self, bus: Bus, connection: dict, device: Device) -> None:
        result = await self._read(bus, device)
        if "blocks" in result:
            message = {"event_id": str(uuid.uuid4()), "endpoint": connection["name"], **result}
            await asyncio.to_thread(self.buffer.put, device.id, json.dumps(message), result["observed_at"])
        interval = device.spec["interval_s"]
        if device.failures_in_row >= GIVE_WAY_AFTER:
            interval = max(interval, GIVE_WAY_S)
        # When reading took too long, skip the missed turns instead of asking several times in a row.
        device.due = max(device.due + interval, time.monotonic())

    async def check(self, device_id: str) -> dict:
        """Reads one device now, for the commissioning test."""
        if device_id not in self.devices:
            return {"observed_at": now(), "error": "not_configured"}
        device, checks = self.devices[device_id]
        answer = asyncio.get_running_loop().create_future()
        checks.put_nowait((device, answer))
        try:
            return await asyncio.wait_for(answer, 15)
        except TimeoutError:
            return {"observed_at": now(), "error": "busy"}

    def health(self) -> list[dict]:
        return [device.health() for device, _ in self.devices.values()]


def now() -> str:
    return datetime.now(UTC).isoformat()
