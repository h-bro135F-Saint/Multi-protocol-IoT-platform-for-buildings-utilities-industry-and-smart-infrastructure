"""Alarm rules, maintenance silences and alarms."""

from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from psycopg.types.json import Jsonb
from pydantic import AfterValidator, BaseModel, Field, model_validator

from adapters.registry import metric_dictionary
from app.auth import Current, Db, Manager, Operator, Technician
from app.db import audit, notify
from app.devices import owned
from app.engine import reset_rule
from app.work import acknowledge_alarm, technician_name

router = APIRouter(tags=["operations"])


def _filled(text: str) -> str:
    if not text.strip():
        raise ValueError("This cannot be left empty")
    return text.strip()


Words = Annotated[str, Field(max_length=300), AfterValidator(_filled)]


def _check_limits(limit) -> None:
    if limit.metric not in metric_dictionary() or None in (limit.comparator, limit.threshold, limit.clear_threshold):
        raise ValueError("A threshold rule needs a known metric, a comparator, a threshold and a clear threshold")
    gap = limit.clear_threshold - limit.threshold
    if (limit.comparator == "lt" and gap < 0) or (limit.comparator == "gt" and gap > 0):
        raise ValueError("The clear threshold is on the wrong side of the threshold")


class Condition(BaseModel):
    device_id: UUID
    metric: str
    comparator: Literal["lt", "gt"]
    threshold: float
    clear_threshold: float

    @model_validator(mode="after")
    def complete(self):
        _check_limits(self)
        return self


class Step(BaseModel):
    en: Words
    ar: Words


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
    also: list[Condition] = Field([], max_length=4)
    active_days: list[Annotated[int, Field(ge=1, le=7)]] | None = None
    active_from: time | None = None
    active_to: time | None = None
    escalate_after_s: int | None = Field(None, ge=60, le=7 * 86400)
    assignee_id: UUID | None = None
    checklist: list[Step] = Field([], max_length=30)
    photo_required: bool = False

    @model_validator(mode="after")
    def complete(self):
        if (self.active_from is None) != (self.active_to is None):
            raise ValueError("Give both the start and the end of the hours")
        if any(t and t.tzinfo for t in (self.active_from, self.active_to)):
            raise ValueError("The hours are in the site's own time")
        self.active_days = sorted(set(self.active_days or [])) or None
        if self.kind == "offline":
            if self.also:
                raise ValueError("Only a threshold rule can have more conditions")
            return self
        if not (self.asset_id or self.device_id):
            raise ValueError("A threshold rule needs an asset or a device")
        _check_limits(self)
        return self


RULE_SQL = """SELECT r.*, coalesce((SELECT jsonb_agg(jsonb_build_object('device_id', c.device_id, 'metric', c.metric,
    'comparator', c.comparator, 'threshold', c.threshold, 'clear_threshold', c.clear_threshold) ORDER BY c.position)
  FROM rule_conditions c WHERE c.rule_id = r.id), '[]') AS also FROM rules r WHERE r.tenant_id = %s"""


@router.get("/rules")
def rules(session: Current, db: Db):
    return db.execute(RULE_SQL + " ORDER BY r.name_en", [session.tenant_id]).fetchall()


def _check_targets(db, body: RuleIn, tenant_id: str) -> None:
    if body.asset_id:
        owned(db, "assets", body.asset_id, tenant_id)
    for device_id in filter(None, [body.device_id, *(c.device_id for c in body.also)]):
        owned(db, "devices", device_id, tenant_id)
    if body.assignee_id and not technician_name(db, tenant_id, body.assignee_id):
        raise HTTPException(422, "Choose a technician from this organisation")


def _save_rule(db, session, body: RuleIn, rule_id: UUID | None) -> dict:
    _check_targets(db, body, session.tenant_id)
    data = body.model_dump(exclude={"also", "checklist"}) | {"checklist": Jsonb(body.model_dump()["checklist"])}
    if rule_id:
        db.execute(f"UPDATE rules SET {', '.join(f'{key} = %s' for key in data)} WHERE id = %s", [*data.values(), rule_id])
        db.execute("DELETE FROM rule_conditions WHERE rule_id = %s", [rule_id])
    else:
        rule_id = db.execute(f"INSERT INTO rules (tenant_id, {', '.join(data)}) VALUES (%s{', %s' * len(data)}) RETURNING id",
                             [session.tenant_id, *data.values()]).fetchone()["id"]
    for position, condition in enumerate(body.also):
        more = condition.model_dump()
        db.execute(f"INSERT INTO rule_conditions (tenant_id, rule_id, position, {', '.join(more)}) VALUES (%s,%s,%s{', %s' * len(more)})",
                   [session.tenant_id, rule_id, position, *more.values()])
    return db.execute(RULE_SQL + " AND r.id = %s", [session.tenant_id, rule_id]).fetchone()


@router.post("/rules", status_code=201)
def create_rule(body: RuleIn, session: Manager, db: Db):
    row = _save_rule(db, session, body, None)
    audit(db, session.tenant_id, session.user_id, "rule.create", row["id"], body.model_dump(mode="json"))
    return row


@router.put("/rules/{rule_id}")
def replace_rule(rule_id: UUID, body: RuleIn, session: Manager, db: Db):
    owned(db, "rules", rule_id, session.tenant_id)
    row = _save_rule(db, session, body, rule_id)
    reset_rule(db, session.tenant_id, rule_id)
    # Kept in full, so that an old alarm can be explained by the rule as it was.
    audit(db, session.tenant_id, session.user_id, "rule.update", rule_id, body.model_dump(mode="json"))
    return row


class RulePatch(BaseModel):
    enabled: bool


@router.patch("/rules/{rule_id}")
def update_rule(rule_id: UUID, body: RulePatch, session: Manager, db: Db):
    owned(db, "rules", rule_id, session.tenant_id)
    db.execute("UPDATE rules SET enabled = %s WHERE id = %s", [body.enabled, rule_id])
    if not body.enabled:
        reset_rule(db, session.tenant_id, rule_id)
    audit(db, session.tenant_id, session.user_id, "rule.update", rule_id, {"enabled": body.enabled})
    return db.execute(RULE_SQL + " AND r.id = %s", [session.tenant_id, rule_id]).fetchone()


class Silence(BaseModel):
    asset_id: UUID | None = None
    device_id: UUID | None = None
    minutes: int = Field(ge=5, le=7 * 24 * 60)
    reason: Words

    @model_validator(mode="after")
    def one_target(self):
        if (self.asset_id is None) == (self.device_id is None):
            raise ValueError("Choose one asset or one device")
        return self


SILENCE_SQL = """SELECT s.*, u.name AS created_by_name, d.name_en AS device_en, d.name_ar AS device_ar, a.name_en AS asset_en,
    a.name_ar AS asset_ar, t.timezone
  FROM silences s JOIN users u ON u.id = s.created_by LEFT JOIN devices d ON d.id = s.device_id LEFT JOIN assets a ON a.id = s.asset_id
  JOIN sites t ON t.id = coalesce(d.site_id, a.site_id) WHERE s.tenant_id = %s AND s.until > now()"""


@router.get("/silences")
def silences(session: Current, db: Db):
    return db.execute(SILENCE_SQL + " ORDER BY s.until", [session.tenant_id]).fetchall()


@router.post("/silences", status_code=201)
def silence(body: Silence, session: Operator, db: Db):
    """Planned maintenance. Always with an end, so that nobody can forget to switch the alarms on again."""
    owned(db, "assets" if body.asset_id else "devices", body.asset_id or body.device_id, session.tenant_id)
    row = db.execute(
        """INSERT INTO silences (tenant_id, asset_id, device_id, reason, created_by, until)
           VALUES (%s,%s,%s,%s,%s, now() + make_interval(mins => %s)) RETURNING id""",
        [session.tenant_id, body.asset_id, body.device_id, body.reason, session.user_id, body.minutes]).fetchone()
    audit(db, session.tenant_id, session.user_id, "silence.create", row["id"], body.model_dump(mode="json"))
    notify(db, session.tenant_id, "alarm")
    return db.execute(SILENCE_SQL + " AND s.id = %s", [session.tenant_id, row["id"]]).fetchone()


@router.delete("/silences/{silence_id}", status_code=204)
def end_silence(silence_id: UUID, session: Operator, db: Db):
    owned(db, "silences", silence_id, session.tenant_id)
    db.execute("UPDATE silences SET until = now(), ended_by = %s WHERE id = %s AND until > now()", [session.user_id, silence_id])
    audit(db, session.tenant_id, session.user_id, "silence.end", silence_id)
    notify(db, session.tenant_id, "alarm")


@router.get("/alarms")
def alarms(session: Current, db: Db, status: Literal["open", "cleared", "all"] = "all", limit: int = 100):
    where = {"open": "AND al.status <> 'cleared'", "cleared": "AND al.status = 'cleared'", "all": ""}[status]
    return db.execute(
        f"""SELECT al.*, r.name_en AS rule_en, r.name_ar AS rule_ar, r.metric, r.kind,
              d.name_en AS device_en, d.name_ar AS device_ar, a.name_en AS asset_en, a.name_ar AS asset_ar,
              s.timezone, w.number AS work_order_number, w.status AS work_order_status,
              (SELECT jsonb_agg(jsonb_build_object('event', e.event, 'at', e.at, 'actor', u.name) ORDER BY e.id)
                 FROM alarm_events e LEFT JOIN users u ON u.id = e.actor_id WHERE e.alarm_id = al.id) AS events
            FROM alarms al JOIN rules r ON r.id = al.rule_id JOIN devices d ON d.id = al.device_id
            JOIN sites s ON s.id = d.site_id LEFT JOIN assets a ON a.id = al.asset_id
            LEFT JOIN work_orders w ON w.id = al.work_order_id
            WHERE al.tenant_id = %s {where} ORDER BY (al.status = 'cleared'), al.opened_at DESC LIMIT %s""",
        [session.tenant_id, min(max(limit, 1), 500)]).fetchall()


@router.post("/alarms/{alarm_id}/acknowledge")
def acknowledge(alarm_id: UUID, session: Technician, db: Db):
    owned(db, "alarms", alarm_id, session.tenant_id)
    if not acknowledge_alarm(db, session.tenant_id, session.user_id, alarm_id):
        raise HTTPException(409, "This alarm is no longer waiting for acknowledgement")
    return owned(db, "alarms", alarm_id, session.tenant_id)


class Snooze(BaseModel):
    minutes: int = Field(ge=5, le=24 * 60)


@router.post("/alarms/{alarm_id}/snooze")
def snooze(alarm_id: UUID, body: Snooze, session: Operator, db: Db):
    """Puts off escalation. The office is reminded at the end if the alarm is still there."""
    owned(db, "alarms", alarm_id, session.tenant_id)
    until = datetime.now(UTC) + timedelta(minutes=body.minutes)
    row = db.execute(
        """UPDATE alarms a SET snoozed_until = %(until)s, escalate_at = CASE WHEN a.escalate_at IS NOT NULL
             THEN %(until)s + make_interval(secs => r.escalate_after_s) END
           FROM rules r WHERE r.id = a.rule_id AND a.id = %(id)s AND a.status = 'active' RETURNING a.*""",
        {"until": until, "id": alarm_id}).fetchone()
    if not row:
        raise HTTPException(409, "This alarm is no longer waiting for acknowledgement")
    db.execute("INSERT INTO alarm_events (tenant_id, alarm_id, event, actor_id, at) VALUES (%s,%s,'snoozed',%s,now())",
               [session.tenant_id, alarm_id, session.user_id])
    audit(db, session.tenant_id, session.user_id, "alarm.snooze", alarm_id, {"minutes": body.minutes})
    notify(db, session.tenant_id, "alarm")
    return row
