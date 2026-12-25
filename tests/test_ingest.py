import json

import pytest
from app.engine import check_offline
from app.ingest import ingest

from tests.samples import SAMPLES, TANK, direct, edge, tank


def device(db, external_id):
    return db.execute("SELECT * FROM devices WHERE external_id = %s", [external_id]).fetchone()


def latest(db, external_id, metric):
    return db.execute("""SELECT l.* FROM latest_device_state l JOIN devices d ON d.id = l.device_id
                         WHERE d.external_id = %s AND metric = %s""", [external_id, metric]).fetchone()


def alarms(db):
    return db.execute("SELECT * FROM alarms ORDER BY opened_at").fetchall()


def jobs(db):
    return db.execute("SELECT * FROM work_orders ORDER BY number").fetchall()


def feed(db, now, *readings):
    """readings: (seconds, percent)"""
    for seconds, percent in readings:
        assert ingest(db, *tank(percent, f"t{seconds}", now(seconds)), now(seconds)) == "accepted"


def test_all_nine_families_share_one_path(db, at):
    for ext, (_, build, expected) in SAMPLES.items():
        assert ingest(db, *build("e1", at(0)), at(1)) == "accepted", ext
        count = db.execute("SELECT count(*) AS n FROM telemetry_readings WHERE device_id = %s",
                           [device(db, ext)["id"]]).fetchone()["n"]
        assert count == len(expected)
    assert len({family for family, *_ in SAMPLES.values()}) == 9


def test_same_event_is_stored_once_but_equal_values_are_kept(db, at):
    assert ingest(db, *tank(50, "a", at(0)), at(0)) == "accepted"
    assert ingest(db, *tank(50, "a", at(0)), at(5)) == "duplicate"
    assert ingest(db, *tank(50, "b", at(10)), at(10)) == "accepted"
    rows = db.execute("SELECT * FROM telemetry_readings WHERE metric = 'level_pct'").fetchall()
    assert [r["observed_at"] for r in rows] == [at(0), at(10)]
    assert db.execute("SELECT duplicate_count FROM raw_events WHERE event_id='a'").fetchone()["duplicate_count"] == 1


def test_late_message_is_history_not_current(db, at):
    feed(db, at, (0, 60))
    assert ingest(db, *tank(10, "late", at(-100)), at(1)) == "accepted"
    assert latest(db, TANK, "level_pct")["value"] == pytest.approx(60)
    assert device(db, TANK)["last_seen_at"] == at(0)


def test_undecodable_message_is_kept_as_rejected(db, at):
    topic, payload = tank(50, "x", at(0))
    broken = payload.replace(b'"fPort": 2', b'"fPort": 9')
    assert ingest(db, topic, broken, at(0)) == "rejected"
    raw = db.execute("SELECT * FROM raw_events").fetchone()
    assert raw["status"] == "rejected" and "fPort" in raw["error"]
    assert latest(db, TANK, "level_pct") is None


def test_future_timestamp_is_rejected(db, at):
    assert ingest(db, *tank(50, "f", at(3600)), at(0)) == "rejected"


@pytest.mark.parametrize("topic,payload", [
    ("devices/nobody/telemetry", b'{"event_id": "e", "observed_at": "2026-01-01T00:00:00Z"}'),
    ("devices/nobody/telemetry", b"\x00\xff{"),
    ("edge/stranger/modbus/meter-main-01", b"{"),
    ("devices/a\x00b/telemetry", b"{"),
])
def test_unknown_or_garbled_is_quarantined(db, at, topic, payload):
    assert ingest(db, topic, payload, at(0)) == "quarantined"
    assert db.execute("SELECT count(*) AS n FROM raw_events").fetchone()["n"] == 0


def test_damaged_message_is_shown_on_its_device(db, at):
    assert ingest(db, "devices/iot-gw-riyadh-01/telemetry", b"\x00\xff{", at(0)) == "rejected"
    raw = db.execute("SELECT * FROM raw_events").fetchone()
    assert raw["device_id"] == device(db, "iot-gw-riyadh-01")["id"] and raw["payload"] == "\\x00\\xff{"
    assert device(db, "iot-gw-riyadh-01")["last_seen_at"] is None


def test_edge_collector_cannot_speak_for_devices_not_linked_to_it(db, at):
    topic, payload = edge("modbus", "meter-main-01", "e", at(0), edge_id="stranger", function=4, start=0,
                          registers=[1] * 9)
    assert ingest(db, topic, payload, at(0)) == "quarantined"


def test_low_tank_raises_one_alarm_and_one_job(db, at):
    feed(db, at, (0, 40), (10, 19), (20, 18), (40, 17), (60, 16))
    assert alarms(db) == []  # below 20 % for only 50 seconds
    feed(db, at, (70, 15), (80, 14), (90, 13))
    [alarm] = alarms(db)
    [job] = jobs(db)
    assert (alarm["status"], alarm["work_order_id"], job["status"], job["priority"]) == \
        ("active", job["id"], "open", "high")
    assert alarm["trigger_value"] == pytest.approx(15)


def test_one_noisy_sample_does_not_alarm(db, at):
    feed(db, at, (0, 19), (30, 40), (60, 19), (100, 19), (110, 40))
    assert alarms(db) == []


def test_silence_is_not_counted_as_continuously_low(db, at):
    feed(db, at, (0, 19), (300, 19))
    assert alarms(db) == []


def test_clears_only_past_the_clear_level_and_leaves_the_job_open(db, at):
    feed(db, at, *[(s, 15) for s in range(0, 70, 10)], (70, 22), (80, 19), (90, 24.9))
    assert [a["status"] for a in alarms(db)] == ["active"]
    feed(db, at, (100, 26))
    assert alarms(db)[0]["status"] == "cleared"
    assert jobs(db)[0]["status"] == "open"


def test_returning_problem_joins_the_unfinished_job(db, at):
    low = lambda start: [(s, 15) for s in range(start, start + 70, 10)]
    feed(db, at, *low(0), (70, 30), *low(80))
    assert len(alarms(db)) == 2 and len(jobs(db)) == 1
    db.execute("UPDATE work_orders SET status = 'closed'")
    feed(db, at, (150, 30), *low(160))
    assert len(alarms(db)) == 3 and [j["number"] for j in jobs(db)] == [1, 2]


def test_impossible_value_never_alarms(db, at):
    # 9.9 m is below the tank floor, so the level comes out negative
    from tests.samples import lorawan
    for s in range(0, 100, 10):
        ingest(db, *lorawan(TANK, 2, "26ac57", f"n{s}", at(s)), at(s))
    assert latest(db, TANK, "level_pct")["quality"] == "out_of_range"
    assert alarms(db) == []


def test_old_history_does_not_alarm(db, at):
    for s in range(-7200, -7000, 10):
        ingest(db, *tank(10, f"h{s}", at(s)), at(0))
    assert alarms(db) == []


def test_silent_device_alarm_is_separate_and_clears(db, at):
    feed(db, at, (0, 50))
    check_offline(db, at(55))
    assert alarms(db) == []
    check_offline(db, at(65))
    check_offline(db, at(70))
    [alarm] = alarms(db)
    assert alarm["trigger_value"] is None
    feed(db, at, (80, 50))
    check_offline(db, at(81))
    assert alarms(db)[0]["status"] == "cleared" and len(jobs(db)) == 1


def test_never_connected_device_is_not_called_silent(db, at):
    check_offline(db, at(99999))
    assert alarms(db) == []


def test_two_channel_controller_keeps_channels_apart(db, at):
    ext = "a84041000181c004"
    ingest(db, *SAMPLES[ext][1]("e", at(0)), at(0))
    rows = db.execute("SELECT channel, value FROM latest_device_state WHERE metric='lamp_on' ORDER BY 1").fetchall()
    assert [(r["channel"], r["value"]) for r in rows] == [("1", 1), ("2", 0)]


def test_stored_envelope_keeps_payload_and_version(db, at):
    topic, payload = direct("iot-gw-riyadh-01", "e", at(0), uptime_s=3600)
    ingest(db, topic, payload, at(2))
    raw = db.execute("SELECT * FROM raw_events").fetchone()
    assert json.loads(raw["payload"])["uptime_s"] == 3600
    assert raw["adapter_version"] == "gateway_iot_industrial-v1"
    assert (raw["observed_at"], raw["received_at"]) == (at(0), at(2))
