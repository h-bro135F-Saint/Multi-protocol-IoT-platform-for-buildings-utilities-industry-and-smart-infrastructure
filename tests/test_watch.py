"""The platform watching itself, and the server's command line."""

from argparse import Namespace
from datetime import UTC, datetime, timedelta

import pytest
from app import accounts, watch
from app.config import settings
from app.manage import _user, add_customer

NOW = datetime.now(UTC)


@pytest.fixture
def mails(monkeypatch):
    sent = []
    monkeypatch.setattr(settings(), "smtp_host", "mail.example")
    monkeypatch.setattr(settings(), "operator_email", "ops@platform.example")
    monkeypatch.setattr(watch, "send_mail", sent.append)
    return sent


def look(db, minutes, connected=True, waiting=0, free=0.5):
    watch.watch(db, connected, waiting, NOW + timedelta(minutes=minutes), free)


def test_a_problem_is_told_once_a_day_and_so_is_its_end(db, mails):
    look(db, 0)
    look(db, 1, connected=False)
    look(db, 2, connected=False)
    assert mails == []  # a moment's break is no news
    look(db, 5, connected=False)
    look(db, 60, connected=False)
    assert len(mails) == 1 and "broker" in mails[0]["Subject"] and mails[0]["To"] == "ops@platform.example"
    look(db, 5 + 24 * 60, connected=False)
    look(db, 6 + 24 * 60)
    assert len(mails) == 3 and "solved" in mails[2]["Subject"]
    assert db.execute("SELECT count(*) AS n FROM system_problems").fetchone()["n"] == 0


def test_a_failed_message_to_the_operator_is_tried_again(db, mails, monkeypatch):
    look(db, 0, free=0.05)
    with monkeypatch.context() as m:
        m.setattr(watch, "send_mail", lambda _: (_ for _ in ()).throw(ConnectionRefusedError()))
        look(db, 5, free=0.05)
    look(db, 6, free=0.05)
    assert len(mails) == 1 and "5.0%" in mails[0].get_content()


def test_missing_backups_are_noticed(db, monkeypatch):
    monkeypatch.setattr(settings(), "backup_hours", 26)
    found = lambda hours: set(watch.problems(db, NOW + timedelta(hours=hours), True, 0, 0.5))
    db.execute("DELETE FROM backups")
    db.execute("INSERT INTO backups (kind, ok, finished_at) VALUES ('backup', true, %s), ('restore_test', true, %s), ('backup', false, now())", [NOW, NOW])
    assert found(25) == set()
    assert found(27) == {"backup"}
    assert found(36 * 24) == {"backup", "restore_test"}


def test_old_messages_go_only_when_asked(db, monkeypatch, at):
    d = db.execute("SELECT id, tenant_id FROM devices LIMIT 1").fetchone()
    for i, age in enumerate((400, 10)):
        db.execute("""INSERT INTO raw_events (tenant_id, device_id, event_id, topic, payload, adapter_version, observed_at, received_at, status)
                      VALUES (%s,%s,%s,'t','p','v', now(), now() - make_interval(days => %s), 'accepted')""", [d["tenant_id"], d["id"], str(i), age])
    left = lambda: db.execute("SELECT count(*) AS n FROM raw_events").fetchone()["n"]
    watch.tidy(db)
    assert left() == 2
    monkeypatch.setattr(settings(), "raw_message_days", 365)
    watch.tidy(db)
    assert left() == 1


def test_a_new_customer_from_the_command_line(db):
    link = add_customer(db, Namespace(slug="acme", name_en="Acme", name_ar="أكمي", site_en="Office", site_ar="المكتب", timezone="Asia/Riyadh",
                                      admin_name="Sara", admin_email="Sara@Acme.example"))
    row = accounts._open_link(db, link.split("#")[1])
    assert row["kind"] == "invite" and row["email"] == "sara@acme.example" and row["tenant_id"] == _user(db, "sara@acme.example")["tenant_id"]
    with pytest.raises(SystemExit):
        _user(db, "nobody@acme.example")


def test_the_status_page_says_little(client):
    r = client.get("/status")
    assert r.status_code in (200, 503) and set(r.json()) == {"status"}
