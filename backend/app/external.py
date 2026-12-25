"""Devices, gateways and converters that connect to the broker themselves.

Each one has a login of its own and can write only below from-device/{login}/ and read only below to-device/{login}/.
What it sends there is up to its maker. The newest message on every topic is kept, so a person can see what there is and
choose what each value means. Equipment behind a gateway or converter is a device of its own, found by where its
topics begin.
"""

import base64
import hashlib
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from adapters.common.envelope import DecodeError, NativeMessage
from adapters.registry import capabilities, leaves, profiles, read_slots
from app.auth import Current, Db, Manager
from app.config import settings
from app.db import audit
from app.devices import owned

router = APIRouter(tags=["mqtt"])
log = logging.getLogger("external")

MAX_TOPIC = 200
MAX_TOPICS = 500
MAX_PAYLOAD = 64 * 1024
MAX_DIRECTORY = 1024 * 1024
REPEAT_S = 60
BUILDING = ("converter_bacnet_to_mqtt", "converter_mqtt_to_bacnet")
TIME_KEYS = ("time", "timestamp", "ts", "observed_at", "last_seen", "response_time")
TOPIC = re.compile(r"[^+#|/\x00-\x1f\x7f][^+#|\x00-\x1f\x7f]*")


def definition_of(device: dict) -> dict:
    return profiles()[(device["model_key"], device["profile_version"])]


# Logins ----------------------------------------------------------------------
def _hash(password: str) -> str:
    """As mosquitto_passwd writes it. The password is long and random, so few rounds are enough."""
    salt, rounds = secrets.token_bytes(12), 101
    digest = hashlib.pbkdf2_hmac("sha512", password.encode(), salt, rounds)
    return f"$7${rounds}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def new_login(db: Connection, tenant_id, device_id) -> dict:
    """Replaces the device's login. The password is returned once and only its hash is kept."""
    db.execute("UPDATE mqtt_logins SET revoked_at = now() WHERE device_id = %s AND revoked_at IS NULL", [device_id])
    username, password = f"d-{secrets.token_hex(6)}", secrets.token_urlsafe(18)
    db.execute("INSERT INTO mqtt_logins (tenant_id, device_id, username, password_hash) VALUES (%s,%s,%s,%s)",
               [tenant_id, device_id, username, _hash(password)])
    return {"username": username, "password": password, **_place(username)}


def _place(username: str) -> dict:
    return {"host": settings().collector_host, "port": settings().device_port,
            "send_to": f"from-device/{username}/", "listen_to": f"to-device/{username}/"}


def write_logins(conn: Connection) -> None:
    """Gives the broker its list of logins. The database decides, so a restored backup restores the logins as well."""
    path = Path(settings().logins_file)
    if not settings().logins_file:
        return
    rows = conn.execute("SELECT username, password_hash FROM mqtt_logins WHERE revoked_at IS NULL ORDER BY username")
    text = "".join(f"{r['username']}:{r['password_hash']}\n" for r in rows.fetchall())
    if not path.exists() or path.read_text() != text:
        fresh = path.with_suffix(".new")
        fresh.write_text(text)
        os.replace(fresh, path)


def _direct(db, device_id, tenant_id: str, lock: bool = False) -> tuple[dict, dict]:
    row = owned(db, "devices", device_id, tenant_id, lock=lock)
    definition = definition_of(row)
    if definition["decoder"] != "topics" or db.execute(
            "SELECT 1 FROM mqtt_children WHERE device_id = %s", [device_id]).fetchone():
        raise HTTPException(422, "This device does not connect to the broker itself")
    return row, definition


@router.post("/devices/{device_id}/mqtt-login", status_code=201)
def create_login(device_id: UUID, session: Manager, db: Db):
    """Returns the password. It cannot be fetched again."""
    _direct(db, device_id, session.tenant_id, lock=True)
    made = new_login(db, session.tenant_id, device_id)
    audit(db, session.tenant_id, session.user_id, "mqtt.login", device_id, {"username": made["username"]})
    return made


@router.get("/broker-certificate")
def broker_certificate(session: Current):
    """The certificate of the authority a device must trust to know that it talks to this platform."""
    path = Path(settings().ca_folder or "/nowhere") / "ca.crt"
    if not path.exists():
        raise HTTPException(503, "Certificates are not set up on this server")
    return {"certificate": path.read_text()}


@router.get("/devices/{device_id}/mqtt")
def mqtt_state(device_id: UUID, session: Current, db: Db):
    """The login, and what has been seen of the equipment behind a gateway or converter."""
    row, definition = _direct(db, device_id, session.tenant_id)
    login = db.execute("SELECT username, created_at, heard_at FROM mqtt_logins WHERE device_id = %s AND revoked_at IS NULL",
                       [device_id]).fetchone()
    if login:
        login |= _place(login["username"])
    behind = _behind(db, row, definition) if definition.get("carries") else []
    return {"login": login, "behind": behind}


# What there is to map --------------------------------------------------------
def _behind(db, parent: dict, definition: dict) -> list[dict]:
    seen: dict[str, dict] = {}
    own = {f["topic"] for f in definition.get("fields", [])}
    known = {r["topic"]: r["device_id"] for r in db.execute(
        "SELECT topic, device_id FROM mqtt_children WHERE parent_id = %s", [parent["id"]]).fetchall()}
    rows = db.execute("SELECT topic, payload, seen_at FROM mqtt_topics WHERE device_id = %s ORDER BY topic",
                      [parent["id"]]).fetchall()
    if definition.get("directory"):
        for row in rows:
            if row["topic"] == "bridge/devices":
                seen = {d["topic"]: {**d, "seen_at": None} for d in json.loads(row["payload"])}
    for row in rows:
        topic = row["topic"]
        if topic in own or topic.startswith("bridge/") and definition.get("directory"):
            continue
        # A name may contain slashes, so a known beginning wins over the first part.
        home = max((t for t in {*seen, *known} if topic == t or topic.startswith(t + "/")), key=len, default=None)
        entry = seen.setdefault(home or topic.split("/")[0], {"topic": home or topic.split("/")[0], "seen_at": None})
        entry["seen_at"] = max(filter(None, [entry["seen_at"], row["seen_at"]]))
    for topic in known:
        seen.setdefault(topic, {"topic": topic, "seen_at": None})
    return [{**entry, "device_id": known.get(topic)} for topic, entry in sorted(seen.items())]


# Names that Zigbee2MQTT and many others use, and what they mean.
MEANINGS = {
    "temperature": ("temperature_c", "°C"), "humidity": ("humidity_pct", "%"), "battery": ("battery_pct", "%"),
    "co2": ("co2_ppm", "ppm"), "pm25": ("pm2_5_ug_m3", "µg/m³"), "pm10": ("pm10_ug_m3", "µg/m³"),
    "illuminance": ("light_lux", "lx"), "occupancy": ("motion_detected", ""), "water_leak": ("leak_detected", ""),
    "voltage": ("voltage_v", ""), "current": ("current_a", "A"), "linkquality": ("link_quality", ""),
    "energy": ("energy_import_kwh", "kWh"),
}


@router.get("/devices/{device_id}/found-points")
def found_points(device_id: UUID, session: Manager, db: Db):
    """The values in the newest messages, for choosing what each one means."""
    row = owned(db, "devices", device_id, session.tenant_id)
    definition = definition_of(row)
    if "points" not in definition or definition["decoder"] not in ("topics", "slots"):
        raise HTTPException(422, "This model has a fixed list of measurements")
    points = _slots(db, row, definition) if definition["decoder"] == "slots" else _values(db, row)
    return {"points": points[:1000], "left_out": max(0, len(points) - 1000)}


def _slots(db, device: dict, definition: dict) -> list[dict]:
    found: dict[str, dict] = {}
    for event in db.execute("""SELECT payload FROM raw_events WHERE device_id = %s ORDER BY received_at DESC LIMIT 20""",
                            [device["id"]]).fetchall():
        try:
            body = json.loads(event["payload"])
            slots = read_slots(definition, {"f_port": body["fPort"], "hex": base64.b64decode(body["data"]).hex()})
        except (DecodeError, KeyError, TypeError, ValueError):
            continue
        for s in slots:
            found.setdefault(s["ref"], {**s, "value": None if s["fault"] else s["value"], "name": s["ref"].replace(",", " "),
                                        "description": "", "unit": "", "suggest": None})
    return sorted(found.values(), key=lambda s: int(s["ref"].split(",")[1]))


def _values(db, device: dict) -> list[dict]:
    child = db.execute("SELECT parent_id, topic FROM mqtt_children WHERE device_id = %s", [device["id"]]).fetchone()
    others = [] if child else [r["topic"] for r in db.execute(
        "SELECT topic FROM mqtt_children WHERE parent_id = %s", [device["id"]]).fetchall()]
    out = []
    for row in db.execute("SELECT topic, payload, seen_at FROM mqtt_topics WHERE device_id = %s ORDER BY topic",
                          [child["parent_id"] if child else device["id"]]).fetchall():
        topic = _below(row["topic"], child["topic"]) if child else row["topic"]
        if topic is None or any(_below(topic, o) is not None for o in others):
            continue
        for path, value in leaves(_body(row["payload"].encode())).items():
            ref = f"{topic}|{path}"
            if value is None or len(ref) > 300 or (not topic and path in TIME_KEYS):
                continue
            metric, unit = MEANINGS.get(path.rsplit(".", 1)[-1], (None, ""))
            out.append({"ref": ref, "name": path or topic, "description": topic if path else "", "unit": unit,
                        "value": value, "fault": False, "suggest": metric, "seen_at": row["seen_at"]})
    return out


def _below(topic: str, start: str) -> str | None:
    """The part of a topic after a device's own beginning. None when it is not the device's."""
    return "" if topic == start else topic[len(start) + 1:] if topic.startswith(start + "/") else None


# Messages --------------------------------------------------------------------
def _body(payload: bytes):
    """JSON, or the text itself for a device that sends one bare value."""
    text = payload.decode("utf-8", "replace").strip()
    try:
        return json.loads(text, parse_constant=lambda name: None)
    except (ValueError, RecursionError) as exc:
        if text[:1] in ("{", "["):
            raise DecodeError("payload is not valid JSON") from exc
        return text


def _own_time(body, now: datetime) -> datetime | None:
    """The time a message carries, if it is one. A clock that is far off is worth less than the time of arrival."""
    for key in TIME_KEYS if isinstance(body, dict) else ():
        value = body.get(key)
        try:
            if isinstance(value, str):
                at = datetime.fromisoformat(value)
                if not at.tzinfo:
                    continue
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                at = datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
            else:
                continue
        except (ValueError, OverflowError, OSError):
            continue
        if now - timedelta(days=30) < at < now + timedelta(seconds=settings().max_clock_ahead_s):
            return at.astimezone(UTC)
    return None


class Unknown(Exception):
    """The login is not a current one, or the topic is not usable."""


def receive(conn: Connection, topic: str, payload: bytes, retained: bool, now: datetime) -> tuple[str, NativeMessage | DecodeError] | None:
    """Finds the device a message belongs to and prepares it for the common path. None: noted, but nothing to store."""
    _, username, rest = (*topic.split("/", 2), "")[:3]
    login = conn.execute("""SELECT l.device_id, d.external_id, d.tenant_id, d.model_key, d.profile_version FROM mqtt_logins l
                            JOIN devices d ON d.id = l.device_id WHERE l.username = %s AND l.revoked_at IS NULL""",
                         [username]).fetchone()
    if not login:
        raise Unknown("this login is unknown or was replaced")
    if not TOPIC.fullmatch(rest) or len(rest) > MAX_TOPIC:
        raise Unknown("this topic cannot be used")
    if not retained:
        # Anything heard shows that the gateway or converter itself is working.
        conn.execute("UPDATE mqtt_logins SET heard_at = %s WHERE username = %s", [now, username])
        conn.execute("UPDATE devices SET last_seen_at = GREATEST(last_seen_at, %s) WHERE id = %s", [now, login["device_id"]])
    parent = definition_of(login)
    directory = bool(parent.get("directory"))
    if directory and rest == "bridge/devices":
        _note(conn, login["device_id"], rest, _directory(payload), now)
        return None
    if len(payload) > MAX_PAYLOAD:
        raise Unknown("payload too large")

    child = conn.execute(
        """SELECT c.topic, d.id, d.external_id, d.model_key, d.profile_version FROM mqtt_children c
           JOIN devices d ON d.id = c.device_id WHERE c.parent_id = %s AND (c.topic = %s OR starts_with(%s, c.topic || '/'))
           ORDER BY length(c.topic) DESC LIMIT 1""", [login["device_id"], rest, rest]).fetchone()
    device = child or {**login, "id": login["device_id"]}
    own = _below(rest, child["topic"]) if child else rest
    fields = {f["topic"] for f in definition_of(device).get("fields", [])}
    if directory and rest.startswith("bridge/") and rest not in fields:
        return None  # logs and settings, which can contain secrets
    try:
        body = _body(payload)
    except DecodeError as exc:
        return device["external_id"], exc
    _note(conn, login["device_id"], rest, payload.decode("utf-8", "replace").replace("\x00", ""), now)
    wanted = own in fields or conn.execute(
        "SELECT 1 FROM device_points WHERE device_id = %s AND starts_with(ref, %s) LIMIT 1", [device["id"], f"{own}|"]).fetchone()
    at = _own_time(body, now)
    # The broker repeats a kept message to whoever asks. Without a time of its own, nobody knows how old it is.
    if not wanted or (retained and not at):
        return None
    mark = hashlib.sha256(rest.encode() + b"\0" + payload + (b"" if at else now.isoformat().encode())).hexdigest()
    return device["external_id"], NativeMessage(
        protocol="mqtt", external_id=device["external_id"], event_id=mark, observed_at=at or now,
        payload={"topic": own, "body": body}, gateway_id=login["external_id"] if child else None,
        source={"gateway_id": login["external_id"], "endpoint": rest} if child else {"endpoint": rest})


def _note(conn, device_id, topic: str, payload: str, now: datetime) -> None:
    conn.execute(
        """INSERT INTO mqtt_topics (device_id, topic, payload, seen_at)
           SELECT %s, %s, %s, %s WHERE (SELECT count(*) FROM mqtt_topics WHERE device_id = %s) < %s
             OR EXISTS (SELECT 1 FROM mqtt_topics WHERE device_id = %s AND topic = %s)
           ON CONFLICT (device_id, topic) DO UPDATE SET payload = excluded.payload, seen_at = excluded.seen_at""",
        [device_id, topic, payload, now, device_id, MAX_TOPICS, device_id, topic])


def _directory(payload: bytes) -> str:
    """Zigbee2MQTT's list of devices, cut down to what is shown."""
    if len(payload) > MAX_DIRECTORY:
        raise Unknown("payload too large")
    try:
        out = []
        for d in json.loads(payload)[:1000]:
            if d.get("type") == "Coordinator" or not TOPIC.fullmatch(str(d["friendly_name"])[:MAX_TOPIC]):
                continue
            about = d.get("definition") or {}
            out.append({"topic": str(d["friendly_name"])[:MAX_TOPIC], "address": str(d.get("ieee_address", ""))[:40],
                        "vendor": str(about.get("vendor") or "")[:80], "model": str(about.get("model") or "")[:80],
                        "description": str(d.get("description") or about.get("description") or "")[:200]})
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
        raise Unknown("the list of devices cannot be read") from exc
    return json.dumps(out).replace("\\u0000", "")


# Readings for a building system ----------------------------------------------
class Share(BaseModel):
    source_id: UUID
    metric: str
    channel: str = Field("", max_length=40)
    topic: str = Field(min_length=1, max_length=MAX_TOPIC)


class Shares(BaseModel):
    readings: list[Share] = Field(max_length=500)


SHARES_SQL = """SELECT s.id, s.source_id, s.metric, s.channel, s.topic, s.sent_at, s.sent, d.name_en AS source_en,
                  d.name_ar AS source_ar FROM shared_readings s JOIN devices d ON d.id = s.source_id
                WHERE s.target_id = %s AND s.removed_at IS NULL ORDER BY s.topic"""


def _receiver(db, device_id, tenant_id) -> dict:
    row = owned(db, "devices", device_id, tenant_id, lock=True)
    if not definition_of(row).get("receives"):
        raise HTTPException(422, "This device does not take readings from the platform")
    return row


@router.get("/devices/{device_id}/shared-readings")
def shared(device_id: UUID, session: Current, db: Db):
    _receiver(db, device_id, session.tenant_id)
    return db.execute(SHARES_SQL, [device_id]).fetchall()


@router.put("/devices/{device_id}/shared-readings")
def set_shared(device_id: UUID, body: Shares, session: Manager, db: Db):
    """Replaces the list of readings the converter shows to the building system."""
    _receiver(db, device_id, session.tenant_id)
    if len({r.topic for r in body.readings}) < len(body.readings):
        raise HTTPException(422, "Two readings use the same name")
    for r in body.readings:
        if not TOPIC.fullmatch(r.topic) or r.topic.endswith("/"):
            raise HTTPException(422, "A name cannot contain + # | or begin or end with /")
        source = owned(db, "devices", r.source_id, session.tenant_id)
        if comes_from_building(db, source):
            raise HTTPException(422, "This reading comes from a building system. Sending it back could make a loop")
        points = db.execute("SELECT metric FROM device_points WHERE device_id = %s", [r.source_id]).fetchall()
        if r.metric not in capabilities(definition_of(source), points):
            raise HTTPException(422, "Choose a measurement from the list")
    # Marked first and removed by the worker, which also clears what the broker kept.
    db.execute("UPDATE shared_readings SET removed_at = now() WHERE target_id = %s AND NOT topic = ANY(%s)",
               [device_id, [r.topic for r in body.readings]])
    for r in body.readings:
        db.execute("""INSERT INTO shared_readings (tenant_id, target_id, source_id, metric, channel, topic) VALUES (%s,%s,%s,%s,%s,%s)
                      ON CONFLICT (target_id, topic) DO UPDATE SET source_id = excluded.source_id, metric = excluded.metric,
                        channel = excluded.channel, removed_at = NULL""",
                   [session.tenant_id, device_id, r.source_id, r.metric, r.channel, r.topic])
    audit(db, session.tenant_id, session.user_id, "device.shared_readings", device_id, {"readings": len(body.readings)})
    return db.execute(SHARES_SQL, [device_id]).fetchall()


def comes_from_building(db, source: dict) -> bool:
    """Read from BACnet or from a converter. Never sending these out is what rules out a loop."""
    parent = source["gateway_device_id"] and db.execute(
        "SELECT model_key, profile_version FROM devices WHERE id = %s", [source["gateway_device_id"]]).fetchone()
    return definition_of(source)["protocol"] == "bacnet" or source["model_key"] in BUILDING or bool(
        parent and parent["model_key"] in BUILDING)


class Sharer:
    """Keeps the converters' readings up to date. The broker keeps the newest one for a converter that is away."""

    def __init__(self, publish: Callable[[str, bytes, bool], None]):
        self.publish = publish
        self.sent: dict[tuple[str, str], tuple[str, float]] = {}

    def run(self, conn: Connection) -> None:
        rows = conn.execute(
            """SELECT s.id, s.topic, s.removed_at, u.username, l.value, l.unit, l.quality, l.observed_at,
                 coalesce(d.last_seen_at > now() - make_interval(secs => 3 * d.expected_interval_s), false) AS online
               FROM shared_readings s JOIN devices d ON d.id = s.source_id
               LEFT JOIN mqtt_logins u ON u.device_id = s.target_id AND u.revoked_at IS NULL
               LEFT JOIN latest_device_state l ON l.device_id = s.source_id AND l.metric = s.metric AND l.channel = s.channel""").fetchall()
        for r in rows:
            place = f"to-device/{r['username']}/{r['topic']}"
            if r["removed_at"]:
                if r["username"]:
                    self.publish(place, b"", True)
                self.sent.pop((str(r["id"]), place), None)
                conn.execute("DELETE FROM shared_readings WHERE id = %s", [r["id"]])
                continue
            if not r["username"]:
                continue
            state = "good" if r["online"] and r["quality"] == "good" else "bad"
            body = {"value": r["value"], "unit": r["unit"] or "", "state": state,
                    "time": r["observed_at"] and r["observed_at"].astimezone(UTC).isoformat()}
            text = json.dumps(body)
            before, at = self.sent.get((str(r["id"]), place), ("", 0.0))
            if text == before and time.monotonic() - at < REPEAT_S:
                continue
            self.publish(place, text.encode(), True)
            self.sent[str(r["id"]), place] = text, time.monotonic()
            conn.execute("UPDATE shared_readings SET sent_at = now(), sent = %s WHERE id = %s", [Jsonb(body), r["id"]])
