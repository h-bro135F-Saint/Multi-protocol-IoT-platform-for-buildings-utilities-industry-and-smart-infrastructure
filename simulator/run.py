"""Plays the simulated fleet live, including the faults real devices produce.

BACnet and MQTT devices publish to the broker. LoRaWAN devices go through simulated gateways to ChirpStack. Modbus
meters wait to be asked, by the site collector.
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

import paho.mqtt.client as mqtt
from chirpstack_api import gw

from adapters.registry import metric_dictionary
from simulator.encode import as_bytes, gateway_stats, lorawan_payload, message, profile_of, read_command
from simulator.fleet import (
    CONNECTIONS,
    EDGE,
    FARM_GATEWAY,
    FLEET,
    GATEWAY,
    JOIN_EUI,
    OTHER_FLEET,
    SPARE,
    SPARE_MODBUS,
    app_key,
)
from simulator.lorawan import JOIN_ACCEPT, LorawanDevice
from simulator.modbus import ModbusServer, registers
from simulator.physics import measure, obey

log = logging.getLogger("simulator")
INTERVAL = int(os.environ.get("SIM_INTERVAL_S", "10"))
CYCLE = 720
# Seconds within each 12-minute cycle.
WASTE_SILENT = range(420, 620)   # long enough to raise the offline alarm
EDGE_OFFLINE = range(300, 325)   # short outage: the edge keeps its readings and sends them afterwards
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

    def __init__(self, device: dict, gateway: Gateway):
        self.device, self.gateway = device, gateway
        self.profile = profile_of(device["model_key"])
        self.radio = LorawanDevice(device["external_id"], JOIN_EUI, bytes.fromhex(app_key(device["external_id"])))
        self.settings: dict = {}
        if self.profile.get("device_class") == "C":
            self.radio.battery_pct = None  # mains powered
        self.cycle = 0
        self.lock = threading.Lock()
        gateway.devices.append(self)

    def report(self, change=None, cut: bool = False, twice: bool = False) -> None:
        with self.lock:
            if not self.radio.session:
                self.gateway.up(self.radio.join_request())
                return
            values = obey(measure(self.device["model_key"], self.device["install"], time.time(), self.cycle),
                          self.settings)
            data = lorawan_payload(self.profile, change(values) if change else values)
            frame = self.radio.uplink(self.profile["f_port"], data[:len(data) // 2] if cut else data)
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


async def serve_modbus() -> None:
    meters = [d for d in [*FLEET, *SPARE_MODBUS] if "modbus" in d]
    for c in CONNECTIONS:
        units = {d["modbus"][1]: modbus_unit(d) for d in meters if d["modbus"][0] == c["name"]}
        await ModbusServer(units, c["transport"] == "rtu_tcp", fault_rate=0.02).start(c["port"])
    await asyncio.Event().wait()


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

    nodes, wired = [], []
    for device, home in [*((d, GATEWAY) for d in [*FLEET, *SPARE]), *((d, FARM_GATEWAY) for d in OTHER_FLEET)]:
        profile = profile_of(device["model_key"])
        if profile["protocol"] == "modbus" or profile.get("collector"):
            continue
        if profile["protocol"] != "lorawan":
            wired.append(device)
        elif device["external_id"] not in gateways:
            nodes.append(Node(device, gateways[home]))

    threading.Thread(target=lambda: asyncio.run(serve_modbus()), daemon=True).start()
    started = time.time()
    held: list[tuple[str, bytes]] = []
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
        for device in wired:
            name = device["external_id"]
            roll = random.random()
            if roll < 0.02:
                log.info("fault: %s skips a message", name)
                continue
            values = measure(device["model_key"], device["install"], now, cycle)
            topic, body = message(device, out_of_range(values) if roll < 0.03 else values,
                                  datetime.fromtimestamp(now, UTC), EDGE, GATEWAY)
            payload = as_bytes(body)
            if roll < 0.03:
                log.info("fault: %s sends an impossible value", name)
            elif roll < 0.04:
                log.info("fault: %s sends a damaged message", name)
                payload = payload[:len(payload) // 2]
            if topic.startswith(f"edge/{EDGE}/") and cycle in EDGE_OFFLINE:
                held.append((topic, payload))
                continue
            for _ in range(2 if 0.04 <= roll < 0.07 else 1):
                client.publish(topic, payload, qos=1)
        if held and cycle not in EDGE_OFFLINE:
            log.info("edge reconnected, sending %s stored messages", len(held))
            for topic, payload in held:
                client.publish(topic, payload, qos=1)
            held.clear()
        stopping.wait(max(0, INTERVAL - (time.time() - now)))
    client.disconnect()
    client.loop_stop()


if __name__ == "__main__":
    main()
