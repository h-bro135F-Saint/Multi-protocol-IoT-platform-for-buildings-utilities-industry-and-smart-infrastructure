"""What ChirpStack reports about a LoRaWAN device beside its readings: joins, link status, problems, commands."""

from datetime import datetime
from uuid import UUID

from psycopg import Connection

from app.db import notify
from connectors.parse import LinkEvent


def handle(conn: Connection, event: LinkEvent) -> bool:
    """False when no registered device has this identifier. A repeated event changes nothing."""
    device = conn.execute("SELECT id, tenant_id FROM devices WHERE external_id = %s AND retired_at IS NULL FOR UPDATE",
                          [event.external_id]).fetchone()
    if not device:
        return False
    match event.kind:
        case "join":
            _link(conn, device, "joined_at", event.at, joined_at=event.at, dev_addr=event.body.get("devAddr"))
        case "status":
            known = not event.body.get("batteryLevelUnavailable") and not event.body.get("externalPowerSource")
            _link(conn, device, "status_at", event.at, status_at=event.at, margin_db=event.body.get("margin", 0),
                  battery_pct=event.body.get("batteryLevel", 0) if known else None,
                  external_power=bool(event.body.get("externalPowerSource")))
        case "log" if event.body.get("level") in ("ERROR", "WARNING"):
            code = str(event.body.get("code", "UNKNOWN"))
            if code == "EXPIRED":  # says something about the command, not about the link
                _finish(conn, _queue_id(event), "expired", event.at, None)
            else:
                if code == "DOWNLINK_PAYLOAD_SIZE":
                    _finish(conn, _queue_id(event), "failed", event.at, "too_large")
                _link(conn, device, "problem_at", event.at, problem_at=event.at, problem_code=code,
                      problem=str(event.body.get("description", ""))[:500])
        case "txack":
            conn.execute("""UPDATE device_commands SET sent_at = coalesce(sent_at, %s),
                              status = CASE status WHEN 'pending' THEN 'sent' ELSE status END WHERE id = %s""",
                         [event.at, _queue_id(event)])
        case "ack":
            ok = bool(event.body.get("acknowledged"))
            _finish(conn, _queue_id(event), "acknowledged" if ok else "failed", event.at,
                    None if ok else "not_confirmed")
    notify(conn, device["tenant_id"], "telemetry")
    return True


def _queue_id(event: LinkEvent) -> UUID | None:
    try:
        return UUID(str(event.body.get("queueItemId") or event.body.get("context", {}).get("queue_item_id")))
    except (ValueError, AttributeError):
        return None


def _link(conn, device, clock: str, at: datetime, **values) -> None:
    """Stores the newest facts. `clock` names the column that says how old the stored ones are."""
    names = list(values)
    conn.execute(
        f"""INSERT INTO lorawan_links (device_id, {', '.join(names)})
            VALUES (%s{', %s' * len(names)}) ON CONFLICT (device_id) DO UPDATE
            SET {', '.join(f'{n} = excluded.{n}' for n in names)}
            WHERE lorawan_links.{clock} IS NULL OR lorawan_links.{clock} <= excluded.{clock}""",
        [device["id"], *values.values()])


def _finish(conn, command_id, status: str, at: datetime, error: str | None) -> None:
    """The device's own confirmation is the truth, so it also corrects a command already given up."""
    conn.execute("""UPDATE device_commands SET status = %s, finished_at = %s, error = %s
                    WHERE id = %s AND (status IN ('pending','sent')
                      OR (%s = 'acknowledged' AND status <> 'acknowledged'))""",
                 [status, at, error, command_id, status])
