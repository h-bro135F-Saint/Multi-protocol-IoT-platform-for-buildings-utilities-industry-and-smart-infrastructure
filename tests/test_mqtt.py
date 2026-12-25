"""MQTT devices with logins of their own, equipment behind gateways and converters, and readings for a building system."""

import base64
import hashlib
import json
from datetime import UTC, datetime

import pytest
from app import external
from app.config import settings
from app.external import Sharer, write_logins
from app.ingest import ingest

from tests.samples import SAMPLES, TANK, direct, lorawan, tank

CONVERTER, ZIGBEE, PUMP, BMS, SLOTS = ("conv-riyadh-01", "rf-gw-riyadh-01", "pump-monitor-01", "conv-bms-01",
                                       "a84041000181c006")


@pytest.fixture
def api(client, login):
    def do(method, path, code=200, who="admin", tenant="demo", **body):
        r = client.request(method, f"/api/v1/{path}", headers=login(who, tenant), json=body or None)
        assert r.status_code == code, r.text
        return r.json() if r.content else None
    return do


@pytest.fixture
def ids(api):
    return {d["external_id"]: d["id"] for d in api("GET", "devices")}


@pytest.fixture
def live(db):
    """Changes the API can see are committed, and undone afterwards."""
    keep = ("devices", "mqtt_logins", "mqtt_children", "device_points", "shared_readings")
    before = {t: [r["r"] for r in db.execute(f"SELECT to_jsonb({t}) AS r FROM {t}")] for t in keep}
    db.commit()
    yield db
    db.rollback()
    db.execute("TRUNCATE mqtt_topics, device_checks, telemetry_readings, latest_device_state, raw_events, quarantined_messages")
    for t in ("shared_readings", "mqtt_children", "device_points", "mqtt_logins"):
        db.execute(f"DELETE FROM {t}")
    db.execute("DELETE FROM devices WHERE NOT id = ANY(%s::uuid[])", [[r["id"] for r in before["devices"]]])
    for t in keep[1:]:
        for r in before[t]:
            db.execute(f"INSERT INTO {t} SELECT * FROM jsonb_populate_record(NULL::{t}, %s)", [json.dumps(r)])
    db.commit()


def value(db, device, metric):
    row = db.execute("""SELECT l.value FROM latest_device_state l JOIN devices d ON d.id = l.device_id
                        WHERE d.external_id = %s AND metric = %s""", [device, metric]).fetchone()
    return row and row["value"]


def test_each_message_reaches_the_equipment_it_is_about(db, at):
    assert ingest(db, *direct(CONVERTER, "chiller-1/analog-input/7", {"value": 6.5}, at(0)), at(1)) == "accepted"
    assert ingest(db, *direct(CONVERTER, "health", {"queue": 1}, at(0)), at(1)) == "accepted"
    rows = db.execute("""SELECT d.external_id, p.external_id AS via FROM raw_events r JOIN devices d ON d.id = r.device_id
                         LEFT JOIN devices p ON p.id = d.gateway_device_id ORDER BY 1""").fetchall()
    assert [(r["external_id"], r["via"]) for r in rows] == [("chiller-riyadh-01", CONVERTER), (CONVERTER, None)]
    # A topic that only looks alike is not the chiller's, and nothing is stored for what nobody has given a meaning.
    assert ingest(db, *direct(CONVERTER, "chiller-10/analog-input/7", {"value": 1}, at(0)), at(1)) == "noted"
    assert ingest(db, *direct(CONVERTER, "chiller-1/analog-input/99", {"value": 1}, at(0)), at(1)) == "noted"


def test_one_login_cannot_report_for_the_equipment_of_another(db, at):
    assert ingest(db, *direct(PUMP, "chiller-1/analog-input/7", {"value": 99}, at(0)), at(1)) == "noted"
    assert value(db, "chiller-riyadh-01", "chilled_water_supply_temperature_c") is None


def test_the_converter_is_heard_even_when_its_equipment_is_silent(db, at):
    ingest(db, *direct(CONVERTER, "anything", {"x": 1}), at(5))
    seen = {r["external_id"]: r["last_seen_at"] for r in db.execute("SELECT external_id, last_seen_at FROM devices")}
    assert seen[CONVERTER] == at(5) and seen["chiller-riyadh-01"] is None


def test_kept_message_without_a_time_is_not_a_reading(db, at):
    topic, payload = direct(CONVERTER, "chiller-1/analog-input/7", {"value": 6.5})
    assert ingest(db, topic, payload, at(0), retained=True) == "noted"
    assert db.execute("SELECT last_seen_at FROM devices WHERE external_id = %s", [CONVERTER]).fetchone()["last_seen_at"] is None
    assert ingest(db, topic, payload, at(0)) == "accepted"
    assert ingest(db, topic, payload, at(10)) == "accepted"  # equal values at different times are two readings
    timed = direct(CONVERTER, "chiller-1/analog-input/7", {"value": 6.6}, at(20))
    assert ingest(db, *timed, at(20)) == "accepted"
    assert ingest(db, *timed, at(30), retained=True) == "duplicate"


@pytest.mark.parametrize("stamp,own", [
    (lambda t: t.timestamp(), True), (lambda t: t.timestamp() * 1000, True), (lambda t: t.isoformat(), True),
    (lambda t: t.isoformat().replace("+00:00", ""), False),  # no zone, so the hour is not known
    (lambda t: 1234, False), (lambda t: "soon", False), (lambda t: True, False), (lambda t: 1e300, False),
])
def test_time_of_a_reading(db, at, stamp, own):
    ingest(db, *direct(PUMP, "status", {"running": True, "ts": stamp(at(-60))}), at(0))
    assert db.execute("SELECT observed_at FROM raw_events").fetchone()["observed_at"] == (at(-60) if own else at(0))


@pytest.mark.parametrize("payload,expected", [
    (b"7.5", 7.5), (b'"7.5"', 7.5), (b" ON ", 1), (b"false", 0), (b"null", None), (b"nan", None), (b"NaN", None), (b"hello", None),
    (b"[" * 5000, None), (b"1e999", None), (b"", None),
])
def test_bare_values(db, at, payload, expected):
    device = db.execute("SELECT id, tenant_id FROM devices WHERE external_id = %s", [PUMP]).fetchone()
    db.execute("INSERT INTO device_points (tenant_id, device_id, ref, metric) VALUES (%s,%s,'bare|','temperature_c')",
               [device["tenant_id"], device["id"]])
    ingest(db, f"from-device/login-{PUMP}/bare", payload, at(0))
    assert value(db, PUMP, "temperature_c") == expected


def test_zigbee_gateway_health_and_directory(db, at):
    assert ingest(db, *direct(ZIGBEE, "bridge/state", {"state": "online"}), at(0)) == "accepted"
    assert value(db, ZIGBEE, "bridge_running") == 1
    ingest(db, *direct(ZIGBEE, "bridge/state", {"state": "offline"}), at(1))
    assert value(db, ZIGBEE, "bridge_running") == 0
    listed = [{"type": "Coordinator", "friendly_name": "Coordinator"},
              {"type": "EndDevice", "friendly_name": "store room/climate", "ieee_address": "0x1", "definition": None}]
    assert ingest(db, *direct(ZIGBEE, "bridge/devices", json.dumps(listed + [{"friendly_name": f"n{i}", "definition": {
        "description": "x" * 2000}} for i in range(200)]).encode()), at(2)) == "noted"
    # Its settings hold the network key, so they are not kept anywhere.
    assert ingest(db, *direct(ZIGBEE, "bridge/info", {"config": {"advanced": {"network_key": [1, 2]}}}), at(3)) == "noted"
    topics = {r["topic"]: r["payload"] for r in db.execute("SELECT topic, payload FROM mqtt_topics").fetchall()}
    assert set(topics) == {"bridge/state", "bridge/devices"}
    assert json.loads(topics["bridge/devices"])[0]["topic"] == "store room/climate"
    assert ingest(db, *direct(ZIGBEE, "bridge/devices", b"[1]"), at(4)) == "quarantined"


def test_topics_kept_for_mapping_are_limited(db, at, monkeypatch):
    monkeypatch.setattr(external, "MAX_TOPICS", 3)
    for i in range(6):
        ingest(db, *direct(PUMP, f"t{i}", {"v": i}), at(0))
    ingest(db, *direct(PUMP, "t0", {"v": 9}), at(1))
    rows = db.execute("SELECT topic, payload FROM mqtt_topics ORDER BY 1").fetchall()
    assert [r["topic"] for r in rows] == ["t0", "t1", "t2"] and json.loads(rows[0]["payload"]) == {"v": 9}


def test_login_is_shown_once_and_replacing_it_ends_the_old_one(live, api, ids, at, tmp_path, monkeypatch):
    monkeypatch.setattr(settings(), "logins_file", str(tmp_path / "passwords"))
    path = f"devices/{ids[PUMP]}/mqtt-login"
    for who, code in (("operator", 403), ("technician", 403), ("viewer", 403)):
        api("POST", path, code, who)
    api("POST", path, 404, tenant="farm")
    api("POST", f"devices/{ids['chiller-riyadh-01']}/mqtt-login", 422)
    api("POST", f"devices/{ids[TANK]}/mqtt-login", 422)
    made = api("POST", path, 201)
    state = api("GET", f"devices/{ids[PUMP]}/mqtt", who="viewer")
    assert state["login"]["username"] == made["username"] and made["password"] not in json.dumps(state)
    assert made["send_to"] == f"from-device/{made['username']}/"
    write_logins(live)
    [line] = [x for x in (tmp_path / "passwords").read_text().splitlines() if x.startswith(made["username"])]
    _, kind, rounds, salt, digest = line.split("$")
    assert kind == "7" and base64.b64decode(digest) == hashlib.pbkdf2_hmac(
        "sha512", made["password"].encode(), base64.b64decode(salt), int(rounds))
    assert f"login-{PUMP}:" not in (tmp_path / "passwords").read_text()
    assert ingest(live, *direct(PUMP, "status", {"running": True}), at(0)) == "quarantined"
    assert ingest(live, f"from-device/{made['username']}/status", b'{"running": true}', at(0)) == "accepted"


def test_add_equipment_behind_a_gateway_from_what_it_sent(live, api, ids, at):
    for name, body in (("store room/climate", {"temperature": 24.5, "humidity": 40, "battery": 88}),
                       ("plant-room-leak", {"water_leak": False})):
        ingest(live, *direct(ZIGBEE, name, body), at(0))
    ingest(live, *direct(ZIGBEE, "bridge/devices", json.dumps([{"friendly_name": "store room/climate", "ieee_address": "0xb2",
        "definition": {"vendor": "Aqara", "model": "W", "description": "Climate"}}]).encode()), at(0))
    live.commit()
    behind = {b["topic"]: b for b in api("GET", f"devices/{ids[ZIGBEE]}/mqtt")["behind"]}
    assert set(behind) == {"store room/climate", "plant-room-leak"}
    assert behind["plant-room-leak"]["device_id"] == ids["0x00158d0001a1b201"]
    assert behind["store room/climate"]["address"] == "0xb2" and behind["store room/climate"]["device_id"] is None

    site = api("GET", f"devices/{ids[ZIGBEE]}")["site_id"]
    new = dict(external_id="0xb2", model_key="mqtt_device", site_id=site, name_en="Store climate", name_ar="مناخ المخزن",
               gateway_device_id=ids[ZIGBEE], topic="store room/climate", expected_interval_s=60)
    api("POST", "devices", 422, **{**new, "topic": None})
    api("POST", "devices", 422, **{**new, "topic": "a/#"})
    api("POST", "devices", 422, **{**new, "gateway_device_id": None})
    api("POST", "devices", 422, **{**new, "gateway_device_id": ids["0016c001ff10a001"]})
    api("POST", "devices", 422, **{**new, "model_key": "gateway_rf"})
    api("POST", "devices", 409, **{**new, "topic": "plant-room-leak"})
    made = api("POST", "devices", 201, **new)["id"]
    found = {p["ref"]: p for p in api("GET", f"devices/{made}/found-points")["points"]}
    assert set(found) == {"|temperature", "|humidity", "|battery"}
    assert (found["|temperature"]["suggest"], found["|temperature"]["value"]) == ("temperature_c", 24.5)
    api("PUT", f"devices/{made}/points", points=[{"ref": "|temperature", "metric": "temperature_c"}])
    api("PUT", f"devices/{made}/points", 422, points=[{"ref": "temperature", "metric": "temperature_c"}])
    assert ingest(live, *direct(ZIGBEE, "store room/climate", {"temperature": 25}, at(5)), at(5)) == "accepted"
    live.commit()
    shown = api("GET", f"devices/{made}")
    assert shown["topic"] == "store room/climate" and shown["connects"] is False
    # Moved to a connection of its own, it needs a login, and its old topic is no longer its own.
    api("PATCH", f"devices/{made}", gateway_device_id=None, topic=None)
    assert api("GET", f"devices/{made}")["connects"] is True
    assert ingest(live, *direct(ZIGBEE, "store room/climate", {"temperature": 26}, at(9)), at(9)) == "noted"
    api("POST", f"devices/{made}/mqtt-login", 201)
    api("PATCH", f"devices/{made}", gateway_device_id=ids[ZIGBEE], topic="store room/climate")
    assert live.execute("SELECT count(*) AS n FROM mqtt_logins WHERE device_id = %s AND revoked_at IS NULL", [made]).fetchone()["n"] == 0
    live.rollback()


def test_slots_of_a_modbus_converter(live, api, ids, at):
    ingest(live, *SAMPLES[SLOTS][1]("s1", at(0)), at(0))
    health = lorawan(SLOTS, 11, "0007" "001e" "02", "s2", at(1))
    assert ingest(live, *health, at(1)) == "accepted"
    assert [value(live, SLOTS, m) for m in ("bridge_errors_total", "bridge_last_poll_age_s", "bridge_queue_depth")] == [7, 30, 2]
    for i, bad in enumerate(("0140", "", "01f000000000", "014040b0000002")):
        assert ingest(live, *lorawan(SLOTS, 10, bad, f"b{i}", at(2)), at(2)) == "rejected", bad
    # The meter behind the converter does not answer.
    assert ingest(live, *lorawan(SLOTS, 10, "014100000000", "s3", at(3)), at(3)) == "accepted"
    row = live.execute("SELECT value, quality FROM latest_device_state WHERE metric = 'active_power_kw'").fetchone()
    assert (row["value"], row["quality"]) == (None, "sensor_fault")
    live.commit()
    found = {p["ref"]: p for p in api("GET", f"devices/{ids[SLOTS]}/found-points")["points"]}
    assert set(found) == {"slot,1", "slot,2", "slot,3", "slot,9"} and found["slot,9"]["fault"] and found["slot,3"]["value"] == 2298


def test_readings_for_a_building_system(live, api, ids):
    path, now = f"devices/{ids[BMS]}/shared-readings", datetime.now(UTC)
    want = lambda ext, metric, topic: {"source_id": ids[ext], "metric": metric, "topic": topic}
    level = want(TANK, "level_pct", "tank/level")
    api("PUT", path, 403, "operator", readings=[level])
    api("PUT", path, 404, tenant="farm", readings=[level])
    api("PUT", f"devices/{ids[CONVERTER]}/shared-readings", 422, readings=[level])
    api("PUT", path, 422, readings=[level, level])
    api("PUT", path, 422, readings=[want(TANK, "voltage_v", "x")])
    api("PUT", path, 422, readings=[want(TANK, "level_pct", "a/#")])
    # What was read from a building system never goes back to one.
    for ext, metric in (("mai-ahu-01", "fan_running"), ("chiller-riyadh-01", "running"),
                        (CONVERTER, "bridge_queue_depth"), (BMS, "bridge_queue_depth")):
        assert "loop" in api("PUT", path, 422, readings=[want(ext, metric, "x")])["detail"]
    api("PUT", path, readings=[level])

    sent = {}
    sharer = Sharer(lambda topic, body, keep: sent.update({topic: (body and json.loads(body), keep)}))
    sharer.run(live)
    place = f"to-device/login-{BMS}/tank/level"
    assert sent[place][0]["state"] == "bad" and sent[place][0]["value"] is None and sent[place][1]
    # The one that was in the demo and is no longer wanted is cleared at the broker.
    assert sent[f"to-device/login-{BMS}/main-panel/power"] == (b"", True)
    ingest(live, *tank(50, "x", now), now)
    sent.clear()
    sharer.run(live)
    assert (sent[place][0]["value"], sent[place][0]["unit"], sent[place][0]["state"]) == (pytest.approx(50), "%", "good")
    sent.clear()
    sharer.run(live)
    assert sent == {}
    live.execute("UPDATE devices SET last_seen_at = now() - interval '1 hour' WHERE external_id = %s", [TANK])
    sharer.run(live)
    assert sent[place][0]["state"] == "bad"
    live.commit()
    assert api("GET", path)[0]["sent"]["state"] == "bad"


def test_commissioning_check_uses_the_newest_readings(live, api, ids):
    path = f"devices/{ids[PUMP]}/checks"
    api("POST", path, 422, "technician")
    now = datetime.now(UTC)
    ingest(live, *direct(PUMP, "status", {"vibration": {"rms": 2.5}, "running": True}), now)
    live.commit()
    check = api("POST", path, 201, "technician")
    assert check["status"] == "done" and {r["name"]: r["value"] for r in check["readings"]} == {"vibration_mm_s": 2.5, "running": 1}
