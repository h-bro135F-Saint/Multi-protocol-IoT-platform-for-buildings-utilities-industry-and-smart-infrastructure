"""Protocol connectors: turn a broker message into a NativeMessage without knowing the device model.

Topics
  application/{app}/device/{devEui}/event/up   LoRaWAN uplink, in the shape ChirpStack v4 publishes
  edge/{edgeId}/modbus/{deviceId}              register snapshot from a site edge collector
  edge/{edgeId}/bacnet/{deviceId}              object values from a site edge collector
  devices/{deviceId}/telemetry                 device or gateway that speaks MQTT itself
"""

import base64
import binascii
import json

from pydantic import ValidationError

from adapters.common.envelope import DecodeError, NativeMessage

SUBSCRIPTIONS = ["application/+/device/+/event/up", "edge/+/modbus/+", "edge/+/bacnet/+", "devices/+/telemetry"]
MAX_PAYLOAD = 64 * 1024


def device_in_topic(topic: str) -> tuple[str, str | None] | None:
    """(device id, edge collector id) named by a topic, for messages whose content cannot be read."""
    match topic.split("/"):
        case ["application", _, "device", device_id, "event", "up"] | ["devices", device_id, "telemetry"]:
            return device_id, None
        case ["edge", edge_id, "modbus" | "bacnet", device_id]:
            return device_id, edge_id
    return None


def _reject_constant(name: str):
    raise ValueError(f"{name} is not valid JSON")


def parse(topic: str, payload: bytes) -> NativeMessage:
    if len(payload) > MAX_PAYLOAD:
        raise DecodeError("payload too large")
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
            case ["edge", edge_id, ("modbus" | "bacnet") as protocol, device_id]:
                return NativeMessage(protocol=protocol, external_id=device_id, event_id=body["event_id"],
                                     observed_at=body["observed_at"], payload=body, gateway_id=edge_id,
                                     source={"gateway_id": edge_id, "endpoint": str(body.get("endpoint", ""))})
            case ["devices", device_id, "telemetry"]:
                return NativeMessage(protocol="mqtt", external_id=device_id, event_id=body["event_id"],
                                     observed_at=body["observed_at"], payload=body)
    except (KeyError, TypeError, AttributeError, ValidationError, binascii.Error) as exc:
        raise DecodeError(f"message is missing or has invalid fields ({type(exc).__name__})") from exc
    raise DecodeError("unknown topic")


def _lorawan(dev_eui: str, body: dict) -> NativeMessage:
    if body["deviceInfo"]["devEui"] != dev_eui:
        raise DecodeError("devEui in payload does not match topic")
    rx = body.get("rxInfo") or []
    best = max(rx, key=lambda r: r["rssi"]) if rx else None
    link = {"signal_rssi_dbm": float(best["rssi"]), "signal_snr_db": float(best["snr"])} if best else {}
    return NativeMessage(
        protocol="lorawan", external_id=dev_eui, event_id=body["deduplicationId"], observed_at=body["time"],
        payload={"f_port": body["fPort"], "f_cnt": body["fCnt"],
                 "hex": base64.b64decode(body["data"], validate=True).hex()},
        source={"gateway_id": best["gatewayId"]} if best else {}, link_metrics=link)
