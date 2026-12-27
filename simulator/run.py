"""Plays the simulated fleet live, including the faults real devices produce.

Devices with a login of their own publish to the broker; see direct.py. LoRaWAN devices go through simulated gateways to ChirpStack. Modbus meters and
BACnet controllers wait to be asked, by the site collector.
"""

import asyncio
import base64
import json
import logging
import os
import random
import signal
import threading
import time
from datetime import UTC, datetime
from pathlib import Path

import paho.mqtt.client as mqtt
from chirpstack_api import gw

from adapters.registry import metric_dictionary
from simulator.bacnet import serve_bacnet
from simulator.direct import connect
from simulator.encode import as_bytes, gateway_stats, profile_of, read_command, uplink
from simulator.fleet import (
    CONNECTIONS,
    FARM_GATEWAY,
    FLEET,
    GATEWAY,
    JOIN_EUI,
    OTHER_FLEET,
    SITE_NETWORK,
    SPARE,
    SPARE_BACNET,
    SPARE_MODBUS,
    SPARE_MQTT,
    app_key,
)
from simulator.lorawan import JOIN_ACCEPT, LorawanDevice
from simulator.modbus import ModbusServer, registers
from simulator.physics import measure, obey, play

log = logging.getLogger("simulator")
INTERVAL = int(os.environ.get("SIM_INTERVAL_S", "10"))
CYCLE = 720
# Seconds within each 12-minute cycle.
WASTE_SILENT = range(420, 620)   # long enough to raise the offline alarm
WASTE = "a84041000181c005"
CHANNELS = [868_100_000, 868_300_000, 868_500_000]


def out_of_range(values: dict) -> dict:
    key = random.choice(list(values))
    name = key[0] if isinstance(key, tuple) else key
    return values | {key: metric_dictionary()[name]["max"] * 1.5 + 1}


class Gateway:
    """A LoRaWAN gateway: passes radio frames between its devices and ChirpStack, and reports its traffic."""

    def __init__(self, gateway_id: str, client: mqtt.Client):
        self.id, self.client = gateway_id, client
        self.devices: list[Node] = []
        self.good = self.sent = 0

    def publish(self, event: str, body: dict) -> None:
        self.client.publish(f"eu868/gateway/{self.id}/event/{event}", as_bytes(body), qos=1)

    def up(self, frame: bytes) -> None:
        self.good += 1
        self.publish("up", {
            "phyPayload": base64.b64encode(frame).decode(),
            "txInfo": {"frequency": random.choice(CHANNELS), "modulation": {
                "lora": {"bandwidth": 125000, "spreadingFactor": 7, "codeRate": "CR_4_5"}}},
            "rxInfo": {"gatewayId": self.id, "uplinkId": random.getrandbits(32),
                       "gwTime": datetime.now(UTC).isoformat(), "rssi": random.randint(-112, -78),
                       "snr": round(random.uniform(-4, 9), 1), "context": "AAAAAA==", "crcStatus": "CRC_OK"}})

    def down(self, payload: bytes) -> None:
        # ChirpStack answers in JSON only once it has heard JSON from the gateway. After its restart, the first
        # downlink can be protobuf.
        if payload.startswith(b"{"):
            body = json.loads(payload)
            downlink_id, frame = body["downlinkId"], base64.b64decode(body["items"][0]["phyPayload"])
        else:
            body = gw.DownlinkFrame.FromString(payload)
            downlink_id, frame = body.downlink_id, body.items[0].phy_payload
        self.publish("ack", {"gatewayId": self.id, "downlinkId": downlink_id, "items": [{"status": "OK"}]})
        self.sent += 1
        for device in self.devices:
            if device.hear(frame):
                return

    def stats(self) -> None:
        values = {"gateway_rx_good": self.good, "gateway_rx_damaged": 0, "gateway_tx_sent": self.sent}
        self.good = self.sent = 0
        topic, body = gateway_stats(self.id, datetime.now(UTC).isoformat(), values)
        self.client.publish(topic, as_bytes(body), qos=1)


class Node:
    """One simulated LoRaWAN sensor or controller."""

    def __init__(self, device: dict, gateway: Gateway, begun: float | None):
        self.device, self.gateway, self.begun = device, gateway, begun
        self.profile = profile_of(device["model_key"])
        self.radio = LorawanDevice(device["external_id"], JOIN_EUI, bytes.fromhex(app_key(device["external_id"])))
        self.settings: dict = {}
        if self.profile.get("device_class") == "C":
            self.radio.battery_pct = None  # mains powered
        self.cycle = self.reports = 0
        self.lock = threading.Lock()
        gateway.devices.append(self)

    def report(self, change=None, cut: bool = False, twice: bool = False) -> None:
        with self.lock:
            if not self.radio.session:
                self.gateway.up(self.radio.join_request())
                return
            values = obey(play(self.device, time.time(), self.cycle, self.begun), self.settings)
            port, data = uplink(self.device, self.profile, change(values) if change else values,
                                health=self.reports % 6 == 0)
            self.reports += 1
            frame = self.radio.uplink(port, data[:len(data) // 2] if cut else data)
            self.gateway.up(frame)
        if twice:
            time.sleep(0.5)
            self.gateway.up(frame)

    def hear(self, frame: bytes) -> bool:
        with self.lock:
            if frame[0] == JOIN_ACCEPT:
                if not self.radio.join_accept(frame):
                    return False
                log.info("%s joined", self.device["external_id"])
            else:
                heard = self.radio.downlink(frame)
                if heard is None:
                    return False
                command = read_command(self.profile, heard[1]) if heard[0] else None
                if not command:
                    return True
                self.settings[command[0]] = command[1]
                log.info("%s obeys: %s = %s", self.device["external_id"], *command)
        # Start with a reading after a join, and show the new state after a command.
        threading.Timer(1.5, self.report).start()
        return True


def modbus_unit(device: dict):
    """The meter's memory, worked out anew for each question. A second is one snapshot, so 32-bit values fit together."""
    profile = profile_of(device["model_key"])
    seen: tuple[int, dict] = (0, {})

    def look(function: int, address: int) -> int | None:
        nonlocal seen
        if seen[0] != int(time.time()):
            seen = int(time.time()), registers(profile, measure(device["model_key"], {}, time.time(), None))
        return seen[1].get((function, address))
    return look


async def serve_site() -> None:
    meters = [d for d in [*FLEET, *SPARE_MODBUS] if profile_of(d["model_key"])["protocol"] == "modbus"]
    for c in CONNECTIONS:
        if c["transport"] == "bacnet_ip":
            continue
        units = {d["wire"][1]: modbus_unit(d) for d in meters if d["wire"][0] == c["name"]}
        await ModbusServer(units, c["transport"] == "rtu_tcp", fault_rate=0.02).start(c["port"])
    controller, *modules = (d for d in FLEET if profile_of(d["model_key"])["protocol"] == "bacnet")
    await serve_bacnet(SITE_NETWORK, controller, SPARE_BACNET, modules)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    stopping = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stopping.set())
    signal.signal(signal.SIGINT, lambda *_: stopping.set())

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="iot-simulator", clean_session=False)
    client.username_pw_set(os.environ.get("MQTT_USERNAME", ""), os.environ.get("MQTT_PASSWORD", ""))
    gateways = {g: Gateway(g, client) for g in (GATEWAY, FARM_GATEWAY)}

    def connected(c, userdata, flags, reason, properties):
        log.info("broker: %s", reason)
        c.subscribe("eu868/gateway/+/command/down")

    def received(c, userdata, m):
        gateway = gateways.get(m.topic.split("/")[2])
        if gateway:
            gateway.down(m.payload)

    client.on_connect, client.on_message = connected, received
    client.connect_async(os.environ.get("MQTT_HOST", "localhost"), int(os.environ.get("MQTT_PORT", "1883")))
    client.loop_start()

    file = Path(os.environ.get("LOGINS_FILE", "/nowhere"))
    logins = json.loads(file.read_text()) if file.exists() else {}
    begun = logins.pop("begun", None)
    nodes = []
    for device, home in [*((d, GATEWAY) for d in [*FLEET, *SPARE]), *((d, FARM_GATEWAY) for d in OTHER_FLEET)]:
        profile = profile_of(device["model_key"])
        if profile["protocol"] == "lorawan" and device["external_id"] not in gateways:
            nodes.append(Node(device, gateways[home], begun))

    direct = connect([*FLEET, *SPARE_MQTT], logins, begun)
    threading.Thread(target=lambda: asyncio.run(serve_site()), daemon=True).start()
    started = time.time()
    while not stopping.is_set():
        now = time.time()
        cycle = int(now - started) % CYCLE
        for node in nodes:
            name, node.cycle = node.device["external_id"], cycle
            if name == WASTE and cycle in WASTE_SILENT:
                continue
            roll = random.random() if node.radio.session else 1
            if roll < 0.02:
                log.info("fault: %s skips a message", name)
                continue
            fault = "an impossible value" if roll < 0.03 else "a damaged message" if roll < 0.04 else ""
            if fault:
                log.info("fault: %s sends %s", name, fault)
            node.report(out_of_range if roll < 0.03 else None, cut=0.03 <= roll < 0.04, twice=0.04 <= roll < 0.05)
        for gateway in gateways.values():
            gateway.stats()
        for sender in direct:
            sender.report(now, cycle, out_of_range)
        stopping.wait(max(0, INTERVAL - (time.time() - now)))
    for sender in direct:
        sender.stop()
    client.disconnect()
    client.loop_stop()


if __name__ == "__main__":
    main()
