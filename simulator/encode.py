"""Packs measurements into each device's native format, the reverse of what the adapters do."""

import base64
import json
import random
import struct
import uuid
from datetime import datetime

from adapters.registry import WIDTH, profiles, register_reads
from simulator.modbus import registers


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


def read_command(profile: dict, payload: bytes) -> tuple[tuple[str, str], float] | None:
    """The device's side of a command: which of its settings to change, and to what."""
    command = next((c for c in profile.get("commands", []) if payload and c["opcode"] == payload[0]), None)
    if not command:
        return None
    start = 2 if "channels" in command else 1
    channel = str(payload[1]) if "channels" in command else ""
    raw = int.from_bytes(payload[start:], "big", signed=command["type"][0] == "i")
    return (command["metric"], channel), raw * command.get("scale", 1)


def message(device: dict, values: dict, at: datetime, gateway: str, access: str = "") -> tuple[str, dict]:
    """Returns (topic, body). values is keyed by metric, or by (metric, channel) for two-channel devices."""
    profile = profile_of(device["model_key"])
    ext, when = device["external_id"], at.isoformat()
    event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{ext}/{when}"))

    if profile["protocol"] == "lorawan" and profile["decoder"] == "json":
        return gateway_stats(ext, when, values)
    if profile["protocol"] == "lorawan":
        data = lorawan_payload(profile, values)
        return f"application/iot/device/{ext}/event/up", {
            "deduplicationId": event_id, "time": when, "deviceInfo": {"devEui": ext},
            "fCnt": int(at.timestamp()) // 10 % 65536, "fPort": profile["f_port"],
            "data": base64.b64encode(data).decode(),
            "rxInfo": [{"gatewayId": gateway, "rssi": random.randint(-112, -78), "snr": round(random.uniform(-4, 9), 1)}]}
    base = {"event_id": event_id, "observed_at": when}
    if profile["protocol"] == "modbus":
        memory = registers(profile, values)
        blocks = [{"function": r["function"], "start": r["start"],
                   "registers": [memory[r["function"], r["start"] + i] for i in range(r["count"])]}
                  for r in register_reads(profile)]
        return f"collector/{access}/data/{ext}", base | {"endpoint": device["wire"][0], "blocks": blocks}
    points = [{"ref": p["ref"], "value": values[p["metric"]]} for p in device.get("points") or profile.get("points", [])]
    if profile["protocol"] == "bacnet":
        return f"collector/{access}/data/{ext}", base | {"endpoint": device["wire"][0], "points": points}
    body = base | ({"points": points} if points else {})
    for f in profile["fields"]:
        *parents, leaf = f["path"].split(".")
        node = body
        for key in parents:
            node = node.setdefault(key, {})
        node[leaf] = round(values[f["metric"]] / f.get("scale", 1), 3)
    return f"devices/{ext}/telemetry", body


def gateway_stats(gateway: str, when: str, values: dict) -> tuple[str, dict]:
    good = values["gateway_rx_good"]
    return f"eu868/gateway/{gateway}/event/stats", {
        "gatewayId": gateway, "time": when, "rxPacketsReceived": good + values["gateway_rx_damaged"],
        "rxPacketsReceivedOk": good, "txPacketsEmitted": values["gateway_tx_sent"]}


def as_bytes(body: dict) -> bytes:
    return json.dumps(body, ensure_ascii=False).encode()
