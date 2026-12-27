"""One's own account, and the people of an organisation. These routes run without the one-customer database role, because
that role may not touch passwords and roles. Every query here therefore names the organisation or the person itself."""

import logging
import re
import secrets
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from psycopg import Connection
from pydantic import BaseModel, Field

from app import two_step
from app.auth import (
    MOST_FORGOT_PER_HOUR,
    MOST_PLACE,
    Db,
    Known,
    Session,
    allow,
    fingerprint,
    hasher,
    one_at_a_time,
    place,
    refuse,
    right_password,
    tidy,
)
from app.config import settings
from app.db import audit
from app.notifications import RETRY_AFTER, Refused, send_mail

log = logging.getLogger("accounts")
mine = APIRouter(prefix="/auth", tags=["auth"])
people = APIRouter(tags=["people"])
Role = Literal["admin", "manager", "operator", "technician", "viewer"]
VALID = {"invite": timedelta(days=7), "reset": timedelta(hours=1)}
SHORTEST = 12


def ready_admin(session: Known) -> Session:
    if session.two_step_needed:
        raise HTTPException(403, "Set up two-step sign-in first")
    return session


Owner = allow("admin", who=ready_admin)


# Passwords ----------------------------------------------------------------------------------------------------------


def check_password(password: str, email: str) -> None:
    """Length counts most. No rules about signs and digits, which lead people to predictable passwords."""
    plain = password.lower()
    if len(password) < SHORTEST:
        raise HTTPException(422, "Use at least 12 characters")
    if len(set(plain)) < 5 or email.split("@")[0] in plain and len(plain) - len(email.split("@")[0]) < 8 or re.fullmatch(r"(.{1,6})\1+", plain):
        raise HTTPException(422, "This password is too easy to guess")


def set_password(db, user_id, password: str, keep: str | None = None) -> None:
    db.execute("UPDATE users SET password_hash = %s, password_set_at = now() WHERE id = %s", [hasher.hash(password), user_id])
    db.execute("UPDATE account_links SET used_at = now() WHERE user_id = %s AND used_at IS NULL", [user_id])
    end_sessions(db, user_id, keep)


def end_sessions(db, user_id, keep: str | None = None) -> None:
    db.execute("UPDATE sessions SET ended_at = now() WHERE user_id = %s AND ended_at IS NULL AND id IS DISTINCT FROM %s::uuid",
               [user_id, keep])


def new_link(db, user_id, kind: str) -> str:
    """The address where the person chooses a password. The secret is behind a #, which browsers send to no server."""
    token = secrets.token_urlsafe(32)
    db.execute("UPDATE account_links SET used_at = now() WHERE user_id = %s AND used_at IS NULL", [user_id])
    db.execute("INSERT INTO account_links (token_hash, user_id, kind, expires_at) VALUES (%s,%s,%s, now() + %s)",
               [fingerprint(token), user_id, kind, VALID[kind]])
    return f"{settings().public_url.rstrip('/')}/password#{token}"


def queue_mail(db, user_id, kind: str) -> None:
    db.execute("INSERT INTO account_mails (user_id, kind) VALUES (%s,%s)", [user_id, kind])


class Forgot(BaseModel):
    email: str = Field(max_length=300)


@mine.post("/forgot", status_code=204)
def forgot(body: Forgot, request: Request, db: Db):
    """Says the same whether or not the email is known. The worker sends the link, so the time taken does not tell either."""
    email, ip = tidy(body.email), place(request)
    who = fingerprint(email)
    one_at_a_time(db, who)
    n = db.execute("""SELECT count(*) FILTER (WHERE email_hash = %s) AS person, count(*) AS place FROM sign_in_failures
                      WHERE kind = 'forgot' AND at > now() - interval '1 hour' AND (email_hash = %s OR ip = %s)""", [who, who, ip]).fetchone()
    if n["place"] >= MOST_PLACE:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes")
    db.execute("INSERT INTO sign_in_failures (email_hash, ip, kind) VALUES (%s,%s,'forgot')", [who, ip])
    user = db.execute("""SELECT u.id, r.tenant_id FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
                         WHERE u.email = %s AND u.active LIMIT 1""", [email]).fetchone()
    if user and n["person"] < MOST_FORGOT_PER_HOUR:
        queue_mail(db, user["id"], "reset")
        audit(db, user["tenant_id"], user["id"], "password.forgot", detail={"ip": ip})


class Link(BaseModel):
    token: str = Field(max_length=200)


class NewPassword(Link):
    password: str = Field(max_length=300)


def _open_link(db, token: str) -> dict:
    row = db.execute("""SELECT l.kind, u.id, u.email, r.tenant_id FROM account_links l JOIN users u ON u.id = l.user_id AND u.active
                        JOIN user_tenant_roles r ON r.user_id = u.id
                        WHERE l.token_hash = %s AND l.used_at IS NULL AND l.expires_at > now() LIMIT 1 FOR UPDATE OF l""",
                     [fingerprint(token)]).fetchone()
    if not row:
        raise HTTPException(410, "This link has expired or was used. Ask for a new one")
    return row


@mine.post("/link")
def look_at_link(body: Link, db: Db):
    row = _open_link(db, body.token)
    return {"kind": row["kind"], "email": row["email"]}


@mine.post("/link/password", status_code=204)
def password_by_link(body: NewPassword, request: Request, db: Db):
    row = _open_link(db, body.token)
    check_password(body.password, row["email"])
    set_password(db, row["id"], body.password)
    db.execute("DELETE FROM sign_in_failures WHERE email_hash = %s AND kind = 'password'", [fingerprint(row["email"])])
    if row["kind"] == "reset":
        queue_mail(db, row["id"], "password_changed")
    audit(db, row["tenant_id"], row["id"], "password.set", detail={"by": row["kind"], "ip": place(request)})


class Change(BaseModel):
    current: str = Field(max_length=300)
    password: str = Field(max_length=300)


def _confirm(db, session: Session, request: Request, password: str) -> dict | None:
    """Asks for the password again before something that would let a borrowed screen take over the account."""
    user = db.execute("SELECT * FROM users WHERE id = %s", [session.user_id]).fetchone()
    who, ip = fingerprint(user["email"]), place(request)
    one_at_a_time(db, who)
    recent = db.execute("SELECT count(*) AS n FROM sign_in_failures WHERE email_hash = %s AND kind <> 'forgot' AND at > now() - interval '15 minutes'",
                        [who]).fetchone()["n"]
    if recent >= 10:
        raise HTTPException(429, "Too many attempts. Try again in 15 minutes")
    if right_password(user["password_hash"], password):
        return user
    db.execute("INSERT INTO sign_in_failures (email_hash, ip, kind) VALUES (%s,%s,'password')", [who, ip])
    return None


WRONG = "The current password is wrong"


@mine.put("/password", status_code=204)
def change_password(body: Change, request: Request, session: Known, db: Db):
    user = _confirm(db, session, request, body.current)
    if not user:
        return refuse(422, WRONG)
    check_password(body.password, user["email"])
    if body.password == body.current:
        raise HTTPException(422, "Choose a password you have not used here")
    set_password(db, user["id"], body.password, keep=session.id)
    queue_mail(db, user["id"], "password_changed")
    audit(db, session.tenant_id, session.user_id, "password.set", detail={"by": "self"})


# Two-step sign-in ---------------------------------------------------------------------------------------------------


class Password(BaseModel):
    password: str = Field(max_length=300)


class Code(BaseModel):
    code: str = Field(max_length=30)


@mine.post("/two-step")
def begin_two_step(body: Password, request: Request, session: Known, db: Db):
    user = _confirm(db, session, request, body.password)
    if not user:
        return refuse(422, WRONG)
    if user["totp_secret"]:
        raise HTTPException(409, "Two-step sign-in is already on")
    secret, stored = two_step.new_secret()
    db.execute("UPDATE users SET totp_waiting = %s WHERE id = %s", [stored, user["id"]])
    return {"secret": secret, "address": two_step.address(secret, user["email"])}


@mine.post("/two-step/confirm")
def confirm_two_step(body: Code, session: Known, db: Db):
    """Switched on only after a code from the app was right, so nobody locks themselves out."""
    user = db.execute("SELECT id, totp_waiting FROM users WHERE id = %s FOR UPDATE", [session.user_id]).fetchone()
    if not user["totp_waiting"]:
        raise HTTPException(409, "Start again")
    code = re.sub(r"\s", "", body.code)
    step = two_step.matching_step(two_step.opened(user["totp_waiting"]), code, None) if re.fullmatch("[0-9]{6}", code) else None
    if not step:
        raise HTTPException(422, "Wrong code")
    db.execute("UPDATE users SET totp_secret = totp_waiting, totp_waiting = NULL, totp_step = %s WHERE id = %s", [step, user["id"]])
    end_sessions(db, user["id"], keep=session.id)
    queue_mail(db, user["id"], "two_step_on")
    audit(db, session.tenant_id, session.user_id, "two_step.on")
    return {"recovery_codes": two_step.new_recovery_codes(db, user["id"])}


@mine.post("/two-step/recovery-codes")
def renew_recovery_codes(body: Password, request: Request, session: Known, db: Db):
    user = _confirm(db, session, request, body.password)
    if not user:
        return refuse(422, WRONG)
    if not user["totp_secret"]:
        raise HTTPException(409, "Two-step sign-in is off")
    audit(db, session.tenant_id, session.user_id, "two_step.recovery_codes")
    return {"recovery_codes": two_step.new_recovery_codes(db, user["id"])}


@mine.post("/two-step/off", status_code=204)
def two_step_off(body: Password, request: Request, session: Known, db: Db):
    user = _confirm(db, session, request, body.password)
    if not user:
        return refuse(422, WRONG)
    if db.execute("SELECT two_step_required AS yes FROM tenants WHERE id = %s", [session.tenant_id]).fetchone()["yes"]:
        raise HTTPException(409, "Your organisation asks for two-step sign-in")
    two_step.switch_off(db, user["id"])
    queue_mail(db, user["id"], "two_step_off")
    audit(db, session.tenant_id, session.user_id, "two_step.off")


@mine.get("/sessions")
def sessions(session: Known, db: Db):
    return db.execute("""SELECT id, created_at, ip, agent, id = %s AS this FROM sessions
                         WHERE user_id = %s AND ended_at IS NULL AND expires_at > now() ORDER BY created_at DESC LIMIT 50""",
                      [session.id, session.user_id]).fetchall()


@mine.post("/sessions/end-others", status_code=204)
def end_others(session: Known, db: Db):
    end_sessions(db, session.user_id, keep=session.id)
    audit(db, session.tenant_id, session.user_id, "sessions.end")


# People of the organisation -----------------------------------------------------------------------------------------

PEOPLE = """SELECT u.id, u.name, u.email, u.active, r.role, u.totp_secret IS NOT NULL AS two_step, u.password_set_at IS NULL AS invited,
              (SELECT max(created_at) FROM sessions s WHERE s.user_id = u.id AND s.tenant_id = r.tenant_id) AS last_sign_in,
              (SELECT m.status FROM account_mails m WHERE m.user_id = u.id AND m.kind IN ('invite','reset') ORDER BY m.id DESC LIMIT 1) AS mail
            FROM users u JOIN user_tenant_roles r ON r.user_id = u.id WHERE r.tenant_id = %s"""


class Person(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(max_length=300, pattern=r"^\s*[^@\s<>,;:\"]+@[^@\s<>,;:\"]+\.[^@\s<>,;:\"]+\s*$")
    role: Role


class PersonPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    role: Role | None = None
    active: bool | None = None


@people.get("/people")
def list_people(db: Db, session: Session = Owner):
    return {"people": db.execute(PEOPLE + " ORDER BY u.active DESC, u.name", [session.tenant_id]).fetchall(),
            "two_step_required": db.execute("SELECT two_step_required AS yes FROM tenants WHERE id = %s", [session.tenant_id]).fetchone()["yes"],
            "email_works": bool(settings().smtp_host)}


def add_person(db, tenant_id, name: str, email: str, role: str) -> UUID | None:
    """None when the email is in use. The account opens once the person has chosen a password."""
    row = db.execute("""INSERT INTO users (email, name, password_hash, password_set_at) VALUES (%s,%s,%s,NULL)
                        ON CONFLICT (email) DO NOTHING RETURNING id""",
                     [tidy(email), name.strip(), hasher.hash(secrets.token_urlsafe(32))]).fetchone()
    if row:
        db.execute("INSERT INTO user_tenant_roles (user_id, tenant_id, role) VALUES (%s,%s,%s)", [row["id"], tenant_id, role])
    return row and row["id"]


def _need_mail() -> None:
    if not settings().smtp_host:
        raise HTTPException(409, "No mail server is set up, so no link can be sent")


@people.post("/people", status_code=201)
def invite(body: Person, db: Db, session: Session = Owner):
    _need_mail()
    user_id = add_person(db, session.tenant_id, body.name, body.email, body.role)
    if not user_id:
        raise HTTPException(409, "This email is already in use")
    queue_mail(db, user_id, "invite")
    audit(db, session.tenant_id, session.user_id, "person.add", user_id, {"role": body.role})
    return _person(db, session, user_id)


def _person(db, session: Session, user_id, lock: bool = False) -> dict:
    if lock:  # one change at a time, so that two admins cannot remove each other at the same moment
        db.execute("SELECT 1 FROM tenants WHERE id = %s FOR UPDATE", [session.tenant_id])
    row = db.execute(PEOPLE + " AND u.id = %s", [session.tenant_id, user_id]).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@people.patch("/people/{user_id}")
def change_person(user_id: UUID, body: PersonPatch, db: Db, session: Session = Owner):
    before = _person(db, session, user_id, lock=True)
    new = before | body.model_dump(exclude_none=True)
    if str(user_id) == session.user_id and (new["role"] != "admin" or not new["active"]):
        raise HTTPException(409, "You cannot take away your own access. Ask another admin")
    db.execute("UPDATE users SET name = %s, active = %s WHERE id = %s", [new["name"].strip(), new["active"], user_id])
    db.execute("UPDATE user_tenant_roles SET role = %s WHERE user_id = %s AND tenant_id = %s", [new["role"], user_id, session.tenant_id])
    if not new["active"]:
        end_sessions(db, user_id)
        db.execute("UPDATE account_links SET used_at = now() WHERE user_id = %s AND used_at IS NULL", [user_id])
        db.execute("DELETE FROM push_subscriptions WHERE user_id = %s", [user_id])
    freed = 0
    if before["role"] == "technician" and (new["role"] != "technician" or not new["active"]):
        # Work must not wait for someone who will not come.
        for table, open_only in (("rules", ""), ("maintenance_plans", ""), ("work_orders", " AND status <> 'closed'")):
            done = db.execute(f"UPDATE {table} SET assignee_id = NULL WHERE tenant_id = %s AND assignee_id = %s{open_only}",
                              [session.tenant_id, user_id]).rowcount
            freed += done if open_only else 0
    changed = {k: new[k] for k in ("name", "role", "active") if new[k] != before[k]}
    if changed:
        audit(db, session.tenant_id, session.user_id, "person.change", user_id, changed | ({"jobs_unassigned": freed} if freed else {}))
    return _person(db, session, user_id) | {"jobs_unassigned": freed}


@people.post("/people/{user_id}/link", status_code=204)
def send_link(user_id: UUID, db: Db, session: Session = Owner):
    """A new link to choose a password. It goes to the person's email, never to the admin's screen."""
    _need_mail()
    row = _person(db, session, user_id)
    if not row["active"]:
        raise HTTPException(409, "This account is switched off")
    recent = db.execute("SELECT count(*) AS n FROM account_mails WHERE user_id = %s AND created_at > now() - interval '1 hour'",
                        [user_id]).fetchone()["n"]
    if recent >= 5:
        raise HTTPException(429, "Too many links in the last hour")
    queue_mail(db, user_id, "invite" if row["invited"] else "reset")
    audit(db, session.tenant_id, session.user_id, "person.link", user_id)


@people.post("/people/{user_id}/two-step/off", status_code=204)
def lost_phone(user_id: UUID, db: Db, session: Session = Owner):
    _person(db, session, user_id)
    if str(user_id) == session.user_id:
        raise HTTPException(409, "Use your own account page for this")
    two_step.switch_off(db, user_id)
    end_sessions(db, user_id)
    queue_mail(db, user_id, "two_step_off")
    audit(db, session.tenant_id, session.user_id, "person.two_step_off", user_id)


class Safety(BaseModel):
    two_step_required: bool


@people.put("/people/two-step", status_code=204)
def require_two_step(body: Safety, db: Db, session: Session = Owner):
    if body.two_step_required and not session.two_step:
        raise HTTPException(409, "Set up two-step sign-in on your own account first")
    db.execute("UPDATE tenants SET two_step_required = %s WHERE id = %s", [body.two_step_required, session.tenant_id])
    audit(db, session.tenant_id, session.user_id, "two_step.required", detail={"on": body.two_step_required})


@people.get("/audit")
def audit_log(db: Db, session: Session = Owner, before: int | None = None, person: UUID | None = None, about: str = "", subject: str = ""):
    """Who did what, newest first, 100 at a time. `about` is the first word of the action, such as `device`."""
    return db.execute(
        """SELECT e.id, e.at, e.action, e.subject, e.detail, u.name AS person,
             coalesce(d.name_en, s.name) AS subject_en, coalesce(d.name_ar, s.name) AS subject_ar
           FROM audit_events e LEFT JOIN users u ON u.id = e.actor_id
           LEFT JOIN devices d ON d.id::text = e.subject AND d.tenant_id = e.tenant_id
           LEFT JOIN users s ON s.id::text = e.subject AND e.action LIKE 'person.%%'
           WHERE e.tenant_id = %(t)s AND (%(b)s::bigint IS NULL OR e.id < %(b)s) AND (%(p)s::uuid IS NULL OR e.actor_id = %(p)s)
             AND (%(a)s = '' OR split_part(e.action, '.', 1) = %(a)s) AND (%(s)s = '' OR e.subject = %(s)s)
           ORDER BY e.id DESC LIMIT 100""", {"t": session.tenant_id, "b": before, "p": person, "a": about, "s": subject}).fetchall()


# In the worker ------------------------------------------------------------------------------------------------------

WORDS = {
    "en": {"hello": "Hello {name},",
           "invite": ("Your account at {tenant}", "An account was made for you at {tenant}. Choose your password here within 7 days:"),
           "reset": ("Choose a new password", "Choose a new password for {tenant} here within one hour:"),
           "ignore": "If you did not ask for this, do nothing. Your password stays as it is.",
           "password_changed": ("Your password was changed", "The password of your account at {tenant} was changed."),
           "two_step_on": ("Two-step sign-in is on", "Two-step sign-in was switched on for your account at {tenant}."),
           "two_step_off": ("Two-step sign-in is off", "Two-step sign-in was switched off for your account at {tenant}."),
           "not_you": "If this was not you, choose a new password at {base}/login and tell your administrator at once."},
    "ar": {"hello": "مرحبًا {name}،",
           "invite": ("حسابك لدى {tenant}", "أُنشئ لك حساب لدى {tenant}. اختر كلمة المرور من هنا خلال ٧ أيام:"),
           "reset": ("اختر كلمة مرور جديدة", "اختر كلمة مرور جديدة لحسابك لدى {tenant} من هنا خلال ساعة واحدة:"),
           "ignore": "إذا لم تطلب ذلك فلا تفعل شيئًا. تبقى كلمة المرور كما هي.",
           "password_changed": ("تم تغيير كلمة المرور", "تم تغيير كلمة مرور حسابك لدى {tenant}."),
           "two_step_on": ("تم تفعيل الدخول بخطوتين", "تم تفعيل الدخول بخطوتين لحسابك لدى {tenant}."),
           "two_step_off": ("تم إيقاف الدخول بخطوتين", "تم إيقاف الدخول بخطوتين لحسابك لدى {tenant}."),
           "not_you": "إذا لم تكن أنت من فعل ذلك فاختر كلمة مرور جديدة من {base}/login وأبلغ المسؤول فورًا."},
}


def compose(person: dict, kind: str, link: str | None) -> EmailMessage:
    # An invited person has chosen no language yet, so the invitation is in both.
    known_lang = person["lang"]
    parts, subjects, base = [], [], settings().public_url.rstrip("/")
    for lang in [known_lang] if known_lang else ["en", "ar"]:
        words, named = WORDS[lang], {"tenant": " ".join(person[f"name_{lang}"].split()), "base": base, "name": " ".join(person["name"].split())}
        subject, text = words[kind]
        subjects.append(subject.format(**named))
        lines = [words["hello"].format(**named), text.format(**named) + (f"\n{link}" if link else "")]
        if kind != "invite":
            lines.append(words["ignore" if kind == "reset" else "not_you"].format(**named))
        parts.append("\n\n".join(lines))
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Auto-Submitted"] = settings().mail_from, person["email"], "auto-generated"
    mail["Subject"] = " / ".join(subjects)[:200]
    mail.set_content("\n\n———\n\n".join(parts) + "\n")
    return mail


def send_account_mail(conn: Connection) -> bool:
    """Sends one waiting email about an account. The link is made here, so that it is written down nowhere."""
    if not settings().smtp_host:
        return False
    m = conn.execute("""SELECT * FROM account_mails WHERE status = 'pending' AND next_at <= now()
                        ORDER BY next_at LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
    if not m:
        return False
    person = conn.execute(
        """SELECT u.email, u.name, p.lang, t.name_en, t.name_ar FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
           JOIN tenants t ON t.id = r.tenant_id LEFT JOIN notification_preferences p ON p.user_id = u.id AND p.tenant_id = r.tenant_id
           WHERE u.id = %s AND u.active LIMIT 1""", [m["user_id"]]).fetchone()
    status, wait = "sent", timedelta(0)
    if not person:
        status = "failed"
    else:
        try:
            with conn.transaction():
                link = new_link(conn, m["user_id"], m["kind"]) if m["kind"] in VALID else None
                send_mail(compose(person, m["kind"], link))
        except Refused:
            status = "failed"
        except (OSError, smtplib.SMTPException, ValueError) as exc:
            log.warning("could not send an account email: %s", type(exc).__name__)
            last = m["attempts"] >= len(RETRY_AFTER)
            status, wait = ("failed", wait) if last else ("pending", RETRY_AFTER[m["attempts"]])
    conn.execute("UPDATE account_mails SET status = %s, attempts = attempts + 1, next_at = now() + %s WHERE id = %s", [status, wait, m["id"]])
    return True
