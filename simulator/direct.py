"""Simulated devices, gateways and converters that connect to the broker with a login of their own."""

import asyncio
import json
import logging
import random
import ssl
import threading
import time
from datetime import UTC, datetime

import paho.mqtt.client as mqtt

from simulator.bacnet import Controller, add_objects, address_in, device_object, show
from simulator.encode import as_bytes, mqtt_messages, profile_of
from simulator.fleet import BMS_INSTANCE, SHARED, SITE_NETWORK
from simulator.physics import play

log = logging.getLogger("direct")
STALE_S = 180  # the platform repeats every reading each minute


class Direct:
    """One login, and the devices that send through it."""

    def __init__(self, device: dict, behind: list[dict], login: dict, begun: float | None):
        self.device, self.behind, self.login, self.begun = device, behind, login, begun
        self.zigbee = profile_of(device["model_key"]).get("directory") == "zigbee2mqtt"
        self.started = time.time()
        self.shown: dict[str, tuple[dict, float]] = {}
        self.errors = 0
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=login["username"], clean_session=False)
        self.client.username_pw_set(login["username"], login["password"])
        self.client.tls_set_context(ssl.create_default_context(cadata=login["ca"]))
        if self.zigbee:
            self.client.will_set(login["send_to"] + "bridge/state", as_bytes({"state": "offline"}), qos=1, retain=True)
        self.client.on_connect, self.client.on_message = self._connected, self._received
        self.client.connect_async(login["host"], login["port"], keepalive=30)
        self.client.loop_start()

    def _connected(self, client, userdata, flags, reason, properties):
        log.info("%s: %s", self.device["external_id"], reason)
        client.subscribe(self.login["listen_to"] + "#", qos=1)
        if self.zigbee:
            self._send("bridge/state", {"state": "online"}, retain=True)
            self._send("bridge/devices", [{"ieee_address": "0x00124b0000000001", "type": "Coordinator",
                                           "friendly_name": "Coordinator"}] + [
                {"ieee_address": d["external_id"], "type": "EndDevice", "friendly_name": d["topic"], "supported": True,
                 "power_source": "Battery", "definition": dict(zip(("model", "vendor", "description"), d["zigbee"], strict=True))}
                for d in self.behind], retain=True)

    def _received(self, client, userdata, message):
        """Readings that the platform wants shown to the building system."""
        name = message.topic[len(self.login["listen_to"]):]
        if not message.payload:
            self.shown.pop(name, None)
            return
        try:
            self.shown[name] = json.loads(message.payload), time.time()
        except ValueError:
            self.errors += 1

    def _send(self, topic: str, body, retain: bool = False) -> None:
        self.client.publish(self.login["send_to"] + topic, as_bytes(body), qos=1, retain=retain)

    def report(self, now: float, cycle: int, change) -> None:
        for device in [self.device, *self.behind]:
            values = play(device, now, cycle, self.begun)
            if "bridge_last_update_age_s" in values:
                values |= {"bridge_errors_total": self.errors, "bridge_last_update_age_s": round(
                    now - max((at for _, at in self.shown.values()), default=self.started), 1)}
            if "bridge_running" in values:
                values["gateway_uptime_h"] = (now - self.started) / 3600
            roll = random.random()
            fault = "skips a message" if roll < 0.02 else "sends an impossible value" if roll < 0.03 else \
                "sends a damaged message" if roll < 0.04 else ""
            if fault:
                log.info("fault: %s %s", device["external_id"], fault)
            if roll < 0.02:
                continue
            for topic, body in mqtt_messages(device, change(values) if 0.02 <= roll < 0.03 else values,
                                             datetime.fromtimestamp(now, UTC), self.login["username"]):
                if topic.endswith("bridge/state"):
                    continue  # sent once, when it changes
                payload = as_bytes(body)
                if 0.03 <= roll < 0.04:
                    payload = payload[:len(payload) // 2]
                for _ in range(2 if 0.04 <= roll < 0.07 else 1):
                    self.client.publish(topic, payload, qos=1)

    def stop(self) -> None:
        self.client.disconnect()
        self.client.loop_stop()


async def serve_shown(converter: Direct) -> None:
    """The BACnet side of the building system converter: what it received, as objects of one BACnet device."""
    units = {"level_pct": "percent", "active_power_kw": "kilowatts"}
    # A port of its own, because the other simulated controller has the usual one at this address.
    app = Controller(device_object(BMS_INSTANCE, "Building system converter"), address_in(SITE_NETWORK, 47809))
    objects = add_objects(app, [dict(ref=f"analog-value,{i}", name=name, unit=units[metric], value=0)
                                for i, (name, _, metric) in enumerate(SHARED, 1)])
    while True:
        for i, (name, *_) in enumerate(SHARED, 1):
            body, at = converter.shown.get(name, ({}, 0))
            obj = objects[f"analog-value,{i}"]
            good = body.get("state") == "good" and body.get("value") is not None and time.time() - at < STALE_S
            if good:
                show(obj, body["value"])
            # A building system must be able to see that a value can no longer be trusted.
            obj.statusFlags = [0, 0 if good else 1, 0, 0]
            obj.reliability = "noFaultDetected" if good else "communicationFailure"
        await asyncio.sleep(1)


def connect(fleet: list[dict], logins: dict[str, dict], begun: float | None = None) -> list[Direct]:
    out = []
    for device in fleet:
        if device["external_id"] in logins:
            behind = [d for d in fleet if d["via"] == device["external_id"]]
            out.append(Direct(device, behind, logins[device["external_id"]], begun))
    for d in out:
        if d.device["model_key"] == "converter_mqtt_to_bacnet":
            threading.Thread(target=lambda c=d: asyncio.run(serve_shown(c)), daemon=True).start()
    return out
