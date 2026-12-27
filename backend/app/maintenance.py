"""Planned maintenance: work that comes back every so many days, weeks or months, and makes its own work orders."""

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from psycopg import Connection
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from app.auth import Current, Db, Manager
from app.db import audit
from app.devices import owned
from app.operations import Step, Words
from app.work import create_job, technician_name

router = APIRouter(prefix="/maintenance-plans", tags=["maintenance"])


def occurrence(first: date, every: int, unit: str, n: int) -> date:
    """The n-th due day. Counted from the first, so that the 31st stays the 31st in the months that have one."""
    if unit != "month":
        return first + timedelta(days=n * every * (7 if unit == "week" else 1))
    index = first.year * 12 + first.month - 1 + n * every
    year, month = index // 12, index % 12 + 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(first.day, last))


def next_after(first: date, every: int, unit: str, day: date) -> date:
    """The first due day later than `day`."""
    n = max(0, (day - first).days // (every * {"day": 1, "week": 7, "month": 31}[unit]))
    while occurrence(first, every, unit, n) <= day:
        n += 1
    return occurrence(first, every, unit, n)


class PlanIn(BaseModel):
    title_en: Words
    title_ar: Words
    asset_id: UUID | None = None
    device_id: UUID | None = None
    every: int = Field(ge=1, le=366)
    unit: Literal["day", "week", "month"]
    first_due: date
    lead_days: int = Field(0, ge=0, le=90)
    priority: Literal["low", "medium", "high"] = "medium"
    assignee_id: UUID | None = None
    checklist: list[Step] = Field([], max_length=30)
    photo_required: bool = False
    enabled: bool = True

    @model_validator(mode="after")
    def sensible(self):
        if (self.asset_id is None) == (self.device_id is None):
            raise ValueError("Choose one asset or one device")
        if not date(2000, 1, 1) <= self.first_due <= date(2100, 1, 1):
            raise ValueError("Choose a day in this century")
        return self


SQL = """SELECT m.*, a.name_en AS asset_en, a.name_ar AS asset_ar, d.name_en AS device_en, d.name_ar AS device_ar, s.timezone, u.name AS assignee,
           (SELECT jsonb_build_object('id', w.id, 'number', w.number, 'planned_for', w.planned_for) FROM work_orders w
            WHERE w.plan_id = m.id AND w.status <> 'closed') AS open_job,
           (SELECT max(w.closed_at) FROM work_orders w WHERE w.plan_id = m.id) AS last_done_at
         FROM maintenance_plans m LEFT JOIN assets a ON a.id = m.asset_id LEFT JOIN devices d ON d.id = m.device_id
         JOIN sites s ON s.id = coalesce(a.site_id, d.site_id) LEFT JOIN users u ON u.id = m.assignee_id"""


@router.get("")
def plans(session: Current, db: Db):
    return db.execute(SQL + " WHERE m.tenant_id = %s ORDER BY m.enabled DESC, m.next_due, m.title_en", [session.tenant_id]).fetchall()


def _save(db, session, body: PlanIn, plan: dict | None) -> dict:
    owned(db, "assets" if body.asset_id else "devices", body.asset_id or body.device_id, session.tenant_id)
    if body.assignee_id and not technician_name(db, session.tenant_id, body.assignee_id):
        raise HTTPException(422, "Choose a technician from this organisation")
    data = body.model_dump() | {"checklist": Jsonb(body.model_dump()["checklist"]), "next_due": body.first_due}
    if plan:
        if (body.first_due, body.every, body.unit) == (plan["first_due"], plan["every"], plan["unit"]):
            del data["next_due"]  # the calendar did not change, so what was already made is not made again
        elif last := db.execute("SELECT max(planned_for) AS day FROM work_orders WHERE plan_id = %s", [plan["id"]]).fetchone()["day"]:
            data["next_due"] = next_after(body.first_due, body.every, body.unit, last)
        db.execute(f"UPDATE maintenance_plans SET {', '.join(f'{key} = %s' for key in data)} WHERE id = %s", [*data.values(), plan["id"]])
        return db.execute(SQL + " WHERE m.id = %s", [plan["id"]]).fetchone()
    row = db.execute(f"INSERT INTO maintenance_plans (tenant_id, {', '.join(data)}) VALUES (%s{', %s' * len(data)}) RETURNING id",
                     [session.tenant_id, *data.values()]).fetchone()
    return db.execute(SQL + " WHERE m.id = %s", [row["id"]]).fetchone()


@router.post("", status_code=201)
def create(body: PlanIn, session: Manager, db: Db):
    row = _save(db, session, body, None)
    audit(db, session.tenant_id, session.user_id, "plan.create", row["id"], body.model_dump(mode="json"))
    return row


@router.put("/{plan_id}")
def replace(plan_id: UUID, body: PlanIn, session: Manager, db: Db):
    row = _save(db, session, body, owned(db, "maintenance_plans", plan_id, session.tenant_id, lock=True))
    audit(db, session.tenant_id, session.user_id, "plan.update", plan_id, body.model_dump(mode="json"))
    return row


@router.delete("/{plan_id}", status_code=204)
def delete(plan_id: UUID, session: Manager, db: Db):
    """The work orders it made stay."""
    row = owned(db, "maintenance_plans", plan_id, session.tenant_id, lock=True)
    db.execute("DELETE FROM maintenance_plans WHERE id = %s", [plan_id])
    audit(db, session.tenant_id, session.user_id, "plan.delete", plan_id, {"title_en": row["title_en"]})


def make_planned_jobs(conn: Connection, now: datetime | None = None) -> None:
    """A plan never has two unfinished work orders. If several due days passed, one work order stands for them."""
    now = now or datetime.now(UTC)
    for m in conn.execute(
            """SELECT m.*, s.timezone, coalesce(a.site_id, d.site_id) AS site FROM maintenance_plans m LEFT JOIN assets a ON a.id = m.asset_id
               LEFT JOIN devices d ON d.id = m.device_id JOIN sites s ON s.id = coalesce(a.site_id, d.site_id)
               WHERE m.enabled AND m.next_due - m.lead_days <= (%s AT TIME ZONE s.timezone)::date
                 AND NOT EXISTS (SELECT 1 FROM work_orders w WHERE w.plan_id = m.id AND w.status <> 'closed')
               FOR UPDATE OF m SKIP LOCKED""", [now]).fetchall():
        zone = ZoneInfo(m["timezone"])
        today, due = now.astimezone(zone).date(), m["next_due"]
        create_job(conn, m["tenant_id"], title=(m["title_en"], m["title_ar"]), priority=m["priority"], at=now, asset_id=m["asset_id"],
                   device_id=m["device_id"], assignee_id=m["assignee_id"], checklist=m["checklist"], photo_required=m["photo_required"],
                   plan_id=m["id"], planned_for=due, not_before=datetime.combine(due + timedelta(days=1), time(), zone))
        conn.execute("UPDATE maintenance_plans SET next_due = %s WHERE id = %s",
                     [next_after(m["first_due"], m["every"], m["unit"], max(due, today)), m["id"]])
