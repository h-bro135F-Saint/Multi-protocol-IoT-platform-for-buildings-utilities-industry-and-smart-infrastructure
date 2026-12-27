"""A person's notifications: reading them, choosing how to get them, and sending them by email and push."""

import json
import logging
import smtplib
import ssl
from datetime import timedelta
from email.errors import MessageError
from email.message import EmailMessage
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import requests
from fastapi import APIRouter, HTTPException
from psycopg import Connection
from py_vapid import Vapid02
from pydantic import BaseModel, Field
from pywebpush import WebPusher

from app.auth import Current, Db, Known
from app.config import settings
from app.db import audit
from app.notices import tell

log = logging.getLogger("notifications")
router = APIRouter(prefix="/notifications", tags=["notifications"])
RETRY_AFTER = [timedelta(minutes=m) for m in (1, 5, 15, 60, 240)]
TOO_OLD = timedelta(hours=24)
MAX_PHONES = 10

WORDS = {
    "en": {"alarm_opened": "New alarm", "alarm_escalated": "Nobody has acknowledged this alarm", "alarm_reminder": "This alarm is still open",
           "job_assigned": "New work order for you", "job_rejected": "The technician handed back a work order",
           "job_reopened": "Your work order was reopened", "job_respond_late": "Nobody has accepted this work order in time",
           "job_resolve_late": "This work order is past its deadline", "programme_failed": "A timed programme could not set every device",
           "early_warning": "Early warning: worth a look",
           "test": "This is a test", "more": "{} notifications",
           "settings": "Change what you receive"},
    "ar": {"alarm_opened": "إنذار جديد", "alarm_escalated": "لم يطّلع أحد على هذا الإنذار", "alarm_reminder": "ما زال هذا الإنذار قائماً",
           "job_assigned": "أمر عمل جديد لك", "job_rejected": "أعاد الفني أمر عمل",
           "job_reopened": "أُعيد فتح أمر العمل الخاص بك", "job_respond_late": "لم يُقبل أمر العمل هذا في الوقت المحدد",
           "job_resolve_late": "تجاوز أمر العمل هذا موعده النهائي", "programme_failed": "تعذّر على برنامج زمني ضبط كل الأجهزة",
           "early_warning": "تنبيه مبكر: يستحق إلقاء نظرة",
           "test": "هذه رسالة تجريبية", "more": "{} إشعارات",
           "settings": "تغيير ما يصلك"},
}


@router.get("")
def mine(session: Current, db: Db):
    who = [session.tenant_id, session.user_id]
    return {
        "unread": db.execute("SELECT count(*) AS n FROM notifications WHERE tenant_id = %s AND user_id = %s AND read_at IS NULL",
                             who).fetchone()["n"],
        "items": db.execute(
            """SELECT n.*, a.device_id, s.timezone, coalesce((SELECT jsonb_agg(jsonb_build_object('channel', d.channel, 'status', d.status,
                   'error', d.error) ORDER BY d.channel) FROM notification_deliveries d WHERE d.notification_id = n.id), '[]') AS deliveries
               FROM notifications n LEFT JOIN alarms a ON a.id = n.alarm_id LEFT JOIN work_orders w ON w.id = n.work_order_id
               LEFT JOIN devices v ON v.id = coalesce(a.device_id, w.device_id) LEFT JOIN assets t ON t.id = w.asset_id
               LEFT JOIN sites s ON s.id = coalesce(v.site_id, t.site_id, w.site_id)
               WHERE n.tenant_id = %s AND n.user_id = %s ORDER BY n.created_at DESC LIMIT 50""", who).fetchall(),
    }


@router.post("/read", status_code=204)
def read_all(session: Current, db: Db):
    db.execute("UPDATE notifications SET read_at = now() WHERE tenant_id = %s AND user_id = %s AND read_at IS NULL",
               [session.tenant_id, session.user_id])


class Preferences(BaseModel):
    email: bool = True
    push: bool = True
    min_severity: Literal["info", "warning", "critical"] = "warning"
    lang: Literal["en", "ar"] = "en"


@router.get("/preferences")
def preferences(session: Current, db: Db):
    own = db.execute("SELECT email, push, min_severity, lang FROM notification_preferences WHERE user_id = %s AND tenant_id = %s",
                     [session.user_id, session.tenant_id]).fetchone()
    # No language yet: the page then offers the one it is shown in.
    return {**(own or Preferences().model_dump() | {"lang": None}), "email_works": bool(settings().smtp_host), "push_key": _public_key()}


@router.put("/preferences")
def save_preferences(body: Preferences, session: Current, db: Db):
    db.execute("""INSERT INTO notification_preferences (user_id, tenant_id, email, push, min_severity, lang) VALUES (%s,%s,%s,%s,%s,%s)
                  ON CONFLICT (user_id, tenant_id) DO UPDATE SET email = excluded.email, push = excluded.push,
                    min_severity = excluded.min_severity, lang = excluded.lang""",
               [session.user_id, session.tenant_id, body.email, body.push, body.min_severity, body.lang])
    return preferences(session, db)


@router.post("/test", status_code=204)
def test(session: Current, db: Db):
    """Lets a person see that messages reach them, before an alarm depends on it."""
    recent = db.execute("SELECT count(*) AS n FROM notifications WHERE user_id = %s AND kind = 'test' AND created_at > now() - interval '1 hour'",
                        [session.user_id]).fetchone()["n"]
    if recent >= 10:
        raise HTTPException(429, "Too many tests in the last hour")
    tenant = db.execute("SELECT name_en, name_ar FROM tenants WHERE id = %s", [session.tenant_id]).fetchone()
    tell(db, session.tenant_id, "test", "info", (tenant["name_en"], tenant["name_ar"]), people=[session.user_id])


class Subscription(BaseModel):
    endpoint: str = Field(max_length=2000)
    p256dh: str = Field(min_length=20, max_length=200, pattern=r"^[A-Za-z0-9_=-]+$")
    auth: str = Field(min_length=10, max_length=100, pattern=r"^[A-Za-z0-9_=-]+$")


def _known_service(endpoint: str) -> bool:
    """The worker sends to this address, so it must not be one that a user can point at our own network."""
    try:
        url = urlsplit(endpoint)
        host = url.hostname or ""
        plain = url.scheme == "https" and url.port in (None, 443) and not url.username
    except ValueError:
        return False
    return plain and any(host == h or (h.startswith(".") and host.endswith(h)) for h in settings().push_hosts)


@router.post("/phones", status_code=204)
def add_phone(body: Subscription, session: Known, db: Db):
    if not _public_key():
        raise HTTPException(409, "Notifications to phones are not set up on this server")
    if not _known_service(body.endpoint):
        raise HTTPException(422, "This browser's message service is not supported")
    # One browser belongs to whoever signed in last on it, also when that was someone of another customer. That is why this
    # runs without the one-customer role.
    db.execute("""INSERT INTO push_subscriptions (user_id, tenant_id, endpoint, p256dh, auth) VALUES (%s,%s,%s,%s,%s)
                  ON CONFLICT (endpoint) DO UPDATE SET user_id = excluded.user_id, tenant_id = excluded.tenant_id,
                    p256dh = excluded.p256dh, auth = excluded.auth, created_at = now()""",
               [session.user_id, session.tenant_id, body.endpoint, body.p256dh, body.auth])
    db.execute("""DELETE FROM push_subscriptions WHERE id IN (SELECT id FROM push_subscriptions WHERE user_id = %s
                  ORDER BY created_at DESC OFFSET %s)""", [session.user_id, MAX_PHONES])
    audit(db, session.tenant_id, session.user_id, "phone.add")


class Endpoint(BaseModel):
    endpoint: str = Field(max_length=2000)


@router.post("/phones/remove", status_code=204)
def remove_phone(body: Endpoint, session: Current, db: Db):
    db.execute("DELETE FROM push_subscriptions WHERE endpoint = %s AND user_id = %s", [body.endpoint, session.user_id])


# Sending ------------------------------------------------------------------------------------------------------------


class Refused(Exception):
    """Trying again would not help."""


@lru_cache
def _public_key() -> str | None:
    file = Path(settings().push_folder or "/nowhere") / "push.pub"
    return file.read_text().strip() if file.exists() else None


@lru_cache
def _signer() -> Vapid02:
    return Vapid02.from_file(str(Path(settings().push_folder) / "push.key"))


def deliver_next(conn: Connection) -> bool:
    """Sends one person's waiting notifications on one channel as a single message. False when nothing is due."""
    due = conn.execute(
        """SELECT n.user_id, n.tenant_id, d.channel FROM notification_deliveries d JOIN notifications n ON n.id = d.notification_id
           WHERE d.status = 'pending' AND d.next_at <= now() ORDER BY d.next_at LIMIT 1 FOR UPDATE OF d SKIP LOCKED""").fetchone()
    if not due:
        return False
    items = conn.execute(
        """SELECT n.*, d.attempts, n.created_at < now() - %s AS too_old FROM notification_deliveries d JOIN notifications n ON n.id = d.notification_id
           WHERE d.status = 'pending' AND d.next_at <= now() AND n.user_id = %s AND n.tenant_id = %s AND d.channel = %s
           ORDER BY n.created_at LIMIT 100 FOR UPDATE OF d SKIP LOCKED""",
        [TOO_OLD, due["user_id"], due["tenant_id"], due["channel"]]).fetchall()
    _finish(conn, [n for n in items if n["too_old"]], due["channel"], "too_old")
    items = [n for n in items if not n["too_old"]]
    # Read now and not when it was recorded: the person may have lost access or changed their mind since.
    person = conn.execute(
        """SELECT u.email AS address, r.role, coalesce(p.email, true) AS email, coalesce(p.push, true) AS push, coalesce(p.lang, 'en') AS lang
           FROM users u JOIN user_tenant_roles r ON r.user_id = u.id AND r.tenant_id = %s
           LEFT JOIN notification_preferences p ON p.user_id = u.id AND p.tenant_id = r.tenant_id
           WHERE u.id = %s AND u.active""", [due["tenant_id"], due["user_id"]]).fetchone()
    if not items:
        return True
    if not person or not person[due["channel"]]:
        _finish(conn, items, due["channel"], "not_wanted")
        return True
    try:
        if due["channel"] == "email":
            _email(person, items)
        else:
            _push(conn, due["user_id"], due["tenant_id"], person, items)
    except Refused as exc:
        _finish(conn, items, due["channel"], str(exc))
    # ValueError and MessageError: one message that cannot be built must not hold up everyone's.
    except (OSError, smtplib.SMTPException, requests.RequestException, ValueError, MessageError) as exc:
        # The address and the server's words stay out of the log.
        log.warning("could not send by %s: %s", due["channel"], type(exc).__name__)
        for item in items:
            if item["attempts"] >= len(RETRY_AFTER):
                _finish(conn, [item], due["channel"], "no_answer")
            else:
                conn.execute("""UPDATE notification_deliveries SET attempts = attempts + 1, next_at = now() + %s, error = 'no_answer'
                                WHERE notification_id = %s AND channel = %s""",
                             [RETRY_AFTER[item["attempts"]], item["id"], due["channel"]])
    else:
        _finish(conn, items, due["channel"], None)
    return True


def _finish(conn, items, channel, error) -> None:
    conn.execute(
        """UPDATE notification_deliveries SET status = CASE WHEN %(error)s::text IS NULL THEN 'sent' ELSE 'failed' END, error = %(error)s,
             attempts = attempts + 1, sent_at = CASE WHEN %(error)s::text IS NULL THEN now() END
           WHERE channel = %(channel)s AND notification_id = ANY(%(ids)s)""",
        {"error": error, "channel": channel, "ids": [n["id"] for n in items]})


def _path(item: dict, role: str) -> str:
    if item["work_order_id"] and (role == "technician" or item["kind"].startswith("job_")):
        return f"/jobs?id={item['work_order_id']}" if role == "technician" else f"/work-orders/{item['work_order_id']}"
    if item["kind"] == "programme_failed":
        return "/programmes"
    return "/alarms" if item["alarm_id"] else "/notifications"


def _line(text: str) -> str:
    """Names come from people. A line break in one must not start a new mail header."""
    return " ".join(text.split())


def _summary(person: dict, items: list) -> tuple[str, str]:
    words, subject = WORDS[person["lang"]], f"subject_{person['lang']}"
    if len(items) == 1:
        return words[items[0]["kind"]], _line(items[0][subject])
    return words["more"].format(len(items)), "\n".join(_line(f"{words[n['kind']]}: {n[subject]}") for n in items)


def _email(person: dict, items: list) -> None:
    s, words, subject = settings(), WORDS[person["lang"]], f"subject_{person['lang']}"
    title, body = _summary(person, items)
    mail = EmailMessage()
    mail["From"], mail["To"] = s.mail_from, person["address"]
    mail["Subject"] = _line(f"{title}: {body}" if len(items) == 1 else title)[:200]
    mail["Auto-Submitted"] = "auto-generated"
    base = s.public_url.rstrip("/")
    lines = [f"{words[n['kind']]}: {_line(n[subject])}\n{base}{_path(n, person['role'])}" for n in items]
    mail.set_content("\n\n".join([*lines, f"{words['settings']}: {base}/notifications"]) + "\n")
    send_mail(mail)


def send_mail(mail: EmailMessage) -> None:
    s, context = settings(), ssl.create_default_context()
    server = (smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=15, context=context) if s.smtp_security == "tls"
              else smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15))
    with server:
        if s.smtp_security == "starttls":
            server.starttls(context=context)
        if s.smtp_username:
            server.login(s.smtp_username, s.smtp_password)
        try:
            server.send_message(mail)
        except smtplib.SMTPRecipientsRefused as exc:
            if all(code >= 500 for code, _ in exc.recipients.values()):
                raise Refused("refused") from exc
            raise


def _push(conn, user_id, tenant_id, person: dict, items: list) -> None:
    phones = conn.execute("SELECT * FROM push_subscriptions WHERE user_id = %s AND tenant_id = %s", [user_id, tenant_id]).fetchall()
    title, body = _summary(person, items)
    message = json.dumps({"title": title, "body": body[:1000], "lang": person["lang"],
                          "url": _path(items[0], person["role"]) if len(items) == 1 else "/notifications"}, ensure_ascii=False)
    reached, trouble = 0, None
    for phone in phones:
        if not _known_service(phone["endpoint"]):
            continue
        origin = "https://" + urlsplit(phone["endpoint"]).netloc
        try:
            answer = _send_push(phone, message, _signer().sign({"aud": origin, "sub": f"mailto:{settings().mail_from}"}))
        except requests.RequestException as exc:
            trouble = exc
            continue
        if answer in (404, 410):  # the person removed the app or withdrew permission
            conn.execute("DELETE FROM push_subscriptions WHERE id = %s", [phone["id"]])
        elif answer < 300:
            reached += 1
        elif answer == 429 or answer >= 500:
            trouble = requests.HTTPError(str(answer))
    if not reached:
        raise trouble or Refused("no_phone")


def _send_push(phone: dict, message: str, headers: dict) -> int:
    with requests.Session() as http:
        http.max_redirects = 0
        return WebPusher({"endpoint": phone["endpoint"], "keys": {"p256dh": phone["p256dh"], "auth": phone["auth"]}},
                         requests_session=http).send(message.encode(), headers=headers | {"Urgency": "high"}, ttl=3600 * 12,
                                                     timeout=15).status_code
