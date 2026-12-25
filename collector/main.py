"""Site collector: reads Modbus and BACnet devices on the local network and delivers the readings to the platform.

It needs one file, made on the gateway's page in the platform. What to read comes from the platform and is kept on
disk, so reading goes on without a connection and after a restart.
"""

import asyncio
import json
import logging
import os
import signal
import ssl
import tempfile
import time
from pathlib import Path

import paho.mqtt.client as mqtt

from collector.buffer import Buffer
from collector.poller import Poller, now

log = logging.getLogger("collector")
VERSION = "1.1"
IN_FLIGHT = 100


def tls(access: dict) -> ssl.SSLContext:
    context = ssl.create_default_context(cadata=access["ca"])
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # Python reads a certificate only from a file, so it exists for a moment, readable by this user alone.
    with tempfile.NamedTemporaryFile("w") as f:
        f.write(access["key"] + access["certificate"])
        f.flush()
        context.load_cert_chain(f.name)
    return context


class Collector:
    def __init__(self, access: dict, folder: Path):
        self.folder = folder
        self.topic = f"collector/{access['id']}"
        self.buffer = Buffer(str(folder / "buffer.sqlite3"))
        self.poller = Poller(self.buffer)
        self.started = time.monotonic()
        self.status_every = 30
        self.connected = False
        # True once the platform has sent settings on this connection. If this collector's access was replaced they
        # never come, and the readings stay here until the new file is installed instead of being refused there.
        self.confirmed = False
        self.replaced = False
        self.next_report = 0.0
        self.sent_up_to = 0
        # Messages handed to the MQTT client and not confirmed yet. The client itself repeats them after a reconnect.
        self.in_flight: dict[int, int] = {}
        self.wake = asyncio.Event()
        self.loop = asyncio.get_running_loop()
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=access["id"])
        self.client.tls_set_context(tls(access))
        self.client.reconnect_delay_set(1, 60)
        self.client.on_connect = lambda c, u, f, reason, p: self._call(self._on_connect, reason)
        self.client.on_disconnect = lambda c, u, f, reason, p: self._call(self._on_disconnect, reason)
        self.client.on_message = lambda c, u, m: self._call(self._on_message, m.topic, m.payload)
        self.client.on_publish = lambda c, u, mid, reason, p: self._call(self._on_delivered, mid)
        self.client.connect_async(access["host"], access["port"], keepalive=30)

    def _call(self, function, *args) -> None:
        """The MQTT client has its own thread. Everything else happens on the event loop."""
        self.loop.call_soon_threadsafe(function, *args)

    def _on_connect(self, reason) -> None:
        if reason.is_failure:
            log.error("the platform refused the connection: %s", reason)
            return
        log.info("connected, %s readings waiting", self.buffer.waiting)
        self.connected = True
        self.next_report = time.monotonic() + 2  # after the settings, which the broker sends at once
        self.client.subscribe([(f"{self.topic}/config", 1), (f"{self.topic}/request", 1)])
        self.wake.set()

    def _on_disconnect(self, reason) -> None:
        if self.connected:
            log.warning("connection lost (%s). Readings are kept until it returns", reason)
        self.connected = self.confirmed = False

    def _on_message(self, topic: str, payload: bytes) -> None:
        if not payload:
            self.confirmed, self.replaced = False, True
            log.error("this collector's access was replaced. Readings are kept; install the new connection file")
            return
        try:
            body = json.loads(payload)
        except ValueError:
            log.error("unreadable message on %s", topic)
            return
        work = self._configure(body) if topic.endswith("/config") else self._answer(body)
        task = self.loop.create_task(work)
        task.add_done_callback(lambda t: t.exception() and log.error("could not handle %s", topic,
                                                                     exc_info=t.exception()))

    async def _configure(self, settings: dict) -> None:
        self.status_every = settings.get("status_interval_s", 30)
        await self.poller.apply(settings)
        # Stored after it worked, so settings that cannot be used never replace good ones on disk.
        self.buffer.write("settings", settings)
        self.confirmed, self.replaced = True, False
        self.report()
        self.wake.set()

    async def _answer(self, request: dict) -> None:
        if "scan_id" in request:
            name = {"scan_id": request["scan_id"]}
            result = await self.poller.scan(request["connection"], request.get("instance"))
        else:
            name = {"check_id": request["check_id"]}
            result = await self.poller.check(request["device"])
        self.client.publish(f"{self.topic}/check", json.dumps({**name, **result}), qos=1)

    def _on_delivered(self, mid: int) -> None:
        row = self.in_flight.pop(mid, None)
        if row is not None:
            self.buffer.delivered(row)
            self.wake.set()

    def send(self) -> None:
        """Oldest first, with a limit on how many are unconfirmed at once."""
        room = IN_FLIGHT - len(self.in_flight)
        if not self.confirmed or room <= 0:
            return
        for row_id, device, payload in self.buffer.after(self.sent_up_to, room):
            self.in_flight[self.client.publish(f"{self.topic}/data/{device}", payload, qos=1).mid] = row_id
            self.sent_up_to = row_id

    def report(self) -> None:
        if self.connected and not self.replaced:
            self.client.publish(f"{self.topic}/status", json.dumps({
                "observed_at": now(), "version": VERSION, "revision": self.poller.revision if self.confirmed else None,
                "uptime_s": round(time.monotonic() - self.started), "waiting": self.buffer.waiting,
                "oldest_waiting_at": self.buffer.oldest(), "dropped": self.buffer.dropped(),
                "devices": self.poller.health()}), qos=1)

    async def run(self, stop: asyncio.Event) -> None:
        saved = self.buffer.read("settings")
        if saved:
            self.status_every = saved.get("status_interval_s", 30)
            await self.poller.apply(saved)
        self.client.loop_start()
        while not stop.is_set():
            self.send()
            (self.folder / "alive").touch()
            if self.connected and time.monotonic() >= self.next_report:
                self.report()
                self.next_report = time.monotonic() + self.status_every
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), 0.5)
            except TimeoutError:
                pass
        await self.poller.stop()
        self.client.disconnect()
        self.client.loop_stop()
        self.buffer.close()


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    for library in ("pymodbus", "bacpypes3"):
        logging.getLogger(library).setLevel(logging.CRITICAL)  # its errors are reported here, once per outage
    access = json.loads(Path(os.environ.get("COLLECTOR_FILE", "/access/collector.json")).read_text())
    stop = asyncio.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    await Collector(access, Path(os.environ.get("COLLECTOR_DATA", "/data"))).run(stop)


if __name__ == "__main__":
    asyncio.run(main())
