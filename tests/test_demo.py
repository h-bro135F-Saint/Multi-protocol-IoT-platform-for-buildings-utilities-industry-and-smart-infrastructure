"""The public demo without a broker: see docs/vercel.md. Each test's work is rolled back, so one connection plays the pool."""

import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime

import pytest
from app import demo
from app.config import DEV_SECRET, Settings
from app.db import make_pool

V1 = "/api/v1"


class OnePool:
    def __init__(self, conn):
        self.conn = conn

    @contextmanager
    def connection(self, timeout=None):
        with self.conn.transaction():
            yield self.conn


@pytest.fixture
def pool(db, monkeypatch):
    monkeypatch.setattr("app.commands.network", demo.DemoNetwork)
    db.execute("DELETE FROM worker_heartbeat")
    return OnePool(db)


def test_a_round_makes_every_device_report_once(db, pool, monkeypatch):
    monkeypatch.setattr(demo, "SILENT_AT", range(0))
    assert demo.live(pool)
    # Other tests leave a device behind that the demo does not know.
    quiet = db.execute("SELECT external_id FROM devices WHERE last_seen_at IS NULL AND external_id = ANY(%s)", [list(demo.KNOWN)])
    assert quiet.fetchall() == []
    assert db.execute("SELECT reason FROM quarantined_messages").fetchall() == []
    assert db.execute("SELECT error FROM raw_events WHERE status = 'rejected'").fetchall() == []
    assert not demo.live(pool), "another round comes only after a while"


def test_a_lamp_obeys_a_command(db, pool):
    lamp = db.execute("SELECT id, tenant_id FROM devices WHERE external_id = 'a84041000181c004'").fetchone()
    person = db.execute("SELECT user_id FROM user_tenant_roles WHERE tenant_id = %s AND role = 'admin'", [lamp["tenant_id"]]).fetchone()
    from app.commands import request_command
    request_command(db, lamp["tenant_id"], person["user_id"], lamp["id"], "dimming", "1", 40, "test", 3600)
    demo.live(pool)
    assert db.execute("SELECT status FROM device_commands").fetchone()["status"] == "acknowledged"
    assert db.execute("SELECT value FROM latest_device_state WHERE device_id = %s AND metric = 'dimming_pct' AND channel = '1'",
                      [lamp["id"]]).fetchone()["value"] == 40


def test_missing_hours_are_filled_in_once_and_raise_nothing(db, pool, monkeypatch):
    monkeypatch.setattr(demo, "WEEKS_S", 2 * demo.DAY)
    monkeypatch.setattr(demo, "RECENT_STEP", 3 * 3600)
    monkeypatch.setattr(demo, "WEEKS_STEP", 6 * 3600)
    now = time.time()
    times = [t for t, _ in demo.missing(db, now)]
    assert 9 <= len(times) <= 13 and times[0] <= now - demo.NOT_YET_S
    assert demo.fill(pool, 60) == 0
    assert demo.missing(db, now) == []
    assert db.execute("SELECT count(*) AS n FROM alarms").fetchone()["n"] == 0
    newest = db.execute("SELECT max(observed_at) AS at FROM telemetry_readings").fetchone()["at"]
    assert (datetime.now(UTC) - newest).total_seconds() >= demo.NOT_YET_S - 60


def test_only_one_copy_plays_at_a_time(db, pool, database):
    other = make_pool(database, 1)
    other.open()
    try:
        with other.connection() as conn:
            assert demo._begin(conn, demo.LIVE_LOCK)
            assert not demo.live(pool)
    finally:
        other.close()


def test_a_visitor_cannot_lock_the_others_out(client, login, monkeypatch):
    assert client.get(f"{V1}/demo/warm").status_code == 404
    admin = login()
    monkeypatch.setattr("app.main.settings", lambda: Settings(demo_live=True))
    assert client.put(f"{V1}/auth/password", json={}, headers=admin).status_code == 403
    assert client.post(f"{V1}/people", json={}, headers=admin).status_code == 403
    assert client.get(f"{V1}/people", headers=admin).status_code == 200


def test_a_known_password_is_refused_on_a_public_address():
    good = dict(environment="public-demo", jwt_secret="x" * 40, data_key="y" * 40, demo_live=True)
    Settings(**good, demo_password="long-enough-password")
    for wrong in (dict(demo_password="demo-password", demo_live=False), dict(demo_password="short"), dict(jwt_secret=DEV_SECRET)):
        with pytest.raises(ValueError):
            Settings(**(good | wrong))


def test_the_warm_up_waits_for_a_round_that_is_still_going(pool, monkeypatch):
    monkeypatch.setattr(demo, "live", lambda pool: False)
    player = demo.Player(pool)
    player.busy.acquire()
    assert player.turn() == {"played": False}, "a dashboard does not wait"
    threading.Timer(0.3, player.busy.release).start()
    assert player.turn(wait=10) == {"played": False, "still_to_fill": None}
    player.busy.acquire()
    player.waiting.acquire()
    assert player.turn(wait=10) == {"played": False}, "a second one does not wait"


def test_history_reaches_no_further_back_than_a_device_clock_is_trusted(db, pool, monkeypatch):
    monkeypatch.setattr(demo, "RECENT_S", 0)
    monkeypatch.setattr(demo, "WEEKS_STEP", 12 * 3600)
    assert demo.fill(pool, 60) == 0
    assert demo.missing(db, time.time()) == []


def test_hours_are_not_played_forever_when_a_visitor_removed_the_device_that_shows_them(db, pool, monkeypatch):
    monkeypatch.setattr(demo, "WEEKS_S", 2 * demo.DAY)
    monkeypatch.setattr(demo, "RECENT_STEP", 6 * 3600)
    monkeypatch.setattr(demo, "WEEKS_STEP", 6 * 3600)
    db.execute("UPDATE devices SET retired_at = now() WHERE external_id = 'a84041000181c001'")
    tried: set = set()
    assert demo.fill(pool, 60, tried) == 0 and tried
    played = []
    monkeypatch.setattr(demo, "_play", lambda *args, **kwargs: played.append(args))
    assert demo.fill(pool, 60, tried) == 0
    assert not played
