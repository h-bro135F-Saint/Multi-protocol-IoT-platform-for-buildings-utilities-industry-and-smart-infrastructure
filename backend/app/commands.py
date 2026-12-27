"""Commands to devices: checked and stored here, handed to the network server by the worker, never sent directly."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg import Connection
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field

from adapters.registry import CommandError, encode_command, profiles
from app.auth import Admin, Current, Db, Operator
from app.db import audit, notify
from app.devices import device as device_detail
from app.devices import owned
from app.network import NetworkUnavailable, network

router = APIRouter(tags=["commands"])
log = logging.getLogger("commands")
HOURLY_LIMIT = 20
# A command that went out but never got an answer is given up this long after it expired.
SILENT_AFTER = timedelta(minutes=5)

COMMAND_SQL = """SELECT c.id, c.kind, c.channel, c.metric, c.value, c.previous_value, c.reason, c.status, c.error,
                        c.created_at, c.expires_at, c.queued_at, c.sent_at, c.finished_at, c.reported_value,
                        c.reported_at, u.name AS requested_by
                 FROM device_commands c JOIN users u ON u.id = c.requested_by"""


class CommandIn(BaseModel):
    kind: str = Field(max_length=50)
    channel: str = Field("", max_length=20)
    value: float = Field(allow_inf_nan=False)
    reason: str = Field(min_length=3, max_length=500)
    expires_in_s: int = Field(3600, ge=60, le=86400)


class ControlIn(BaseModel):
    enabled: bool


@router.put("/devices/{device_id}/control")
def set_control(device_id: UUID, body: ControlIn, session: Admin, db: Db):
    """Remote control is off for every new device. An admin turns it on once it is safe at that installation."""
    device = owned(db, "devices", device_id, session.tenant_id)
    if body.enabled and not profiles()[(device["model_key"], device["profile_version"])].get("commands"):
        raise HTTPException(422, "This model has no commands")
    db.execute("UPDATE devices SET control_enabled = %s WHERE id = %s", [body.enabled, device_id])
    audit(db, session.tenant_id, session.user_id, "device.control", device_id, {"enabled": body.enabled})
    return device_detail(device_id, session, db)


@router.get("/devices/{device_id}/commands")
def commands(device_id: UUID, session: Current, db: Db):
    owned(db, "devices", device_id, session.tenant_id, past=True)
    return db.execute(COMMAND_SQL + " WHERE c.device_id = %s ORDER BY c.created_at DESC LIMIT 20",
                      [device_id]).fetchall()


@router.post("/devices/{device_id}/commands", status_code=201)
def send(device_id: UUID, body: CommandIn, session: Operator, db: Db):
    row = request_command(db, session.tenant_id, session.user_id, device_id, body.kind, body.channel, body.value, body.reason, body.expires_in_s)
    return db.execute(COMMAND_SQL + " WHERE c.id = %s", [row]).fetchone()


def request_command(db, tenant_id, user_id, device_id, kind: str, channel: str, value: float, reason: str, expires_in_s: int,
                    programme_id=None) -> UUID:
    """The only way a command comes about, whether a person or a programme asks for it."""
    device = owned(db, "devices", device_id, tenant_id)
    if not device["control_enabled"]:
        raise HTTPException(409, "Remote control is off for this device")
    profile = profiles()[(device["model_key"], device["profile_version"])]
    try:
        command, payload = encode_command(profile, kind, channel, value)
    except CommandError as exc:
        raise HTTPException(422, str(exc)) from exc
    # Locking the device makes the hourly count exact when two people press at once.
    db.execute("SELECT 1 FROM devices WHERE id = %s FOR UPDATE", [device_id])
    recent = db.execute("SELECT count(*) AS n FROM device_commands WHERE device_id = %s "
                        "AND created_at > now() - interval '1 hour'", [device_id]).fetchone()["n"]
    if recent >= HOURLY_LIMIT:
        raise HTTPException(429, "Too many commands for this device in the last hour")
    before = db.execute("SELECT value FROM latest_device_state WHERE device_id=%s AND metric=%s AND channel=%s",
                        [device_id, command["metric"], channel]).fetchone()
    try:
        with db.transaction():
            row = db.execute(
                """INSERT INTO device_commands (tenant_id, device_id, kind, channel, metric, value, previous_value,
                     reason, f_port, payload, requested_by, programme_id, expires_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now() + make_interval(secs => %s)) RETURNING id""",
                [tenant_id, device_id, kind, channel, command["metric"], value, before and before["value"], reason.strip(),
                 command["f_port"], payload, user_id, programme_id, expires_in_s]).fetchone()
    except UniqueViolation as exc:
        raise HTTPException(409, "The previous command has not finished yet") from exc
    audit(db, tenant_id, user_id, "command.create", row["id"],
          {"device": str(device_id), "kind": kind, "channel": channel, "value": value, "reason": reason.strip()}
          | ({"programme": str(programme_id)} if programme_id else {}))
    notify(db, tenant_id, "telemetry")
    return row["id"]


def close_overdue(conn: Connection, now: datetime | None = None) -> None:
    """Gives up on commands that ran out of time, allowing a moment for news already on its way."""
    now = now or datetime.now(UTC)
    closed = conn.execute(
        """UPDATE device_commands SET finished_at = %(now)s,
             status = CASE status WHEN 'pending' THEN 'expired' ELSE 'failed' END,
             error = CASE status WHEN 'sent' THEN 'no_answer' END
           WHERE (status = 'pending' AND expires_at < %(now)s - interval '15 seconds')
              OR (status = 'sent' AND expires_at < %(late)s)
           RETURNING tenant_id""", {"now": now, "late": now - SILENT_AFTER}).fetchall()
    for tenant in {row["tenant_id"] for row in closed}:
        notify(conn, tenant, "telemetry")


def dispatch_next(conn: Connection) -> bool:
    """Hands the oldest waiting command to the network server. False when there is nothing more to do now."""
    c = conn.execute(
        """SELECT c.*, d.external_id FROM device_commands c JOIN devices d ON d.id = c.device_id
           WHERE c.status = 'pending' AND c.queued_at IS NULL AND c.expires_at > now() ORDER BY c.created_at LIMIT 1
           FOR UPDATE OF c SKIP LOCKED""").fetchone()
    if not c:
        return False
    try:
        network().enqueue(c["external_id"], str(c["id"]), c["f_port"], bytes(c["payload"]), c["expires_at"])
    except NetworkUnavailable as exc:
        # It stays pending and is tried again, until it expires.
        log.warning("command %s not queued yet: %s", c["id"], exc)
        return False
    conn.execute("UPDATE device_commands SET queued_at = now() WHERE id = %s", [c["id"]])
    return True


def note_report(conn: Connection, device_id, metrics: list, observed_at: datetime) -> None:
    """Records what the device itself reports after a command, which may differ from what was asked."""
    for m in metrics:
        if m.quality == "good":
            conn.execute("""UPDATE device_commands SET reported_value = %s, reported_at = %s
                            WHERE device_id = %s AND metric = %s AND channel = %s AND reported_at IS NULL
                              AND status = 'acknowledged' AND coalesce(sent_at, queued_at, created_at) < %s""",
                         [m.value, observed_at, device_id, m.name, m.channel, observed_at])
