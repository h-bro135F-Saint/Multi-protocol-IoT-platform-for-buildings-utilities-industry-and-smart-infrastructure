"""Usage, cost, limits and the other figures of the reports, worked out by hand and compared."""

import csv
import io
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from app import report_mail, reports
from app.sun import sun
from app.usage import cost_per_day, counted

RIYADH = ZoneInfo("Asia/Riyadh")
V1 = "/api/v1"
DAY = date(2026, 3, 10)  # a Tuesday
NOON = datetime(2026, 3, 20, 9, tzinfo=UTC)


def local(hour, minute=0, day=DAY):
    return datetime(day.year, day.month, day.day, tzinfo=RIYADH) + timedelta(hours=hour, minutes=minute)


def put(db, device, metric, values, channel="", quality="good"):
    """values: (moment, value) pairs."""
    d = db.execute("SELECT * FROM devices WHERE external_id = %s", [device]).fetchone()
    for at, value in values:
        db.execute("""INSERT INTO telemetry_readings (observed_at, received_at, tenant_id, site_id, asset_id, device_id, metric, channel, value,
                        unit, quality, raw_event_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'',%s,1)""",
                   [at, at, d["tenant_id"], d["site_id"], d["asset_id"], d["id"], metric, channel, value, quality])
        db.execute("""INSERT INTO latest_device_state VALUES (%s,%s,%s,%s,%s,'',%s,%s) ON CONFLICT (device_id, metric, channel)
                      DO UPDATE SET value = excluded.value""", [d["id"], d["tenant_id"], metric, channel, value, quality, at])
    return d


def site_of(db, slug="demo"):
    return db.execute("SELECT s.* FROM sites s JOIN tenants t ON t.id = s.tenant_id WHERE t.slug = %s", [slug]).fetchone()


def make(db, kind, period="day", day=DAY, now=NOON):
    site = site_of(db)
    return reports.build(db, site["tenant_id"], site, kind, period, day, now)


def values(report):
    return {i["key"]: i["value"] for i in report["summary"]}


def row(report, table, device):
    found = next(t for t in report["tables"] if t["key"] == table)
    return next(r for r in found["rows"] if r["name_en"] == device)


def hours(first, last, *, max_=None, min_=None, at=0):
    return {"first": first, "last": last, "max": max_ or max(first, last), "min": min_ if min_ is not None else min(first, last),
            "first_at": local(at), "last_at": local(at, 50)}


# Counters ------------------------------------------------------------------------------------------------------------


def test_usage_is_what_the_counter_gained():
    c = counted([hours(100, 105), hours(106, 110, at=1), hours(111, 120, at=2)], 60)
    assert c.total(local(0), local(3)) == pytest.approx(20)
    assert c.total(local(0), local(1)) == pytest.approx(6)  # the step of 1 falls in the last ten minutes of the hour
    assert c.hours(local(0), local(3)) == (pytest.approx(2 + 50 / 60), 0)


def test_a_counter_that_starts_again_is_not_negative_usage():
    between = counted([hours(100, 105), hours(2, 4, at=1)], 60)
    assert between.total(local(0), local(2)) == pytest.approx(5 + 2)
    inside = counted([hours(100, 3, max_=104, min_=0)], 60)
    assert inside.total(local(0), local(1)) == pytest.approx(4 + 3)


@pytest.mark.parametrize("wrong", [0, 211509812.2])
@pytest.mark.parametrize("minute", [120, 135, 165, 0])  # first of an hour, inside it, last of it, first of the day
def test_one_wrong_reading_is_not_usage(db, wrong, minute):
    steady(db, "meter-main-01", "energy_import_kwh", date(2026, 3, 9), 3, 4, start=1000)
    db.execute("UPDATE telemetry_readings SET value = %s WHERE observed_at = %s", [wrong, local(0, minute)])
    assert values(make(db, "energy"))["energy"] == pytest.approx(96)


def test_a_counter_that_really_starts_again_keeps_both_parts(db):
    put(db, "meter-main-01", "energy_import_kwh", [(local(1, 15 * i), v) for i, v in enumerate([50, 52, 54, 0, 1, 2, 3])])
    assert values(make(db, "energy"))["energy"] == pytest.approx(4 + 3)


def test_the_step_to_a_new_unit_is_not_usage_whichever_way_it_goes():
    for first in (2, 5000):
        c = counted([hours(100, 105), hours(first, first + 3, at=1)], 60, [local(0, 55)])
        assert c.total(local(0), local(2)) == pytest.approx(5 + 3)


def test_usage_over_a_silence_is_shared_out_and_marked():
    c = counted([hours(0, 0), hours(100, 100, at=10)], 60)
    assert c.total(local(0, 50), local(5, 25)) == pytest.approx(50)
    assert c.hours(local(0), local(11))[1] == pytest.approx(10 - 50 / 60)


def test_a_stepped_price_follows_the_month():
    price = {"price": 0.2, "step_above": 100, "step_price": 0.5}
    prices = [{"valid_from": date(2026, 1, 1), **price}, {"valid_from": date(2026, 2, 1), "price": 1, "step_above": None, "step_price": None}]
    amounts = {date(2026, 1, d): 40.0 for d in (1, 2, 3, 4)} | {date(2026, 2, 1): 10.0}
    assert list(cost_per_day(amounts, prices).values()) == pytest.approx([8, 8, 20 * 0.2 + 20 * 0.5, 20, 10])
    assert cost_per_day({date(2025, 12, 31): 5.0}, prices) == {date(2025, 12, 31): None}


# Energy and water ----------------------------------------------------------------------------------------------------


def steady(db, device, metric, first_day, days, per_hour, start=0.0, every=15):
    begin = local(0, day=first_day)
    steps = days * 24 * 60 // every
    return put(db, device, metric, [(begin + timedelta(minutes=i * every), start + per_hour * i * every / 60) for i in range(steps + 1)])


def test_energy_report(db):
    site = site_of(db)
    main = steady(db, "meter-main-01", "energy_import_kwh", date(2026, 3, 8), 4, 5)
    steady(db, "meter-kiosk-01", "energy_import_kwh", date(2026, 3, 8), 4, 1)  # behind the main panel
    put(db, "meter-main-01", "active_power_kw", [(local(9), 4), (local(10), 9), (local(11), 5)])
    r = make(db, "energy")
    assert values(r)["energy"] == pytest.approx(120) and values(r)["change"] == pytest.approx(0)
    assert "cost" not in values(r) and any("No price" in n["en"] for n in r["notes"])
    assert len(r["charts"][0]["points"]) == 24 and r["charts"][0]["points"][0]["value"] == pytest.approx(5)
    assert row(r, "meters", "Kiosk meter")["energy"] == pytest.approx(24) and not row(r, "meters", "Kiosk meter")["in_total"]
    assert row(r, "meters", "Main panel meter")["peak"] == 9

    db.execute("INSERT INTO prices VALUES (%s,%s,'electricity','2026-01-01',0.2,300,0.5)", [site["tenant_id"], site["id"]])
    # 240 kWh on the 8th and 9th; the 300th is reached halfway through the 10th.
    assert values(make(db, "energy"))["cost"] == pytest.approx(60 * 0.2 + 60 * 0.5)
    assert row(make(db, "energy"), "meters", "Kiosk meter")["cost"] == pytest.approx(24 * (42 / 120))
    # From the start of a month without readings, a month's report says how much is missing.
    month = make(db, "energy", "month")
    assert values(month)["energy"] == pytest.approx(480) and "change" not in values(month)
    assert row(month, "meters", "Main panel meter")["unmeasured"] > 300
    assert main["in_site_total"]


def test_a_running_period_is_compared_with_the_same_length_of_the_last_one(db):
    begin = local(0, day=date(2026, 3, 9))
    # Twice as fast on the second day.
    points = [(begin + timedelta(minutes=30 * i), i / 2 if i <= 48 else 24 + (i - 48)) for i in range(73)]
    put(db, "meter-main-01", "energy_import_kwh", points)
    r = make(db, "energy", now=local(12))
    assert not r["over"] and values(r)["energy"] == pytest.approx(24) and values(r)["change"] == pytest.approx(100)
    assert r["charts"][0]["points"][13]["value"] is None  # the afternoon has not happened yet


def test_replaced_meter_in_the_middle_of_an_hour(db):
    d = put(db, "meter-main-01", "energy_import_kwh",
            [(local(8), 100), (local(8, 20), 102), (local(8, 40), 9000), (local(8, 50), 9001), (local(9, 10), 9003)])
    admin = db.execute("SELECT id FROM users LIMIT 1").fetchone()["id"]
    db.execute("""INSERT INTO device_replacements (tenant_id, device_id, old_external_id, new_external_id, reason, replaced_by, replaced_at)
                  VALUES (%s,%s,'a','b','broken',%s,%s)""", [d["tenant_id"], d["id"], admin, local(8, 30)])
    assert values(make(db, "energy"))["energy"] == pytest.approx(2 + 1 + 2)


def test_water_report_shows_flow_at_night(db):
    steady(db, "wmeter-tank-01", "water_volume_m3", DAY, 1, 2)
    put(db, "wmeter-tank-01", "flow_m3_h", [(local(h, m), 0.4 if h == 3 and m else 2) for h in range(24) for m in (0, 30)])
    r = make(db, "water")
    assert values(r)["water"] == pytest.approx(48) and row(r, "meters", "Tank supply water meter")["night_flow"] == pytest.approx(0.4)


# The others -----------------------------------------------------------------------------------------------------------


def test_air_limits_are_judged_over_their_own_time(db):
    # Dust: one bad hour does not make a bad day. Carbon dioxide: every hour counts.
    put(db, "a84041000181c003", "pm2_5_ug_m3", [(local(h), 90 if h == 9 else 8) for h in range(24)])
    put(db, "a84041000181c003", "co2_ppm", [(local(h), 1400 if h in (9, 10, 11) else 600) for h in range(24)])
    put(db, "a84041000181c003", "tvoc_ppb", [(local(h), 100) for h in range(24)])
    rows = {r["measure_en"]: r for r in make(db, "air")["tables"][0]["rows"]}
    assert rows["PM2.5"]["outside_en"] == "0 of 1 day" and rows["PM2.5"]["highest"] == 90
    assert rows["CO₂"]["outside_en"] == "3 of 24 hours" and rows["CO₂"]["outside_share"] == pytest.approx(12.5)
    assert rows["TVOC"]["limits"] is None and rows["TVOC"]["outside_share"] is None
    site = site_of(db)
    db.execute("INSERT INTO air_limits VALUES (%s,%s,'co2_ppm',NULL,1500)", [site["tenant_id"], site["id"]])
    rows = {r["measure_en"]: r for r in make(db, "air")["tables"][0]["rows"]}
    assert rows["CO₂"]["outside_en"] == "0 of 24 hours"


def test_a_day_with_few_readings_is_not_judged(db):
    put(db, "a84041000181c003", "pm2_5_ug_m3", [(local(h), 90) for h in range(6)])
    dust = make(db, "air")["tables"][0]["rows"][0]
    assert dust["outside_share"] is None and dust["average"] == pytest.approx(90)


def test_hvac_report(db):
    minutes = [(h, m) for h in range(24) for m in range(0, 60, 10)]
    db.execute("UPDATE devices SET expected_interval_s = 600 WHERE external_id IN ('mai-ahu-01', 'chiller-riyadh-01', 'a84041000181c002')")
    put(db, "mai-ahu-01", "fan_running", [(local(h, m), int(7 <= h < 17)) for h, m in minutes])
    put(db, "mai-ahu-01", "valve_position_pct", [(local(h, m), 100 if h < 2 else 40) for h, m in minutes])
    for metric, value in (("chilled_water_supply_temperature_c", 7), ("chilled_water_return_temperature_c", 12)):
        put(db, "chiller-riyadh-01", metric, [(local(h, m), value) for h, m in minutes])
    put(db, "a84041000181c002", "temperature_c", [(local(h, m), 26 if h < 12 else 23) for h, m in minutes])
    put(db, "a84041000181c002", "setpoint_c", [(local(h, m), 23) for h, m in minutes])
    put(db, "a84041000181c002", "hvac_mode", [(local(h, m), 0 if h < 6 else 1) for h, m in minutes])
    r = make(db, "hvac")
    assert row(r, "running", "AHU-1 controller")["run_hours"] == pytest.approx(10)
    valve = row(r, "positions", "AHU-1 controller")
    assert valve["position"] == pytest.approx(45) and valve["open_hours"] == pytest.approx(2)
    assert row(r, "chilled", "Chiller 1 controller")["delta"] == pytest.approx(5)
    assert row(r, "rooms", "Meeting room thermostat")["away_hours"] == pytest.approx(6)  # while off it need not hold the setpoint


def test_streetlights_report_finds_lamps_lit_in_daylight(db):
    db.execute("UPDATE devices SET expected_interval_s = 600 WHERE external_id = 'a84041000181c01a'")
    lit = [(local(h, m), int(h < 5 or h == 12 or h >= 19)) for h in range(24) for m in range(0, 60, 10)]
    put(db, "a84041000181c01a", "lamp_on", lit)
    put(db, "a84041000181c01a", "dimming_pct", [(at, 60 * on) for at, on in lit])
    put(db, "a84041000181c01a", "lamp_energy_kwh", [(local(0), 10), (local(24), 11.5)])
    lamp = make(db, "lighting")["tables"][0]["rows"][0]
    assert lamp["lit_hours"] == pytest.approx(11) and lamp["daylight_hours"] == pytest.approx(1)
    assert lamp["dimming"] == pytest.approx(60) and lamp["energy"] == pytest.approx(1.5)


def test_waste_report_counts_emptying(db):
    put(db, "a84041000181c005", "fill_pct", [(local(h), [20, 40, 60, 80, 5, 25, 45, 10][h // 3]) for h in range(0, 24, 3)])
    put(db, "a84041000181c01b", "weight_kg", [(local(h), 100 if h < 12 else 15) for h in range(24)])
    r = make(db, "waste")
    assert values(r)["emptied"] == 2 and values(r)["collected"] == pytest.approx(85)


def test_operations_report_says_what_was_received(db):
    db.execute("UPDATE devices SET expected_interval_s = 3600, created_at = '2026-01-01' WHERE external_id = 'meter-main-01'")
    put(db, "meter-main-01", "voltage_v", [(local(h), 230) for h in range(12)])
    r = make(db, "operations")
    assert row(r, "data", "Main panel meter")["complete"] == pytest.approx(50)
    assert values(r)["alarms"] == 0 and "acknowledge_min" not in values(r)


def test_nothing_measured_is_said_and_not_shown_as_zero(db):
    for kind in ("energy", "water", "air", "hvac", "lighting", "waste"):
        r = make(db, kind)
        assert r["summary"] == [] and r["tables"] == [] and "no readings" in r["notes"][0]["en"], kind


def test_weeks_begin_on_sunday_and_months_on_the_first():
    assert reports.bounds("week", date(2026, 3, 14)) == (date(2026, 3, 8), date(2026, 3, 15))
    assert reports.bounds("week", date(2026, 3, 15))[0] == date(2026, 3, 15)
    assert reports.bounds("month", date(2026, 12, 25)) == (date(2026, 12, 1), date(2027, 1, 1))


def test_sunrise_and_sunset():
    """Within a few minutes of published times for Riyadh and London; none in a polar night."""
    def near(day, place, zone, rise, set_):
        times = [t.astimezone(ZoneInfo(zone)) for t in sun(day, *place)]
        for t, (h, m) in zip(times, (rise, set_), strict=True):
            assert t.date() == day and abs(t.hour * 60 + t.minute - h * 60 - m) <= 3, (day, t)
    near(date(2026, 6, 21), (24.7136, 46.6753), "Asia/Riyadh", (5, 4), (18, 45))
    near(date(2026, 12, 21), (24.7136, 46.6753), "Asia/Riyadh", (6, 33), (17, 9))
    near(date(2026, 6, 21), (51.5074, -0.1278), "Europe/London", (4, 43), (21, 22))
    assert sun(date(2026, 12, 21), 78, 15) is None


# Files, settings and access --------------------------------------------------------------------------------------------


def test_a_file_opens_safely_and_in_arabic(db):
    db.execute("UPDATE devices SET name_en = '=HYPERLINK(1)', name_ar = '+س' WHERE external_id = 'meter-main-01'")
    steady(db, "meter-main-01", "energy_import_kwh", DAY, 1, 5)
    report = make(db, "energy")
    english, arabic = (reports.as_csv(report, lang) for lang in ("en", "ar"))
    assert arabic.startswith(b"\xef\xbb\xbf")
    lines = list(csv.reader(io.StringIO(english.decode("utf-8-sig"))))
    assert ["Energy used (kWh)", "120.0"] in lines
    assert any(line and line[0] == "'=HYPERLINK(1)" for line in lines) and "'+س" in arabic.decode("utf-8-sig")


def test_settings_and_access(client, login):
    admin, operator, other = login("admin"), login("operator"), login("admin", "farm")
    site = client.get(f"{V1}/sites", headers=admin).json()[0]["id"]
    view = f"{V1}/reports/view/energy?site_id={site}"
    assert client.get(view, headers=operator).status_code == 200 and client.get(view, headers=other).status_code == 404
    assert client.get(f"{view}&day=2999-01-01", headers=admin).status_code == 422
    assert client.post(f"{V1}/reports/export/energy?site_id={site}", headers=other).status_code == 404
    file = client.post(f"{V1}/reports/export/energy?site_id={site}&lang=ar", headers=operator)
    assert file.headers["content-type"].startswith("text/csv") and "attachment" in file.headers["content-disposition"]
    price = {"site_id": site, "utility": "water", "valid_from": "2026-02-01", "price": 7.5}
    assert client.put(f"{V1}/reports/prices", json=price, headers=operator).status_code == 403
    assert client.put(f"{V1}/reports/prices", json=price, headers=other).status_code == 404
    assert client.put(f"{V1}/reports/prices", json=price | {"step_above": 5}, headers=admin).status_code == 422
    assert client.put(f"{V1}/reports/prices", json=price, headers=admin).status_code == 204
    settings = client.get(f"{V1}/reports/settings?site_id={site}", headers=operator).json()
    assert {"utility": "water", "valid_from": "2026-02-01", "price": 7.5, "step_above": None, "step_price": None} in settings["prices"]
    assert client.delete(f"{V1}/reports/prices?site_id={site}&utility=water&valid_from=2026-02-01", headers=admin).status_code == 204
    assert client.put(f"{V1}/reports/limits/{site}/co2_ppm", json={"low": 9, "high": 3}, headers=admin).status_code == 422
    assert client.put(f"{V1}/reports/limits/{site}/co2_ppm", json={"high": 900}, headers=admin).status_code == 204
    limit = next(x for x in client.get(f"{V1}/reports/settings?site_id={site}", headers=admin).json()["limits"] if x["metric"] == "co2_ppm")
    assert limit["high"] == 900 and limit["own"]
    assert client.delete(f"{V1}/reports/limits/{site}/co2_ppm", headers=admin).status_code == 204
    assert client.put(f"{V1}/reports/places/sites/{site}", json={"latitude": 24}, headers=admin).status_code == 422
    assert client.put(f"{V1}/reports/places/sites/{site}", json={"latitude": 24.7136, "longitude": 46.6753}, headers=other).status_code == 404


# By email ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def mailbox(monkeypatch):
    sent = []
    monkeypatch.setattr(report_mail.settings(), "smtp_host", "mail.example")
    monkeypatch.setattr(report_mail, "send_mail", sent.append)
    return sent


def schedule(db, period="day", created="2026-03-01"):
    site, people = site_of(db), db.execute("SELECT id FROM users WHERE email IN ('admin@demo.example', 'viewer@demo.example') ORDER BY email").fetchall()
    return db.execute("""INSERT INTO report_schedules (tenant_id, site_id, kinds, period, send_hour, recipients, created_at)
                         VALUES (%s,%s,'{energy,air}',%s,7,%s,%s) RETURNING *""", [site["tenant_id"], site["id"], period, [p["id"] for p in people], created]).fetchone()


def test_a_report_goes_out_once_after_its_period(db, mailbox):
    steady(db, "meter-main-01", "energy_import_kwh", DAY, 1, 5)
    schedule(db)
    db.execute("""INSERT INTO notification_preferences (user_id, tenant_id, lang) SELECT id, %s, 'ar' FROM users WHERE email = 'viewer@demo.example'
                  ON CONFLICT (user_id, tenant_id) DO UPDATE SET lang = 'ar'""", [site_of(db)["tenant_id"]])
    report_mail.queue_reports(db, local(30, 59))
    waiting = "SELECT period_start FROM report_mails WHERE period_start = '2026-03-10'"
    assert not db.execute(waiting).fetchall()  # the hour has not come
    db.execute("DELETE FROM report_mails")
    for _ in range(2):
        report_mail.queue_reports(db, local(31, 1))
    while report_mail.send_next(db):
        pass
    assert len(mailbox) == 2
    english, arabic = sorted(mailbox, key=lambda m: m["To"])
    assert "Energy used (kWh): 120.0" in english.get_body().get_content() and "day=2026-03-10" in english.get_body().get_content()
    assert [a.get_filename() for a in english.iter_attachments()] == ["energy-day-2026-03-10.csv"]  # nothing was measured for the air
    assert "الطاقة المستهلكة" in arabic.get_body().get_content()
    assert db.execute("SELECT count(*) AS n FROM audit_events WHERE action = 'report.send'").fetchone()["n"] >= 2


def test_after_an_outage_only_the_latest_report_goes_out(db, mailbox):
    schedule(db)
    report_mail.queue_reports(db, local(24 * 5 + 8))
    assert {r["period_start"] for r in db.execute("SELECT * FROM report_mails")} == {date(2026, 3, 14)}


def test_a_new_schedule_does_not_send_the_past_and_a_leaver_gets_nothing(db, mailbox):
    s = schedule(db, "month", created="2026-03-05")
    report_mail.queue_reports(db, NOON)
    assert not db.execute("SELECT 1 FROM report_mails").fetchall()
    db.execute("INSERT INTO report_mails (schedule_id, user_id, period_start) SELECT %s, unnest(recipients), '2026-02-01' FROM report_schedules", [s["id"]])
    db.execute("UPDATE users SET active = false WHERE email = 'viewer@demo.example'")
    while report_mail.send_next(db):
        pass
    assert [m["To"] for m in mailbox] == ["admin@demo.example"]


def test_mail_server_down_or_a_broken_report_does_not_stop_the_queue(db, mailbox, monkeypatch):
    schedule(db)
    report_mail.queue_reports(db, local(31, 1))
    monkeypatch.setattr(report_mail, "send_mail", lambda m: (_ for _ in ()).throw(OSError()))
    assert report_mail.send_next(db)
    monkeypatch.setattr(report_mail, "compose", lambda *a: 1 / 0)
    assert report_mail.send_next(db) and not report_mail.send_next(db)
    assert {(r["status"], r["attempts"]) for r in db.execute("SELECT * FROM report_mails")} == {("pending", 1)}


def test_only_people_of_the_organisation_can_receive(client, login):
    admin, other = login("admin"), login("admin", "farm")
    site = client.get(f"{V1}/sites", headers=admin).json()[0]["id"]
    stranger = client.get(f"{V1}/auth/me", headers=other).json()["id"]
    body = {"site_id": site, "kinds": ["energy"], "period": "week", "recipients": [stranger]}
    assert client.post(f"{V1}/report-schedules", json=body, headers=admin).status_code == 422
    body["recipients"] = [client.get(f"{V1}/auth/me", headers=admin).json()["id"]]
    assert client.post(f"{V1}/report-schedules", json=body, headers=login("operator")).status_code == 403
    made = client.post(f"{V1}/report-schedules", json=body, headers=admin).json()
    assert client.delete(f"{V1}/report-schedules/{made['id']}", headers=other).status_code == 404
    assert client.delete(f"{V1}/report-schedules/{made['id']}", headers=admin).status_code == 204
