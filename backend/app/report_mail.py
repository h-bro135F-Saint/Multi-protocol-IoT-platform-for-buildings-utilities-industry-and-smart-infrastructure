"""Reports that go out by email when a day, a week or a month is over."""

import logging
import smtplib
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, HTTPException
from psycopg import Connection
from pydantic import BaseModel, Field

from app.auth import Current, Db, Manager
from app.config import settings
from app.db import audit
from app.devices import owned
from app.notifications import RETRY_AFTER, Refused, send_mail
from app.report_words import PERIODS
from app.reports import Kind, Period, as_csv, bounds, build, filename, heading, shown

log = logging.getLogger("report_mail")
router = APIRouter(prefix="/report-schedules", tags=["reports"])
WORDS = {
    "en": {"subject": "{period} report, {site}, {first}", "to": "to", "open": "Open on the platform",
           "file": "The attached files open in Excel and other spreadsheets.", "stop": "You receive this because someone at {tenant} added you to a scheduled report."},
    "ar": {"subject": "تقرير {period}، {site}، {first}", "to": "إلى", "open": "الفتح على المنصة",
           "file": "تُفتح الملفات المرفقة في Excel وبرامج الجداول الأخرى.", "stop": "تصلك هذه الرسالة لأن أحداً في {tenant} أضافك إلى تقرير مجدول."},
}


class ScheduleIn(BaseModel):
    site_id: UUID
    kinds: list[Kind] = Field(min_length=1, max_length=7)
    period: Period
    send_hour: int = Field(7, ge=0, le=23)
    recipients: list[UUID] = Field(min_length=1, max_length=50)
    enabled: bool = True


SQL = """SELECT r.id, r.site_id, r.kinds, r.period, r.send_hour, r.recipients, r.enabled, s.name_en AS site_en, s.name_ar AS site_ar, s.timezone,
           (SELECT jsonb_build_object('at', max(m.sent_at), 'failed', count(*) FILTER (WHERE m.status = 'failed')) FROM report_mails m
            WHERE m.schedule_id = r.id AND m.period_start = (SELECT max(period_start) FROM report_mails WHERE schedule_id = r.id)) AS last
         FROM report_schedules r JOIN sites s ON s.id = r.site_id WHERE r.tenant_id = %s"""


@router.get("")
def schedules(session: Current, db: Db):
    return {"email_works": bool(settings().smtp_host),
            "schedules": db.execute(SQL + " ORDER BY r.created_at", [session.tenant_id]).fetchall(),
            "people": db.execute("""SELECT u.id, u.name FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
                                    WHERE r.tenant_id = %s AND u.active ORDER BY u.name""", [session.tenant_id]).fetchall()}


def _check(db, session, body: ScheduleIn) -> list:
    owned(db, "sites", body.site_id, session.tenant_id)
    people = set(body.recipients)
    known = db.execute("""SELECT count(*) AS n FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
                          WHERE r.tenant_id = %s AND u.active AND u.id = ANY(%s)""", [session.tenant_id, list(people)]).fetchone()["n"]
    # Only people with an account: an address typed by hand could send a customer's figures anywhere.
    if known < len(people):
        raise HTTPException(422, "Choose people from this organisation")
    return [body.site_id, list(dict.fromkeys(body.kinds)), body.period, body.send_hour, list(people), body.enabled]


@router.post("", status_code=201)
def create(body: ScheduleIn, session: Manager, db: Db):
    row = db.execute("""INSERT INTO report_schedules (tenant_id, site_id, kinds, period, send_hour, recipients, enabled)
                        VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id""", [session.tenant_id, *_check(db, session, body)]).fetchone()
    audit(db, session.tenant_id, session.user_id, "report_schedule.create", row["id"], body.model_dump(mode="json"))
    return db.execute(SQL + " AND r.id = %s", [session.tenant_id, row["id"]]).fetchone()


@router.put("/{schedule_id}")
def replace(schedule_id: UUID, body: ScheduleIn, session: Manager, db: Db):
    owned(db, "report_schedules", schedule_id, session.tenant_id)
    db.execute("""UPDATE report_schedules SET site_id = %s, kinds = %s, period = %s, send_hour = %s, recipients = %s, enabled = %s
                  WHERE id = %s""", [*_check(db, session, body), schedule_id])
    audit(db, session.tenant_id, session.user_id, "report_schedule.update", schedule_id, body.model_dump(mode="json"))
    return db.execute(SQL + " AND r.id = %s", [session.tenant_id, schedule_id]).fetchone()


@router.delete("/{schedule_id}", status_code=204)
def delete(schedule_id: UUID, session: Manager, db: Db):
    owned(db, "report_schedules", schedule_id, session.tenant_id)
    db.execute("DELETE FROM report_schedules WHERE id = %s", [schedule_id])
    audit(db, session.tenant_id, session.user_id, "report_schedule.delete", schedule_id)


# In the worker --------------------------------------------------------------------------------------------------------


def last_ended(period: str, today: date) -> tuple[date, date]:
    first, _ = bounds(period, today)
    return bounds(period, first - timedelta(days=1))


def queue_reports(conn: Connection, now: datetime | None = None) -> None:
    """After an outage only the latest period goes out, not one email for each that was missed."""
    now = now or datetime.now(UTC)
    if not settings().smtp_host:
        return
    for r in conn.execute("""SELECT r.*, s.timezone FROM report_schedules r JOIN sites s ON s.id = r.site_id WHERE r.enabled""").fetchall():
        local = now.astimezone(ZoneInfo(r["timezone"]))
        first, after = last_ended(r["period"], local.date())
        due = datetime(after.year, after.month, after.day, r["send_hour"], tzinfo=local.tzinfo)
        # A period that ended before the schedule was made is not sent.
        if now < due or after < r["created_at"].astimezone(local.tzinfo).date():
            continue
        # A late reading, from a site that was cut off, can still be in time: the hour of sending is the customer's choice.
        conn.execute("""INSERT INTO report_mails (schedule_id, user_id, period_start) SELECT %s, p, %s FROM unnest(%s::uuid[]) p
                        ON CONFLICT DO NOTHING""", [r["id"], first, r["recipients"]])


def send_next(conn: Connection) -> bool:
    """Sends one waiting report. False when there is none."""
    m = conn.execute(
        """SELECT m.*, r.kinds, r.period, r.tenant_id, r.site_id, r.recipients FROM report_mails m JOIN report_schedules r ON r.id = m.schedule_id
           WHERE m.status = 'pending' AND m.next_at <= now() AND r.enabled ORDER BY m.next_at LIMIT 1 FOR UPDATE OF m SKIP LOCKED""").fetchone()
    if not m:
        return False
    # Read now: the person may have left, or been taken off the list, since it was queued.
    person = conn.execute(
        """SELECT u.email, coalesce(p.lang, 'en') AS lang, t.name_en, t.name_ar FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
           JOIN tenants t ON t.id = r.tenant_id LEFT JOIN notification_preferences p ON p.user_id = u.id AND p.tenant_id = r.tenant_id
           WHERE u.id = %s AND r.tenant_id = %s AND u.active""", [m["user_id"], m["tenant_id"]]).fetchone()
    key = [m["schedule_id"], m["user_id"], m["period_start"]]
    if not person or m["user_id"] not in m["recipients"]:
        _done(conn, key, "not_wanted")
        return True
    try:
        with conn.transaction():
            mail = compose(conn, m, person)
        send_mail(mail)
    except Refused as exc:
        _done(conn, key, str(exc))
    except psycopg.OperationalError:
        raise
    except Exception as exc:  # whatever is wrong with one report, the next one still has to go out
        if isinstance(exc, (OSError, smtplib.SMTPException)):
            log.warning("could not send a report: %s", type(exc).__name__)
        else:
            log.exception("could not make a report")
        if m["attempts"] >= len(RETRY_AFTER):
            _done(conn, key, "no_answer")
        else:
            conn.execute("""UPDATE report_mails SET attempts = attempts + 1, next_at = now() + %s, error = 'no_answer'
                            WHERE schedule_id = %s AND user_id = %s AND period_start = %s""", [RETRY_AFTER[m["attempts"]], *key])
    else:
        _done(conn, key, None)
        audit(conn, m["tenant_id"], None, "report.send", m["schedule_id"],
              {"to": str(m["user_id"]), "kinds": m["kinds"], "period": m["period"], "first": m["period_start"].isoformat()})
    return True


def _done(conn, key: list, error: str | None) -> None:
    conn.execute("""UPDATE report_mails SET status = %s, error = %s, attempts = attempts + 1, sent_at = %s
                    WHERE schedule_id = %s AND user_id = %s AND period_start = %s""",
                 ["failed" if error else "sent", error, None if error else datetime.now(UTC), *key])


def compose(conn, m: dict, person: dict) -> EmailMessage:
    lang, s = person["lang"], settings()
    words, base = WORDS[lang], s.public_url.rstrip("/")
    site = conn.execute("SELECT * FROM sites WHERE id = %s", [m["site_id"]]).fetchone()
    zone, day = ZoneInfo(site["timezone"]), m["period_start"]
    made = [build(conn, m["tenant_id"], site, kind, m["period"], day) for kind in m["kinds"]]
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Auto-Submitted"] = s.mail_from, person["email"], "auto-generated"
    subject = words["subject"].format(period=PERIODS[m["period"]][lang == "ar"], site=site[f"name_{lang}"], first=day.isoformat())
    mail["Subject"] = " ".join(subject.split())[:200]
    parts = [f"{' '.join(site[f'name_{lang}'].split())}, {day.isoformat()} {words['to']} {made[0]['last'].isoformat()}"]
    for r in made:
        lines = [r[f"title_{lang}"], *(f"  {heading(i, lang)}: {shown(i['value'], i, lang, zone)}" for i in r["summary"])]
        lines += [f"  {n[lang]}" for n in r["notes"]] if not r["tables"] else []
        lines.append(f"  {words['open']}: {base}/reports?kind={r['kind']}&site={site['id']}&period={r['period']}&day={day.isoformat()}")
        parts.append("\n".join(lines))
    mail.set_content("\n\n".join([*parts, words["file"], words["stop"].format(tenant=" ".join(person[f"name_{lang}"].split()))]) + "\n")
    for r in made:
        if r["tables"]:
            mail.add_attachment(as_csv(r, lang), maintype="text", subtype="csv", filename=filename(r))
    return mail
