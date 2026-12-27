"""Watches the platform itself and tells the people who run it. It cannot report its own death: an outside monitor should
ask for /status, which says when this has stopped."""

import logging
import shutil
import smtplib
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage

from psycopg import Connection

from app.config import settings
from app.notifications import send_mail

log = logging.getLogger("watch")
WAIT = timedelta(minutes=3)  # something that lasts a moment is no news
AGAIN = timedelta(days=1)
LEAST_FREE = 0.15
MOST_WAITING = 2000
RESTORE_TEST_DAYS = 35


def problems(conn: Connection, now: datetime, connected: bool, waiting: int, free: float) -> dict[str, str]:
    """What is wrong now, by name. The text is for the operator and names no customer's data."""
    s, found = settings(), {}
    if not connected:
        found["broker"] = "The worker has no connection to the MQTT broker, so no readings arrive."
    if waiting > MOST_WAITING:
        found["backlog"] = f"{waiting} messages are waiting to be stored. The database may be too slow."
    if free < LEAST_FREE:
        found["disk"] = f"Only {free:.1%} of the disk is free."
    late = conn.execute(
        """SELECT (SELECT count(*) FROM notification_deliveries d JOIN notifications n ON n.id = d.notification_id
                   WHERE d.status = 'pending' AND d.channel = 'email' AND n.created_at < %(t)s)
                + (SELECT count(*) FROM account_mails WHERE status = 'pending' AND created_at < %(t)s) AS n""",
        {"t": now - timedelta(minutes=15)}).fetchone()["n"]
    if late:
        found["mail"] = f"{late} emails have waited for more than 15 minutes. Check the mail server's settings."
    strange = conn.execute("SELECT count(*) AS n FROM quarantined_messages WHERE received_at > %s", [now - timedelta(hours=1)]).fetchone()["n"]
    if strange > 1000:
        found["unknown_devices"] = f"{strange} messages in the last hour came from devices that nobody registered."
    ending = conn.execute("""SELECT count(*) AS n, min(expires_at) AS first FROM collector_access
                             WHERE revoked_at IS NULL AND expires_at < %s""", [now + timedelta(days=30)]).fetchone()
    if ending["n"]:
        found["collector_files"] = f"The connection files of {ending['n']} site collectors end soon, the first on {ending['first']:%Y-%m-%d}."
    if s.backup_hours:
        last = conn.execute("""SELECT max(finished_at) FILTER (WHERE kind = 'backup' AND ok) AS good, max(finished_at) FILTER (WHERE kind = 'restore_test' AND ok)
                                 AS tested, min(finished_at) AS first FROM backups""").fetchone()
        since = last["good"] or conn.execute("SELECT min(at) AS t FROM audit_events").fetchone()["t"] or now
        if now - since > timedelta(hours=s.backup_hours):
            found["backup"] = "The last good backup is from " + (f"{last['good']:%Y-%m-%d %H:%M} UTC." if last["good"] else "never.")
        if last["first"] and now - (last["tested"] or last["first"]) > timedelta(days=RESTORE_TEST_DAYS):
            found["restore_test"] = f"No backup has been restored as a test in the last {RESTORE_TEST_DAYS} days."
    return found


def watch(conn: Connection, connected: bool, waiting: int, now: datetime | None = None, free: float | None = None) -> None:
    now = now or datetime.now(UTC)
    if free is None:
        disk = shutil.disk_usage("/")
        free = disk.free / disk.total
    found = problems(conn, now, connected, waiting, free)
    for name, detail in found.items():
        conn.execute("""INSERT INTO system_problems (name, detail, since) VALUES (%s,%s,%s)
                        ON CONFLICT (name) DO UPDATE SET detail = excluded.detail""", [name, detail, now])
    over = conn.execute("DELETE FROM system_problems WHERE NOT name = ANY(%s) RETURNING *", [list(found)]).fetchall()
    for p in over:
        log.warning("solved: %s", p["name"])
    news = conn.execute("""SELECT * FROM system_problems WHERE since <= %s AND (mailed_at IS NULL OR mailed_at <= %s) ORDER BY since""",
                        [now - WAIT, now - AGAIN]).fetchall()
    for p in news:
        log.error("problem: %s: %s", p["name"], p["detail"])
    solved = [p for p in over if p["mailed_at"]]
    if (news or solved) and _tell(news, solved):
        conn.execute("UPDATE system_problems SET mailed_at = %s WHERE name = ANY(%s)", [now, [p["name"] for p in news]])


def _tell(news: list[dict], solved: list[dict]) -> bool:
    s = settings()
    if not s.operator_email or not s.smtp_host:
        return True
    mail = EmailMessage()
    mail["From"], mail["To"], mail["Auto-Submitted"] = s.mail_from, s.operator_email, "auto-generated"
    mail["Subject"] = f"{s.product_name}: " + (", ".join(p["name"] for p in news) if news else "solved: " + ", ".join(p["name"] for p in solved))
    lines = [f"{p['name']}, since {p['since']:%Y-%m-%d %H:%M} UTC\n{p['detail']}" for p in news] + [f"Solved: {p['name']}" for p in solved]
    mail.set_content("\n\n".join([*lines, f"What to do about each: docs/runbooks.md\n{s.public_url}"]) + "\n")
    try:
        send_mail(mail)
        return True
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("could not tell the operator: %s", type(exc).__name__)
        return False


def tidy(conn: Connection) -> None:
    """Deletes what is no longer needed, a little at a time so that nothing else has to wait."""
    s = settings()
    conn.execute("DELETE FROM sign_in_failures WHERE at < now() - interval '30 days'")
    conn.execute("DELETE FROM account_links WHERE expires_at < now() - interval '30 days'")
    conn.execute("DELETE FROM account_mails WHERE status <> 'pending' AND created_at < now() - interval '90 days'")
    conn.execute("DELETE FROM sessions WHERE expires_at < now() - interval '90 days'")
    if s.raw_message_days:
        conn.execute("""DELETE FROM raw_events WHERE id IN (SELECT id FROM raw_events WHERE received_at < now() - make_interval(days => %s)
                        ORDER BY id LIMIT 20000)""", [s.raw_message_days])
    if s.audit_days:
        conn.execute("DELETE FROM audit_events WHERE at < now() - make_interval(days => %s)", [s.audit_days])
