"""What the rules engine, the API and the worker share about work orders."""

from datetime import datetime, timedelta

from psycopg import Connection

from app.db import audit, notify
from app.notices import tell

SEVERITY = {"high": "critical", "medium": "warning", "low": "info"}
# Seconds to accept and to finish, until the customer sets their own. The clock runs day and night.
TARGETS = {"high": (30 * 60, 4 * 3600), "medium": (4 * 3600, 24 * 3600), "low": (24 * 3600, 72 * 3600)}


def targets(conn: Connection, tenant_id) -> dict[str, dict]:
    own = {r["priority"]: r for r in conn.execute("SELECT * FROM job_targets WHERE tenant_id = %s", [tenant_id])}
    return {p: {"respond_s": own[p]["respond_s"], "resolve_s": own[p]["resolve_s"]} if p in own
            else {"respond_s": respond, "resolve_s": resolve} for p, (respond, resolve) in TARGETS.items()}


def add_note(conn: Connection, tenant_id, work_order_id, author_id, kind: str, body: str, at: datetime | None = None) -> None:
    conn.execute(
        """INSERT INTO work_order_notes (tenant_id, work_order_id, author_id, kind, body, done_at)
           VALUES (%s,%s,%s,%s,%s,coalesce(%s, now()))""", [tenant_id, work_order_id, author_id, kind, body, at])
    notify(conn, tenant_id, "work_order")


def technician_name(conn: Connection, tenant_id, user_id) -> str | None:
    row = user_id and conn.execute(
        """SELECT u.name FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
           WHERE u.id = %s AND r.tenant_id = %s AND r.role = 'technician' AND u.active""", [user_id, tenant_id]).fetchone()
    return row["name"] if row else None


def acknowledge_alarm(conn: Connection, tenant_id, user_id, alarm_id) -> bool:
    """False when it was acknowledged before or has cleared."""
    if not conn.execute("UPDATE alarms SET status = 'acknowledged', acknowledged_by = %s, snoozed_until = NULL WHERE id = %s "
                        "AND status = 'active' RETURNING id", [user_id, alarm_id]).fetchone():
        return False
    conn.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, actor_id, at) VALUES (%s,%s,'acknowledged',%s,now())",
                 [tenant_id, alarm_id, user_id])
    audit(conn, tenant_id, user_id, "alarm.acknowledge", alarm_id)
    notify(conn, tenant_id, "alarm")
    return True


def create_job(conn: Connection, tenant_id, *, title: tuple[str, str], priority: str, at: datetime, asset_id=None,
               device_id=None, rule_id=None, channel="", assignee_id=None, checklist=(), photo_required=False,
               created_by=None, site_id=None, plan_id=None, planned_for=None, not_before: datetime | None = None):
    """checklist: steps as {"en", "ar"}, and "asset_id" for a step that is at another place. A technician who has left since
    the rule was written is not assigned. not_before: a planned day that the deadline waits for."""
    number = conn.execute("UPDATE tenants SET last_work_order = last_work_order + 1 WHERE id = %s RETURNING last_work_order",
                          [tenant_id]).fetchone()["last_work_order"]
    name = technician_name(conn, tenant_id, assignee_id)
    target = targets(conn, tenant_id)[priority]
    job = conn.execute(
        """INSERT INTO work_orders (tenant_id, number, title_en, title_ar, asset_id, device_id, rule_id, channel, priority,
             created_at, created_by, assignee_id, photo_required, site_id, plan_id, planned_for, respond_by, resolve_by)
           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        [tenant_id, number, *title, asset_id, device_id, rule_id, channel, priority, at, created_by,
         assignee_id if name else None, photo_required, site_id, plan_id, planned_for, at + timedelta(seconds=target["respond_s"]),
         max(at + timedelta(seconds=target["resolve_s"]), not_before or at)]).fetchone()["id"]
    for position, step in enumerate(checklist):
        conn.execute("INSERT INTO work_order_checks (tenant_id, work_order_id, position, text_en, text_ar, asset_id) VALUES (%s,%s,%s,%s,%s,%s)",
                     [tenant_id, job, position, step["en"], step["ar"], step.get("asset_id")])
    if name:
        add_note(conn, tenant_id, job, created_by, "assignment", name, at)
        tell(conn, tenant_id, "job_assigned", SEVERITY[priority], title, people=[assignee_id], work_order_id=job)
    notify(conn, tenant_id, "work_order")
    return job


def check_deadlines(conn: Connection, now: datetime) -> None:
    """Marks each missed deadline once, and tells the office and the technician."""
    late = [("respond", "status = 'open'"), ("resolve", "status NOT IN ('closed', 'on_hold')")]
    for deadline, waiting in late:
        for job in conn.execute(
                f"""UPDATE work_orders SET {deadline}_late = true WHERE {waiting} AND {deadline}_by <= %s AND NOT {deadline}_late
                    RETURNING *""", [now]).fetchall():
            add_note(conn, job["tenant_id"], job["id"], None, "late", deadline, now)
            tell(conn, job["tenant_id"], f"job_{deadline}_late", SEVERITY[job["priority"]], (job["title_en"], job["title_ar"]),
                 office=True, people=[job["assignee_id"]], work_order_id=job["id"])
