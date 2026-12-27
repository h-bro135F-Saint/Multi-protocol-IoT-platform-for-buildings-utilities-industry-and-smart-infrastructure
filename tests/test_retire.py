"""Taking a device out of service for good."""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from app.engine import check_offline
from app.ingest import ingest
from psycopg.rows import dict_row

from simulator.fleet import EDGE
from tests.samples import TANK, tank

KEY, WHY = "0f" * 16, {"reason": "The building was sold"}


@pytest.fixture
def api(client, login):
    def do(method, path, code=200, who="admin", tenant="demo", **body):
        r = client.request(method, f"/api/v1/{path}", headers=login(who, tenant), json=body or None)
        assert r.status_code == code, r.text
        return r.json() if r.content else None
    return do


@pytest.fixture
def conn(database):
    with psycopg.connect(database, row_factory=dict_row, autocommit=True) as c:
        start = c.execute("SELECT now() AS t").fetchone()["t"]
        yield c
        c.execute("""TRUNCATE alarm_events, alarms, work_order_notes, early_findings, work_orders, work_order_checks, work_order_attachments, work_order_actions,
                     rule_states, notifications, notification_deliveries, programme_targets, device_commands, lorawan_links,
                     latest_device_state, telemetry_readings, raw_events, quarantined_messages, silences, maintenance_plans""")
        c.execute("DELETE FROM rules WHERE name_en = 'Own rule'")
        c.execute("DELETE FROM devices WHERE created_at > %s", [start])
        c.execute("UPDATE devices SET last_seen_at = NULL")


@pytest.fixture
def sensor(api):
    like = next(d for d in api("GET", "devices") if d["external_id"] == TANK)
    new = {k: like[k] for k in ("site_id", "asset_id", "gateway_device_id", "model_key", "install", "name_en", "name_ar")}
    return lambda eui: api("POST", "devices", 201, **new, external_id=eui, app_key=KEY, expected_interval_s=60)


def test_a_retired_device_keeps_its_history_and_nothing_else(api, conn, sensor, lorawan_network):
    now, eui = datetime.now(UTC), uuid.uuid4().hex[:16]
    d = sensor(eui)
    one = f"devices/{d['id']}"
    rule = api("POST", "rules", 201, name_en="Own rule", name_ar="x", kind="threshold", device_id=d["id"], metric="level_pct", comparator="lt",
               threshold=20, clear_threshold=25, duration_s=0, severity="warning")
    plan = api("POST", "maintenance-plans", 201, title_en="x", title_ar="x", device_id=d["id"], every=1, unit="month", first_due="2030-01-01")
    assert ingest(conn, *tank(10, "low", now, eui=eui), now) == "accepted"
    assert [a["status"] for a in api("GET", "alarms") if a["device_id"] == d["id"]] == ["active"]
    before = api("GET", "overview")["devices"]["total"]
    lorawan_network.calls.clear()

    api("POST", f"{one}/retire", 403, who="operator", **WHY)
    gone = api("POST", f"{one}/retire", **WHY)
    assert gone["retired_at"] and gone["retire_reason"] == WHY["reason"]
    assert lorawan_network.calls == [("remove", (eui, False))]
    assert d["id"] not in {x["id"] for x in api("GET", "devices")} | {x["device_id"] for x in api("GET", "telemetry/latest")}
    assert [x["id"] for x in api("GET", "devices?retired=true")] == [d["id"]]
    assert api("GET", "overview")["devices"]["total"] == before - 1
    assert [a for a in api("GET", "alarms") if a["device_id"] == d["id"] and a["status"] != "cleared"] == []
    assert not next(r for r in api("GET", "rules") if r["id"] == rule["id"])["enabled"]
    assert not conn.execute("SELECT enabled FROM maintenance_plans WHERE id = %s", [plan["id"]]).fetchone()["enabled"]

    later = now + timedelta(minutes=1)
    assert ingest(conn, *tank(9, "late", later, eui=eui), later) == "quarantined"
    check_offline(conn, now + timedelta(days=3))
    assert conn.execute("SELECT count(*) AS n FROM alarms WHERE device_id = %s AND status <> 'cleared'", [d["id"]]).fetchone()["n"] == 0
    assert api("GET", f"telemetry/query?device_id={d['id']}&metric=level_pct")["series"]
    assert len(api("GET", f"{one}/raw-events")) == 1
    for method, path, body in (("POST", f"{one}/retire", WHY), ("PATCH", one, {"name_en": "x"}), ("PUT", f"{one}/join-key", {"app_key": KEY}),
                               ("POST", f"{one}/replace", {"external_id": "00" * 8, "app_key": KEY, **WHY})):
        api(method, path, 409, **body)
    api("GET", one, 404, tenant="farm")


def test_the_unit_can_start_again_as_a_new_device(api, conn, sensor):
    now, eui = datetime.now(UTC), uuid.uuid4().hex[:16]
    first = sensor(eui)
    api("POST", f"devices/{first['id']}/retire", **WHY)
    second = sensor(eui)
    assert ingest(conn, *tank(50, "one", now, eui=eui), now) == "accepted"
    assert api("GET", f"devices/{second['id']}")["last_seen_at"] and not api("GET", f"devices/{first['id']}")["last_seen_at"]


def test_a_gateway_stays_while_others_need_it(api, conn):
    edge = next(d for d in api("GET", "devices") if d["external_id"] == EDGE)
    r = api("POST", f"devices/{edge['id']}/retire", 409, **WHY)
    assert r["detail"] == "Other devices still connect through this one"
