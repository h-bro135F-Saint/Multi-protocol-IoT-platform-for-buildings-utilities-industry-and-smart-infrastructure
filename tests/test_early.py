"""Early warnings: what counts as unusual, where wear is heading, and what people can do with a warning."""

import random
from datetime import UTC, datetime, timedelta

import pytest
from app import early, patterns

from simulator import trial

V1 = "/api/v1/early-warnings"
HOUR, DAY = timedelta(hours=1), timedelta(days=1)
NOW = datetime(2026, 3, 18, 12, tzinfo=UTC)       # a Wednesday, 15:00 in Riyadh
PUMP, METER = "pump-monitor-01", "a84041000181c014"


# The statistics --------------------------------------------------------------------------------------------------------


def test_it_finds_faults_and_leaves_well_working_equipment_alone():
    """The figures in docs/early-warnings.md come from the same trial with more buildings."""
    result = trial.trial(12)
    assert all(rate <= 0.2 for rate in result["false"].values())
    for name, (share, _) in result["found"].items():
        assert share >= (0 if "15%" in name else 0.7), name      # that little is found only now and then
    assert result["trends"].pop("No wear") == (0, None)
    for name, (share, wrong) in result["trends"].items():
        assert share >= 0.9 and wrong < 4, name


def days(values, first=datetime(2026, 1, 1)):
    return [((first + timedelta(days=i)).date(), v) for i, v in enumerate(values)]


def test_a_forecast_says_when_and_how_sure():
    r = random.Random(3)
    h = patterns.heading(days([2 + 0.1 * i + r.gauss(0, 0.05) for i in range(20)]), 4.9, True)
    assert h.days == pytest.approx(10, abs=2.5)
    assert h.soonest <= h.days <= h.latest
    # A battery runs down; the limit is below it.
    h = patterns.heading(days([60 - i + r.gauss(0, 0.3) for i in range(30)]), 15, False)
    assert h.days == pytest.approx(16, abs=2)
    assert h.per_day == pytest.approx(-1, abs=0.1)


def test_a_new_filter_starts_a_new_trend():
    r = random.Random(4)
    old = [90 + 2 * i + r.gauss(0, 1) for i in range(20)]
    new = [90 + 1 * i + r.gauss(0, 1) for i in range(12)]
    h = patterns.heading(days(old + new), 120, True)
    assert h.since == days(old + new)[20][0]
    assert h.per_day == pytest.approx(1, abs=0.3)


def test_no_forecast_from_too_little_or_once_the_limit_is_passed():
    assert patterns.heading(days([1, 2, 3, 4, 5]), 10, True) is None
    assert patterns.heading(days([i for i in range(20)]), 10, True) is None
    assert patterns.heading(days([1 + i / 1000 for i in range(20)]), 10, True) is None       # years away


# On stored readings ----------------------------------------------------------------------------------------------------


def fill(db, external_id, metric, value, weeks=5, channel="", until=NOW, step=30):
    """value: a function of the moment. Two readings an hour, written straight to the table."""
    d = db.execute("SELECT * FROM devices WHERE external_id = %s", [external_id]).fetchone()
    at, rows = until - timedelta(weeks=weeks), []
    while at < until:
        rows.append((at, at, d["tenant_id"], d["site_id"], d["asset_id"], d["id"], metric, channel, value(at)))
        at += timedelta(minutes=step)
    with db.cursor() as cur:
        cur.executemany("""INSERT INTO telemetry_readings (observed_at, received_at, tenant_id, site_id, asset_id, device_id, metric, channel, value,
                             unit, quality, raw_event_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'','good',1)""", rows)
    return d


def look(db, now=NOW, new_day=True, tenant="demo"):
    tid = db.execute("SELECT id FROM tenants WHERE slug = %s", [tenant]).fetchone()["id"]
    early.look(db, tid, early.devices_of(db, tid), now, new_day)
    return db.execute("SELECT f.*, d.external_id FROM early_findings f JOIN devices d ON d.id = f.device_id ORDER BY found_at, metric").fetchall()


def noise(at, size):
    return random.Random(at.timestamp()).uniform(-size, size)


def meter(per_hour, leak=0.0, since=NOW):
    """A counter that rises by per_hour, and by more from a moment on."""
    zero = NOW - timedelta(weeks=9)
    return lambda at: 100 + per_hour * (at - zero) / HOUR + leak * max(0.0, (at - since) / HOUR) + noise(at, 0.01)


def test_a_leak_is_noticed_once_and_told_quietly(db):
    fill(db, METER, "water_volume_m3", meter(0.8, 0.5, NOW - 5 * HOUR))
    [f] = look(db)
    assert (f["external_id"], f["kind"], f["rising"]) == (METER, "unusual", True)
    assert f["value"] == pytest.approx(1.3, abs=0.1) and f["usual"] == pytest.approx(0.8, abs=0.1)
    assert f["since"] == NOW - 5 * HOUR
    told = db.execute("SELECT * FROM notifications WHERE kind = 'early_warning'").fetchall()
    assert len(told) == 2 and {n["severity"] for n in told} == {"info"}          # the admin and the operator
    assert told[0]["subject_en"] == "Irrigation water meter: Water used is higher than usual"
    assert not db.execute("SELECT 1 FROM notification_deliveries").fetchall()
    assert not db.execute("SELECT 1 FROM work_orders").fetchall()
    assert len(look(db, new_day=False)) == 1
    assert len(db.execute("SELECT 1 FROM notifications").fetchall()) == 2


def test_a_leak_that_single_hours_hide_shows_in_a_whole_day(db):
    """Watering comes and goes, so an hour with the leak looks like any busy hour."""
    uneven = lambda at: 0.7 * (at.hour * 7 + at.day * 5) % 9 / 9
    total, at, values = 100.0, NOW - timedelta(weeks=5), {}
    while at < NOW:
        values[at] = total
        total += (0.4 + uneven(at) + 0.4 * (at >= NOW - 2 * DAY)) / 2
        at += timedelta(minutes=30)
    fill(db, METER, "water_volume_m3", values.get)
    [f] = look(db)
    assert f["whole_day"] and f["value"] - f["usual"] == pytest.approx(0.4, abs=0.1)


def test_two_odd_hours_are_not_enough(db):
    fill(db, METER, "water_volume_m3", meter(0.8, 0.5, NOW - 2 * HOUR))
    assert look(db) == []


def test_two_weeks_are_needed_before_anything_is_said(db):
    fill(db, METER, "water_volume_m3", meter(0.8, 0.5, NOW - 5 * HOUR), weeks=1)
    assert look(db) == []


def test_a_warning_ends_after_a_day_as_usual(db):
    fill(db, PUMP, "bearing_temperature_c", lambda at: 45 + noise(at, 0.5) + 10 * (at >= NOW - 6 * HOUR), until=NOW)
    assert len(look(db)) == 1
    fill(db, PUMP, "bearing_temperature_c", lambda at: 45 + noise(at, 0.5), until=NOW + 48 * HOUR, weeks=2 / 7)
    assert look(db, NOW + 12 * HOUR, False)[0]["ended_at"] is None
    assert look(db, NOW + 24 * HOUR, False)[0]["ended_at"] == NOW + 24 * HOUR


def test_silence_does_not_end_a_warning(db):
    fill(db, PUMP, "bearing_temperature_c", lambda at: 45 + noise(at, 0.5) + 10 * (at >= NOW - 6 * HOUR))
    look(db)
    assert look(db, NOW + 24 * 8 * HOUR, True)[0]["ended_at"] is None


def test_a_trend_names_the_day_and_stands_alone(db):
    """Vibration that rises towards the limit of the demo's rule. It is unusual as well, but one warning says it."""
    begun = NOW - timedelta(days=20)
    fill(db, PUMP, "vibration_mm_s", lambda at: 2.3 + noise(at, 0.15) + 0.085 * max(0, (at - begun) / timedelta(days=1)))
    [f] = look(db)
    assert (f["kind"], f["limit_value"], f["rising"]) == ("trend", 4.5, True)
    assert f["reaches_at"] - NOW == pytest.approx(timedelta(days=5.9), abs=timedelta(days=2))
    assert f["soonest_at"] <= f["reaches_at"]
    [n, _] = db.execute("SELECT * FROM notifications").fetchall()
    assert n["severity"] == "warning"                       # less than two weeks to go


def test_a_battery_needs_no_rule(db):
    fill(db, METER, "battery_pct", lambda at: 30 + noise(at, 0.2) - 0.3 * (35 - (NOW - at) / timedelta(days=1)))
    [f] = look(db)
    assert (f["kind"], f["limit_value"], f["rising"]) == ("trend", early.BATTERY_LOW, False)


def test_a_sensor_that_stopped_moving(db):
    fill(db, PUMP, "bearing_temperature_c", lambda at: 45.0 if at >= NOW - 26 * HOUR else 45 + noise(at, 0.5))
    [f] = look(db)
    assert f["kind"] == "stuck" and f["since"] == NOW - 26 * HOUR


def test_a_meter_that_stopped_counting(db):
    stop = NOW - 26 * HOUR
    fill(db, METER, "water_volume_m3", lambda at: meter(0.8)(at) if at < stop else meter(0.8)(stop))
    assert [f["kind"] for f in look(db)] in (["stuck"], ["stuck", "unusual"])


def test_a_sensor_that_is_often_still_is_not_stuck(db):
    fill(db, PUMP, "bearing_temperature_c", lambda at: 45.0 if at >= NOW - 26 * HOUR else round(45 + noise(at, 0.6)))
    assert look(db) == []


def test_the_weather_is_not_a_fault(db):
    outdoor = db.execute("SELECT external_id FROM devices WHERE model_key = %s", [early.OUTDOORS]).fetchone()["external_id"]
    fill(db, outdoor, "temperature_c", lambda at: 20 + noise(at, 0.5) + 12 * (at >= NOW - 6 * HOUR))
    assert look(db) == []


def test_planned_maintenance_keeps_it_quiet(db):
    d = fill(db, METER, "water_volume_m3", meter(0.8, 0.5, NOW - 5 * HOUR))
    user = db.execute("SELECT id FROM users LIMIT 1").fetchone()["id"]
    columns = {r["column_name"] for r in db.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'silences'")}
    who = next(c for c in ("created_by", "started_by", "user_id") if c in columns)
    db.execute(f"INSERT INTO silences (tenant_id, device_id, until, {who}, reason) VALUES (%s,%s,%s,%s,'')", [d["tenant_id"], d["id"], NOW + HOUR, user])
    assert look(db) == []


def test_it_does_not_learn_from_what_it_warned_about(db):
    """A leak that nobody answers for weeks must not become the usual."""
    fill(db, METER, "water_volume_m3", meter(0.8, 0.5, NOW - 5 * HOUR), until=NOW + timedelta(days=30), weeks=9)
    look(db)
    f = look(db, NOW + timedelta(days=30))
    assert len(f) == 1 and f[0]["ended_at"] is None and f[0]["usual"] == pytest.approx(0.8, abs=0.1)


# On screen -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def warning(client, db):
    """Through the API, so it has to be stored, and taken away again."""
    fill(db, METER, "water_volume_m3", meter(0.8, 0.5, NOW - 5 * HOUR))
    [f] = look(db)
    db.commit()
    yield str(f["id"])
    db.rollback()
    db.execute("TRUNCATE early_usual, early_findings, telemetry_readings, notifications, notification_deliveries, work_orders, work_order_notes, work_order_checks CASCADE")
    db.commit()


def test_what_people_see_and_do(client, login, db, warning):
    [w] = client.get(V1, headers=login()).json()["items"]
    assert w["device_en"] == "Irrigation water meter" and w["asset_en"] == "Garden"
    c = client.get(f"{V1}/{warning}/chart", headers=login("viewer")).json()
    last = [p for p in c["points"] if p["value"] is not None][-1]
    assert c["step"] == "hour" and last["value"] == pytest.approx(1.3, abs=0.1) and last["low"] < 0.8 < last["high"] < 1.3

    assert client.post(f"{V1}/{warning}/work-order", headers=login("viewer")).status_code == 403
    made = client.post(f"{V1}/{warning}/work-order", headers=login("operator"))
    assert made.status_code == 201 and made.json()["job_status"] == "open"
    assert client.post(f"{V1}/{warning}/work-order", headers=login("operator")).status_code == 409

    done = client.post(f"{V1}/{warning}/answer", json={"answer": "normal_now"}, headers=login("operator")).json()
    assert done["answered_name"] == "Demo operator" and done["ended_at"]
    assert client.get(V1, headers=login()).json()["items"] == []
    assert len(client.get(f"{V1}?ended=true", headers=login()).json()["items"]) == 1
    assert len(look(db, NOW + HOUR)) == 1                                        # it learns anew, and says nothing until it has


def test_not_a_problem_stays_quiet_for_a_month(client, login, db, warning):
    client.post(f"{V1}/{warning}/answer", json={"answer": "no_fault"}, headers=login("operator"))
    assert len(look(db, new_day=False)) == 1


def test_another_customer_sees_none_of_it(client, login, warning):
    farm = login(tenant="farm")
    assert client.get(V1, headers=farm).json()["items"] == []
    assert client.get(f"{V1}/{warning}/chart", headers=farm).status_code == 404
    assert client.post(f"{V1}/{warning}/answer", json={"answer": "no_fault"}, headers=farm).status_code == 404
