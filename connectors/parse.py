"""Protocol connectors: turn a broker message into a NativeMessage without knowing the device model.

Topics
  application/{app}/device/{devEui}/event/up   LoRaWAN uplink, in the shape ChirpStack v4 publishes
  application/{app}/device/{devEui}/event/...  joins, link status, problems and command results from ChirpStack
  {region}/gateway/{gatewayId}/event/stats     LoRaWAN gateway report, as ChirpStack's gateway bridge sends it
  collector/{accessId}/data/{deviceId}         registers or object values read by a site collector
  collector/{accessId}/status                  the collector's own health and that of its devices
  collector/{accessId}/check                   result of a commissioning test or a search
  devices/{deviceId}/telemetry                 device or gateway that speaks MQTT itself
"""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import UTC, datetime

from chirpstack_api import gw
from google.protobuf import json_format
from google.protobuf.message import DecodeError as ProtobufError

from adapters.common.envelope import DecodeError, NativeMessage

SUBSCRIPTIONS = ["application/+/device/+/event/+", "+/gateway/+/event/stats", "collector/+/data/+", "collector/+/status",
                 "collector/+/check", "devices/+/telemetry"]
MAX_PAYLOAD = 64 * 1024
MAX_SEARCH = 1024 * 1024  # a controller can have a thousand points


@dataclass(frozen=True)
class LinkEvent:
    """News about a LoRaWAN device that is not a reading."""

    external_id: str
    kind: str
    at: datetime
    body: dict


@dataclass(frozen=True)
class CheckResult:
    """Answer of a site collector to a commissioning test or a search."""

    body: dict


def device_in_topic(topic: str) -> tuple[str, str | None] | None:
    """(device id, collector access id) named by a topic, for messages whose content cannot be read."""
    match topic.split("/"):
        case ["application", _, "device", device_id, "event", "up"] | ["devices", device_id, "telemetry"]:
            return device_id, None
        case [_, "gateway", gateway_id, "event", "stats"]:
            return gateway_id, None
        case ["collector", access_id, "data", device_id]:
            return device_id, access_id
    return None


def _reject_constant(name: str):
    raise ValueError(f"{name} is not valid JSON")


def parse(topic: str, payload: bytes) -> NativeMessage | LinkEvent | CheckResult:
    if len(payload) > (MAX_SEARCH if topic.endswith("/check") else MAX_PAYLOAD):
        raise DecodeError("payload too large")
    match topic.split("/"):
        case [_, "gateway", gateway_id, "event", "stats"]:
            return _gateway_stats(gateway_id, payload)
    try:
        body = json.loads(payload, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise DecodeError("payload is not valid JSON") from exc
    if not isinstance(body, dict):
        raise DecodeError("payload is not a JSON object")
    try:
        match topic.split("/"):
            case ["application", _, "device", dev_eui, "event", "up"]:
                return _lorawan(dev_eui, body)
            case ["application", _, "device", dev_eui, "event", kind]:
                _same_device(dev_eui, body)
                at = datetime.fromisoformat(body["time"])
                return LinkEvent(dev_eui, kind, at if at.tzinfo else at.replace(tzinfo=UTC), body)
            case ["collector", _, "status"]:
                # The sender is known by its access, so the gateway's identifier is filled in later.
                return NativeMessage(protocol="mqtt", external_id="", event_id=f"status:{body['observed_at']}",
                                     observed_at=body["observed_at"], payload=body)
            case ["collector", _, "check"]:
                return CheckResult(body)
            case ["collector", access_id, "data", device_id]:
                protocol = "bacnet" if "points" in body else "modbus"
                return NativeMessage(protocol=protocol, external_id=device_id, event_id=body["event_id"],
                                     observed_at=body["observed_at"], payload=body, gateway_id=access_id,
                                     source={"gateway_id": access_id, "endpoint": str(body.get("endpoint", ""))})
            case ["devices", device_id, "telemetry"]:
                return NativeMessage(protocol="mqtt", external_id=device_id, event_id=body["event_id"],
                                     observed_at=body["observed_at"], payload=body)
    except (KeyError, TypeError, ValueError, AttributeError, binascii.Error) as exc:
        raise DecodeError(f"message is missing or has invalid fields ({type(exc).__name__})") from exc
    raise DecodeError("unknown topic")


def _same_device(dev_eui: str, body: dict) -> None:
    if body["deviceInfo"]["devEui"] != dev_eui:
        raise DecodeError("devEui in payload does not match topic")


def _gateway_stats(gateway_id: str, payload: bytes) -> NativeMessage:
    """Real gateways send protobuf by default and JSON when set to; ChirpStack accepts both, so this does too."""
    stats = gw.GatewayStats()
    try:
        if payload[:1] == b"{":
            json_format.Parse(payload, stats, ignore_unknown_fields=True)
        else:
            stats.ParseFromString(payload)
        if stats.gateway_id != gateway_id:
            raise DecodeError("gateway in payload does not match topic")
        if not stats.HasField("time"):
            raise DecodeError("gateway report has no time")
        at = stats.time.ToDatetime(tzinfo=UTC)
    except (json_format.ParseError, ProtobufError, UnicodeDecodeError, ValueError, OverflowError) as exc:
        if isinstance(exc, DecodeError):
            raise
        raise DecodeError("gateway report cannot be read") from exc
    received, good = stats.rx_packets_received, stats.rx_packets_received_ok
    return NativeMessage(protocol="lorawan", external_id=gateway_id, event_id=f"stats:{at.isoformat()}",
                         observed_at=at, payload={"rx_good": good, "rx_damaged": max(0, received - good),
                                                  "tx": stats.tx_packets_emitted})


def _lorawan(dev_eui: str, body: dict) -> NativeMessage:
    _same_device(dev_eui, body)
    rx = body.get("rxInfo") or []
    best = max(rx, key=lambda r: r["rssi"]) if rx else None
    link = {"signal_rssi_dbm": float(best["rssi"]), "signal_snr_db": float(best["snr"])} if best else {}
    return NativeMessage(
        protocol="lorawan", external_id=dev_eui, event_id=body["deduplicationId"], observed_at=body["time"],
        payload={"f_port": body["fPort"], "f_cnt": body["fCnt"],
                 "hex": base64.b64decode(body["data"], validate=True).hex()},
        source={"gateway_id": best["gatewayId"]} if best else {}, link_metrics=link)
