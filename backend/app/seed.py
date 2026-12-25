"""Loads the device catalogue, and the demo customers when DEMO_PASSWORD is set. Safe to run repeatedly."""

import time
from datetime import UTC, datetime

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from adapters import support
from adapters.registry import profiles
from app.auth import hasher
from app.catalogue import FAMILIES, OTHER
from app.collectors import ConnectionIn, insert_connection, open_access
from app.config import settings
from app.devices import insert_device, insert_points
from app.external import new_login
from app.ingest import ingest
from simulator.encode import as_bytes, message, mqtt_messages, profile_of
from simulator.fleet import CONNECTIONS, FARM_GATEWAY, FLEET, GATEWAY, OTHER_FLEET, SHARED
from simulator.physics import play

ASSETS = {
    "roof": ("building", "Roof", "السطح"), "plant": ("plant_room", "Plant room", "غرفة المعدات"),
    "panel": ("panel", "Main electrical panel", "اللوحة الكهربائية الرئيسية"),
    "tank": ("tank", "Domestic water tank", "خزان المياه"),
    "chiller": ("chiller", "Chiller 1", "المبرد 1"), "ahu": ("ahu", "Air handling unit 1", "وحدة مناولة الهواء 1"),
    "meeting": ("room", "Meeting room", "غرفة الاجتماعات"), "pole": ("streetlight", "Car park pole 1", "عمود المواقف 1"),
    "kiosk": ("shop", "Coffee kiosk", "كشك القهوة"), "garden": ("garden", "Garden", "الحديقة"),
    "server": ("room", "Server room", "غرفة الخوادم"), "lobby": ("room", "Lobby", "الردهة"),
    "office": ("room", "Open office", "المكتب المفتوح"), "gate": ("streetlight", "Main gate pole", "عمود البوابة الرئيسية"),
    "truck": ("vehicle", "Collection truck 1", "شاحنة الجمع 1"),
    "bin": ("bin", "Loading bay bin", "حاوية منطقة التحميل"),
}
TANK_STEPS = [{"en": "Check the inlet valve", "ar": "افحص صمام الدخول"},
              {"en": "Compare the level with the tank's own gauge", "ar": "قارن المستوى بمؤشر الخزان نفسه"}]
USERS = [("admin", "Demo admin"), ("operator", "Demo operator"), ("technician", "Demo technician"),
         ("viewer", "Demo viewer")]


def catalogue(db) -> None:
    for f_pos, (family, en, ar, models) in enumerate([*FAMILIES, OTHER]):
        db.execute("""INSERT INTO device_families VALUES (%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE
                      SET position=excluded.position, name_en=excluded.name_en, name_ar=excluded.name_ar""",
                   [family, f_pos, en, ar])
        for m_pos, (key, m_en, m_ar) in enumerate(models):
            db.execute(
                """INSERT INTO device_models (key, family_key, position, name_en, name_ar, listed_protocols, status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE
                   SET family_key=excluded.family_key, position=excluded.position, name_en=excluded.name_en,
                     name_ar=excluded.name_ar, listed_protocols=excluded.listed_protocols, status=excluded.status""",
                [key, family, m_pos, m_en, m_ar, support.entry(key).get("interfaces", ["MQTT"]), support.status(key)])
    for (model, version), definition in profiles().items():
        stored = db.execute("SELECT definition FROM device_profiles WHERE model_key=%s AND version=%s",
                            [model, version]).fetchone()
        if not stored:
            db.execute("INSERT INTO device_profiles VALUES (%s,%s,%s,%s)",
                       [model, version, definition["protocol"], Jsonb(definition)])
        elif stored["definition"] != definition:
            raise SystemExit(f"Profile {model} v{version} was edited after use. Add a new version file instead, "
                             "so past readings keep their meaning.")


def tenant(db, slug, en, ar, site_en, site_ar, fleet, users) -> bool:
    """False when this customer already exists; it is then left alone."""
    if db.execute("SELECT 1 FROM tenants WHERE slug = %s", [slug]).fetchone():
        return False
    tid = db.execute("INSERT INTO tenants (slug, name_en, name_ar) VALUES (%s,%s,%s) RETURNING id",
                     [slug, en, ar]).fetchone()["id"]
    sid = db.execute("INSERT INTO sites (tenant_id, name_en, name_ar) VALUES (%s,%s,%s) RETURNING id",
                     [tid, site_en, site_ar]).fetchone()["id"]
    assets, devices, lines = {}, {}, {}
    for d in fleet:
        if d["asset"] not in assets:
            kind, a_en, a_ar = ASSETS[d["asset"]]
            assets[d["asset"]] = db.execute(
                "INSERT INTO assets (tenant_id, site_id, asset_type, name_en, name_ar) VALUES (%s,%s,%s,%s,%s) "
                "RETURNING id", [tid, sid, kind, a_en, a_ar]).fetchone()["id"]
        definition = profile_of(d["model_key"])
        row = insert_device(db, tid, {**d, "site_id": sid, "asset_id": assets[d["asset"]], "expected_interval_s": 10,
                                      "gateway_device_id": devices.get(d["via"]),
                                      "wire": d.get("wire") and {"connection_id": lines[d["wire"][0]],
                                                                 "address": d["wire"][1]}},
                            {"version": definition["version"], "definition": definition})
        insert_points(db, tid, row["id"], d.get("points", []))
        devices[d["external_id"]] = row["id"]
        if definition["decoder"] == "topics" and not d["via"]:
            new_login(db, tid, row["id"])  # provision gives the simulator a login whose password it knows
        if definition.get("receives"):
            wanted = row["id"]
        if definition.get("collector"):
            open_access(db, tid, row["id"])
            lines = {c["name"]: insert_connection(db, tid, row["id"], ConnectionIn(**c))["id"] for c in CONNECTIONS}
        # Remote control starts off for every device a person adds. The simulated ones can harm nothing.
        db.execute("UPDATE devices SET control_enabled = %s WHERE id = %s", ["commands" in definition, row["id"]])
    for name, source, metric in SHARED if fleet is FLEET else ():
        db.execute("INSERT INTO shared_readings (tenant_id, target_id, source_id, metric, topic) VALUES (%s,%s,%s,%s,%s)",
                   [tid, wanted, devices[source], metric, name])
    # The plan's example waits five minutes; the demo waits one so the alarm is seen sooner.
    db.execute(
        """INSERT INTO rules (tenant_id, name_en, name_ar, kind, asset_id, metric, comparator, threshold,
             clear_threshold, duration_s, severity) VALUES
           (%s, 'Low tank level', 'انخفاض مستوى الخزان', 'threshold', %s, 'level_pct', 'lt', 20, 25, 60, 'critical')""",
        [tid, assets["tank"]])
    db.execute("""INSERT INTO rules (tenant_id, name_en, name_ar, kind, duration_s, severity)
                  VALUES (%s, 'Device not reporting', 'الجهاز لا يرسل بيانات', 'offline', 60, 'warning')""", [tid])
    for role, name in users:
        uid = db.execute("INSERT INTO users (email, name, password_hash) VALUES (%s,%s,%s) RETURNING id",
                         [f"{role}@{slug}.example", name, hasher.hash(settings().demo_password)]).fetchone()["id"]
        db.execute("INSERT INTO user_tenant_roles VALUES (%s,%s,%s)", [uid, tid, role])
        if role == "technician":
            db.execute("""UPDATE rules SET assignee_id = %s, photo_required = true, escalate_after_s = 300, checklist = %s
                          WHERE tenant_id = %s AND asset_id = %s""", [uid, Jsonb(TANK_STEPS), tid, assets["tank"]])
    return True


def history(db, fleet, gateway: str) -> None:
    """Past readings for the charts, through the normal ingestion path. Live data then comes over the broker."""
    if not settings().demo_history_hours:
        return
    access = db.execute("SELECT id FROM collector_access WHERE revoked_at IS NULL LIMIT 1").fetchone()["id"]
    logins = {r["external_id"]: r["username"] for r in db.execute(
        "SELECT d.external_id, l.username FROM mqtt_logins l JOIN devices d ON d.id = l.device_id WHERE l.revoked_at IS NULL")}
    now = int(time.time())
    for when in range(now - settings().demo_history_hours * 3600, now + 1, 300):
        for d in fleet:
            at, values = datetime.fromtimestamp(when, UTC), play(d, when, None)
            if username := logins.get(d["external_id"]) or logins.get(d["via"]):
                messages = [m for m in mqtt_messages(d, values, at, username) if not m[0].endswith("bridge/state")]
            else:
                messages = [message(d, values, at, gateway, str(access))]
            for topic, body in messages:
                ingest(db, topic, as_bytes(body))
    # Invented history is not a sign of life. Without this, a slow first start raises "not reporting" alarms.
    db.execute("UPDATE devices SET last_seen_at = NULL")


def seed(url: str) -> None:
    with psycopg.connect(url, row_factory=dict_row) as db:
        catalogue(db)
        if settings().demo_password:
            if tenant(db, "demo", "Demo Facilities", "مرافق تجريبية", "Riyadh office", "مكتب الرياض", FLEET, USERS):
                history(db, FLEET, GATEWAY)
            if tenant(db, "farm", "Second Customer", "عميل ثانٍ", "Al Kharj farm", "مزرعة الخرج", OTHER_FLEET,
                      USERS[:1]):
                history(db, OTHER_FLEET, FARM_GATEWAY)


if __name__ == "__main__":
    seed(settings().database_url)
