"""Publishes the simulated fleet to the broker, including the faults real devices produce."""

import logging
import os
import random
import signal
import time
from datetime import UTC, datetime
from pathlib import Path

import paho.mqtt.client as mqtt

from adapters.registry import metric_dictionary
from simulator.encode import as_bytes, message
from simulator.fleet import EDGE, FLEET, GATEWAY, OTHER_TENANT, SPARE
from simulator.physics import measure

log = logging.getLogger("simulator")
INTERVAL = int(os.environ.get("SIM_INTERVAL_S", "10"))
BACKFILL_H = int(os.environ.get("SIM_BACKFILL_HOURS", "24"))
STATE = Path(os.environ.get("SIM_STATE_DIR", "/tmp")) / "backfill-done"
CYCLE = 720
# Seconds within each 12-minute cycle.
WASTE_SILENT = range(420, 620)   # long enough to raise the offline alarm
EDGE_OFFLINE = range(300, 325)   # short outage: the edge keeps its readings and sends them afterwards
WASTE = "a84041000181c005"
running = True


def out_of_range(values: dict) -> dict:
    key = random.choice(list(values))
    name = key[0] if isinstance(key, tuple) else key
    return values | {key: metric_dictionary()[name]["max"] * 1.5 + 1}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    def stop(*_):
        global running
        running = False
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="iot-simulator", clean_session=False)
    client.username_pw_set(os.environ.get("MQTT_USERNAME", ""), os.environ.get("MQTT_PASSWORD", ""))
    client.on_connect = lambda c, u, f, reason, p: log.info("broker: %s", reason)
    client.connect_async(os.environ.get("MQTT_HOST", "localhost"), int(os.environ.get("MQTT_PORT", "1883")))
    client.loop_start()

    def send(device, when, cycle, change=None):
        values = measure(device["model_key"], device["install"], when, cycle)
        topic, body = message(device, change(values) if change else values,
                              datetime.fromtimestamp(when, UTC), EDGE, GATEWAY)
        return topic, as_bytes(body)

    fleet = [*FLEET, OTHER_TENANT]
    if BACKFILL_H and not STATE.exists():
        now = int(time.time())
        log.info("sending %s hours of history", BACKFILL_H)
        last = None
        for when in range(now - BACKFILL_H * 3600, now + 1, 300):
            for device in fleet:
                last = client.publish(*send(device, when, None), qos=1)
            time.sleep(0.02)
        while last and running and not last.is_published():
            time.sleep(0.2)
        STATE.touch()

    started = time.time()
    fleet += SPARE  # after the history: nobody has registered them yet, so their past would be refused
    held: list[tuple[str, bytes]] = []
    while running:
        now = time.time()
        cycle = int(now - started) % CYCLE
        for device in fleet:
            if device["external_id"] == WASTE and cycle in WASTE_SILENT:
                continue
            roll = random.random()
            if roll < 0.02:
                log.info("fault: %s skips a message", device["external_id"])
                continue
            topic, payload = send(device, now, cycle, out_of_range if roll < 0.03 else None)
            if roll < 0.03:
                log.info("fault: %s sends an impossible value", device["external_id"])
            elif roll < 0.04:
                log.info("fault: %s sends a damaged message", device["external_id"])
                payload = payload[:len(payload) // 2]
            if topic.startswith(f"edge/{EDGE}/") and cycle in EDGE_OFFLINE:
                held.append((topic, payload))
                continue
            client.publish(topic, payload, qos=1)
            if 0.04 <= roll < 0.07:
                log.info("fault: %s sends a message twice", device["external_id"])
                client.publish(topic, payload, qos=1)
        if held and cycle not in EDGE_OFFLINE:
            log.info("edge reconnected, sending %s stored messages", len(held))
            for topic, payload in held:
                client.publish(topic, payload, qos=1)
            held.clear()
        time.sleep(max(0, INTERVAL - (time.time() - now)))
    client.disconnect()
    client.loop_stop()


if __name__ == "__main__":
    main()
