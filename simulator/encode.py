"""Packs measurements into each device's native format, the reverse of what the adapters do."""

import base64
import json
import random
import struct
import uuid
from datetime import datetime

from adapters.registry import SLOT_FORMATS, WIDTH, metric_dictionary, profiles, register_reads
from simulator.modbus import registers
from simulator.physics import raw


def field_bytes(spec: dict, value: float | None) -> bytes:
    kind = spec["type"]
    if kind == "f32":
        return struct.pack(">f", value / spec.get("scale", 1))
    bits = 8 * WIDTH[kind]
    if value is None:
        return spec["missing"].to_bytes(WIDTH[kind], "big")
    low, high = (-(1 << bits - 1), (1 << bits - 1) - 2) if kind[0] == "i" else (0, (1 << bits) - 2)
    return max(low, min(high, round(value / spec.get("scale", 1)))).to_bytes(WIDTH[kind], "big", signed=kind[0] == "i")


def profile_of(model: str) -> dict:
    """The newest version, which is what a device registered today gets."""
    return next(p for (key, _), p in reversed(profiles().items()) if key == model)


def field_value(values: dict, f: dict):
    return values.get((f["metric"], f["channel"]) if f.get("channel") else f["metric"])


def lorawan_payload(profile: dict, values: dict) -> bytes:
    return b"".join(field_bytes(f, field_value(values, f)) for f in profile["fields"])


def uplink(device: dict, profile: dict, values: dict, health: bool = False) -> tuple[int, bytes]:
    """The port and bytes of a sensor's next message. A Modbus converter sends its readings and its health apart."""
    if profile["decoder"] != "slots":
        return profile["f_port"], lorawan_payload(profile, values)
    if health:
        return profile["health_port"], lorawan_payload(profile, values)
    out = b""
    for p in device["points"]:
        form, value = p["form"], values[p["metric"]] / p.get("scale", 1)
        out += bytes([int(p["ref"].split(",")[1]), form << 4])
        out += struct.pack(SLOT_FORMATS[form], value if form == 4 else round(value) % (1 << (32 if form in (2, 3) else 16)))
    # One more slot, for a register the meter does not answer. Nobody has given it a meaning.
    return profile["slots_port"], out + bytes([9, 0x02, 0, 0, 0, 0])


def read_command(profile: dict, payload: bytes) -> tuple[tuple[str, str], float] | None:
    """The device's side of a command: which of its settings to change, and to what."""
    command = next((c for c in profile.get("commands", []) if payload and c["opcode"] == payload[0]), None)
    if not command:
        return None
    start = 2 if "channels" in command else 1
    channel = str(payload[1]) if "channels" in command else ""
    raw = int.from_bytes(payload[start:], "big", signed=command["type"][0] == "i")
    return (command["metric"], channel), raw * command.get("scale", 1)


def mqtt_messages(device: dict, values: dict, at: datetime, username: str) -> list[tuple[str, dict]]:
    """What a device with a format of its own sends, on one or more topics below its login."""
    profile, bodies = profile_of(device["model_key"]), {}
    wanted = [(f["topic"], f["path"], f) for f in profile.get("fields", [])]
    wanted += [(*p["ref"].split("|", 1), p) for p in device.get("points", [])]
    for topic, path, target in wanted:
        value = (values[target["metric"]] - target.get("offset", 0)) / target.get("scale", 1)
        if metric_dictionary()[target["metric"]]["kind"] == "state":
            value = ("online" if value else "offline") if path == "state" else bool(value)
        place = "/".join(filter(None, [f"from-device/{username}", device.get("topic"), topic]))
        node = bodies.setdefault(place, {})
        *parents, leaf = path.split(".")
        for key in parents:
            node = node.setdefault(key, {})
        node[leaf] = value if isinstance(value, (bool, str)) else round(value, 3)
    for place, body in bodies.items():
        if place.endswith("bridge/health"):
            body["response_time"] = round(at.timestamp() * 1000)
        elif not place.endswith("bridge/state"):
            body["last_seen" if "zigbee" in device else "time"] = at.isoformat()
    return list(bodies.items())


def message(device: dict, values: dict, at: datetime, gateway: str, access: str = "") -> tuple[str, dict]:
    """For devices that send one message at a time. Returns (topic, body). values is keyed by metric, or by (metric, channel) for two-channel devices."""
    profile = profile_of(device["model_key"])
    ext, when = device["external_id"], at.isoformat()
    event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{ext}/{when}"))

    if profile["protocol"] == "lorawan" and profile["decoder"] == "json":
        return gateway_stats(ext, when, values)
    if profile["protocol"] == "lorawan":
        port, data = uplink(device, profile, values)
        return f"application/iot/device/{ext}/event/up", {
            "deduplicationId": event_id, "time": when, "deviceInfo": {"devEui": ext},
            "fCnt": int(at.timestamp()) // 10 % 65536, "fPort": port,
            "data": base64.b64encode(data).decode(),
            "rxInfo": [{"gatewayId": gateway, "rssi": random.randint(-112, -78), "snr": round(random.uniform(-4, 9), 1)}]}
    base = {"event_id": event_id, "observed_at": when}
    if profile["protocol"] == "modbus":
        memory = registers(profile, values)
        blocks = [{"function": r["function"], "start": r["start"],
                   "registers": [memory[r["function"], r["start"] + i] for i in range(r["count"])]}
                  for r in register_reads(profile)]
        return f"collector/{access}/data/{ext}", base | {"endpoint": device["wire"][0], "blocks": blocks}
    if profile["protocol"] == "bacnet":
        points = [{"ref": p["ref"], "value": raw(device, p, values)} for p in device["points"]]
        return f"collector/{access}/data/{ext}", base | {"endpoint": device["wire"][0], "points": points}
    # The site gateway's own report. Only history uses this: live, the collector sends it.
    return f"collector/{access}/status", base | {
        f["path"]: round(values[f["metric"]] / f.get("scale", 1)) for f in profile["fields"]}


def gateway_stats(gateway: str, when: str, values: dict) -> tuple[str, dict]:
    good = values["gateway_rx_good"]
    return f"eu868/gateway/{gateway}/event/stats", {
        "gatewayId": gateway, "time": when, "rxPacketsReceived": good + values["gateway_rx_damaged"],
        "rxPacketsReceivedOk": good, "txPacketsEmitted": values["gateway_tx_sent"]}


def as_bytes(body: dict) -> bytes:
    return json.dumps(body, ensure_ascii=False).encode()
