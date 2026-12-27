"""A new unit takes the place of a broken one."""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from app.ingest import ingest
from psycopg.rows import dict_row

from tests.samples import SAMPLES, TANK, lorawan

KEY = "0f" * 16
OLD_LIGHT, METER, CONVERTER = "a84041000181c004", "meter-main-01", "conv-riyadh-01"
WHY = {"reason": "Struck by lightning"}


@pytest.fixture
def api(client, login):
    def do(method, path, code=200, who="admin", tenant="demo", **body):
        r = client.request(method, f"/api/v1/{path}", headers=login(who, tenant), json=body or None)
        assert r.status_code == code, r.text
        return r.json() if r.content else None
    return do


@pytest.fixture
def conn(database):
    """What the API saw is really stored, and put back afterwards."""
    kept = ("external_id", "profile_version", "control_enabled", "last_seen_at")
    with psycopg.connect(database, row_factory=dict_row, autocommit=True) as c:
        before = c.execute(f"SELECT id, {', '.join(kept)} FROM devices").fetchall()
        logins = c.execute("SELECT username FROM mqtt_logins WHERE revoked_at IS NULL").fetchall()
        yield c
        c.execute("TRUNCATE device_replacements, programme_targets, device_commands, lorawan_links, latest_device_state, telemetry_readings, raw_events, "
                  "quarantined_messages")
        for d in before:
            c.execute(f"UPDATE devices SET {', '.join(f'{k} = %s' for k in kept)} WHERE id = %s", [*(d[k] for k in kept), d["id"]])
        c.execute("UPDATE mqtt_logins SET revoked_at = NULL WHERE username = ANY(%s)", [[r["username"] for r in logins]])


def find(api, external_id):
    return next((d for d in api("GET", "devices") if d["external_id"] == external_id), None)


def test_the_place_keeps_its_history_and_the_old_unit_is_out(api, conn, lorawan_network):
    now, new = datetime.now(UTC), uuid.uuid4().hex[:16]
    d = find(api, OLD_LIGHT)
    conn.execute("UPDATE devices SET profile_version = 2 WHERE id = %s", [d["id"]])
    ingest(conn, *lorawan(OLD_LIGHT, 5, "015003c400000000000001", "before", now), now)
    ingest(conn, *lorawan(OLD_LIGHT, 5, "00", "bad", now), now)
    waiting = api("POST", f"devices/{d['id']}/commands", 201, kind="lamp", channel="1", value=1, reason="Test")
    seen = api("GET", f"devices/{d['id']}")["last_seen_at"]
    lorawan_network.calls.clear()

    made = api("POST", f"devices/{d['id']}/replace", external_id=new.upper(), app_key=KEY, **WHY)
    assert (made["id"], made["external_id"], made["profile_version"], made["control_enabled"]) == (d["id"], new, 3, False)
    assert made["asset_id"] == d["asset_id"] and made["last_seen_at"] == seen  # silent until the new unit speaks
    assert [u["external_id"] for u in made["earlier_units"]] == [OLD_LIGHT]
    assert [(name, args[0] if name == "remove" else args[2]) for name, args in lorawan_network.calls] == [
        ("ensure_device", new), ("remove", OLD_LIGHT)]
    assert api("GET", f"devices/{d['id']}/commands")[0]["status"] == "expired" and waiting["status"] == "pending"

    later = now + timedelta(seconds=30)
    assert ingest(conn, *SAMPLES[OLD_LIGHT][1]("late", later), later) == "quarantined"
    topic, payload = SAMPLES[OLD_LIGHT][1]("after", later)
    fresh = (topic.replace(OLD_LIGHT, new), payload.replace(OLD_LIGHT.encode(), new.encode()))
    assert ingest(conn, *fresh, later) == "accepted"
    path = f"devices/{d['id']}/raw-events"
    assert {e["event_id"] for e in api("GET", path)} == {"before", "bad", "after"}
    assert api("DELETE", f"devices/{d['id']}", 409)


def test_a_wired_unit_keeps_its_line_and_number(api, conn, lorawan_network):
    now, d = datetime.now(UTC), find(api, METER)
    made = api("POST", f"devices/{d['id']}/replace", external_id="meter-main-02", **WHY)
    assert made["wire"] == d["wire"] and not lorawan_network.calls
    topic, payload = SAMPLES[METER][1]("e", now)
    assert ingest(conn, topic.replace(METER, "meter-main-02"), payload, now) == "accepted"


def test_a_converter_needs_a_new_login(api, conn):
    d = find(api, CONVERTER)
    made = api("POST", f"devices/{d['id']}/replace", external_id="conv-riyadh-02", **WHY)
    assert made["points"] == d["points"]
    assert conn.execute("SELECT count(*) AS n FROM mqtt_logins WHERE device_id = %s AND revoked_at IS NULL",
                        [d["id"]]).fetchone()["n"] == 0


def test_mistakes_change_nothing(api, conn, lorawan_network):
    d = find(api, TANK)
    path, new = f"devices/{d['id']}/replace", uuid.uuid4().hex[:16]
    api("POST", path, 422, external_id=new, **WHY)  # no key
    api("POST", path, 422, external_id="sensor-1", app_key=KEY, **WHY)
    api("POST", path, 422, external_id=TANK, app_key=KEY, **WHY)
    api("POST", path, 409, external_id=OLD_LIGHT, app_key=KEY, **WHY)
    api("POST", path, 422, external_id=new, app_key=KEY, reason=" ")
    api("POST", path, 403, who="technician", external_id=new, app_key=KEY, **WHY)
    api("POST", path, 404, tenant="farm", external_id=new, app_key=KEY, **WHY)
    lorawan_network.down = True
    api("POST", path, 503, external_id=new, app_key=KEY, **WHY)
    assert find(api, TANK)["earlier_units"] == [] and not find(api, new)
    api("POST", f"devices/{find(api, 'iot-gw-riyadh-01')['id']}/replace", 422, external_id="pc-2", **WHY)
