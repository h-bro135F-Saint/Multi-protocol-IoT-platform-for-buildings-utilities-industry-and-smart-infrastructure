"""One path for every device: raw message -> native message -> standard envelope -> storage and rules."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Literal

from psycopg import Connection

from adapters.common.envelope import DecodeError, NativeMessage, TelemetryEnvelope
from adapters.registry import DeviceContext, decode, profiles
from app import collectors, external, lorawan
from app.commands import note_report
from app.config import settings
from app.db import notify
from app.engine import evaluate_readings
from connectors.parse import CheckResult, LinkEvent, device_in_topic, parse

Outcome = Literal["accepted", "duplicate", "rejected", "quarantined", "noted"]


def _text(payload: bytes) -> str:
    # PostgreSQL text cannot hold NUL; invalid UTF-8 is kept readable for diagnosis.
    return payload[:65536].decode("utf-8", "backslashreplace").replace("\x00", "\\x00")


def quarantine(conn: Connection, topic: str, payload: bytes, reason: str) -> Outcome:
    conn.execute("INSERT INTO quarantined_messages (topic, payload, reason) VALUES (%s,%s,%s)",
                 [topic.replace("\x00", ""), _text(payload), reason])
    return "quarantined"


def _find_device(conn: Connection, external_id: str) -> dict | None:
    # The row lock keeps two copies of one message, or two messages of one device, from racing.
    return conn.execute(
        """SELECT d.*, g.external_id AS gateway_external_id FROM devices d
           LEFT JOIN devices g ON g.id = d.gateway_device_id
           WHERE d.external_id = %s AND d.retired_at IS NULL FOR UPDATE OF d""", [external_id]).fetchone()


def _record(conn, device, topic, payload, event_id, observed_at, now, error) -> dict:
    return conn.execute(
        """INSERT INTO raw_events (tenant_id, device_id, event_id, topic, payload, adapter_version, observed_at,
             received_at, status, error) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
           ON CONFLICT (device_id, event_id) DO UPDATE SET duplicate_count = raw_events.duplicate_count + 1
           RETURNING id, duplicate_count""",
        [device["tenant_id"], device["id"], event_id, topic, _text(payload), _version(device), observed_at,
         now, "rejected" if error else "accepted", error]).fetchone()


def _version(device: dict) -> str:
    return f"{device['model_key']}-v{device['profile_version']}"


def _unreadable(conn: Connection, topic: str, payload: bytes, reason: str, now: datetime,
                access: dict | None) -> Outcome:
    """Shows a damaged message in its device's history when the topic says whose it is."""
    named = device_in_topic(topic)
    device = _find_device(conn, named[0]) if named and "\x00" not in topic else None
    via = access["external_id"] if access else named and named[1]
    if not device or (via and via != device["gateway_external_id"]):
        return quarantine(conn, topic, payload, reason)
    return _damaged(conn, device, topic, payload, reason, now)


def _damaged(conn: Connection, device: dict, topic: str, payload: bytes, reason: str, now: datetime) -> Outcome:
    event_id = "unreadable:" + hashlib.sha256(payload).hexdigest()
    raw = _record(conn, device, topic, payload, event_id, now, now, reason)
    notify(conn, device["tenant_id"], "telemetry")
    return "duplicate" if raw["duplicate_count"] else "rejected"


def ingest(conn: Connection, topic: str, payload: bytes, now: datetime | None = None, retained: bool = False) -> Outcome:
    """Runs inside the caller's transaction, so a message is stored completely or not at all."""
    now = now or datetime.now(UTC)
    access = None
    if topic.startswith("collector/"):
        # The broker lets a collector use only the topics named after its own certificate.
        access = collectors.access_of(conn, topic.split("/")[1])
        if not access:
            return quarantine(conn, topic, payload, "this collector's access is unknown or was replaced")
    if topic.startswith("from-device/"):
        try:
            found = external.receive(conn, topic, payload, retained, now)
        except external.Unknown as exc:
            return quarantine(conn, topic, payload, str(exc))
        if not found:
            return "noted"
        external_id, native = found
        if isinstance(native, DecodeError):
            return _damaged(conn, _find_device(conn, external_id), topic, payload, str(native), now)
    else:
        try:
            native = parse(topic, payload)
        except DecodeError as exc:
            return _unreadable(conn, topic, payload, str(exc), now, access)

    if isinstance(native, CheckResult):
        collectors.note_check(conn, access, native.body)
        return "accepted"
    if access:
        if topic.endswith("/status"):
            collectors.note_status(conn, access, native.observed_at, native.payload)
            native = native.model_copy(update={"external_id": access["external_id"]})
        else:
            native = native.model_copy(update={"gateway_id": access["external_id"]})

    if isinstance(native, LinkEvent):
        if lorawan.handle(conn, native):
            return "accepted"
        return quarantine(conn, topic, payload, "device is not registered")

    device = _find_device(conn, native.external_id)
    if not device:
        return quarantine(conn, topic, payload, "device is not registered")
    if native.gateway_id and native.gateway_id != device["gateway_external_id"]:
        return quarantine(conn, topic, payload, "device is not linked to this gateway")

    metrics, error = [], None
    points = conn.execute(collectors.POINTS_SQL, [device["id"]]).fetchall()
    # A controller's point can belong to another asset than the controller itself.
    homes = {(p["metric"], p["channel"]): p["asset_id"] for p in points if p["asset_id"]}
    if native.observed_at > now + timedelta(seconds=settings().max_clock_ahead_s):
        error = "device time is in the future"
    else:
        try:
            metrics = _decode(device, native, points)
        except DecodeError as exc:
            error = str(exc)

    raw = _record(conn, device, topic, payload, native.event_id, native.observed_at, now, error)
    if raw["duplicate_count"]:
        return "duplicate"
    if error:
        notify(conn, device["tenant_id"], "telemetry")
        return "rejected"

    envelope = TelemetryEnvelope(
        event_id=native.event_id, tenant_id=str(device["tenant_id"]), site_id=str(device["site_id"]),
        asset_id=str(device["asset_id"]) if device["asset_id"] else None, device_id=str(device["id"]),
        device_model=device["model_key"], protocol=native.protocol, observed_at=native.observed_at,
        received_at=now, metrics=metrics, source=native.source, adapter_version=_version(device))
    store(conn, envelope, raw["id"], homes)
    if envelope.observed_at >= now - timedelta(seconds=settings().live_window_s):
        evaluate_readings(conn, device, envelope.metrics, envelope.observed_at, homes)
        note_report(conn, device["id"], envelope.metrics, envelope.observed_at)
    notify(conn, device["tenant_id"], "telemetry")
    return "accepted"


def _decode(device: dict, native: NativeMessage, points: list[dict]):
    profile = profiles()[(device["model_key"], device["profile_version"])]
    return decode(profile, native, DeviceContext(install=device["install"], points=points))


def store(conn: Connection, e: TelemetryEnvelope, raw_event_id: int, homes: dict) -> None:
    with conn.cursor() as cur:
        cur.executemany(
            """INSERT INTO telemetry_readings (observed_at, received_at, tenant_id, site_id, asset_id, device_id,
                 metric, channel, value, unit, quality, raw_event_id)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            [[e.observed_at, e.received_at, e.tenant_id, e.site_id, homes.get((m.name, m.channel), e.asset_id), e.device_id, m.name, m.channel,
              m.value, m.unit, m.quality, raw_event_id] for m in e.metrics])
        # A late message goes into history but never replaces a newer current value.
        cur.executemany(
            """INSERT INTO latest_device_state (device_id, tenant_id, metric, channel, value, unit, quality,
                 observed_at) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (device_id, metric, channel) DO UPDATE SET value = excluded.value,
                 unit = excluded.unit, quality = excluded.quality, observed_at = excluded.observed_at
               WHERE excluded.observed_at > latest_device_state.observed_at""",
            [[e.device_id, e.tenant_id, m.name, m.channel, m.value, m.unit, m.quality, e.observed_at]
             for m in e.metrics])
        cur.execute("UPDATE devices SET last_seen_at = GREATEST(last_seen_at, %s) WHERE id = %s",
                    [min(e.observed_at, e.received_at), e.device_id])
