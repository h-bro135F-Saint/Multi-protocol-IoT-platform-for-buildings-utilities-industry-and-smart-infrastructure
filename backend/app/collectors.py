"""Site collectors: their access, the connections they read, their health, commissioning checks and searches.

The platform decides what is read. The worker sends each collector its settings and compares the revision the
collector reports, so settings that did not arrive are sent again.
"""

import hashlib
import ipaddress
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg import Connection
from psycopg.errors import ForeignKeyViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from adapters.common.envelope import DecodeError, NativeMessage
from adapters.registry import DeviceContext, decode, profiles, register_reads
from app import certificates
from app.auth import Current, Db, Manager, Technician
from app.config import settings
from app.db import audit, notify
from app.devices import owned

router = APIRouter(tags=["collectors"])
log = logging.getLogger("collectors")
RESEND_S = 30
CHECK_TIMEOUT_S = 25
SCAN_TIMEOUT_S = 180
POINTS_SQL = 'SELECT ref, metric, channel, scale, "offset", asset_id FROM device_points WHERE device_id = %s'
SERIAL_PORT = re.compile(r"/dev/[A-Za-z0-9/_.-]{1,80}|COM[0-9]{1,3}")
HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")


class ConnectionIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    transport: Literal["tcp", "rtu_tcp", "serial", "bacnet_ip"]
    host: str | None = None
    port: int | None = Field(None, ge=1, le=65535)
    serial_port: str | None = None
    baud: Literal[1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200] | None = None
    parity: Literal["N", "E", "O"] | None = None
    stop_bits: Literal[1, 2] | None = None
    network: str | None = None
    own_instance: int | None = Field(None, ge=0, le=4194302)
    bbmd: str | None = None
    timeout_ms: int = Field(1000, ge=100, le=10000)

    @model_validator(mode="after")
    def complete(self):
        if self.transport == "serial":
            if not (self.serial_port and SERIAL_PORT.fullmatch(self.serial_port)):
                raise ValueError("serial port")
            if not (self.baud and self.parity and self.stop_bits):
                raise ValueError("serial line settings")
            self.host = self.port = None
        elif self.transport == "bacnet_ip":
            self.port = self.port or 47808
            network = ipaddress.IPv4Network(self.network or "", strict=False)
            if not 8 <= network.prefixlen <= 30 or self.own_instance is None:
                raise ValueError("network")
            self.network = str(network)
            if self.bbmd:
                address, _, port = self.bbmd.partition(":")
                self.bbmd = f"{ipaddress.IPv4Address(address)}:{int(port or 47808)}"
                if not 1 <= int(port or 47808) <= 65535:
                    raise ValueError("port")
            self.host = self.serial_port = self.baud = self.parity = self.stop_bits = None
        else:
            if not self.host or not self.port or not _is_host(self.host):
                raise ValueError("address")
            self.serial_port = self.baud = self.parity = self.stop_bits = None
        if self.transport != "bacnet_ip":
            self.network = self.own_instance = self.bbmd = None
        self.bbmd = self.bbmd or None
        return self


def _is_host(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
        return True
    except ValueError:
        return bool(HOST.fullmatch(text))


class Comparison(BaseModel):
    """What the device's own display showed, by position in the check's readings."""

    displayed: dict[int, float] = Field(min_length=1)
    note: str = Field("", max_length=500)


def _gateway(db, gateway_id: UUID, tenant_id: str) -> dict:
    row = owned(db, "devices", gateway_id, tenant_id)
    if not profiles()[(row["model_key"], row["profile_version"])].get("collector"):
        raise HTTPException(422, "This gateway does not run the site collector")
    return row


# Access ----------------------------------------------------------------------
def open_access(db: Connection, tenant_id, gateway_id) -> str:
    """A new identity for the gateway's collector. The old one stops being believed at once."""
    db.execute("UPDATE collector_access SET revoked_at = now() WHERE gateway_device_id = %s AND revoked_at IS NULL",
               [gateway_id])
    return str(db.execute("INSERT INTO collector_access (tenant_id, gateway_device_id) VALUES (%s,%s) RETURNING id",
                          [tenant_id, gateway_id]).fetchone()["id"])


def issue(db: Connection, access_id: str) -> dict:
    file, expires = certificates.issue(access_id)
    db.execute("UPDATE collector_access SET expires_at = %s WHERE id = %s", [expires, access_id])
    return file


@router.get("/devices/{gateway_id}/collector")
def collector(gateway_id: UUID, session: Current, db: Db):
    _gateway(db, gateway_id, session.tenant_id)
    access = db.execute("""SELECT id, created_at, expires_at, status_at, version, revision, oldest_waiting_at
                           FROM collector_access WHERE gateway_device_id = %s AND revoked_at IS NULL""",
                        [gateway_id]).fetchone()
    if access:
        access["settings_applied"] = access.pop("revision") == desired(db, gateway_id)["revision"]
    connections = db.execute(
        """SELECT c.*, (SELECT count(*) FROM wired_devices m WHERE m.connection_id = c.id) AS devices
           FROM site_connections c WHERE c.gateway_device_id = %s ORDER BY c.name, c.id""", [gateway_id]).fetchall()
    return {"access": access, "connections": connections}


@router.post("/devices/{gateway_id}/collector/access", status_code=201)
def create_access(gateway_id: UUID, session: Manager, db: Db):
    """Returns the collector's connection file. It holds a private key and cannot be fetched again."""
    _gateway(db, gateway_id, session.tenant_id)
    if not settings().ca_folder:
        raise HTTPException(503, "Collector certificates are not set up on this server")
    db.execute("SELECT 1 FROM devices WHERE id = %s FOR UPDATE", [gateway_id])
    access_id = open_access(db, session.tenant_id, gateway_id)
    audit(db, session.tenant_id, session.user_id, "collector.access", gateway_id, {"access": access_id})
    return issue(db, access_id)


# Connections -----------------------------------------------------------------
FIELDS = list(ConnectionIn.model_fields)


@router.get("/connections")
def connections(session: Current, db: Db):
    return db.execute("SELECT * FROM site_connections WHERE tenant_id = %s ORDER BY name, id",
                      [session.tenant_id]).fetchall()


@router.post("/devices/{gateway_id}/connections", status_code=201)
def create_connection(gateway_id: UUID, body: ConnectionIn, session: Manager, db: Db):
    _gateway(db, gateway_id, session.tenant_id)
    row = insert_connection(db, session.tenant_id, gateway_id, body)
    audit(db, session.tenant_id, session.user_id, "connection.create", row["id"], body.model_dump(exclude_none=True))
    return row


def insert_connection(db, tenant_id, gateway_id, body: ConnectionIn) -> dict:
    return db.execute(f"""INSERT INTO site_connections (tenant_id, gateway_device_id, {', '.join(FIELDS)})
                          VALUES (%s, %s{', %s' * len(FIELDS)}) RETURNING *""",
                      [tenant_id, gateway_id, *body.model_dump().values()]).fetchone()


@router.put("/connections/{connection_id}")
def update_connection(connection_id: UUID, body: ConnectionIn, session: Manager, db: Db):
    owned(db, "site_connections", connection_id, session.tenant_id)
    old = db.execute("SELECT transport, (SELECT count(*) FROM wired_devices WHERE connection_id = c.id) AS devices "
                     "FROM site_connections c WHERE id = %s", [connection_id]).fetchone()
    if old["devices"] and (old["transport"] == "bacnet_ip") != (body.transport == "bacnet_ip"):
        raise HTTPException(409, "Devices still use this connection")
    row = db.execute(f"UPDATE site_connections SET {', '.join(f'{f} = %s' for f in FIELDS)} WHERE id = %s RETURNING *",
                     [*body.model_dump().values(), connection_id]).fetchone()
    audit(db, session.tenant_id, session.user_id, "connection.update", connection_id, body.model_dump(exclude_none=True))
    return row


@router.delete("/connections/{connection_id}", status_code=204)
def delete_connection(connection_id: UUID, session: Manager, db: Db):
    owned(db, "site_connections", connection_id, session.tenant_id)
    try:
        with db.transaction():
            db.execute("DELETE FROM site_connections WHERE id = %s", [connection_id])
    except ForeignKeyViolation as exc:
        raise HTTPException(409, "Devices still use this connection") from exc
    audit(db, session.tenant_id, session.user_id, "connection.delete", connection_id)


# Commissioning checks --------------------------------------------------------
CHECK_SQL = """SELECT c.id, c.created_at, c.finished_at, c.status, c.error, c.detail, c.blocks, c.readings, c.note,
                      c.compared_at, u.name AS requested_by, v.name AS compared_by
               FROM device_checks c JOIN users u ON u.id = c.requested_by LEFT JOIN users v ON v.id = c.compared_by"""


@router.get("/devices/{device_id}/checks")
def checks(device_id: UUID, session: Current, db: Db):
    owned(db, "devices", device_id, session.tenant_id, past=True)
    return db.execute(CHECK_SQL + " WHERE c.device_id = %s ORDER BY c.created_at DESC LIMIT 10", [device_id]).fetchall()


@router.post("/devices/{device_id}/checks", status_code=201)
def create_check(device_id: UUID, session: Technician, db: Db):
    """Asks the collector to read the device now; the result arrives through the worker. A device that sends by itself
    cannot be asked, so its newest readings are taken."""
    row = owned(db, "devices", device_id, session.tenant_id, lock=True)
    if not db.execute("SELECT 1 FROM wired_devices WHERE device_id = %s FOR UPDATE", [device_id]).fetchone():
        return _check_newest(db, row, session)
    if points_missing(db, device_id):
        raise HTTPException(422, "Choose the points to read first")
    if db.execute("SELECT 1 FROM device_checks WHERE device_id = %s AND status = 'pending'", [device_id]).fetchone():
        raise HTTPException(409, "A test is already running")
    row = db.execute("INSERT INTO device_checks (tenant_id, device_id, requested_by) VALUES (%s,%s,%s) RETURNING id",
                     [session.tenant_id, device_id, session.user_id]).fetchone()
    return db.execute(CHECK_SQL + " WHERE c.id = %s", [row["id"]]).fetchone()


def _check_newest(db, device: dict, session) -> dict:
    readings = db.execute(
        """SELECT metric AS name, channel, value, unit, quality, observed_at FROM latest_device_state
           WHERE device_id = %s AND observed_at > now() - make_interval(secs => %s) ORDER BY metric, channel""",
        [device["id"], 3 * device["expected_interval_s"]]).fetchall()
    if not readings:
        raise HTTPException(422, "There are no recent readings to compare")
    at = max(r.pop("observed_at") for r in readings)
    row = db.execute("""INSERT INTO device_checks (tenant_id, device_id, requested_by, status, finished_at, readings)
                        VALUES (%s,%s,%s,'done',%s,%s) RETURNING id""",
                     [session.tenant_id, device["id"], session.user_id, at, Jsonb(readings)]).fetchone()
    return db.execute(CHECK_SQL + " WHERE c.id = %s", [row["id"]]).fetchone()


@router.put("/device-checks/{check_id}/comparison")
def compare(check_id: UUID, body: Comparison, session: Technician, db: Db):
    """Records what the device's display showed. Kept as evidence, so it can be entered once."""
    check = owned(db, "device_checks", check_id, session.tenant_id, lock=True)
    if check["status"] != "done" or check["compared_at"]:
        raise HTTPException(409, "This test cannot be compared any more")
    readings = check["readings"]
    if not all(0 <= i < len(readings) for i in body.displayed):
        raise HTTPException(422, "This test has no such reading")
    for i, shown in body.displayed.items():
        readings[i]["displayed"] = shown
    db.execute("UPDATE device_checks SET readings=%s, note=%s, compared_by=%s, compared_at=now() WHERE id=%s",
               [Jsonb(readings), body.note.strip() or None, session.user_id, check_id])
    audit(db, session.tenant_id, session.user_id, "device.compare", check["device_id"], {"check": str(check_id)})
    return db.execute(CHECK_SQL + " WHERE c.id = %s", [check_id]).fetchone()


def points_missing(db, device_id) -> bool:
    row = db.execute("""SELECT d.model_key, d.profile_version, EXISTS (SELECT 1 FROM device_points WHERE device_id = d.id)
                          AS mapped FROM devices d WHERE d.id = %s""", [device_id]).fetchone()
    return profiles()[(row["model_key"], row["profile_version"])]["decoder"] == "points" and not row["mapped"]


# Searches --------------------------------------------------------------------
class ScanIn(BaseModel):
    """Without a device number: look for controllers. With one: list that controller's points."""

    instance: int | None = Field(None, ge=0, le=4194302)


@router.post("/connections/{connection_id}/scans", status_code=201)
def create_scan(connection_id: UUID, session: Manager, db: Db, body: ScanIn | None = None):
    instance = body.instance if body else None
    connection = owned(db, "site_connections", connection_id, session.tenant_id, lock=True)
    if connection["transport"] != "bacnet_ip":
        raise HTTPException(422, "Only a BACnet network can be searched")
    if db.execute("SELECT 1 FROM site_scans WHERE connection_id = %s AND status = 'pending'", [connection_id]).fetchone():
        raise HTTPException(409, "A search is already running")
    return db.execute("""INSERT INTO site_scans (tenant_id, connection_id, instance, requested_by) VALUES (%s,%s,%s,%s)
                         RETURNING id, instance, created_at, finished_at, status, error, detail, result""",
                      [session.tenant_id, connection_id, instance, session.user_id]).fetchone()


@router.get("/connections/{connection_id}/scans")
def last_scan(connection_id: UUID, session: Manager, db: Db, instance: int | None = None):
    """The newest search of this kind, as a list of one or none."""
    owned(db, "site_connections", connection_id, session.tenant_id)
    return db.execute("""SELECT id, instance, created_at, finished_at, status, error, detail, result FROM site_scans
                         WHERE connection_id = %s AND instance IS NOT DISTINCT FROM %s
                         ORDER BY created_at DESC LIMIT 1""", [connection_id, instance]).fetchall()


# Worker side -----------------------------------------------------------------
def desired(conn: Connection, gateway_id) -> dict:
    """The settings the gateway's collector should be using now."""
    gateway = conn.execute("SELECT expected_interval_s FROM devices WHERE id = %s", [gateway_id]).fetchone()
    rows = conn.execute(
        """SELECT m.connection_id, m.address, d.id, d.external_id, d.model_key, d.profile_version, d.expected_interval_s
           FROM wired_devices m JOIN devices d ON d.id = m.device_id
           JOIN site_connections c ON c.id = m.connection_id
           WHERE c.gateway_device_id = %s ORDER BY m.address""", [gateway_id]).fetchall()
    connections = []
    for c in conn.execute("SELECT * FROM site_connections WHERE gateway_device_id = %s ORDER BY id",
                          [gateway_id]).fetchall():
        connections.append({"id": str(c["id"]), **{f: str(c[f]) if f == "network" else c[f] for f in FIELDS if c[f] is not None}, "devices": [
            {"id": r["external_id"], "unit": r["address"], "interval_s": r["expected_interval_s"], **_what(conn, r)}
            for r in rows if r["connection_id"] == c["id"]]})
    body = {"status_interval_s": gateway["expected_interval_s"], "connections": connections}
    return {"revision": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16], **body}


def _what(conn: Connection, device: dict) -> dict:
    """What to read: register blocks of a Modbus device, or the mapped points of a BACnet controller."""
    profile = profiles()[(device["model_key"], device["profile_version"])]
    if profile["protocol"] == "modbus":
        return {"reads": register_reads(profile)}
    return {"points": [p["ref"] for p in conn.execute("SELECT ref FROM device_points WHERE device_id = %s ORDER BY ref",
                                                      [device["id"]]).fetchall()]}


class Dispatcher:
    """Sends settings and test requests. `publish` takes topic, body, and whether the broker should keep it."""

    def __init__(self, publish: Callable[[str, bytes, bool], None]):
        self.publish = publish
        self.sent: dict[str, tuple[str, float]] = {}

    def run(self, conn: Connection) -> None:
        for access in conn.execute("SELECT id, gateway_device_id, revision FROM collector_access "
                                   "WHERE revoked_at IS NULL").fetchall():
            wanted = desired(conn, access["gateway_device_id"])
            if access["revision"] != wanted["revision"]:
                self._send(str(access["id"]), wanted["revision"], json.dumps(wanted).encode())
        for access in conn.execute("SELECT id FROM collector_access WHERE revoked_at > now() - interval '1 hour'"):
            # Clears what the broker kept, which also tells the replaced collector to stop reading.
            self._send(str(access["id"]), "revoked", b"")
        for check in conn.execute(
                """SELECT c.id, d.external_id, a.id AS access_id FROM device_checks c
                   JOIN devices d ON d.id = c.device_id
                   JOIN collector_access a ON a.gateway_device_id = d.gateway_device_id AND a.revoked_at IS NULL
                   WHERE c.status = 'pending' AND c.sent_at IS NULL FOR UPDATE OF c SKIP LOCKED""").fetchall():
            self.publish(f"collector/{check['access_id']}/request",
                         json.dumps({"check_id": str(check["id"]), "device": check["external_id"]}).encode(), False)
            conn.execute("UPDATE device_checks SET sent_at = now() WHERE id = %s", [check["id"]])
        for scan in conn.execute(
                """SELECT s.id, s.connection_id, s.instance, a.id AS access_id FROM site_scans s
                   JOIN site_connections c ON c.id = s.connection_id
                   JOIN collector_access a ON a.gateway_device_id = c.gateway_device_id AND a.revoked_at IS NULL
                     AND a.status_at > now() - interval '2 minutes'
                   WHERE s.status = 'pending' AND s.sent_at IS NULL FOR UPDATE OF s SKIP LOCKED""").fetchall():
            self.publish(f"collector/{scan['access_id']}/request", json.dumps(
                {"scan_id": str(scan["id"]), "connection": str(scan["connection_id"]),
                 "instance": scan["instance"]}).encode(), False)
            conn.execute("UPDATE site_scans SET sent_at = now() WHERE id = %s", [scan["id"]])
        for late in conn.execute(
                """UPDATE site_scans SET status = 'failed', error = 'no_collector', finished_at = now()
                   WHERE status = 'pending' AND created_at < now() - make_interval(secs => CASE WHEN sent_at IS NULL
                     THEN %s ELSE %s END) RETURNING tenant_id""", [CHECK_TIMEOUT_S, SCAN_TIMEOUT_S]).fetchall():
            notify(conn, late["tenant_id"], "telemetry")
        for late in conn.execute(
                """UPDATE device_checks SET status = 'failed', error = 'no_collector', finished_at = now()
                   WHERE status = 'pending' AND created_at < now() - make_interval(secs => %s) RETURNING tenant_id""",
                [CHECK_TIMEOUT_S]).fetchall():
            notify(conn, late["tenant_id"], "telemetry")

    def _send(self, access_id: str, revision: str, payload: bytes) -> None:
        before, at = self.sent.get(access_id, ("", 0.0))
        if before == revision and (not payload or time.monotonic() - at < RESEND_S):
            return
        self.publish(f"collector/{access_id}/config", payload, True)
        self.sent[access_id] = (revision, time.monotonic())


def access_of(conn: Connection, access_id: str) -> dict | None:
    """The gateway behind a collector's topic. None for an identity that is unknown or was replaced."""
    try:
        UUID(access_id)
    except ValueError:
        return None
    return conn.execute(
        """SELECT a.id, a.tenant_id, a.gateway_device_id, d.external_id FROM collector_access a
           JOIN devices d ON d.id = a.gateway_device_id WHERE a.id = %s AND a.revoked_at IS NULL""",
        [access_id]).fetchone()


def note_status(conn: Connection, access: dict, at: datetime, body: dict) -> None:
    """Keeps the newest report about the collector and the devices it reads."""
    newer = conn.execute(
        """UPDATE collector_access SET status_at = %s, version = %s, revision = %s, oldest_waiting_at = %s
           WHERE id = %s AND (status_at IS NULL OR status_at < %s) RETURNING 1""",
        [at, str(body.get("version", ""))[:50], body.get("revision"), _time(body.get("oldest_waiting_at")),
         access["id"], at]).fetchone()
    if not newer:
        return
    for d in body.get("devices", []):
        conn.execute(
            """UPDATE wired_devices m SET ok_at = coalesce(%s, m.ok_at), response_ms = coalesce(%s, m.response_ms),
                 problem_code = coalesce(%s, m.problem_code), problem = coalesce(%s, m.problem),
                 problem_at = coalesce(%s, m.problem_at), read_ok = %s, read_failed = %s
               FROM devices d, site_connections c WHERE d.id = m.device_id AND c.id = m.connection_id
                 AND d.external_id = %s AND c.gateway_device_id = %s""",
            [_time(d.get("ok_at")), d.get("response_ms"), d.get("problem"), d.get("problem_detail"),
             _time(d.get("problem_at")), d["ok"], d["failed"], d["id"], access["gateway_device_id"]])


def note_scan(conn: Connection, access: dict, body: dict) -> None:
    row = conn.execute(
        """UPDATE site_scans s SET status = %s, error = %s, detail = %s, result = %s, finished_at = now()
           FROM site_connections c WHERE s.id = %s AND s.status = 'pending' AND c.id = s.connection_id
             AND c.gateway_device_id = %s RETURNING s.tenant_id, s.connection_id, s.instance, s.id""",
        ["failed" if body.get("error") else "done", body.get("error"), body.get("detail"), Jsonb(body.get("result")),
         body["scan_id"], access["gateway_device_id"]]).fetchone()
    if row:
        # Only the newest of each kind is ever shown.
        conn.execute("""DELETE FROM site_scans WHERE connection_id = %s AND instance IS NOT DISTINCT FROM %s
                        AND id <> %s AND status <> 'pending'""", [row["connection_id"], row["instance"], row["id"]])
        notify(conn, row["tenant_id"], "telemetry")


def note_check(conn: Connection, access: dict, body: dict) -> None:
    if "scan_id" in body:
        note_scan(conn, access, body)
        return
    check = conn.execute(
        """SELECT c.id, c.tenant_id, c.device_id, d.external_id, d.model_key, d.profile_version, d.install FROM device_checks c
           JOIN devices d ON d.id = c.device_id
           WHERE c.id = %s AND c.status = 'pending' AND d.gateway_device_id = %s FOR UPDATE OF c""",
        [body["check_id"], access["gateway_device_id"]]).fetchone()
    if not check:
        return
    error, readings = body.get("error"), None
    detail = body.get("detail")
    if not error:
        profile = profiles()[(check["model_key"], check["profile_version"])]
        points = conn.execute(POINTS_SQL, [check["device_id"]]).fetchall()
        try:
            readings = [m.model_dump(include={"name", "channel", "value", "unit", "quality"}) for m in decode(
                profile,
                NativeMessage(protocol=profile["protocol"], external_id=check["external_id"], event_id="check",
                              observed_at=datetime.now(UTC), payload=body), DeviceContext(install=check["install"], points=points))]
        except DecodeError as exc:
            error, detail = "unexpected", str(exc)
    conn.execute("""UPDATE device_checks SET status = %s, error = %s, detail = %s, blocks = %s, readings = %s,
                      finished_at = now() WHERE id = %s""",
                 ["failed" if error else "done", error, detail and str(detail)[:300], Jsonb(body.get("blocks") or body.get("points")),
                  Jsonb(readings) if readings else None, check["id"]])
    notify(conn, check["tenant_id"], "telemetry")


def _time(text) -> datetime | None:
    return datetime.fromisoformat(text) if text else None
