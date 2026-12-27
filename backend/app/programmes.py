"""Timed programmes: one setting for a group of lamps or thermostats, by the clock or by the sun.

The worker looks at what should be set now, not at a list of past moments. After an outage it therefore applies the
step that is current, and not the ones that were missed."""

import logging
from datetime import UTC, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

import psycopg
from fastapi import APIRouter, HTTPException
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field, model_validator

from adapters.registry import CommandError, encode_command, profiles
from app.auth import Current, Db, Manager, Operator
from app.commands import request_command
from app.db import audit, notify
from app.devices import owned
from app.notices import tell
from app.operations import Words
from app.sun import sun

router = APIRouter(prefix="/programmes", tags=["programmes"])
log = logging.getLogger("programmes")
TRIES = 4
TRY_AGAIN = timedelta(minutes=5)
LOOK_AGAIN = timedelta(seconds=15)
EXPIRES_S = 900


class Step(BaseModel):
    days: list[Annotated[int, Field(ge=1, le=7)]] = Field(min_length=1, max_length=7)
    at: time | None = None
    sun: Literal["sunrise", "sunset"] | None = None
    offset_min: int = Field(0, ge=-180, le=180)
    value: float = Field(allow_inf_nan=False)

    @model_validator(mode="after")
    def one_moment(self):
        if (self.at is None) == (self.sun is None):
            raise ValueError("Give a time, or sunrise or sunset")
        if self.at and self.at.tzinfo:
            raise ValueError("The time is in the site's own time")
        self.days = sorted(set(self.days))
        return self


class Target(BaseModel):
    device_id: UUID
    channel: str = Field("", max_length=20)


class ProgrammeIn(BaseModel):
    site_id: UUID
    name_en: Words
    name_ar: Words
    kind: str = Field(max_length=50)
    steps: list[Step] = Field(min_length=1, max_length=20)
    targets: list[Target] = Field(min_length=1, max_length=500)
    enabled: bool = True


def moment(step: dict, day, zone: ZoneInfo, place: tuple | None) -> datetime | None:
    if step["at"]:
        return datetime.combine(day, time.fromisoformat(step["at"]), zone).astimezone(UTC)
    times = place and sun(day, *place)
    return times[step["sun"] == "sunset"] + timedelta(minutes=step["offset_min"]) if times else None


def around(steps: list[dict], zone: str, place: tuple | None, now: datetime) -> tuple[tuple | None, tuple | None]:
    """The step in force and the one after it, each as (moment, step)."""
    today, all_ = now.astimezone(ZoneInfo(zone)).date(), []
    for offset in range(-8, 9):
        day = today + timedelta(days=offset)
        for position, step in enumerate(steps):
            if day.isoweekday() in step["days"] and (at := moment(step, day, ZoneInfo(zone), place)):
                all_.append((at, position, step))
    all_.sort(key=lambda s: s[:2])
    past, future = [s for s in all_ if s[0] <= now], [s for s in all_ if s[0] > now]
    return (past[-1][0], past[-1][2]) if past else None, (future[0][0], future[0][2]) if future else None


def _place(row: dict) -> tuple | None:
    return (row["latitude"], row["longitude"]) if row["latitude"] is not None else None


SQL = """SELECT p.*, s.timezone, s.latitude, s.longitude, u.name AS saved_by_name,
           (SELECT jsonb_agg(jsonb_build_object('device_id', t.device_id, 'channel', t.channel, 'state', t.state, 'problem', t.problem,
              'name_en', d.name_en, 'name_ar', d.name_ar, 'control_enabled', d.control_enabled) ORDER BY d.name_en, t.channel)
            FROM programme_targets t JOIN devices d ON d.id = t.device_id WHERE t.programme_id = p.id) AS targets
         FROM programmes p JOIN sites s ON s.id = p.site_id JOIN users u ON u.id = p.saved_by WHERE p.tenant_id = %s"""


def _show(row: dict) -> dict:
    current, following = around(row["steps"], row["timezone"], _place(row), datetime.now(UTC))

    def view(found):
        return found and {"at": found[0], "value": found[1]["value"]}
    return {k: v for k, v in row.items() if k not in ("latitude", "longitude", "saved_by", "told_due_at")} | {
        "placed": row["latitude"] is not None, "current": view(current), "following": view(following), "targets": row["targets"] or []}


@router.get("")
def programmes(session: Current, db: Db):
    return [_show(r) for r in db.execute(SQL + " ORDER BY p.name_en", [session.tenant_id])]


def _check(db, tenant_id, body: ProgrammeIn) -> None:
    site = owned(db, "sites", body.site_id, tenant_id)
    if any(s.sun for s in body.steps) and site["latitude"] is None:
        raise HTTPException(422, "Set the site's position first, so that sunrise and sunset are known")
    if len({(t.device_id, t.channel) for t in body.targets}) < len(body.targets):
        raise HTTPException(422, "A device is chosen twice")
    for target in body.targets:
        device = owned(db, "devices", target.device_id, tenant_id)
        if device["site_id"] != body.site_id:
            raise HTTPException(422, "Choose devices of one site")
        for step in body.steps:
            try:
                encode_command(profiles()[device["model_key"], device["profile_version"]], body.kind, target.channel, step.value)
            except CommandError as exc:
                raise HTTPException(422, str(exc)) from exc


def _save(db, session, body: ProgrammeIn, programme_id=None) -> dict:
    _check(db, session.tenant_id, body)
    steps = Jsonb([s.model_dump(mode="json") for s in body.steps])
    values = [body.site_id, body.name_en, body.name_ar, body.kind, steps, body.enabled, session.user_id]
    if programme_id:
        db.execute("""UPDATE programmes SET site_id = %s, name_en = %s, name_ar = %s, kind = %s, steps = %s, enabled = %s, saved_by = %s,
                        told_due_at = NULL WHERE id = %s""", [*values, programme_id])
        db.execute("DELETE FROM programme_targets WHERE programme_id = %s", [programme_id])
    else:
        programme_id = db.execute("""INSERT INTO programmes (tenant_id, site_id, name_en, name_ar, kind, steps, enabled, saved_by)
                                     VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""", [session.tenant_id, *values]).fetchone()["id"]
    try:
        with db.transaction():
            for target in body.targets:
                db.execute("INSERT INTO programme_targets (tenant_id, programme_id, device_id, channel, kind) VALUES (%s,%s,%s,%s,%s)",
                           [session.tenant_id, programme_id, target.device_id, target.channel, body.kind])
    except UniqueViolation as exc:
        raise HTTPException(409, "One of these devices already follows another programme for the same setting") from exc
    return _show(db.execute(SQL + " AND p.id = %s", [session.tenant_id, programme_id]).fetchone())


@router.post("", status_code=201)
def create(body: ProgrammeIn, session: Manager, db: Db):
    row = _save(db, session, body)
    audit(db, session.tenant_id, session.user_id, "programme.create", row["id"], body.model_dump(mode="json"))
    return row


@router.put("/{programme_id}")
def replace(programme_id: UUID, body: ProgrammeIn, session: Manager, db: Db):
    owned(db, "programmes", programme_id, session.tenant_id, lock=True)
    row = _save(db, session, body, programme_id)
    audit(db, session.tenant_id, session.user_id, "programme.update", programme_id, body.model_dump(mode="json"))
    return row


@router.delete("/{programme_id}", status_code=204)
def delete(programme_id: UUID, session: Manager, db: Db):
    row = owned(db, "programmes", programme_id, session.tenant_id, lock=True)
    db.execute("DELETE FROM programmes WHERE id = %s", [programme_id])
    audit(db, session.tenant_id, session.user_id, "programme.delete", programme_id, {"name_en": row["name_en"]})


class Now(BaseModel):
    value: float = Field(allow_inf_nan=False)
    reason: str = Field(min_length=3, max_length=500)


@router.post("/{programme_id}/send")
def send_all(programme_id: UUID, body: Now, session: Operator, db: Db):
    """The whole group at once, until the programme's next step. One device that refuses does not stop the others."""
    row, results = owned(db, "programmes", programme_id, session.tenant_id, lock=True), []
    for t in db.execute("SELECT * FROM programme_targets WHERE programme_id = %s ORDER BY device_id, channel", [programme_id]).fetchall():
        problem = None
        try:
            request_command(db, session.tenant_id, session.user_id, t["device_id"], row["kind"], t["channel"], body.value, body.reason,
                            EXPIRES_S, programme_id)
            # A step that is still being tried must not undo this a moment later.
            db.execute("""UPDATE programme_targets SET next_try_at = NULL, state = 'done', problem = NULL
                          WHERE device_id = %s AND channel = %s AND kind = %s""", [t["device_id"], t["channel"], t["kind"]])
        except HTTPException as exc:
            problem = exc.detail
        results.append({"device_id": t["device_id"], "channel": t["channel"], "problem": problem})
    return results


# In the worker --------------------------------------------------------------------------------------------------------


def run_programmes(conn: Connection, now: datetime) -> None:
    for p in conn.execute("""SELECT p.*, s.timezone, s.latitude, s.longitude FROM programmes p JOIN sites s ON s.id = p.site_id
                             WHERE p.enabled FOR UPDATE OF p SKIP LOCKED""").fetchall():
        try:
            with conn.transaction():
                _run(conn, p, now)
        except psycopg.OperationalError:
            raise
        except Exception:  # one programme that cannot run must not stop the others
            log.exception("programme %s could not run", p["id"])


def _run(conn, p: dict, now: datetime) -> None:
    current, _ = around(p["steps"], p["timezone"], _place(p), now)
    if not current:
        return
    due, step = current
    conn.execute("""UPDATE programme_targets SET due_at = %(due)s, state = 'waiting', attempts = 0, next_try_at = %(now)s, problem = NULL,
                      command_id = NULL WHERE programme_id = %(id)s AND due_at IS DISTINCT FROM %(due)s""",
                 {"due": due, "now": now, "id": p["id"]})
    waiting = conn.execute("""SELECT t.*, c.status, c.error FROM programme_targets t LEFT JOIN device_commands c ON c.id = t.command_id
                              WHERE t.programme_id = %s AND t.next_try_at <= %s ORDER BY t.device_id, t.channel FOR UPDATE OF t""",
                           [p["id"], now]).fetchall()
    if not waiting:
        return
    for t in waiting:
        _advance(conn, p, step, t, now)
    failed = conn.execute("SELECT count(*) AS n FROM programme_targets WHERE programme_id = %s AND state = 'failed'", [p["id"]]).fetchone()["n"]
    if failed and p["told_due_at"] != due:
        conn.execute("UPDATE programmes SET told_due_at = %s WHERE id = %s", [due, p["id"]])
        tell(conn, p["tenant_id"], "programme_failed", "warning", (p["name_en"], p["name_ar"]), office=True)
    notify(conn, p["tenant_id"], "telemetry")


def _advance(conn, p: dict, step: dict, t: dict, now: datetime) -> None:
    def note(state, problem=None, wait=None, command=t["command_id"], attempts=t["attempts"]):
        conn.execute("""UPDATE programme_targets SET state = %s, problem = %s, next_try_at = %s, command_id = %s, attempts = %s
                        WHERE device_id = %s AND channel = %s AND kind = %s""",
                     [state, problem, wait and now + wait, command, attempts, t["device_id"], t["channel"], t["kind"]])

    def again(problem):
        attempts = t["attempts"] + (t["state"] == "waiting")
        note("failed" if attempts >= TRIES else "waiting", problem, None if attempts >= TRIES else TRY_AGAIN, None, attempts)

    if t["state"] == "sent":
        if t["status"] == "acknowledged":
            note("done")
        elif t["status"] in ("pending", "sent"):
            note("sent", wait=LOOK_AGAIN)
        else:
            again("The device did not confirm the command")
        return
    try:
        command = request_command(conn, p["tenant_id"], p["saved_by"], t["device_id"], p["kind"], t["channel"], step["value"],
                                  p["name_en"], EXPIRES_S, p["id"])
    except HTTPException as exc:
        again(exc.detail)
    else:
        note("sent", wait=LOOK_AGAIN, command=command, attempts=t["attempts"] + 1)
