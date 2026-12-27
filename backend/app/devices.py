"""Catalogue, sites, assets and the device registry."""

import logging
import re
from contextlib import contextmanager
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.errors import ForeignKeyViolation, UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from adapters import support
from adapters.registry import (
    INSTALL_FIELDS,
    capabilities,
    install_error,
    metric_dictionary,
    profiles,
    uses_join,
)
from app.auth import Current, Db, Manager, Technician
from app.db import audit
from app.engine import reset_rule
from app.network import NetworkUnavailable, network

router = APIRouter(tags=["registry"])
log = logging.getLogger("registry")
WIRED = ("modbus", "bacnet")  # read by a site collector
REFS = {"points": r"[A-Za-z0-9/_.-]{1,80},[0-9]{1,7}", "slots": r"slot,[0-9]{1,3}", "topics": r"[^|]{0,200}\|.{0,200}"}

DEVICE_SQL = """
SELECT d.id, d.external_id, d.name_en, d.name_ar, d.site_id, d.asset_id, d.gateway_device_id, d.install,
       d.expected_interval_s, d.last_seen_at, d.profile_version, d.control_enabled, d.in_site_total, d.retired_at, d.retire_reason,
       coalesce(d.last_seen_at > now() - make_interval(secs => 3 * d.expected_interval_s), false) AS online,
       m.key AS model_key, m.name_en AS model_en, m.name_ar AS model_ar, m.family_key, m.status AS model_status,
       p.protocol, p.definition->'headline' AS headline,
       s.name_en AS site_en, s.name_ar AS site_ar, s.timezone,
       a.name_en AS asset_en, a.name_ar AS asset_ar, a.asset_type,
       coalesce((SELECT jsonb_agg(jsonb_build_object('metric', l.metric, 'channel', l.channel, 'value', l.value,
                    'unit', l.unit, 'quality', l.quality, 'observed_at', l.observed_at)
                    ORDER BY l.channel, l.metric)
                 FROM latest_device_state l WHERE l.device_id = d.id), '[]') AS latest,
       to_jsonb(k) - 'device_id' AS link,
       coalesce((SELECT jsonb_agg(jsonb_build_object('external_id', r.old_external_id, 'until', r.replaced_at,
                    'reason', r.reason) ORDER BY r.replaced_at)
                 FROM device_replacements r WHERE r.device_id = d.id), '[]') AS earlier_units,
       to_jsonb(mb) - 'device_id' - 'tenant_id' || jsonb_build_object('connection', mc.name, 'transport', mc.transport) AS wire,
       coalesce((p.definition->>'collector')::boolean, false) AS collects,
       coalesce((p.definition->>'carries')::boolean, false) AS carries,
       coalesce((p.definition->>'receives')::boolean, false) AS receives,
       ch.topic, p.definition->>'decoder' = 'topics' AND ch.topic IS NULL AS connects,
       p.definition->>'decoder' AS decoder
FROM devices d
JOIN device_models m ON m.key = d.model_key
JOIN device_families f ON f.key = m.family_key
JOIN device_profiles p ON p.model_key = d.model_key AND p.version = d.profile_version
JOIN sites s ON s.id = d.site_id
LEFT JOIN assets a ON a.id = d.asset_id
LEFT JOIN lorawan_links k ON k.device_id = d.id
LEFT JOIN wired_devices mb ON mb.device_id = d.id
LEFT JOIN site_connections mc ON mc.id = mb.connection_id
LEFT JOIN mqtt_children ch ON ch.device_id = d.id
WHERE d.tenant_id = %(tenant)s"""


class AssetIn(BaseModel):
    site_id: UUID
    parent_id: UUID | None = None
    asset_type: str = Field(min_length=1, max_length=50)
    name_en: str = Field(min_length=1, max_length=200)
    name_ar: str = Field(min_length=1, max_length=200)


class Wiring(BaseModel):
    """Where a site collector finds the device: a Modbus unit number or a BACnet device number."""

    connection_id: UUID
    address: int = Field(ge=0, le=4194302)


class DeviceIn(BaseModel):
    site_id: UUID
    asset_id: UUID | None = None
    gateway_device_id: UUID | None = None
    model_key: str
    external_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,64}$")
    name_en: str = Field(min_length=1, max_length=200)
    name_ar: str = Field(min_length=1, max_length=200)
    install: dict[str, float] = {}
    expected_interval_s: int = Field(ge=1, le=7 * 86400)
    join_eui: str = Field("0" * 16, pattern=r"^[0-9A-Fa-f]{16}$")
    app_key: str | None = Field(None, pattern=r"^[0-9A-Fa-f]{32}$")
    wire: Wiring | None = None
    topic: str | None = Field(None, max_length=200)


class JoinKey(BaseModel):
    join_eui: str = Field("0" * 16, pattern=r"^[0-9A-Fa-f]{16}$")
    app_key: str = Field(pattern=r"^[0-9A-Fa-f]{32}$")


class DevicePatch(BaseModel):
    asset_id: UUID | None = None
    gateway_device_id: UUID | None = None
    name_en: str | None = Field(None, min_length=1, max_length=200)
    name_ar: str | None = Field(None, min_length=1, max_length=200)
    install: dict[str, float] | None = None
    expected_interval_s: int | None = Field(None, ge=1, le=7 * 86400)
    wire: Wiring | None = None
    topic: str | None = Field(None, max_length=200)


class Replacement(BaseModel):
    external_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,64}$")
    join_eui: str = Field("0" * 16, pattern=r"^[0-9A-Fa-f]{16}$")
    app_key: str | None = Field(None, pattern=r"^[0-9A-Fa-f]{32}$")
    reason: str = Field(min_length=3, max_length=500)


class Point(BaseModel):
    """One value of a controller, converter or MQTT device, and what it measures here. value = raw * scale + offset"""

    ref: str = Field(min_length=1, max_length=300, pattern=r"^[^\x00-\x1f\x7f]+$")
    label: str = Field("", max_length=80)
    metric: str
    channel: str = Field("", max_length=40)
    scale: float = Field(1, allow_inf_nan=False)
    offset: float = Field(0, allow_inf_nan=False)
    asset_id: UUID | None = None


class Points(BaseModel):
    points: list[Point] = Field(max_length=500)


def owned(db, table: str, row_id: Any, tenant_id: str, lock: bool = False, past: bool = False) -> dict:
    """Fetches a row only if this tenant owns it. Another tenant's id looks exactly like a missing one.

    A device out of service can be looked at (`past`), but nothing can be done with it any more.
    """
    assert table in {"sites", "assets", "devices", "alarms", "work_orders", "rules", "site_connections", "device_checks", "silences",
                     "programmes", "maintenance_plans", "report_schedules", "early_findings"}
    row = db.execute(f"SELECT * FROM {table} WHERE id = %s AND tenant_id = %s{' FOR UPDATE' * lock}",
                     [row_id, tenant_id]).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    if row.get("retired_at") and not past:
        raise HTTPException(409, "This device is out of service")
    return row


def _check_asset(db, asset_id, site_id, tenant_id) -> None:
    if asset_id and owned(db, "assets", asset_id, tenant_id)["site_id"] != site_id:
        raise HTTPException(422, "The asset belongs to a different site")


@router.get("/metrics")
def metrics(session: Current):
    return metric_dictionary()


@router.get("/device-families")
def families(session: Current, db: Db):
    return db.execute("SELECT * FROM device_families ORDER BY position").fetchall()


@router.get("/device-models")
def models(session: Current, db: Db):
    rows = db.execute("""SELECT m.*, p.version AS profile_version, p.protocol, p.definition->>'derived' AS derived,
                                p.definition->>'decoder' IN ('bytes','slots') AS needs_join_key,
                                p.definition->>'decoder' = 'topics' AND NOT p.definition ? 'login' AS free_format,
                                coalesce((p.definition->>'carries')::boolean, false) AS carries
                         FROM device_models m JOIN device_families f ON f.key = m.family_key
                         LEFT JOIN LATERAL (SELECT * FROM device_profiles WHERE model_key = m.key
                                            ORDER BY version DESC LIMIT 1) p ON true
                         ORDER BY f.position, m.position""").fetchall()
    for row in rows:
        row["install_fields"] = INSTALL_FIELDS.get(row.pop("derived"), {"required": [], "optional": []})
    return rows


@router.get("/device-models/{key}")
def model(key: str, session: Current, db: Db):
    """What the model measures, how it is installed, and what is missing before it can be called supported."""
    row = next((m for m in models(session, db) if m["key"] == key), None)
    if not row:
        raise HTTPException(404, "Not found")
    known, profile = support.entry(key), support.newest(key)
    if profile:
        row |= {"measures": sorted(capabilities(profile)), "mapped": "points" in profile and not profile["points"],
                "commands": [command_summary(c) for c in profile.get("commands", [])],
                "guide": support.guide(key, row["family_key"])}
    if known:
        row |= {"page": support.page(key), "checks": support.checks(key), "questions": known.get("questions", []),
                "missing": [support.documents()[d] for d in support.missing(key)]}
    return row


@router.get("/sites")
def sites(session: Current, db: Db):
    return db.execute("SELECT id, name_en, name_ar, timezone FROM sites WHERE tenant_id = %s ORDER BY name_en",
                      [session.tenant_id]).fetchall()


@router.get("/assets")
def assets(session: Current, db: Db):
    return db.execute("SELECT * FROM assets WHERE tenant_id = %s ORDER BY name_en", [session.tenant_id]).fetchall()


@router.post("/assets", status_code=201)
def create_asset(body: AssetIn, session: Manager, db: Db):
    owned(db, "sites", body.site_id, session.tenant_id)
    _check_asset(db, body.parent_id, body.site_id, session.tenant_id)
    row = db.execute("""INSERT INTO assets (tenant_id, site_id, parent_id, asset_type, name_en, name_ar)
                        VALUES (%s,%s,%s,%s,%s,%s) RETURNING *""",
                     [session.tenant_id, body.site_id, body.parent_id, body.asset_type, body.name_en,
                      body.name_ar]).fetchone()
    audit(db, session.tenant_id, session.user_id, "asset.create", row["id"])
    return row


@router.get("/devices")
def devices(session: Current, db: Db, retired: bool = False):
    """Those in service, or with `retired` those that were taken out of it."""
    rows = db.execute(f"{DEVICE_SQL} AND d.retired_at IS {'NOT ' * retired}NULL ORDER BY f.position, d.name_en",
                      {"tenant": session.tenant_id}).fetchall()
    return _with_capabilities(db, rows)


@router.get("/devices/{device_id}")
def device(device_id: UUID, session: Current, db: Db):
    row = db.execute(DEVICE_SQL + " AND d.id = %(id)s", {"tenant": session.tenant_id, "id": device_id}).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return _with_capabilities(db, [row])[0]


def command_summary(command: dict) -> dict:
    return {key: command.get(key) for key in ("kind", "metric", "channels", "options", "min", "max", "step")}


def _with_capabilities(db, rows: list[dict]) -> list[dict]:
    """Adds each device's mapped points and the metrics it can report."""
    points: dict = {}
    for p in db.execute("""SELECT device_id, ref, label, metric, channel, scale, "offset", asset_id FROM device_points
                           WHERE device_id = ANY(%s) ORDER BY ref""", [[r["id"] for r in rows]]).fetchall():
        points.setdefault(p.pop("device_id"), []).append(p)
    for row in rows:
        row["points"] = points.get(row["id"], [])
        profile = profiles()[(row["model_key"], row["profile_version"])]
        row["capabilities"] = sorted(capabilities(profile, row["points"]))
        row["commands"] = [command_summary(c) for c in profile.get("commands", [])]
        row["joins"] = uses_join(profile)
        row["mappable"] = "points" in profile
        # A module's usual measurements may not be the ones mapped at this installation.
        row["headline"] = [h for h in row["headline"] or [] if h in row["capabilities"]] or list(dict.fromkeys(p["metric"] for p in row["points"]))[:2]
    return rows


def _check_gateway(db, gateway_id, tenant_id: str, definition: dict) -> None:
    if gateway_id:
        gateway = owned(db, "devices", gateway_id, tenant_id)
        if definition["decoder"] == "topics":
            if definition.get("login"):
                raise HTTPException(422, "This device connects to the platform itself")
            if not profiles()[(gateway["model_key"], gateway["profile_version"])].get("carries"):
                raise HTTPException(422, "Choose a gateway or converter that passes on MQTT messages")
            return
        family = db.execute("SELECT family_key FROM device_models WHERE key = %s", [gateway["model_key"]]).fetchone()
        if family["family_key"] != "gateway":
            raise HTTPException(422, "Choose a gateway")


def _wired_gateway(db, wire: dict | None, protocol: str, tenant_id: str) -> UUID:
    """A Modbus or BACnet device is reached through one of a gateway's connections, which decides the gateway."""
    if not wire:
        raise HTTPException(422, "This device needs a connection and its number there")
    connection = owned(db, "site_connections", wire["connection_id"], tenant_id)
    if (connection["transport"] == "bacnet_ip") != (protocol == "bacnet"):
        raise HTTPException(422, "This connection is for another protocol")
    if protocol == "modbus" and not 1 <= wire["address"] <= (255 if connection["transport"] == "tcp" else 247):
        raise HTTPException(422, "Unit numbers go from 1 to 247, and to 255 with Modbus TCP")
    if connection["own_instance"] == wire["address"]:
        raise HTTPException(422, "This is the collector's own device number")
    return connection["gateway_device_id"]


def _check_topic(gateway_id, topic: str | None, definition: dict) -> None:
    """Behind a gateway, a device is known by where its topics begin. One with its own login needs no topic."""
    if definition["decoder"] != "topics" or not gateway_id:
        if topic:
            raise HTTPException(422, "Only a device behind an MQTT gateway or converter has a topic")
    elif not topic or not re.fullmatch(r"[^+#|/\x00-\x1f\x7f][^+#|\x00-\x1f\x7f]*", topic) or topic.endswith("/"):
        raise HTTPException(422, "Enter the topic without + # | and without / at either end")


def _check_install(definition: dict, install: dict) -> None:
    if problem := install_error(definition, install):
        raise HTTPException(422, problem)


@router.post("/devices", status_code=201)
def create_device(body: DeviceIn, session: Manager, db: Db):
    owned(db, "sites", body.site_id, session.tenant_id)
    _check_asset(db, body.asset_id, body.site_id, session.tenant_id)
    profile = db.execute("SELECT version, definition FROM device_profiles WHERE model_key = %s "
                         "ORDER BY version DESC LIMIT 1", [body.model_key]).fetchone()
    if not profile:
        raise HTTPException(422, "This model has no profile yet, so its data cannot be read")
    definition = profile["definition"]
    values = body.model_dump()
    if definition["protocol"] in WIRED:
        values["gateway_device_id"] = _wired_gateway(db, values["wire"], definition["protocol"], session.tenant_id)
    elif body.wire:
        raise HTTPException(422, "This device is not read by a site collector")
    _check_gateway(db, values["gateway_device_id"], session.tenant_id, definition)
    _check_topic(values["gateway_device_id"], body.topic, definition)
    _check_install(definition, body.install)
    values["external_id"] = _identifier(body, definition)
    try:
        with db.transaction():
            row = insert_device(db, session.tenant_id, values, profile)
    except UniqueViolation as exc:
        raise _taken(exc) from exc
    audit(db, session.tenant_id, session.user_id, "device.create", row["id"], {"external_id": values["external_id"]})
    if definition["protocol"] == "lorawan":
        with _network_errors():
            register(session.tenant_id, values, definition)
    return device(row["id"], session, db)


def _identifier(body: DeviceIn | Replacement, definition: dict) -> str:
    if definition["protocol"] != "lorawan":
        return body.external_id
    if not re.fullmatch(r"[0-9a-fA-F]{16}", body.external_id):
        raise HTTPException(422, "A LoRaWAN identifier has 16 characters, 0 to 9 and A to F")
    if uses_join(definition) and not body.app_key:
        raise HTTPException(422, "A LoRaWAN device needs its AppKey")
    return body.external_id.lower()


def _taken(exc: UniqueViolation) -> HTTPException:
    if exc.diag.table_name == "wired_devices":
        return HTTPException(409, "Another device already uses this number on this connection")
    if exc.diag.table_name == "mqtt_children":
        return HTTPException(409, "Another device already uses this topic")
    return HTTPException(409, "This device identifier is already registered")


@contextmanager
def _network_errors():
    """The request is rolled back, so the platform never lists a device the network server does not know."""
    try:
        yield
    except NetworkUnavailable as exc:
        log.error("network server: %s", exc)
        raise HTTPException(503, "The LoRaWAN network server cannot be reached") from exc


def register(tenant_id, d: dict, definition: dict) -> None:
    if uses_join(definition):
        network().ensure_device(str(tenant_id), definition, d["external_id"], d["join_eui"].lower(),
                                d["app_key"].lower(), d["name_en"])
    else:
        network().ensure_gateway(str(tenant_id), d["external_id"], d["name_en"], d["expected_interval_s"])


@router.put("/devices/{device_id}/join-key", status_code=204)
def set_join_key(device_id: UUID, body: JoinKey, session: Manager, db: Db):
    """Corrects a mistyped key. The key goes to the network server and is never stored or shown here."""
    row = owned(db, "devices", device_id, session.tenant_id)
    definition = profiles()[(row["model_key"], row["profile_version"])]
    if not uses_join(definition):
        raise HTTPException(422, "This device does not use a join key")
    with _network_errors():
        register(session.tenant_id, {**row, **body.model_dump()}, definition)
    audit(db, session.tenant_id, session.user_id, "device.join_key", device_id)


@router.post("/devices/{device_id}/replace")
def replace_device(device_id: UUID, body: Replacement, session: Manager, db: Db):
    """A new unit takes the place of a broken one. The history, the asset, the points and the rules stay with the place.

    When it was last heard stays too, so the new unit counts as silent until it really reports.
    """
    old = owned(db, "devices", device_id, session.tenant_id, lock=True)
    before = profiles()[(old["model_key"], old["profile_version"])]
    if before.get("collector"):
        raise HTTPException(422, "Make a new connection file for the new computer instead")
    # A new unit is taken to have the newest layout, unless that is read in another way altogether.
    newest = support.newest(old["model_key"])
    after = newest if (newest["protocol"], newest["decoder"]) == (before["protocol"], before["decoder"]) else before
    identifier = _identifier(body, after)
    if identifier == old["external_id"]:
        raise HTTPException(422, "This is the identifier of the unit that is there now")
    try:
        with db.transaction():
            db.execute("""UPDATE devices SET external_id = %s, profile_version = %s, control_enabled = false WHERE id = %s""",
                       [identifier, after["version"], device_id])
    except UniqueViolation as exc:
        raise _taken(exc) from exc
    db.execute("""INSERT INTO device_replacements (tenant_id, device_id, old_external_id, new_external_id, reason, replaced_by)
                  VALUES (%s,%s,%s,%s,%s,%s)""",
               [session.tenant_id, device_id, old["external_id"], identifier, body.reason.strip(), session.user_id])
    db.execute("DELETE FROM lorawan_links WHERE device_id = %s", [device_id])
    db.execute("UPDATE mqtt_logins SET revoked_at = now() WHERE device_id = %s AND revoked_at IS NULL", [device_id])
    end_commands(db, device_id)
    if "points" not in after:
        gone = [r["metric"] for r in db.execute("DELETE FROM latest_device_state WHERE device_id = %s AND NOT metric = ANY(%s) "
                                                "RETURNING metric", [device_id, list(capabilities(after))]).fetchall()]
        for rule in db.execute("SELECT id FROM rules WHERE tenant_id = %s AND metric = ANY(%s)",
                               [session.tenant_id, gone]).fetchall():
            reset_rule(db, session.tenant_id, rule["id"], device_id)
    audit(db, session.tenant_id, session.user_id, "device.replace", device_id,
          {"old": old["external_id"], "new": identifier, "profile_version": after["version"]})
    if after["protocol"] == "lorawan":
        with _network_errors():
            register(session.tenant_id, {**old, **body.model_dump(), "external_id": identifier}, after)
            network().remove(old["external_id"], not uses_join(before))
    return device(device_id, session, db)


class Retirement(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


@router.post("/devices/{device_id}/retire")
def retire_device(device_id: UUID, body: Retirement, session: Manager, db: Db):
    """Takes a device out of service for good. Its history stays; its identifier can be registered again as a new device."""
    row = owned(db, "devices", device_id, session.tenant_id, lock=True)
    definition = profiles()[(row["model_key"], row["profile_version"])]
    behind = db.execute("SELECT count(*) AS n FROM devices WHERE gateway_device_id = %s AND retired_at IS NULL", [device_id]).fetchone()["n"]
    if behind:
        raise HTTPException(409, "Other devices still connect through this one")
    now = {"id": device_id}
    db.execute("""UPDATE devices SET retired_at = now(), retired_by = %s, retire_reason = %s, control_enabled = false WHERE id = %s""",
               [session.user_id, body.reason.strip(), device_id])
    end_commands(db, device_id)
    db.execute("UPDATE mqtt_logins SET revoked_at = now() WHERE device_id = %(id)s AND revoked_at IS NULL", now)
    db.execute("UPDATE collector_access SET revoked_at = now() WHERE gateway_device_id = %(id)s AND revoked_at IS NULL", now)
    # Its place on the line, on the network and in the plans is free for another device.
    for table, where in (("wired_devices", "device_id = %(id)s"), ("mqtt_children", "device_id = %(id)s"), ("mqtt_topics", "device_id = %(id)s"),
                         ("lorawan_links", "device_id = %(id)s"), ("shared_readings", "source_id = %(id)s OR target_id = %(id)s"),
                         ("programme_targets", "device_id = %(id)s")):
        db.execute(f"DELETE FROM {table} WHERE {where}", now)
    # Rules and plans for this device alone, and rules that look at it as a second condition, can never be right again.
    for rule in db.execute("""UPDATE rules SET enabled = false WHERE device_id = %(id)s
                                OR id IN (SELECT rule_id FROM rule_conditions WHERE device_id = %(id)s) RETURNING id""", now).fetchall():
        reset_rule(db, session.tenant_id, rule["id"])
    db.execute("UPDATE maintenance_plans SET enabled = false WHERE device_id = %(id)s", now)
    for rule in db.execute("""SELECT rule_id AS id FROM alarms WHERE device_id = %(id)s AND status <> 'cleared'
                              UNION SELECT rule_id FROM rule_states WHERE device_id = %(id)s""", now).fetchall():
        reset_rule(db, session.tenant_id, rule["id"], device_id)
    db.execute("UPDATE silences SET until = now(), ended_by = %s WHERE device_id = %s AND until > now()",
               [session.user_id, device_id])
    audit(db, session.tenant_id, session.user_id, "device.retire", device_id, {"external_id": row["external_id"], "reason": body.reason.strip()})
    if definition["protocol"] == "lorawan":
        with _network_errors():
            network().remove(row["external_id"], not uses_join(definition))
    return device(device_id, session, db)


def end_commands(db, device_id) -> None:
    db.execute("""UPDATE device_commands SET status = CASE status WHEN 'pending' THEN 'expired' ELSE 'failed' END,
                    error = CASE status WHEN 'sent' THEN 'no_answer' END, finished_at = now()
                  WHERE device_id = %s AND status IN ('pending','sent')""", [device_id])


def insert_device(db, tenant_id, d: dict, profile: dict) -> dict:
    row = db.execute(
        """INSERT INTO devices (tenant_id, site_id, asset_id, gateway_device_id, external_id, model_key,
             profile_version, name_en, name_ar, install, expected_interval_s)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        [tenant_id, d["site_id"], d["asset_id"], d["gateway_device_id"], d["external_id"], d["model_key"],
         profile["version"], d["name_en"], d["name_ar"], Jsonb(d["install"]), d["expected_interval_s"]]).fetchone()
    insert_points(db, tenant_id, row["id"], profile["definition"].get("points", []))
    if d.get("wire"):
        db.execute("INSERT INTO wired_devices (device_id, tenant_id, connection_id, address) VALUES (%s,%s,%s,%s)",
                   [row["id"], tenant_id, d["wire"]["connection_id"], d["wire"]["address"]])
    if d.get("topic"):
        _place_behind(db, tenant_id, row["id"], d["gateway_device_id"], d["topic"])
    return row


def _place_behind(db, tenant_id, device_id, parent_id, topic: str) -> None:
    db.execute("""INSERT INTO mqtt_children (device_id, tenant_id, parent_id, topic) VALUES (%s,%s,%s,%s)
                  ON CONFLICT (device_id) DO UPDATE SET parent_id = excluded.parent_id, topic = excluded.topic""",
               [device_id, tenant_id, parent_id, topic])


def insert_points(db, tenant_id, device_id, points: list[dict]) -> None:
    for p in points:
        db.execute("""INSERT INTO device_points (tenant_id, device_id, ref, label, metric, channel, scale, "offset", asset_id)
                      VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                   [tenant_id, device_id, p["ref"], p.get("label", ""), p["metric"], p.get("channel", ""),
                    p.get("scale", 1), p.get("offset", 0), p.get("asset_id")])


@router.put("/devices/{device_id}/points")
def set_points(device_id: UUID, body: Points, session: Manager, db: Db):
    """Replaces the list of points. Readings stored before keep the meaning they had."""
    row = owned(db, "devices", device_id, session.tenant_id, lock=True)
    definition = profiles()[(row["model_key"], row["profile_version"])]
    if "points" not in definition:
        raise HTTPException(422, "This model has a fixed list of measurements")
    points = [p.model_dump() for p in body.points]
    if any(p["metric"] not in metric_dictionary() for p in points):
        raise HTTPException(422, "Choose a measurement from the list")
    if not all(re.fullmatch(REFS[definition["decoder"]], p["ref"]) for p in points):
        raise HTTPException(422, "Choose the points from the list")
    if any(p["scale"] == 0 for p in points):
        raise HTTPException(422, "The factor cannot be zero")
    if len({p["ref"] for p in points}) < len(points):
        raise HTTPException(422, "A point is in the list twice")
    if len({(p["metric"], p["channel"]) for p in points}) < len(points):
        raise HTTPException(422, "Two points measure the same thing. Give each its own part name")
    for asset_id in {p["asset_id"] for p in points}:
        _check_asset(db, asset_id, row["site_id"], session.tenant_id)
    before = db.execute("SELECT metric, channel, scale, \"offset\", asset_id, ref FROM device_points WHERE device_id = %s",
                        [device_id]).fetchall()
    fields = ("metric", "channel", "scale", "offset", "asset_id", "ref")
    changed = {tuple(p[f] for f in fields) for p in before} ^ {tuple(p[f] for f in fields) for p in points}
    for rule in db.execute("SELECT id FROM rules WHERE tenant_id = %s AND metric = ANY(%s)",
                           [session.tenant_id, list({c[0] for c in changed})]).fetchall():
        reset_rule(db, session.tenant_id, rule["id"], device_id)
    db.execute("DELETE FROM device_points WHERE device_id = %s", [device_id])
    insert_points(db, session.tenant_id, device_id, points)
    # The last value of something no longer read, or read from elsewhere now, is not a current reading.
    for metric, channel in {c[:2] for c in changed}:
        db.execute("DELETE FROM latest_device_state WHERE device_id = %s AND metric = %s AND channel = %s",
                   [device_id, metric, channel])
    audit(db, session.tenant_id, session.user_id, "device.points", device_id, {"points": len(points)})
    return device(device_id, session, db)


@router.patch("/devices/{device_id}")
def update_device(device_id: UUID, body: DevicePatch, session: Manager, db: Db):
    existing = owned(db, "devices", device_id, session.tenant_id)
    changes = body.model_dump(exclude_unset=True)
    if any(value is None for key, value in changes.items() if key not in ("asset_id", "gateway_device_id", "topic")):
        raise HTTPException(422, "This cannot be left empty")
    _check_asset(db, changes.get("asset_id"), existing["site_id"], session.tenant_id)
    definition = profiles()[(existing["model_key"], existing["profile_version"])]
    if definition["protocol"] in WIRED:
        changes.pop("gateway_device_id", None)
    if "wire" in changes:
        if definition["protocol"] not in WIRED:
            raise HTTPException(422, "This device is not read by a site collector")
        changes["gateway_device_id"] = _wired_gateway(db, changes["wire"], definition["protocol"], session.tenant_id)
        try:
            with db.transaction():
                db.execute("UPDATE wired_devices SET connection_id = %s, address = %s WHERE device_id = %s",
                           [changes["wire"]["connection_id"], changes["wire"]["address"], device_id])
        except UniqueViolation as exc:
            raise _taken(exc) from exc
    new = {**existing, **changes}
    if "gateway_device_id" in changes:
        if changes["gateway_device_id"] == device_id:
            raise HTTPException(422, "A device cannot be its own gateway")
        _check_gateway(db, changes["gateway_device_id"], session.tenant_id, definition)
    if definition["decoder"] == "topics" and ("gateway_device_id" in changes or "topic" in changes):
        _check_topic(new["gateway_device_id"], changes.get("topic"), definition)
        if changes.get("topic"):
            try:
                with db.transaction():
                    _place_behind(db, session.tenant_id, device_id, new["gateway_device_id"], changes["topic"])
            except UniqueViolation as exc:
                raise _taken(exc) from exc
            # It no longer speaks for itself.
            db.execute("UPDATE mqtt_logins SET revoked_at = now() WHERE device_id = %s AND revoked_at IS NULL", [device_id])
        else:
            db.execute("DELETE FROM mqtt_children WHERE device_id = %s", [device_id])
    if "install" in changes:
        _check_install(definition, changes["install"])
    if new["asset_id"] != existing["asset_id"]:
        # Rules on the old asset no longer cover this device.
        for rule in db.execute("SELECT id FROM rules WHERE asset_id = %s AND device_id IS NULL",
                               [existing["asset_id"]]).fetchall():
            reset_rule(db, session.tenant_id, rule["id"], device_id)
    db.execute("""UPDATE devices SET asset_id=%s, gateway_device_id=%s, name_en=%s, name_ar=%s, install=%s,
                    expected_interval_s=%s WHERE id=%s""",
               [new["asset_id"], new["gateway_device_id"], new["name_en"], new["name_ar"], Jsonb(new["install"]), new["expected_interval_s"],
                device_id])
    audit(db, session.tenant_id, session.user_id, "device.update", device_id, {"fields": sorted(changes)})
    return device(device_id, session, db)


def _delete_unused(db, session, table: str, row_id) -> None:
    owned(db, table, row_id, session.tenant_id)
    try:
        with db.transaction():
            db.execute(f"DELETE FROM {table} WHERE id = %s", [row_id])
    except ForeignKeyViolation as exc:
        raise HTTPException(409, "This is in use or has history, so it cannot be deleted") from exc
    audit(db, session.tenant_id, session.user_id, f"{table}.delete", row_id)


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: UUID, session: Manager, db: Db):
    """Only for a device registered by mistake. One that has sent data keeps its history."""
    row = owned(db, "devices", device_id, session.tenant_id)
    definition = profiles()[(row["model_key"], row["profile_version"])]
    _delete_unused(db, session, "devices", device_id)
    if definition["protocol"] == "lorawan":
        with _network_errors():
            network().remove(row["external_id"], not uses_join(definition))


@router.delete("/assets/{asset_id}", status_code=204)
def delete_asset(asset_id: UUID, session: Manager, db: Db):
    _delete_unused(db, session, "assets", asset_id)


@router.get("/devices/{device_id}/raw-events")
def raw_events(device_id: UUID, session: Technician, db: Db, limit: int = 20):
    owned(db, "devices", device_id, session.tenant_id, past=True)
    return db.execute(
        """SELECT id, event_id, topic, payload, adapter_version, observed_at, received_at, status, error,
             duplicate_count FROM raw_events WHERE device_id = %s ORDER BY received_at DESC, id DESC LIMIT %s""",
        [device_id, min(max(limit, 1), 100)]).fetchall()
