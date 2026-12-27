"""Rules with schedules and more conditions, silences, escalation, the work order lifecycle, and notifications."""

import base64
import io
import json
import smtplib
import uuid
from datetime import UTC, datetime, time, timedelta

import http_ece
import psycopg
import pytest
import requests
from app import notifications
from app.config import settings
from app.engine import check_offline, follow_up, in_schedule
from app.ingest import ingest
from app.notifications import deliver_next
from app.work import check_deadlines
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from PIL import Image
from psycopg.rows import dict_row

from tests.samples import GATEWAY, TANK, gateway_stats, tank

V1 = "/api/v1"
NAMES = {"name_en": "x", "name_ar": "x"}


def rows(db, sql, *args):
    return db.execute(sql, args).fetchall()


def drain(db, at, start=0, seconds=80, percent=15):
    for s in range(start, start + seconds, 10):
        ingest(db, *tank(percent, f"op{s}-{percent}", at(s)))


def low_rule(db):
    return db.execute("""SELECT r.* FROM rules r JOIN tenants t ON t.id = r.tenant_id
                         WHERE t.slug = 'demo' AND r.name_en = 'Low tank level'""").fetchone()


# Rules ----------------------------------------------------------------------------------------------------------------

# Riyadh is three hours ahead of UTC. 2026-01-05 is a Monday.
@pytest.mark.parametrize("days, start, end, when, expected", [
    (None, None, None, "2026-01-05T03:00", True),
    ([1], None, None, "2026-01-05T20:59", True), ([1], None, None, "2026-01-05T21:00", False),  # Tuesday 00:00 there
    (None, time(8), time(17), "2026-01-05T05:00", True), (None, time(8), time(17), "2026-01-05T04:59", False),
    (None, time(8), time(17), "2026-01-05T14:00", False),
    ([1], time(22), time(6), "2026-01-05T19:00", True), ([1], time(22), time(6), "2026-01-06T02:59", True),
    ([1], time(22), time(6), "2026-01-06T03:00", False), ([1], time(22), time(6), "2026-01-05T02:00", False),
    (None, time(0), time(0), "2026-01-05T12:00", True),
])
def test_schedule_uses_the_sites_own_time(db, days, start, end, when, expected):
    site = db.execute("SELECT id FROM sites LIMIT 1").fetchone()["id"]
    rule = {"active_days": days, "active_from": start, "active_to": end}
    assert in_schedule(db, rule, site, datetime.fromisoformat(when).replace(tzinfo=UTC)) is expected


def test_outside_its_hours_a_rule_opens_nothing_but_still_clears(db, at):
    today = db.execute("SELECT extract(isodow FROM %s AT TIME ZONE 'Asia/Riyadh')::int AS d", [at(0)]).fetchone()["d"]
    others = [d for d in range(1, 8) if d != today and d != today % 7 + 1]
    db.execute("UPDATE rules SET active_days = %s", [others])
    drain(db, at)
    assert not rows(db, "SELECT 1 FROM alarms")
    db.execute("UPDATE rules SET active_days = NULL")
    drain(db, at, 80)
    db.execute("UPDATE rules SET active_days = %s", [others])
    drain(db, at, 200, 10, percent=60)
    assert [a["status"] for a in rows(db, "SELECT status FROM alarms")] == ["cleared"]


def test_every_condition_has_to_hold(db, at):
    """Low level alone is not enough when the rule also wants another sensor hot."""
    now, at = at, lambda s: now(s - 420)
    rule, tenant = low_rule(db), low_rule(db)["tenant_id"]
    other = db.execute("SELECT id FROM devices WHERE tenant_id = %s AND external_id <> %s AND expected_interval_s = 10 LIMIT 1",
                       [tenant, TANK]).fetchone()["id"]
    db.execute("""INSERT INTO rule_conditions (tenant_id, rule_id, position, device_id, metric, comparator, threshold, clear_threshold)
                  VALUES (%s,%s,0,%s,'temperature_c','gt',30,28)""", [tenant, rule["id"], other])

    def other_says(value, seconds, quality="good"):
        db.execute("""INSERT INTO latest_device_state (device_id, tenant_id, metric, channel, value, unit, quality, observed_at)
                      VALUES (%s,%s,'temperature_c','',%s,'°C',%s,%s) ON CONFLICT (device_id, metric, channel)
                      DO UPDATE SET value = excluded.value, quality = excluded.quality, observed_at = excluded.observed_at""",
                   [other, tenant, value, quality, at(seconds)])

    def status():
        return [a["status"] for a in rows(db, "SELECT status FROM alarms")]
    drain(db, at)
    assert status() == []  # nothing known about the other reading
    other_says(35, 80, "sensor_fault")
    drain(db, at, 80)
    assert status() == []
    other_says(25, 160)
    drain(db, at, 160)
    assert status() == []
    other_says(35, 300)
    drain(db, at, 240)
    assert status() == ["active"]
    other_says(29, 320)
    drain(db, at, 320, 10)
    assert status() == ["active"]  # between the two limits
    drain(db, at, 400, 10)
    assert status() == ["active"]  # too old to say it has recovered
    other_says(25, 410)
    drain(db, at, 410, 10)
    assert status() == ["cleared"]


def test_rule_with_everything_is_saved_and_returned(client, login):
    h = login()
    device = next(d for d in client.get(f"{V1}/devices", headers=h).json() if d["external_id"] == TANK)["id"]
    person = client.get(f"{V1}/technicians", headers=h).json()[0]["id"]
    limits = {"metric": "level_pct", "comparator": "lt", "threshold": 1, "clear_threshold": 2}
    body = {**NAMES, "kind": "threshold", "device_id": device, **limits, "severity": "info", "active_days": [5, 1, 1],
            "active_from": "08:00", "active_to": "17:30", "escalate_after_s": 600, "assignee_id": person, "photo_required": True,
            "checklist": [{"en": "Look", "ar": "انظر"}], "also": [{**limits, "device_id": device, "metric": "battery_pct"}]}
    made = client.post(f"{V1}/rules", json=body, headers=h).json()
    assert (made["active_days"], made["active_from"], made["also"], made["checklist"]) == \
        ([1, 5], "08:00:00", body["also"], body["checklist"])
    client.put(f"{V1}/rules/{made['id']}", json={**body, "also": []}, headers=h)
    saved = next(r for r in client.get(f"{V1}/rules", headers=h).json() if r["id"] == made["id"])
    assert saved["also"] == [] and saved["enabled"]
    for wrong in ({"active_to": None}, {"active_days": [8]}, {"escalate_after_s": 5}, {"checklist": [{"en": " ", "ar": "x"}]},
                  {"also": [{**limits, "device_id": device, "clear_threshold": 0}]}, {"also": body["also"] * 5}):
        assert client.post(f"{V1}/rules", json={**body, **wrong}, headers=h).status_code == 422, wrong
    client.patch(f"{V1}/rules/{made['id']}", json={"enabled": False}, headers=h)


def test_maintenance_silences_an_asset_and_what_is_inside_it(db, at):
    rule = low_rule(db)
    user = db.execute("SELECT user_id FROM user_tenant_roles WHERE tenant_id = %s LIMIT 1", [rule["tenant_id"]]).fetchone()["user_id"]
    tank_asset = db.execute("SELECT * FROM assets WHERE id = %s", [rule["asset_id"]]).fetchone()
    above = db.execute("INSERT INTO assets (tenant_id, site_id, asset_type, name_en, name_ar) VALUES (%s,%s,'building','B','ب') RETURNING id",
                       [rule["tenant_id"], tank_asset["site_id"]]).fetchone()["id"]
    db.execute("UPDATE assets SET parent_id = %s WHERE id = %s", [above, rule["asset_id"]])
    db.execute("INSERT INTO silences (tenant_id, asset_id, reason, created_by, until) VALUES (%s,%s,'Cleaning',%s,%s)",
               [rule["tenant_id"], above, user, at(75)])
    drain(db, at)
    assert not rows(db, "SELECT 1 FROM alarms")
    check_offline(db, at(-10))
    drain(db, at, 80, 10)  # over, and the level is still low: no new wait
    assert len(rows(db, "SELECT 1 FROM alarms")) == 1


def test_silent_gateway_is_one_alarm_and_not_one_for_each_device(db, at):
    gateway = db.execute("SELECT id FROM devices WHERE external_id = %s", [GATEWAY]).fetchone()["id"]
    db.execute("UPDATE devices SET last_seen_at = NULL")

    def names(status):
        return {r["external_id"] for r in rows(db, """SELECT external_id FROM alarms a JOIN devices d ON d.id = a.device_id
                                                      WHERE a.status = %s""", status)}
    ingest(db, *gateway_stats(GATEWAY, at(0), 5, 5, 0))
    ingest(db, *tank(60, "last", at(0)))
    db.execute("UPDATE devices SET last_seen_at = %s WHERE id = %s OR external_id = %s", [at(0), gateway, TANK])
    check_offline(db, at(61))
    assert names("active") == {GATEWAY}
    db.execute("UPDATE devices SET last_seen_at = %s WHERE id = %s", [at(100), gateway])
    check_offline(db, at(101))
    assert (names("cleared"), names("active")) == ({GATEWAY}, {TANK})  # the gateway is back, the sensor is not


def test_device_silence_is_not_hidden_when_no_rule_watches_the_gateway(db, at):
    device = db.execute("SELECT id FROM devices WHERE external_id = %s", [TANK]).fetchone()["id"]
    db.execute("UPDATE rules SET device_id = %s WHERE kind = 'offline' AND tenant_id = %s", [device, low_rule(db)["tenant_id"]])
    db.execute("UPDATE devices SET last_seen_at = NULL")
    db.execute("UPDATE devices SET last_seen_at = %s WHERE external_id IN (%s, %s)", [at(0), TANK, GATEWAY])
    check_offline(db, at(61))
    assert len(rows(db, "SELECT 1 FROM alarms")) == 1


# Notifications, escalation and deadlines ---------------------------------------------------------------------------------


def told(db):
    return sorted((r["email"].split("@")[0], r["kind"]) for r in rows(
        db, "SELECT u.email, n.kind FROM notifications n JOIN users u ON u.id = n.user_id"))


def technician(db, tenant):
    return db.execute("SELECT user_id FROM user_tenant_roles WHERE tenant_id = %s AND role = 'technician'", [tenant]).fetchone()["user_id"]


def test_the_right_people_are_told_once(db, at):
    rule = low_rule(db)
    db.execute("""UPDATE rules SET escalate_after_s = 300, assignee_id = %s, photo_required = true,
                  checklist = '[{"en":"Open the valve","ar":"افتح الصمام"}]' WHERE id = %s""", [technician(db, rule["tenant_id"]), rule["id"]])
    drain(db, at)
    first = [("admin", "alarm_opened"), ("operator", "alarm_opened"), ("technician", "job_assigned")]
    assert told(db) == first
    job = db.execute("SELECT * FROM work_orders").fetchone()
    assert job["assignee_id"] and job["photo_required"] and job["resolve_by"] - job["created_at"] == timedelta(hours=4)
    assert [c["text_ar"] for c in rows(db, "SELECT text_ar FROM work_order_checks")] == ["افتح الصمام"]
    follow_up(db, at(200))
    assert told(db) == first
    for _ in range(2):
        follow_up(db, datetime.now(UTC) + timedelta(seconds=400))
    escalated = [(who, "alarm_escalated") for who in ("admin", "operator", "technician")]
    assert told(db) == sorted(first + escalated)
    for _ in range(2):
        check_deadlines(db, at(2000))
    assert told(db) == sorted(first + escalated + [(who, "job_respond_late") for who in ("admin", "operator", "technician")])


def test_acknowledged_alarm_is_not_escalated(db, at):
    db.execute("UPDATE rules SET escalate_after_s = 300")
    drain(db, at)
    db.execute("UPDATE alarms SET status = 'acknowledged'")
    follow_up(db, at(9000))
    assert "alarm_escalated" not in {kind for _, kind in told(db)}


def test_snoozed_alarm_comes_back(db, at):
    db.execute("UPDATE rules SET escalate_after_s = 300, assignee_id = NULL")
    drain(db, at)
    db.execute("UPDATE alarms SET snoozed_until = %s, escalate_at = %s", [at(1000), at(1300)])
    follow_up(db, at(900))
    assert {kind for _, kind in told(db)} == {"alarm_opened"}
    follow_up(db, at(1001))
    assert {kind for _, kind in told(db)} == {"alarm_opened", "alarm_reminder"}
    follow_up(db, at(1301))
    assert "alarm_escalated" in {kind for _, kind in told(db)}


class Mailbox:
    """Stands in for the mail server. The full stack uses a real one."""
    def __init__(self):
        self.mails, self.trouble = [], None

    def __call__(self, *args, **kwargs):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def send_message(self, mail):
        if self.trouble:
            raise self.trouble
        self.mails.append(mail)


@pytest.fixture
def mailbox(monkeypatch):
    box = Mailbox()
    monkeypatch.setattr(settings(), "smtp_host", "mail.example")
    monkeypatch.setattr(settings(), "smtp_security", "none")
    monkeypatch.setattr(notifications.smtplib, "SMTP", box)
    return box


def due(db):
    db.execute("UPDATE notification_deliveries SET next_at = now()")
    while deliver_next(db):
        pass
    return {(r["channel"], r["status"], r["error"]) for r in rows(db, "SELECT * FROM notification_deliveries")}


def test_email_in_the_readers_language_gathers_what_is_due(db, at, mailbox):
    rule = low_rule(db)
    db.execute("UPDATE rules SET name_en = E'Low\r\nBcc: someone@else.example', assignee_id = NULL WHERE id = %s", [rule["id"]])
    db.execute("DELETE FROM user_tenant_roles WHERE role = 'admin' AND tenant_id = %s", [rule["tenant_id"]])
    operator = db.execute("SELECT id FROM users WHERE email = 'operator@demo.example'").fetchone()["id"]
    drain(db, at)
    assert due(db) == {("email", "sent", None)}
    [mail] = mailbox.mails
    assert mail["To"] == "operator@demo.example" and mail["Bcc"] is None
    assert mail["Subject"].startswith("New alarm: Low Bcc: someone@else.example: ")
    assert "http://localhost:3000/alarms" in mail.get_content()

    db.execute("INSERT INTO notification_preferences VALUES (%s,%s,true,true,'warning','ar')", [operator, rule["tenant_id"]])
    drain(db, at, 100, 10, percent=60)
    drain(db, at, 110)
    follow_up(db, at(0))
    db.execute("UPDATE alarms SET escalate_at = %s WHERE status = 'active'", [at(0)])
    follow_up(db, at(300))
    due(db)
    assert mailbox.mails[1]["Subject"] == "2 إشعارات" and "إنذار جديد: انخفاض مستوى الخزان" in mailbox.mails[1].get_content()


def test_preferences_limit_alarms_but_not_a_persons_own_work(db, at, mailbox):
    tenant = low_rule(db)["tenant_id"]
    db.execute("UPDATE rules SET severity = 'warning', assignee_id = %s", [technician(db, tenant)])
    db.execute("""INSERT INTO notification_preferences (user_id, tenant_id, email, min_severity)
                  SELECT user_id, tenant_id, role <> 'admin', 'critical' FROM user_tenant_roles WHERE tenant_id = %s""", [tenant])
    drain(db, at)
    assert len(told(db)) == 3  # the dashboard shows everything
    due(db)
    assert [m["To"] for m in mailbox.mails] == ["technician@demo.example"]
    assert "http://localhost:3000/jobs?id=" in mailbox.mails[0].get_content()


def test_mail_trouble_is_tried_again_and_refusal_is_not(db, at, mailbox):
    drain(db, at)
    mailbox.trouble = OSError("down")
    for _ in range(3):
        assert due(db) == {("email", "pending", "no_answer")}
    mailbox.trouble = smtplib.SMTPRecipientsRefused({"x": (550, b"no such user")})
    assert due(db) == {("email", "failed", "refused")}
    mailbox.trouble = OSError("down")
    db.execute("UPDATE notification_deliveries SET status = 'pending', attempts = 0")
    for _ in range(6):
        state = due(db)
    assert state == {("email", "failed", "no_answer")}
    db.execute("UPDATE notification_deliveries SET status = 'pending'")
    db.execute("UPDATE notifications SET created_at = now() - interval '25 hours'")
    assert due(db) == {("email", "failed", "too_old")}


def test_a_message_that_cannot_be_built_does_not_hold_up_the_others(db, at, mailbox):
    db.execute("UPDATE users SET email = E'bad\naddress' WHERE email = 'operator@demo.example'")
    drain(db, at)
    assert due(db) == {("email", "pending", "no_answer"), ("email", "sent", None)}
    assert len(mailbox.mails) == 2


def test_someone_who_lost_access_gets_nothing_more(db, at, mailbox):
    drain(db, at)
    db.execute("UPDATE users SET active = false")
    assert due(db) == {("email", "failed", "not_wanted")} and not mailbox.mails


def test_push_is_encrypted_for_the_phone_and_gone_phones_are_forgotten(db, at, monkeypatch, tmp_path):
    """The message service is simulated, the encryption is not: the message is opened with the phone's own key."""
    from app import certificates
    monkeypatch.setattr(settings(), "push_folder", str(tmp_path))
    for cached in (notifications._public_key, notifications._signer):
        cached.cache_clear()
    certificates.push_key()
    first = (tmp_path / "push.key").read_bytes()
    certificates.push_key()
    assert (tmp_path / "push.key").read_bytes() == first
    phone, secret = ec.generate_private_key(ec.SECP256R1()), b"0123456789abcdef"
    public = phone.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    tenant = low_rule(db)["tenant_id"]
    operator = db.execute("SELECT id FROM users WHERE email = 'operator@demo.example'").fetchone()["id"]
    for path in ("mine", "old"):
        db.execute("INSERT INTO push_subscriptions (user_id, tenant_id, endpoint, p256dh, auth) VALUES (%s,%s,%s,%s,%s)",
                   [operator, tenant, f"https://fcm.googleapis.com/fcm/send/{path}",
                    *(base64.urlsafe_b64encode(b).decode().rstrip("=") for b in (public, secret))])
    sent = {}

    def post(self, url, data=None, headers=None, **_):
        sent[url.rsplit("/", 1)[1]] = (data, headers)
        answer = requests.Response()
        answer.status_code = 410 if url.endswith("old") else 201
        return answer
    monkeypatch.setattr(requests.Session, "post", post)
    drain(db, at)
    assert due(db) == {("push", "sent", None)}
    data, headers = sent["mine"]
    message = json.loads(http_ece.decrypt(data, private_key=phone, auth_secret=secret))
    assert (message["title"], message["url"]) == ("New alarm", "/alarms") and "Low tank level" in message["body"]
    assert headers["Authorization"].startswith("vapid t=")
    assert [r["endpoint"][-4:] for r in rows(db, "SELECT endpoint FROM push_subscriptions")] == ["mine"]
    for cached in (notifications._public_key, notifications._signer):
        cached.cache_clear()


def test_phone_address_must_be_a_browser_makers_service(client, login, monkeypatch):
    monkeypatch.setattr(notifications, "_public_key", lambda: "key")
    keys = {"p256dh": "A" * 87, "auth": "B" * 22}
    for bad in ("http://fcm.googleapis.com/x", "https://localhost/x", "https://fcm.googleapis.com.evil.example/x",
                "https://fcm.googleapis.com:8443/x", "https://a@fcm.googleapis.com/x", "https://evilpush.apple.com/x", "https://[x"):
        r = client.post(f"{V1}/notifications/phones", json={"endpoint": bad, **keys}, headers=login())
        assert r.status_code == 422, bad
    good = {"endpoint": f"https://updates.push.services.mozilla.com/{uuid.uuid4()}"}
    assert client.post(f"{V1}/notifications/phones", json={**good, **keys}, headers=login()).status_code == 204
    assert client.post(f"{V1}/notifications/phones/remove", json=good, headers=login("viewer")).status_code == 204
    with psycopg.connect(settings().database_url) as conn:
        assert conn.execute("SELECT count(*) FROM push_subscriptions WHERE endpoint = %s", [good["endpoint"]]).fetchone()[0] == 1
        conn.execute("DELETE FROM push_subscriptions")


def test_each_person_sees_only_their_own_notifications(client, login):
    before = client.get(f"{V1}/notifications", headers=login("viewer")).json()["unread"]
    assert client.post(f"{V1}/notifications/test", headers=login("viewer")).status_code == 204
    mine = client.get(f"{V1}/notifications", headers=login("viewer")).json()
    assert mine["unread"] == before + 1 and mine["items"][0]["kind"] == "test"
    assert not any(n["kind"] == "test" for n in client.get(f"{V1}/notifications", headers=login("operator")).json()["items"])
    client.post(f"{V1}/notifications/read", headers=login("viewer"))
    assert client.get(f"{V1}/notifications", headers=login("viewer")).json()["unread"] == 0


# Work orders ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def job(client, login, database):
    """A job made by the office for the demo technician, with a checklist and a required photo."""
    office, tech = login("operator"), login("technician")
    person = client.get(f"{V1}/technicians", headers=office).json()[0]["id"]
    device = next(d for d in client.get(f"{V1}/devices", headers=office).json() if d["external_id"] == TANK)
    made = client.post(f"{V1}/work-orders", headers=office, json={
        "title": "Clean the sensor", "description": "It is dusty", "device_id": device["id"], "assignee_id": person,
        "checklist": ["Clean", "Compare"], "photo_required": True})
    assert made.status_code == 201, made.text

    def act(kind, headers=tech, status=200, **body):
        r = client.post(f"{V1}/work-orders/{made.json()['id']}/actions", json={"kind": kind, **body}, headers=headers)
        assert r.status_code == status, r.text
        return r.json()

    def photo(data=None, headers=tech, status=201, **params):
        r = client.post(f"{V1}/work-orders/{made.json()['id']}/pictures", params={"id": str(uuid.uuid4()), **params},
                        content=data or picture(), headers=headers)
        assert r.status_code == status, r.text
        return r.json()
    act.job, act.photo, act.office, act.person, act.asset = made.json(), photo, office, person, device["asset_id"]
    act.backdate = lambda hours: _backdate(database, made.json()["id"], hours)
    return act


def _backdate(database, job_id, hours):
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE work_orders SET created_at = created_at - make_interval(hours => %s) WHERE id = %s", [hours, job_id])


def picture(kind="JPEG", size=(3000, 1500), **extra):
    out = io.BytesIO()
    Image.new("RGB", size, "red").save(out, kind, **extra)
    return out.getvalue()


def test_job_is_closed_only_with_its_evidence(job):
    assert job.job["asset_id"] and [n["kind"] for n in job.job["notes"]] == ["assignment", "note"]
    job("accept")
    job("start", status=422, scanned_asset_id=str(uuid.uuid4()))
    started = job("start", scanned_asset_id=job.asset)
    assert started["arrival_scanned"] and started["arrived_at"]
    assert job("close", status=422, note="Done")["detail"] == "Finish the checklist first"
    for step in started["checks"]:
        job("check", check_id=step["id"])
    assert job("close", status=422, note="Done")["detail"] == "This work order needs a photo before it is closed"
    job.photo(kind="signature")
    assert job("close", status=422, note="Done")["detail"].startswith("This work order needs a photo")
    job.photo()
    done = job("close", note="Done", signed_by="Building guard")
    assert (done["status"], done["signed_by"]) == ("closed", "Building guard")
    assert [n["kind"] for n in done["notes"]] == ["assignment", "note", "status", "status", "check", "check", "photo", "signature",
                                                  "status", "note"]

    job("reopen", status=403, note="Still dusty")
    assert job("reopen", job.office, 422)["detail"] == "Say why it is reopened"
    again = job("reopen", job.office, note="Still dusty")
    assert (again["status"], again["assignee"], again["closed_at"], len(again["attachments"])) == ("open", "Demo technician", None, 2)
    job("start")
    assert job("close", status=422, note="Done")["detail"].startswith("This work order needs a photo")  # the old one does not count
    job.photo()
    assert job("close", note="Done")["status"] == "closed"


def test_handing_back_and_holding(client, login, job):
    assert job("reject", status=422)["detail"] == "Say why you hand it back"
    back = job("reject", note="On leave")
    assert (back["status"], back["assignee"], back["notes"][-1]["kind"]) == ("open", None, "rejection")
    kinds = [n["kind"] for n in client.get(f"{V1}/notifications", headers=login("operator")).json()["items"]]
    assert kinds[0] == "job_rejected"
    assert job("accept")["assignee"] == "Demo technician"  # an unassigned job goes to who takes it
    held = job("hold", age_s=0, note="Waiting for a part")
    assert held["held_since"]
    resumed = job("resume")
    assert resumed["status"] == "accepted" and resumed["held_since"] is None and resumed["resolve_by"] > job.job["resolve_by"]


def test_technician_cannot_work_on_a_colleagues_job(client, login, database, job):
    from app.auth import hasher
    with psycopg.connect(database) as conn:
        conn.execute("""WITH u AS (INSERT INTO users (email, name, password_hash) VALUES ('second@demo.example', 'Second', %s)
                          ON CONFLICT (email) DO UPDATE SET active = true RETURNING id)
                        INSERT INTO user_tenant_roles SELECT u.id, t.id, 'technician' FROM u, tenants t WHERE t.slug = 'demo'
                        ON CONFLICT DO NOTHING""", [hasher.hash("demo-password")])
    second = login("second")
    assert job("start", second, 403)["detail"] == "This work order is assigned to someone else"
    assert job("note", second, note="I saw it too")["notes"][-1]["author"] == "Second"
    assert job.job["id"] not in [j["id"] for j in client.get(f"{V1}/work-orders?mine=true", headers=second).json()]
    assert job.job["id"] in [j["id"] for j in client.get(f"{V1}/work-orders?mine=true", headers=login("technician")).json()]
    with psycopg.connect(database) as conn:
        conn.execute("UPDATE users SET active = false WHERE email = 'second@demo.example'")
    client.cookies.clear()


def test_work_done_without_signal_arrives_later_and_only_once(job):
    job.backdate(5)
    ids = [str(uuid.uuid4()) for _ in range(3)]
    job("start", id=ids[0], age_s=7200)
    for _ in range(2):
        job("note", id=ids[1], age_s=5400, note="Found a crack")
    for step in job.job["checks"]:
        job("check", check_id=step["id"], age_s=5000)
    for _ in range(2):
        job.photo(id=ids[2], age_s=4000)
    done = job("close", note="Fixed", age_s=3600)
    assert [n["body"] for n in done["notes"]].count("Found a crack") == 1 and len(done["attachments"]) == 1
    closed = datetime.fromisoformat(done["closed_at"])
    assert timedelta(minutes=59) < datetime.now(UTC) - closed < timedelta(minutes=61)
    job("note", age_s=3700, note="Taken before closing")
    job("note", status=409, age_s=100, note="Too late")
    job("note", status=409, id=ids[1], headers=job.office, note="Someone else's identifier")


def test_reopened_job_gives_way_to_a_newer_one(db, client, login, at):
    """Covered by the database rule that one incident has one unfinished job."""
    drain(db, at)
    old = db.execute("SELECT * FROM work_orders").fetchone()
    db.execute("UPDATE work_orders SET status = 'closed', closed_at = now()")
    drain(db, at, 100, 10, percent=60)
    drain(db, at, 110)
    with pytest.raises(psycopg.errors.UniqueViolation):
        db.execute("UPDATE work_orders SET status = 'open' WHERE id = %s", [old["id"]])


def test_pictures_are_redrawn_and_private(client, login, job):
    exif = Image.Exif()
    exif[0x010F] = "SecretPhone"
    [kept] = job.photo(picture(exif=exif))["attachments"]
    r = client.get(f"{V1}/pictures/{kept['id']}", headers=login("viewer"))
    image = Image.open(io.BytesIO(r.content))
    assert (r.headers["content-type"], image.size) == ("image/jpeg", (2000, 1000)) and b"SecretPhone" not in r.content
    assert client.get(f"{V1}/pictures/{kept['id']}", headers=login("admin", "farm")).status_code == 404
    for bad in (b"<html>", picture()[:500], picture("GIF")):
        job.photo(bad, status=422)
    job.photo(picture(size=(6000, 6000)), status=413)
    job.photo(b"x" * (13 * 1024 * 1024), status=413)
    job.photo(headers=login("viewer"), status=403)


def test_targets_apply_to_new_jobs(client, login, job):
    r = client.put(f"{V1}/job-targets/medium", json={"respond_s": 600, "resolve_s": 1200}, headers=login())
    assert r.json()["medium"] == {"respond_s": 600, "resolve_s": 1200}
    assert client.put(f"{V1}/job-targets/medium", json={"respond_s": 1200, "resolve_s": 600}, headers=login()).status_code == 422
    assert client.put(f"{V1}/job-targets/medium", json={"respond_s": 600, "resolve_s": 1200}, headers=login("operator")).status_code == 403
    new = client.post(f"{V1}/work-orders", json={"title": "x", "asset_id": job.asset}, headers=login("operator")).json()
    due = datetime.fromisoformat(new["resolve_by"]) - datetime.fromisoformat(new["created_at"])
    assert due == timedelta(seconds=1200)
    same = client.get(f"{V1}/work-orders/{job.job['id']}", headers=login()).json()
    assert same["resolve_by"] == job.job["resolve_by"]


def test_accepting_answers_the_alarm(database, client, login):
    """And one incident stays one alarm and one job, however many readings arrive."""
    eui = uuid.uuid4().hex[:16]
    h = login()
    site = client.get(f"{V1}/sites", headers=h).json()[0]["id"]
    device = client.post(f"{V1}/devices", headers=h, json={
        **NAMES, "site_id": site, "model_key": "water_level_lorawan", "external_id": eui, "app_key": "00" * 16,
        "install": {"sensor_height_m": 3.2, "full_level_m": 3}, "expected_interval_s": 10}).json()["id"]
    rule = client.post(f"{V1}/rules", headers=h, json={
        **NAMES, "kind": "threshold", "device_id": device, "metric": "level_pct", "comparator": "lt", "threshold": 20,
        "clear_threshold": 25, "severity": "warning", "escalate_after_s": 600}).json()["id"]
    start = datetime.now(UTC) - timedelta(seconds=300)
    with psycopg.connect(database, row_factory=dict_row) as conn:
        for s in range(0, 200, 10):
            ingest(conn, *tank(15, uuid.uuid4().hex, start + timedelta(seconds=s), eui))
        [alarm] = rows(conn, "SELECT * FROM alarms WHERE rule_id = %s", rule)
        assert len(rows(conn, "SELECT 1 FROM work_orders WHERE rule_id = %s", rule)) == 1
    snoozed = client.post(f"{V1}/alarms/{alarm['id']}/snooze", json={"minutes": 30}, headers=login("operator")).json()
    assert snoozed["snoozed_until"] and snoozed["escalate_at"] > snoozed["snoozed_until"]
    assert client.post(f"{V1}/alarms/{alarm['id']}/snooze", json={"minutes": 30}, headers=login("technician")).status_code == 403
    client.post(f"{V1}/work-orders/{alarm['work_order_id']}/actions", json={"kind": "accept"}, headers=login("technician"))
    listed = next(a for a in client.get(f"{V1}/alarms", headers=h).json() if a["id"] == str(alarm["id"]))
    assert (listed["status"], listed["snoozed_until"], [(e["event"], e["actor"]) for e in listed["events"]]) == (
        "acknowledged", None, [("opened", None), ("snoozed", "Demo operator"), ("acknowledged", "Demo technician")])
    client.patch(f"{V1}/rules/{rule}", json={"enabled": False}, headers=h)


def test_silences_through_the_api(client, login):
    h = login("operator")
    asset = client.get(f"{V1}/assets", headers=h).json()[0]["id"]
    body = {"asset_id": asset, "minutes": 60, "reason": "Cleaning"}
    assert client.post(f"{V1}/silences", json=body, headers=login("technician")).status_code == 403
    for wrong in ({"minutes": 0}, {"minutes": 99999}, {"reason": " "}, {"asset_id": None}):
        assert client.post(f"{V1}/silences", json={**body, **wrong}, headers=h).status_code == 422
    made = client.post(f"{V1}/silences", json=body, headers=h).json()
    assert made["created_by_name"] == "Demo operator" and len(client.get(f"{V1}/silences", headers=h).json()) == 1
    assert client.delete(f"{V1}/silences/{made['id']}", headers=login("admin", "farm")).status_code == 404
    assert client.delete(f"{V1}/silences/{made['id']}", headers=h).status_code == 204
    assert client.get(f"{V1}/silences", headers=h).json() == []
