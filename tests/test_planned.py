"""Timed programmes, planned maintenance and collection rounds."""

import itertools
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from app.collection import full_at, kilometres, shortest
from app.maintenance import make_planned_jobs, next_after, occurrence
from app.programmes import TRIES, around, run_programmes
from app.sun import sun
from app.work import create_job
from psycopg.types.json import Jsonb

V1 = "/api/v1"
RIYADH, PLACE = ZoneInfo("Asia/Riyadh"), (24.7136, 46.6753)
ALL = [1, 2, 3, 4, 5, 6, 7]


def local(hour, minute=0, day=date(2026, 3, 10)):  # a Tuesday
    return datetime(day.year, day.month, day.day, tzinfo=RIYADH) + timedelta(hours=hour, minutes=minute)


def step(value, at=None, sun=None, offset=0, days=ALL):
    return {"days": days, "at": at, "sun": sun, "offset_min": offset, "value": value}


# Timed programmes --------------------------------------------------------------------------------------------------------


def test_the_step_in_force():
    steps = [step(100, sun="sunset", offset=-10), step(60, "23:00:00"), step(0, sun="sunrise")]

    def now(at):
        current, following = around(steps, "Asia/Riyadh", PLACE, at)
        return current[1]["value"], following[1]["value"]
    assert [now(local(h)) for h in (3, 12, 20, 23)] == [(60, 0), (0, 100), (100, 60), (60, 0)]
    assert around(steps, "Asia/Riyadh", PLACE, local(12))[1][0] == sun(date(2026, 3, 10), *PLACE)[1] - timedelta(minutes=10)
    office = [step(22, "07:00:00", days=[7, 1, 2, 3, 4]), step(27, "17:00:00", days=[7, 1, 2, 3, 4])]
    friday = around(office, "Asia/Riyadh", None, local(12, day=date(2026, 3, 13)))
    assert friday[0] == (local(17, day=date(2026, 3, 12)), office[1]) and friday[1][0] == local(7, day=date(2026, 3, 15))


def programme(db, steps, lamps=(("a84041000181c004", "1"), ("a84041000181c01a", ""))):
    site = db.execute("SELECT s.* FROM sites s JOIN tenants t ON t.id = s.tenant_id WHERE t.slug = 'demo'").fetchone()
    admin = db.execute("SELECT id FROM users WHERE email = 'admin@demo.example'").fetchone()["id"]
    p = db.execute("""INSERT INTO programmes (tenant_id, site_id, name_en, name_ar, kind, steps, saved_by)
                      VALUES (%s,%s,'Lights','x','dimming',%s,%s) RETURNING *""", [site["tenant_id"], site["id"], Jsonb(steps), admin]).fetchone()
    for device, channel in lamps:
        db.execute("""INSERT INTO programme_targets (tenant_id, programme_id, device_id, channel, kind)
                      SELECT %s, %s, id, %s, 'dimming' FROM devices WHERE external_id = %s""", [site["tenant_id"], p["id"], channel, device])
    return p


def commands(db):
    return db.execute("SELECT * FROM device_commands ORDER BY created_at, channel").fetchall()


def states(db):
    return sorted(r["state"] for r in db.execute("SELECT state FROM programme_targets"))


NIGHT = [step(100, "18:00:00"), step(40, "23:00:00")]


def test_a_step_is_sent_once_and_followed_until_confirmed(db):
    p = programme(db, NIGHT)
    for minute in range(3):
        run_programmes(db, local(19, minute))
    sent = commands(db)
    assert [(c["value"], c["reason"], c["programme_id"]) for c in sent] == [(100, "Lights", p["id"])] * 2 and states(db) == ["sent", "sent"]
    db.execute("UPDATE device_commands SET status = 'acknowledged', finished_at = now()")
    run_programmes(db, local(19, 5))
    assert states(db) == ["done", "done"]
    # After a long outage only what should be set now is sent, not each step that passed.
    run_programmes(db, local(24 * 3 + 23, 30))
    assert sorted(c["value"] for c in commands(db)) == [40, 40, 100, 100]


def test_a_lamp_that_does_not_answer_is_tried_a_few_times_and_reported_once(db):
    programme(db, NIGHT)
    for minute in range(0, 60, 2):
        run_programmes(db, local(19, minute))
        db.execute("UPDATE device_commands SET status = 'expired', finished_at = now() WHERE channel = '1' AND status = 'pending'")
        db.execute("UPDATE device_commands SET status = 'acknowledged', finished_at = now() WHERE channel = '' AND status = 'pending'")
    assert states(db) == ["done", "failed"]
    assert sum(c["channel"] == "1" for c in commands(db)) == TRIES and sum(c["channel"] == "" for c in commands(db)) == 1
    told = db.execute("SELECT DISTINCT kind, subject_en, user_id FROM notifications").fetchall()
    assert {(n["kind"], n["subject_en"]) for n in told} == {("programme_failed", "Lights")}
    assert db.execute("SELECT count(*) AS n FROM notifications").fetchone()["n"] == len(told)


def test_a_programme_never_gets_past_the_switch_for_remote_control(db):
    programme(db, NIGHT)
    db.execute("UPDATE devices SET control_enabled = false WHERE external_id = 'a84041000181c01a'")
    run_programmes(db, local(19))
    assert [c["channel"] for c in commands(db)] == ["1"]
    off = db.execute("SELECT * FROM programme_targets WHERE channel = ''").fetchone()
    assert off["state"] == "waiting" and off["problem"] == "Remote control is off for this device"


def test_one_broken_programme_does_not_stop_the_others(db):
    programme(db, [{"days": ALL}], lamps=[("a84041000181c004", "2")])
    programme(db, NIGHT)
    run_programmes(db, local(19))
    assert len(commands(db)) == 2


def test_programmes_through_the_api(client, login):
    admin, operator, other = login("admin"), login("operator"), login("admin", "farm")
    site = client.get(f"{V1}/sites", headers=admin).json()[0]["id"]
    devices = {d["external_id"]: d["id"] for d in client.get(f"{V1}/devices", headers=admin).json()}
    body = {"site_id": site, "name_en": "Office", "name_ar": "المكتب", "kind": "setpoint", "steps": [{"days": ALL, "at": "07:00", "value": 22}],
            "targets": [{"device_id": devices["a84041000181c002"]}, {"device_id": devices["a84041000181c016"]}], "enabled": False}

    def refused(status, who=admin, **changes):
        r = client.post(f"{V1}/programmes", json=body | changes, headers=who)
        assert r.status_code == status, r.text
    refused(403, operator)
    refused(404, other)
    refused(422, steps=[{"days": ALL, "at": "07:00", "value": 22.3}])  # the thermostat takes half degrees
    refused(422, steps=[{"days": ALL, "at": "07:00", "sun": "sunset", "value": 22}])
    refused(422, steps=[{"days": [], "at": "07:00", "value": 22}])
    refused(422, targets=[{"device_id": devices["meter-main-01"]}])
    made = client.post(f"{V1}/programmes", json=body, headers=admin).json()
    assert made["following"]["value"] == 22 and len(made["targets"]) == 2
    refused(409)  # the same thermostats in a second programme
    url = f"{V1}/programmes/{made['id']}"
    assert client.put(url, json=body | {"enabled": True}, headers=admin).json()["enabled"]
    assert client.post(f"{url}/send", json={"value": 24, "reason": "warm day"}, headers=other).status_code == 404
    result = client.post(f"{url}/send", json={"value": 24, "reason": "warm day"}, headers=operator).json()
    assert [r["problem"] for r in result] == [None, None]
    again = client.post(f"{url}/send", json={"value": 24, "reason": "warm day"}, headers=operator).json()
    assert {r["problem"] for r in again} == {"The previous command has not finished yet"}
    assert client.delete(url, headers=other).status_code == 404 and client.delete(url, headers=admin).status_code == 204
    # What was sent stays on record.
    assert client.get(f"{V1}/devices/{devices['a84041000181c002']}/commands", headers=admin).json()[0]["reason"] == "warm day"


# Planned maintenance ------------------------------------------------------------------------------------------------------


def test_the_calendar_keeps_its_day():
    first = date(2026, 1, 31)
    assert [occurrence(first, 1, "month", n) for n in range(4)] == [first, date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]
    assert occurrence(date(2024, 2, 29), 12, "month", 1) == date(2025, 2, 28)
    for every, unit in itertools.product((1, 2, 5), ("day", "week", "month")):
        for ahead in (-40, 0, 1, 27, 31, 400):
            day = first + timedelta(days=ahead)
            found = next_after(first, every, unit, day)
            earlier = [occurrence(first, every, unit, n) for n in range(500) if occurrence(first, every, unit, n) < found]
            assert found > day and all(e <= day for e in earlier)


def plan(db, first_due, every=1, unit="month", lead=3):
    return db.execute("""INSERT INTO maintenance_plans (tenant_id, title_en, title_ar, asset_id, every, unit, first_due, next_due, lead_days, priority, checklist)
                         SELECT tenant_id, 'Filter', 'x', id, %s, %s, %s, %s, %s, 'medium', '[{"en": "a", "ar": "b"}]' FROM assets WHERE name_en = 'Air handling unit 1'
                         RETURNING *""", [every, unit, first_due, first_due, lead]).fetchone()


def test_a_plan_makes_one_work_order_at_a_time(db):
    p = plan(db, date(2026, 3, 13))

    def jobs():
        return db.execute("SELECT * FROM work_orders ORDER BY number").fetchall()

    def next_due():
        return db.execute("SELECT next_due FROM maintenance_plans WHERE id = %s", [p["id"]]).fetchone()["next_due"]
    make_planned_jobs(db, local(23, 59, date(2026, 3, 9)))
    assert not jobs()
    for _ in range(2):
        make_planned_jobs(db, local(0, 1))
    assert [j["planned_for"] for j in jobs()] == [date(2026, 3, 13)] and next_due() == date(2026, 4, 13)
    assert jobs()[0]["resolve_by"] == local(0, day=date(2026, 3, 14))  # not late before its day is over
    make_planned_jobs(db, local(9, day=date(2026, 5, 1)))
    assert len(jobs()) == 1  # the first is still open
    db.execute("UPDATE work_orders SET status = 'closed', closed_at = now()")
    make_planned_jobs(db, local(9, day=date(2026, 6, 20)))
    # April, May and June were missed. One work order stands for them.
    assert [j["planned_for"] for j in jobs()] == [date(2026, 3, 13), date(2026, 4, 13)] and next_due() == date(2026, 7, 13)
    assert db.execute("SELECT count(*) AS n FROM work_order_checks").fetchone()["n"] == 2


def test_plans_through_the_api(client, login):
    admin, other = login("admin"), login("admin", "farm")
    asset = next(a for a in client.get(f"{V1}/assets", headers=admin).json() if a["name_en"] == "Chiller 1")
    body = {"title_en": "Inspect", "title_ar": "فحص", "asset_id": asset["id"], "every": 1, "unit": "month", "first_due": "2099-01-31"}
    assert client.post(f"{V1}/maintenance-plans", json=body, headers=login("operator")).status_code == 403
    assert client.post(f"{V1}/maintenance-plans", json=body, headers=other).status_code == 404
    assert client.post(f"{V1}/maintenance-plans", json=body | {"every": 0}, headers=admin).status_code == 422
    made = client.post(f"{V1}/maintenance-plans", json=body, headers=admin).json()
    assert made["next_due"] == "2099-01-31" and made["asset_en"] == "Chiller 1"
    changed = client.put(f"{V1}/maintenance-plans/{made['id']}", json=body | {"first_due": "2099-02-10", "enabled": False}, headers=admin).json()
    assert changed["next_due"] == "2099-02-10" and not changed["enabled"]
    assert client.delete(f"{V1}/maintenance-plans/{made['id']}", headers=other).status_code == 404
    assert client.delete(f"{V1}/maintenance-plans/{made['id']}", headers=admin).status_code == 204


def test_changing_the_calendar_does_not_repeat_what_was_made(db, client, login):
    p = plan(db, date(2026, 3, 13))
    make_planned_jobs(db, local(1))
    from app.auth import Session
    from app.maintenance import PlanIn, _save
    session = Session(id="", user_id=str(db.execute("SELECT id FROM users LIMIT 1").fetchone()["id"]), tenant_id=str(p["tenant_id"]), role="admin")
    p = db.execute("SELECT * FROM maintenance_plans WHERE id = %s", [p["id"]]).fetchone()
    body = {"title_en": "x", "title_ar": "x", "asset_id": p["asset_id"], "unit": "month", "first_due": p["first_due"]}
    assert _save(db, session, PlanIn(**body, every=1), p)["next_due"] == date(2026, 4, 13)
    assert _save(db, session, PlanIn(**body, every=2), p)["next_due"] == date(2026, 5, 13)


# Collection ------------------------------------------------------------------------------------------------------------


def test_the_round_is_as_short_as_the_best_one_for_a_few_stops():
    stops = [(24.70, 46.60), (24.75, 46.70), (24.71, 46.61), (24.76, 46.68), (24.69, 46.72), (24.73, 46.65)]

    def length(order):
        line = [PLACE, *(stops[i] for i in order)]
        return sum(kilometres(a, b) for a, b in itertools.pairwise(line))
    order = shortest(stops, PLACE)
    assert sorted(order) == list(range(6))
    assert length(order) <= 1.05 * min(length(o) for o in itertools.permutations(range(6)))
    assert shortest([], PLACE) == [] and shortest(stops[:1], None) == [0]
    assert kilometres((24.7136, 46.6753), (21.4858, 39.1925)) == pytest.approx(845, abs=15)  # Riyadh to Jeddah


def test_when_a_bin_will_be_full():
    def filling(levels):
        return [{"last": v, "last_at": local(3 * i), "hour": local(3 * i)} for i, v in enumerate(levels)]
    assert full_at(filling([10, 20, 30, 40])) == local(27)
    assert full_at(filling([70, 80, 5, 15, 25, 35])) == local(15 + 3 * 6.5)  # only since it was emptied
    assert full_at(filling([40, 40, 40, 41])) is None and full_at(filling([10, 60])) is None


def test_a_collection_round(client, login):
    admin, operator, other = login("admin"), login("operator"), login("admin", "farm")
    site = client.get(f"{V1}/sites", headers=admin).json()[0]["id"]
    assets = {a["name_en"]: a["id"] for a in client.get(f"{V1}/assets", headers=admin).json()}
    names = {i: n for n, i in assets.items()}
    # A bin appears once its sensor has reported a level.
    with client.app.state.pool.connection() as conn:
        conn.execute("""INSERT INTO latest_device_state SELECT id, tenant_id, 'fill_pct', '', 80, '%%', 'good', %s FROM devices
                        WHERE model_key = 'waste_level' ON CONFLICT DO NOTHING""", [datetime.now(UTC)])
    wanted = [assets[n] for n in ("Market bin", "Park bin", "North gate bin")]
    bins = client.get(f"{V1}/collection?site_id={site}", headers=operator).json()["bins"]
    assert {b["asset_id"] for b in bins} >= set(wanted)
    route = client.post(f"{V1}/collection/route", json={"site_id": site, "asset_ids": wanted}, headers=operator).json()
    assert sorted(route["asset_ids"]) == sorted(wanted) and 3 < route["kilometres"] < 12
    body = {"site_id": site, "asset_ids": route["asset_ids"]}
    assert client.post(f"{V1}/collection/jobs", json=body, headers=other).status_code == 404
    assert client.post(f"{V1}/collection/jobs", json=body, headers=login("technician")).status_code == 403
    assert client.post(f"{V1}/collection/jobs", json=body | {"asset_ids": [assets["Roof"]]}, headers=operator).status_code == 404
    job = client.post(f"{V1}/collection/jobs", json=body, headers=operator).json()["id"]
    detail = client.get(f"{V1}/work-orders/{job}", headers=operator).json()
    assert [c["text_en"] for c in detail["checks"]] == [names[i] for i in route["asset_ids"]] and detail["checks"][0]["latitude"]
    assert detail["title_en"] == "Empty 3 bins" and detail["site_en"] == "Riyadh office"
    assert client.post(f"{V1}/collection/jobs", json=body, headers=operator).status_code == 409  # already on a round


def test_a_job_without_a_plan_keeps_its_own_deadline(db):
    tenant = db.execute("SELECT id FROM tenants WHERE slug = 'demo'").fetchone()["id"]
    job = create_job(db, tenant, title=("x", "x"), priority="high", at=local(9))
    assert db.execute("SELECT resolve_by FROM work_orders WHERE id = %s", [job]).fetchone()["resolve_by"] == local(13)
