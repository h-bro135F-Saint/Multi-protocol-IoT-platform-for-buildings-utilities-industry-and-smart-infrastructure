"""The one message shape every device is converted to, whatever its protocol."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

Quality = Literal["good", "out_of_range", "sensor_fault"]


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    name: str
    # Never zero for "unknown": a value the device did not report is left out of the list,
    # and a value from a faulty sensor is None.
    value: float | None
    unit: str
    channel: str = ""
    quality: Quality = "good"


class TelemetryEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0"] = "1.0"
    event_id: str = Field(min_length=1, max_length=200)
    tenant_id: str
    site_id: str
    asset_id: str | None
    device_id: str
    device_model: str
    protocol: str
    observed_at: AwareDatetime
    received_at: AwareDatetime
    metrics: list[Metric] = Field(min_length=1)
    source: dict[str, str] = {}
    adapter_version: str


class NativeMessage(BaseModel):
    """What a connector hands over: transport details parsed, payload still in the device's own format."""

    protocol: Literal["lorawan", "modbus", "bacnet", "mqtt"]
    external_id: str
    event_id: str = Field(min_length=1, max_length=200)
    observed_at: AwareDatetime
    payload: dict
    # Identity of the gateway or edge collector that carried the message, when the transport names one.
    gateway_id: str | None = None
    source: dict[str, str] = {}
    link_metrics: dict[str, float] = {}


class DecodeError(ValueError):
    """The payload cannot be interpreted with this device's profile."""


__all__ = ["DecodeError", "Metric", "NativeMessage", "Quality", "TelemetryEnvelope"]
