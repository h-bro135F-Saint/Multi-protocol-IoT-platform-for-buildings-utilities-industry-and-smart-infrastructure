"""Rules, alarms and work orders."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from adapters.registry import metric_dictionary
from app.auth import Current, Db, Manager, Operator, Technician
from app.db import audit, notify
from app.devices import owned
from app.engine import reset_rule

router = APIRouter(tags=["operations"])


class RuleIn(BaseModel):
    name_en: str = Field(min_length=1, max_length=200)
    name_ar: str = Field(min_length=1, max_length=200)
    kind: Literal["threshold", "offline"]
    asset_id: UUID | None = None
    device_id: UUID | None = None
    metric: str | None = None
    comparator: Literal["lt", "gt"] | None = None
    threshold: float | None = None
    clear_threshold: float | None = None
    duration_s: int = Field(0, ge=0, le=7 * 86400)
    severity: Literal["info", "warning", "critical"]
    create_work_order: bool = True

    @model_validator(mode="after")
    def complete(self):
        if self.kind == "offline":
            return self
        if self.metric not in metric_dictionary() or None in (self.comparator, self.threshold, self.clear_threshold):
            raise ValueError("A threshold rule needs a known metric, a comparator, a threshold and a clear threshold")
        if not (self.asset_id or self.device_id):
            raise ValueError("A threshold rule needs an asset or a device")
        gap = self.clear_threshold - self.threshold
        if (self.comparator == "lt" and gap < 0) or (self.comparator == "gt" and gap > 0):
            raise ValueError("The clear threshold is on the wrong side of the threshold")
        return self


@router.get("/rules")
def rules(session: Current, db: Db):
    return db.execute("SELECT * FROM rules WHERE tenant_id = %s ORDER BY name_en", [session.tenant_id]).fetchall()


def _check_targets(db, body: RuleIn, tenant_id: str) -> None:
    if body.asset_id:
        owned(db, "assets", body.asset_id, tenant_id)
    if body.device_id:
        owned(db, "devices", body.device_id, tenant_id)


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, session: Manager, db: Db):
    _check_targets(db, body, session.tenant_id)
    data = body.model_dump()
    row = db.execute(f"INSERT INTO rules (tenant_id, {', '.join(data)}) VALUES (%s{', %s' * len(data)}) RETURNING *",
                     [session.tenant_id, *data.values()]).fetchone()
    audit(db, session.tenant_id, session.user_id, "rule.create", row["id"])
    return row


@router.put("/rules/{rule_id}")
def replace_rule(rule_id: UUID, body: RuleIn, session: Manager, db: Db):
    owned(db, "rules", rule_id, session.tenant_id)
    _check_targets(db, body, session.tenant_id)
    data = body.model_dump()
    row = db.execute(f"UPDATE rules SET {', '.join(f'{key} = %s' for key in data)} WHERE id = %s RETURNING *",
                     [*data.values(), rule_id]).fetchone()
    reset_rule(db, session.tenant_id, rule_id)
    audit(db, session.tenant_id, session.user_id, "rule.update", rule_id)
    return row


class RulePatch(BaseModel):
    enabled: bool


@router.patch("/rules/{rule_id}")
def update_rule(rule_id: UUID, body: RulePatch, session: Manager, db: Db):
    owned(db, "rules", rule_id, session.tenant_id)
    row = db.execute("UPDATE rules SET enabled = %s WHERE id = %s RETURNING *", [body.enabled, rule_id]).fetchone()
    if not body.enabled:
        reset_rule(db, session.tenant_id, rule_id)
    audit(db, session.tenant_id, session.user_id, "rule.update", rule_id, {"enabled": body.enabled})
    return row


@router.get("/alarms")
def alarms(session: Current, db: Db, status: Literal["open", "cleared", "all"] = "all", limit: int = 100):
    where = {"open": "AND al.status <> 'cleared'", "cleared": "AND al.status = 'cleared'", "all": ""}[status]
    return db.execute(
        f"""SELECT al.*, r.name_en AS rule_en, r.name_ar AS rule_ar, r.metric, r.kind,
              d.name_en AS device_en, d.name_ar AS device_ar, a.name_en AS asset_en, a.name_ar AS asset_ar,
              s.timezone, w.number AS work_order_number, w.status AS work_order_status
            FROM alarms al JOIN rules r ON r.id = al.rule_id JOIN devices d ON d.id = al.device_id
            JOIN sites s ON s.id = d.site_id LEFT JOIN assets a ON a.id = al.asset_id
            LEFT JOIN work_orders w ON w.id = al.work_order_id
            WHERE al.tenant_id = %s {where} ORDER BY (al.status = 'cleared'), al.opened_at DESC LIMIT %s""",
        [session.tenant_id, min(max(limit, 1), 500)]).fetchall()


@router.post("/alarms/{alarm_id}/acknowledge")
def acknowledge(alarm_id: UUID, session: Technician, db: Db):
    owned(db, "alarms", alarm_id, session.tenant_id)
    row = db.execute("UPDATE alarms SET status='acknowledged', acknowledged_by=%s WHERE id=%s AND status='active' "
                     "RETURNING *", [session.user_id, alarm_id]).fetchone()
    if not row:
        raise HTTPException(409, "This alarm is no longer waiting for acknowledgement")
    db.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, actor_id, at) "
               "VALUES (%s,%s,'acknowledged',%s,now())", [session.tenant_id, alarm_id, session.user_id])
    audit(db, session.tenant_id, session.user_id, "alarm.acknowledge", alarm_id)
    notify(db, session.tenant_id, "alarm")
    return row


NEXT = {"open": {"in_progress", "on_hold"}, "in_progress": {"on_hold", "closed"},
        "on_hold": {"in_progress"}, "closed": set()}

WORK_ORDER_SQL = """
SELECT w.*, u.name AS assignee, a.name_en AS asset_en, a.name_ar AS asset_ar, d.name_en AS device_en,
  d.name_ar AS device_ar, s.timezone,
  EXISTS (SELECT 1 FROM alarms al WHERE al.work_order_id = w.id AND al.status <> 'cleared') AS alarm_open,
  coalesce((SELECT jsonb_agg(jsonb_build_object('id', n.id, 'kind', n.kind, 'body', n.body, 'author', nu.name,
      'created_at', n.created_at) ORDER BY n.id) FROM work_order_notes n LEFT JOIN users nu ON nu.id = n.author_id
      WHERE n.work_order_id = w.id), '[]') AS notes
FROM work_orders w LEFT JOIN users u ON u.id = w.assignee_id LEFT JOIN assets a ON a.id = w.asset_id
LEFT JOIN devices d ON d.id = w.device_id LEFT JOIN sites s ON s.id = coalesce(d.site_id, a.site_id)
WHERE w.tenant_id = %(tenant)s"""


@router.get("/work-orders")
def work_orders(session: Current, db: Db):
    return db.execute(WORK_ORDER_SQL + " ORDER BY (w.status = 'closed'), w.number DESC LIMIT 200",
                      {"tenant": session.tenant_id}).fetchall()


@router.get("/technicians")
def technicians(session: Current, db: Db):
    return db.execute("""SELECT u.id, u.name FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
                         WHERE r.tenant_id = %s AND r.role = 'technician' AND u.active ORDER BY u.name""",
                      [session.tenant_id]).fetchall()


class Assign(BaseModel):
    assignee_id: UUID


class Move(BaseModel):
    status: Literal["in_progress", "on_hold", "closed"]
    note: str = Field("", max_length=4000)


class Note(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


def _locked(db, work_order_id, tenant_id) -> dict:
    row = db.execute("SELECT * FROM work_orders WHERE id = %s AND tenant_id = %s FOR UPDATE",
                     [work_order_id, tenant_id]).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    if row["status"] == "closed":
        raise HTTPException(409, "This work order is already closed")
    return row


def _note(db, session, work_order_id, kind, body) -> None:
    db.execute("INSERT INTO work_order_notes (tenant_id, work_order_id, author_id, kind, body) VALUES (%s,%s,%s,%s,%s)",
               [session.tenant_id, work_order_id, session.user_id, kind, body])
    audit(db, session.tenant_id, session.user_id, f"work_order.{kind}", work_order_id, {"body": body})
    notify(db, session.tenant_id, "work_order")


def _result(db, session, work_order_id):
    return db.execute(WORK_ORDER_SQL + " AND w.id = %(id)s",
                      {"tenant": session.tenant_id, "id": work_order_id}).fetchone()


@router.post("/work-orders/{work_order_id}/assign")
def assign(work_order_id: UUID, body: Assign, session: Operator, db: Db):
    _locked(db, work_order_id, session.tenant_id)
    person = next((t for t in technicians(session, db) if t["id"] == body.assignee_id), None)
    if not person:
        raise HTTPException(422, "Choose a technician from this organisation")
    db.execute("UPDATE work_orders SET assignee_id = %s WHERE id = %s", [person["id"], work_order_id])
    _note(db, session, work_order_id, "assignment", person["name"])
    return _result(db, session, work_order_id)


@router.post("/work-orders/{work_order_id}/status")
def move(work_order_id: UUID, body: Move, session: Technician, db: Db):
    row = _locked(db, work_order_id, session.tenant_id)
    if body.status not in NEXT[row["status"]]:
        raise HTTPException(409, f"A work order cannot go from {row['status']} to {body.status}")
    if body.status == "closed" and not body.note.strip():
        raise HTTPException(422, "Say what was done before closing")
    db.execute("UPDATE work_orders SET status = %s, closed_at = CASE WHEN %s = 'closed' THEN now() END WHERE id = %s",
               [body.status, body.status, work_order_id])
    _note(db, session, work_order_id, "status", body.status)
    if body.note.strip():
        _note(db, session, work_order_id, "note", body.note.strip())
    return _result(db, session, work_order_id)


@router.post("/work-orders/{work_order_id}/notes", status_code=201)
def add_note(work_order_id: UUID, body: Note, session: Technician, db: Db):
    _locked(db, work_order_id, session.tenant_id)
    _note(db, session, work_order_id, "note", body.body.strip())
    return _result(db, session, work_order_id)
