"""Packs measurements into each device's native format, the reverse of what the adapters do."""

import base64
import json
import random
import uuid
from datetime import datetime

from adapters.registry import WIDTH, profiles


def _raw(spec: dict, value: float | None) -> bytes:
    kind = spec["type"]
    bits = 8 * WIDTH[kind]
    if value is None:
        return spec["missing"].to_bytes(WIDTH[kind], "big")
    low, high = (-(1 << bits - 1), (1 << bits - 1) - 2) if kind[0] == "i" else (0, (1 << bits) - 2)
    return max(low, min(high, round(value / spec["scale"]))).to_bytes(WIDTH[kind], "big", signed=kind[0] == "i")


def message(device: dict, values: dict, at: datetime, edge: str, gateway: str) -> tuple[str, dict]:
    """Returns (topic, body). values is keyed by metric, or by (metric, channel) for two-channel devices."""
    profile = next(p for (model, _), p in reversed(profiles().items()) if model == device["model_key"])
    ext, when = device["external_id"], at.isoformat()
    event_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{ext}/{when}"))

    def value_of(f):
        return values.get((f["metric"], f["channel"]) if f.get("channel") else f["metric"])

    if profile["protocol"] == "lorawan":
        data = b"".join(_raw(f, value_of(f)) for f in profile["fields"])
        return f"application/iot/device/{ext}/event/up", {
            "deduplicationId": event_id, "time": when, "deviceInfo": {"devEui": ext},
            "fCnt": int(at.timestamp()) // 10 % 65536, "fPort": profile["f_port"],
            "data": base64.b64encode(data).decode(),
            "rxInfo": [{"gatewayId": gateway, "rssi": random.randint(-112, -78), "snr": round(random.uniform(-4, 9), 1)}]}
    base = {"event_id": event_id, "observed_at": when}
    if profile["protocol"] == "modbus":
        data = b"".join(_raw(f, value_of(f)) for f in profile["fields"])
        registers = [int.from_bytes(data[i:i + 2], "big") for i in range(0, len(data), 2)]
        return f"edge/{edge}/modbus/{ext}", base | {"endpoint": "rs485-1", "function": profile["unit_function"],
                                                    "start": profile["start"], "registers": registers}
    points = [{"ref": p["ref"], "value": values[p["metric"]]} for p in profile.get("points", [])]
    if profile["protocol"] == "bacnet":
        return f"edge/{edge}/bacnet/{ext}", base | {"endpoint": "bacnet-ip", "points": points}
    body = base | ({"points": points} if points else {})
    for f in profile["fields"]:
        *parents, leaf = f["path"].split(".")
        node = body
        for key in parents:
            node = node.setdefault(key, {})
        node[leaf] = round(values[f["metric"]] / f.get("scale", 1), 3)
    return f"devices/{ext}/telemetry", body


def as_bytes(body: dict) -> bytes:
    return json.dumps(body, ensure_ascii=False).encode()
