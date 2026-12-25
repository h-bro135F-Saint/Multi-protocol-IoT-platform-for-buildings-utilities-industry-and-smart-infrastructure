"""Loads device profiles and turns native payloads into standard metrics.

Adding a device model normally means adding one YAML file to profiles/ plus test samples. A changed
register map or payload is a new version file; old versions stay so history is never reinterpreted.
"""

import math
import struct
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml

from adapters.common.envelope import DecodeError, Metric, NativeMessage

ROOT = Path(__file__).parent
WIDTH = {"bit": 2, "u8": 1, "i8": 1, "u16": 2, "i16": 2, "u32": 4, "i32": 4, "f32": 4, "u64": 8, "i64": 8}


@dataclass(frozen=True)
class DeviceContext:
    """Per-installation facts a decoder needs: tank geometry, mapped points."""

    install: dict = field(default_factory=dict)
    points: list[dict] = field(default_factory=list)


@lru_cache
def metric_dictionary() -> dict[str, dict]:
    return yaml.safe_load((ROOT / "common" / "metrics.yaml").read_text(encoding="utf-8"))


@lru_cache
def profiles() -> dict[tuple[str, int], dict]:
    found = {}
    for path in sorted((ROOT / "profiles").glob("*.yaml")):
        p = yaml.safe_load(path.read_text(encoding="utf-8"))
        found[(p["model"], p["version"])] = p
    return found


def uses_join(profile: dict) -> bool:
    """LoRaWAN sensors join with a key. A LoRaWAN gateway is only known by its identifier."""
    return profile["protocol"] == "lorawan" and profile["decoder"] in ("bytes", "slots")


def capabilities(profile: dict, points: list[dict] | None = None) -> set[str]:
    """Every metric a device with this profile may report."""
    mapped = profile.get("points", []) if points is None else points
    names = {f["metric"] for f in profile.get("fields", [])} | {p["metric"] for p in mapped}
    names |= set(profile.get("derived_metrics", []))
    if uses_join(profile):
        names |= {"signal_rssi_dbm", "signal_snr_db"}
    return names


def _metric(name: str, value: float, channel: str = "", fault: bool = False) -> Metric:
    spec = metric_dictionary()[name]
    if fault or not math.isfinite(value):
        return Metric(name=name, value=None, unit=spec["unit"], channel=channel, quality="sensor_fault")
    ok = spec["min"] <= value <= spec["max"]
    if spec["kind"] == "state":
        ok = ok and float(value).is_integer()
    return Metric(name=name, value=round(value, 6), unit=spec["unit"], channel=channel,
                  quality="good" if ok else "out_of_range")


def _number(raw, where: str) -> float:
    if isinstance(raw, bool):
        return float(raw)
    if not isinstance(raw, (int, float)):
        raise DecodeError(f"{where} is not a number")
    return float(raw)


def _read_value(data: bytes, offset: int, kind: str) -> int | float:
    if kind == "f32":
        return struct.unpack_from(">f", data, offset)[0]
    return int.from_bytes(data[offset:offset + WIDTH[kind]], "big", signed=kind[0] == "i")


def _field(f: dict, raw: float) -> list[Metric]:
    return [] if raw == f.get("missing") else [_metric(f["metric"], raw * f.get("scale", 1), f.get("channel", ""))]


def _decode_bytes(profile: dict, payload: dict, ctx: DeviceContext) -> list[Metric]:
    if payload.get("f_port") != profile["f_port"]:
        raise DecodeError(f"unexpected fPort {payload.get('f_port')}")
    try:
        data = bytes.fromhex(payload["hex"])
    except (KeyError, ValueError, TypeError) as exc:
        raise DecodeError("payload is not valid bytes") from exc
    if len(data) != profile["length"]:
        raise DecodeError(f"expected {profile['length']} bytes, got {len(data)}")
    return [m for f in profile["fields"] for m in _field(f, _read_value(data, f["offset"], f["type"]))]


def _decode_registers(profile: dict, payload: dict, ctx: DeviceContext) -> list[Metric]:
    blocks = payload.get("blocks", [payload])
    expected = register_reads(profile)
    if not isinstance(blocks, list) or len(blocks) != len(expected):
        raise DecodeError("register blocks do not match the profile")
    values: dict[tuple[int, int], int] = {}
    for block, want in zip(blocks, expected, strict=True):
        regs = block.get("registers") if isinstance(block, dict) else None
        if not isinstance(regs, list) or block.get("function") != want["function"] or block.get("start") != want["start"]:
            raise DecodeError("register blocks do not match the profile")
        if len(regs) != want["count"]:
            raise DecodeError(f"expected {want['count']} registers")
        if not all(type(r) is int and 0 <= r <= 0xFFFF for r in regs):
            raise DecodeError("register value outside 0..65535")
        values |= {(want["function"], want["start"] + i): r for i, r in enumerate(regs)}
    out = []
    for f in profile["fields"]:
        function = f.get("function", expected[0]["function"])
        words = [values[function, f["address"] + i] for i in range(WIDTH[f["type"]] // 2)]
        # Within a register the high byte always comes first. Which register comes first differs between makers.
        if f.get("word_order", profile.get("word_order", "high_first")) == "low_first":
            words.reverse()
        out += _field(f, _read_value(b"".join(w.to_bytes(2, "big") for w in words), 0, f["type"]))
    return out


def register_reads(profile: dict) -> list[dict]:
    """The register blocks to ask a Modbus device for."""
    return profile.get("reads") or [
        {"function": profile["unit_function"], "start": profile["start"], "count": profile["count"]}]


def _decode_points(profile: dict, payload: dict, ctx: DeviceContext) -> list[Metric]:
    points = payload.get("points")
    if not isinstance(points, list):
        raise DecodeError("points list missing")
    mapping = {p["ref"]: p for p in ctx.points}
    out = []
    for item in points:
        if not isinstance(item, dict):
            raise DecodeError("point is not an object")
        target = mapping.get(item.get("ref"))
        if target is None or item.get("value") is None:
            continue
        value = _number(item["value"], str(item["ref"])) * target.get("scale", 1) + target.get("offset", 0)
        out.append(_metric(target["metric"], value, target.get("channel", ""), bool(item.get("fault"))))
    return out


def _decode_json(profile: dict, payload: dict, ctx: DeviceContext) -> list[Metric]:
    out = []
    for f in profile["fields"]:
        node = payload
        for key in f["path"].split("."):
            node = node.get(key) if isinstance(node, dict) else None
        if node is None:
            continue
        out.append(_metric(f["metric"], _number(node, f["path"]) * f.get("scale", 1), f.get("channel", "")))
    if "points" in payload:
        out += _decode_points(profile, payload, ctx)
    return out


# Words that devices use for yes and no.
WORDS = {"on": 1, "off": 0, "true": 1, "false": 0, "online": 1, "offline": 0, "yes": 1, "no": 0}


def leaves(body, path: str = "", depth: int = 0) -> dict[str, float | None]:
    """Every single value in a message of unknown shape, by its path. None means it is there but is no number."""
    if isinstance(body, (dict, list)):
        out: dict[str, float | None] = {}
        if depth < 8:
            for key, item in body.items() if isinstance(body, dict) else enumerate(body):
                out |= leaves(item, f"{path}.{key}" if path else str(key), depth + 1)
                if len(out) > 1000:
                    break
        return out
    if body is None:
        return {}
    if isinstance(body, str):
        body = body.strip()
        if body.lower() in WORDS:
            return {path: float(WORDS[body.lower()])}
        try:
            body = float(body)
        except ValueError:
            return {path: None}
    return {path: float(body) if math.isfinite(body) else None}


def _decode_topics(profile: dict, payload: dict, ctx: DeviceContext) -> list[Metric]:
    found = leaves(payload["body"])
    wanted = [(f["path"], f) for f in profile.get("fields", []) if f["topic"] == payload["topic"]]
    head = f"{payload['topic']}|"
    wanted += [(p["ref"][len(head):], p) for p in ctx.points if p["ref"].startswith(head)]
    out = []
    for path, target in wanted:
        if (value := found.get(path)) is not None:
            out.append(_metric(target["metric"], value * target.get("scale", 1) + target.get("offset", 0),
                               target.get("channel", "")))
    return out


SLOT_FORMATS = {0: ">xxH", 1: ">xxh", 2: ">I", 3: ">i", 4: ">f"}


def read_slots(profile: dict, payload: dict) -> list[dict]:
    """What a converter packed into one radio message: numbered values, each with its own format."""
    if payload.get("f_port") != profile["slots_port"]:
        return []
    data = bytes.fromhex(payload["hex"])
    if not data or len(data) % 6:
        raise DecodeError("the message does not consist of whole slots")
    out = []
    for i in range(0, len(data), 6):
        form, result = data[i + 1] >> 4, data[i + 1] & 15
        if form not in SLOT_FORMATS:
            raise DecodeError(f"slot {data[i]} has an unknown format")
        value = struct.unpack(SLOT_FORMATS[form], data[i + 2:i + 6])[0]
        good = result == 0 and math.isfinite(value)
        out.append({"ref": f"slot,{data[i]}", "value": value if good else 0, "fault": not good})
    return out


def _decode_slots(profile: dict, payload: dict, ctx: DeviceContext) -> list[Metric]:
    if payload.get("f_port") == profile["health_port"]:
        return _decode_bytes(profile | {"f_port": profile["health_port"]}, payload, ctx)
    try:
        slots = read_slots(profile, payload)
    except DecodeError:
        raise
    except (KeyError, ValueError, TypeError) as exc:
        raise DecodeError("payload is not valid bytes") from exc
    if not slots:
        raise DecodeError(f"unexpected fPort {payload.get('f_port')}")
    return _decode_points(profile, {"points": slots}, ctx)


def _distance(metrics: list[Metric]) -> float | None:
    return next((m.value for m in metrics if m.name == "distance_m" and m.quality == "good"), None)


def _tank_level(metrics: list[Metric], install: dict) -> list[Metric]:
    """Vertical-sided tank. Without the installed height and full level, no percentage is invented."""
    d, mount, full = _distance(metrics), install.get("sensor_height_m"), install.get("full_level_m")
    if d is None or not mount or not full:
        return []
    level = mount - d
    out = [_metric("level_m", level), _metric("level_pct", level / full * 100)]
    if install.get("capacity_m3"):
        out.append(_metric("volume_m3", level / full * install["capacity_m3"]))
    return out


def _bin_fill(metrics: list[Metric], install: dict) -> list[Metric]:
    d, empty, full = _distance(metrics), install.get("empty_distance_m"), install.get("full_distance_m")
    if d is None or empty is None or full is None or empty <= full:
        return []
    # Waste piled above the "full" line or an uneven bin floor is normal, so the ends are clamped.
    return [_metric("fill_pct", min(100.0, max(0.0, (empty - d) / (empty - full) * 100)))]


DECODERS = {"bytes": _decode_bytes, "registers": _decode_registers, "points": _decode_points,
            "json": _decode_json, "topics": _decode_topics, "slots": _decode_slots}
DERIVED = {"tank_level": _tank_level, "bin_fill": _bin_fill}


# Measurements an installer enters, and the rule they must satisfy to give a sensible percentage.
INSTALL_FIELDS = {
    "tank_level": {"required": ["sensor_height_m", "full_level_m"], "optional": ["capacity_m3"]},
    "bin_fill": {"required": ["empty_distance_m", "full_distance_m"], "optional": []},
}


def install_error(profile: dict, install: dict) -> str | None:
    fields = INSTALL_FIELDS.get(profile.get("derived"), {"required": [], "optional": []})
    if set(install) - set(fields["required"]) - set(fields["optional"]):
        return "This model does not use one of these measurements"
    if not install:
        return None
    if any(not math.isfinite(v) or v <= 0 for v in install.values()):
        return "Measurements must be greater than zero"
    if set(fields["required"]) - set(install):
        return "A measurement is missing"
    if "full_level_m" in install and install["full_level_m"] > install["sensor_height_m"]:
        return "The sensor must be at or above the full level"
    if "empty_distance_m" in install and install["empty_distance_m"] <= install["full_distance_m"]:
        return "The empty distance must be larger than the full distance"
    return None


class CommandError(ValueError):
    """The profile does not allow this command or this value."""


def encode_command(profile: dict, kind: str, channel: str, value: float) -> tuple[dict, bytes]:
    """Checks a command against the profile and packs it. A profile without commands accepts none."""
    command = next((c for c in profile.get("commands", []) if c["kind"] == kind), None)
    if not command:
        raise CommandError("This model does not have this command")
    if channel not in command.get("channels", [""]):
        raise CommandError("Choose one of the device's outputs")
    if "options" in command:
        if value not in command["options"]:
            raise CommandError("This value is not allowed")
    elif not command["min"] <= value <= command["max"]:
        raise CommandError("This value is not allowed")
    raw = value / command.get("scale", 1)
    if abs(raw - round(raw)) > 1e-6:
        raise CommandError("This value is not allowed")
    head = bytes([command["opcode"]]) + (bytes([int(channel)]) if channel else b"")
    kind_of = command["type"]
    return command, head + round(raw).to_bytes(WIDTH[kind_of], "big", signed=kind_of[0] == "i")


def decode(profile: dict, message: NativeMessage, ctx: DeviceContext) -> list[Metric]:
    if message.protocol != profile["protocol"]:
        raise DecodeError(f"{message.protocol} message for a {profile['protocol']} device")
    metrics = DECODERS[profile["decoder"]](profile, message.payload, ctx)
    if "derived" in profile:
        metrics += DERIVED[profile["derived"]](metrics, ctx.install)
    if not metrics:
        raise DecodeError("no usable readings in the message")
    return metrics + [_metric(name, value) for name, value in message.link_metrics.items()]
