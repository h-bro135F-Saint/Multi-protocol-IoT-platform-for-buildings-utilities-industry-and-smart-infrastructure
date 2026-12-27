import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

ADMIN_URL = os.environ.get("TEST_ADMIN_URL", "postgresql://iot:local-db-password@localhost:5432/iot")
TEST_URL = ADMIN_URL.rsplit("/", 1)[0] + "/iot_test"
os.environ["DATABASE_URL"] = TEST_URL
os.environ["DEMO_PASSWORD"] = "demo-password"

from alembic import command
from alembic.config import Config
from app.main import app
from app.network import NetworkUnavailable
from app.seed import seed
from fastapi.testclient import TestClient

from tests.samples import ACCESS

BACKEND = Path(__file__).parent.parent / "backend"
NOW = datetime.now(UTC).replace(microsecond=0)


@pytest.fixture(scope="session")
def database():
    """A separate database, rebuilt with the real migrations. The demo database is never touched."""
    with psycopg.connect(ADMIN_URL, autocommit=True) as conn:
        conn.execute("DROP DATABASE IF EXISTS iot_test WITH (FORCE)")
        conn.execute("CREATE DATABASE iot_test")
    sys.argv = sys.argv[:1]
    command.upgrade(Config(str(BACKEND / "alembic.ini")), "head")
    seed(TEST_URL)
    with psycopg.connect(TEST_URL) as conn:
        # Run in the background it would move the line below which only stored hours count, in the middle of a test.
        conn.execute("SELECT remove_continuous_aggregate_policy('telemetry_hourly')")
        conn.execute("UPDATE collector_access SET id = %s", [ACCESS])
        conn.execute("UPDATE mqtt_logins l SET username = 'login-' || d.external_id FROM devices d WHERE d.id = l.device_id")
    return TEST_URL


@pytest.fixture
def db(database):
    """A connection that starts with no telemetry and whose work is rolled back after the test."""
    with psycopg.connect(database, row_factory=dict_row, options="-c timezone=UTC") as conn:
        conn.execute("""TRUNCATE mqtt_topics, device_commands, device_checks, site_scans, lorawan_links, raw_events, quarantined_messages,
                        telemetry_readings, latest_device_state,
                        rule_states, alarm_events, alarms, work_order_notes, work_orders, work_order_checks,
                        work_order_attachments, work_order_actions, silences, notifications, notification_deliveries,
                        programmes, programme_targets, maintenance_plans, prices, air_limits, report_schedules, report_mails, device_replacements,
                        early_usual, early_findings, early_checked""")
        conn.execute("UPDATE devices SET last_seen_at = NULL")
        conn.execute("UPDATE tenants SET last_work_order = 0")
        yield conn
        conn.rollback()


class FakeNetwork:
    """Stands in for ChirpStack. The real one is exercised by the full stack; see docs/lorawan.md."""

    def __init__(self):
        self.calls, self.down = [], False

    def __getattr__(self, name):
        def record(*args):
            if self.down:
                raise NetworkUnavailable("down for the test")
            self.calls.append((name, args))
        return record


@pytest.fixture(autouse=True)
def lorawan_network(monkeypatch):
    fake = FakeNetwork()
    monkeypatch.setattr("app.devices.network", lambda: fake)
    monkeypatch.setattr("app.commands.network", lambda: fake)
    return fake


@pytest.fixture(scope="session")
def client(database):
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def login(client):
    def do(who="admin", tenant="demo"):
        r = client.post("/api/v1/auth/login",
                        json={"email": f"{who}@{tenant}.example", "password": "demo-password"})
        assert r.status_code == 200, r.text
        client.cookies.clear()
        return {"Authorization": f"Bearer {r.json()['access_token']}"}
    return do


@pytest.fixture
def at():
    return lambda seconds: NOW + timedelta(seconds=seconds)
