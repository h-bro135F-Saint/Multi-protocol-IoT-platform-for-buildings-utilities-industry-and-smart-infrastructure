"""Work orders: from the alarm to the technician and back, with the evidence that the job was done."""

import hashlib
import io
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from PIL import Image, ImageOps
from psycopg.errors import UniqueViolation
from pydantic import BaseModel, Field, model_validator

from app.auth import Current, Db, Manager, Operator, Technician
from app.db import audit
from app.devices import owned
from app.notices import tell
from app.operations import Words
from app.work import SEVERITY, acknowledge_alarm, add_note, create_job, targets, technician_name

router = APIRouter(tags=["work orders"])

JOB_SQL = """
SELECT w.*, u.name AS assignee, cu.name AS created_by_name, a.name_en AS asset_en, a.name_ar AS asset_ar, d.name_en AS device_en,
  d.name_ar AS device_ar, s.timezone, s.name_en AS site_en, s.name_ar AS site_ar,
  coalesce((SELECT jsonb_agg(jsonb_build_object('opened_at', al.opened_at, 'cleared_at', al.cleared_at) ORDER BY al.opened_at)
      FROM alarms al WHERE al.work_order_id = w.id), '[]') AS alarms,
  coalesce((SELECT jsonb_agg(jsonb_build_object('id', c.id, 'text_en', c.text_en, 'text_ar', c.text_ar, 'done', c.done_at IS NOT NULL,
      'latitude', ca.latitude, 'longitude', ca.longitude) ORDER BY c.position) FROM work_order_checks c
      LEFT JOIN assets ca ON ca.id = c.asset_id WHERE c.work_order_id = w.id), '[]') AS checks,
  coalesce((SELECT jsonb_agg(jsonb_build_object('id', p.id, 'kind', p.kind, 'taken_at', p.taken_at) ORDER BY p.taken_at)
      FROM work_order_attachments p WHERE p.work_order_id = w.id), '[]') AS attachments,
  coalesce((SELECT jsonb_agg(jsonb_build_object('id', n.id, 'kind', n.kind, 'body', n.body, 'author', nu.name, 'done_at', n.done_at,
      'created_at', n.created_at) ORDER BY n.done_at, n.id) FROM work_order_notes n LEFT JOIN users nu ON nu.id = n.author_id
      WHERE n.work_order_id = w.id), '[]') AS notes
FROM work_orders w LEFT JOIN users u ON u.id = w.assignee_id LEFT JOIN users cu ON cu.id = w.created_by
LEFT JOIN assets a ON a.id = w.asset_id LEFT JOIN devices d ON d.id = w.device_id LEFT JOIN sites s ON s.id = coalesce(w.site_id, d.site_id, a.site_id)
WHERE w.tenant_id = %(tenant)s"""


@router.get("/work-orders")
def work_orders(session: Current, db: Db, mine: bool = False, status: Literal["unfinished", "closed", "all"] = "all"):
    """`mine` is what a phone keeps: the caller's unfinished jobs, and those closed in the last day."""
    where = {"unfinished": " AND w.status <> 'closed'", "closed": " AND w.status = 'closed'", "all": ""}[status]
    if mine:
        where += " AND w.assignee_id = %(user)s AND (w.status <> 'closed' OR w.closed_at > now() - interval '1 day')"
    return db.execute(JOB_SQL + where + " ORDER BY (w.status = 'closed'), w.number DESC LIMIT 200",
                      {"tenant": session.tenant_id, "user": session.user_id}).fetchall()


@router.get("/work-orders/{work_order_id}")
def work_order(work_order_id: UUID, session: Current, db: Db):
    row = db.execute(JOB_SQL + " AND w.id = %(id)s", {"tenant": session.tenant_id, "id": work_order_id}).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


@router.get("/technicians")
def technicians(session: Current, db: Db):
    return db.execute("""SELECT u.id, u.name FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
                         WHERE r.tenant_id = %s AND r.role = 'technician' AND u.active ORDER BY u.name""",
                      [session.tenant_id]).fetchall()


class NewJob(BaseModel):
    title: Words
    description: str = Field("", max_length=4000)
    asset_id: UUID | None = None
    device_id: UUID | None = None
    priority: Literal["low", "medium", "high"] = "medium"
    assignee_id: UUID | None = None
    checklist: list[Words] = Field([], max_length=30)
    photo_required: bool = False

    @model_validator(mode="after")
    def one_place(self):
        if (self.asset_id is None) == (self.device_id is None):
            raise ValueError("Choose one asset or one device")
        return self


@router.post("/work-orders", status_code=201)
def new_job(body: NewJob, session: Operator, db: Db):
    place = owned(db, "assets" if body.asset_id else "devices", body.asset_id or body.device_id, session.tenant_id)
    if body.assignee_id and not technician_name(db, session.tenant_id, body.assignee_id):
        raise HTTPException(422, "Choose a technician from this organisation")
    at = datetime.now(UTC)
    job = create_job(db, session.tenant_id, title=(body.title, body.title), priority=body.priority, at=at,
                     asset_id=body.asset_id or place.get("asset_id"), device_id=body.device_id, assignee_id=body.assignee_id,
                     checklist=[{"en": c, "ar": c} for c in body.checklist], photo_required=body.photo_required,
                     created_by=session.user_id)
    if body.description.strip():
        add_note(db, session.tenant_id, job, session.user_id, "note", body.description.strip(), at)
    audit(db, session.tenant_id, session.user_id, "work_order.create", job, body.model_dump(mode="json"))
    return work_order(job, session, db)


class Target(BaseModel):
    respond_s: int = Field(ge=300, le=90 * 86400)
    resolve_s: int = Field(ge=300, le=90 * 86400)

    @model_validator(mode="after")
    def in_order(self):
        if self.resolve_s < self.respond_s:
            raise ValueError("The time to finish is shorter than the time to accept")
        return self


@router.get("/job-targets")
def job_targets(session: Current, db: Db):
    return targets(db, session.tenant_id)


@router.put("/job-targets/{priority}")
def set_target(priority: Literal["low", "medium", "high"], body: Target, session: Manager, db: Db):
    """For new work orders. The deadlines already given stay as they are."""
    db.execute("""INSERT INTO job_targets VALUES (%s,%s,%s,%s) ON CONFLICT (tenant_id, priority)
                  DO UPDATE SET respond_s = excluded.respond_s, resolve_s = excluded.resolve_s""",
               [session.tenant_id, priority, body.respond_s, body.resolve_s])
    audit(db, session.tenant_id, session.user_id, "job_target.update", priority, body.model_dump())
    return targets(db, session.tenant_id)


# What people do with a work order -------------------------------------------------------------------------------------

UNFINISHED = {"open", "accepted", "in_progress", "on_hold"}
# From which states an action is possible.
POSSIBLE = {
    "assign": UNFINISHED, "accept": {"open"}, "reject": UNFINISHED, "start": {"open", "accepted"},
    "hold": {"open", "accepted", "in_progress"}, "resume": {"on_hold"}, "close": {"in_progress"}, "reopen": {"closed"},
    "check": {"accepted", "in_progress"}, "uncheck": {"accepted", "in_progress"},
}
NEEDS_NOTE = {"reject": "Say why you hand it back", "hold": "Say why it is on hold", "close": "Say what was done before closing",
              "reopen": "Say why it is reopened", "note": "Write a note first"}
OFFICE_ONLY = {"assign", "reopen"}
MAX_AGE_S = 14 * 86400


class Action(BaseModel):
    """`age_s` is how long ago it happened, for a phone that had no signal. An age does not depend on the phone's clock."""
    id: UUID = Field(default_factory=uuid4)
    kind: Literal["assign", "accept", "reject", "start", "hold", "resume", "close", "reopen", "check", "uncheck", "note"]
    age_s: float = Field(0, ge=0, le=MAX_AGE_S)
    note: str = Field("", max_length=4000)
    assignee_id: UUID | None = None
    check_id: UUID | None = None
    scanned_asset_id: UUID | None = None
    signed_by: str = Field("", max_length=200)


def _lock(db, work_order_id, session) -> dict:
    row = db.execute("SELECT * FROM work_orders WHERE id = %s AND tenant_id = %s FOR UPDATE",
                     [work_order_id, session.tenant_id]).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return row


def _first_time(db, action_id, work_order_id, session) -> bool:
    """A phone sends an action again when it did not hear the answer. The second one changes nothing."""
    done = db.execute("SELECT * FROM work_order_actions WHERE id = %s", [action_id]).fetchone()
    if done and (str(done["user_id"]), done["work_order_id"]) != (session.user_id, work_order_id):
        raise HTTPException(409, "This action identifier is already used")
    if not done:
        db.execute("INSERT INTO work_order_actions (id, tenant_id, work_order_id, user_id) VALUES (%s,%s,%s,%s)",
                   [action_id, session.tenant_id, work_order_id, session.user_id])
    return not done


def _when(age_s: float, job: dict) -> datetime:
    now = datetime.now(UTC)
    return min(now, max(now - timedelta(seconds=age_s), job["created_at"]))


def _still_welcome(job: dict, at: datetime) -> None:
    """A note or photo from before the closing belongs to the job even if it arrives after it."""
    if job["status"] == "closed" and at > job["closed_at"]:
        raise HTTPException(409, "This work order is already closed")


@router.post("/work-orders/{work_order_id}/actions")
def act(work_order_id: UUID, body: Action, session: Technician, db: Db):
    job = _lock(db, work_order_id, session)
    if not _first_time(db, body.id, work_order_id, session):
        return work_order(work_order_id, session, db)
    kind, note, at = body.kind, body.note.strip(), _when(body.age_s, job)
    if kind in OFFICE_ONLY and session.role == "technician":
        raise HTTPException(403, "Your role does not allow this")
    if kind == "note":
        _still_welcome(job, at)
    else:
        if session.role == "technician" and job["assignee_id"] and str(job["assignee_id"]) != session.user_id:
            raise HTTPException(403, "This work order is assigned to someone else")
        if job["status"] not in POSSIBLE[kind]:
            raise HTTPException(409, "This work order is already closed" if job["status"] == "closed"
                                else "The work order has moved on, so this is no longer possible")
    if kind in NEEDS_NOTE and not note:
        raise HTTPException(422, NEEDS_NOTE[kind])

    if kind != "note":
        STEPS[kind](db, session, job, body, at)
    if note and kind != "reject":
        add_note(db, session.tenant_id, work_order_id, session.user_id, "note", note, at)
    audit(db, session.tenant_id, session.user_id, f"work_order.{kind}", work_order_id,
          body.model_dump(mode="json", exclude={"id", "kind"}, exclude_defaults=True))
    return work_order(work_order_id, session, db)


def _change(db, session, job, at, note_kind: str, note_body: str, **fields) -> None:
    if job["held_since"] and fields.get("status", "on_hold") != "on_hold":
        # Waiting time does not count against the deadline.
        fields |= {"held_since": None, "resolve_by": job["resolve_by"] and job["resolve_by"] + max(at - job["held_since"], timedelta())}
    db.execute(f"UPDATE work_orders SET {', '.join(f'{f} = %s' for f in fields)} WHERE id = %s", [*fields.values(), job["id"]])
    add_note(db, session.tenant_id, job["id"], session.user_id, note_kind, note_body, at)


def _titles(job) -> tuple[str, str]:
    return job["title_en"], job["title_ar"]


def _assign(db, session, job, body, at) -> None:
    name = technician_name(db, session.tenant_id, body.assignee_id)
    if not name:
        raise HTTPException(422, "Choose a technician from this organisation")
    if body.assignee_id == job["assignee_id"]:
        return
    # Someone new has to accept it again.
    _change(db, session, job, at, "assignment", name, assignee_id=body.assignee_id, status="open", accepted_at=None,
            arrived_at=None, arrival_scanned=False)
    tell(db, session.tenant_id, "job_assigned", SEVERITY[job["priority"]], _titles(job), people=[body.assignee_id],
         work_order_id=job["id"])


def _take(db, session, job, at) -> dict:
    """Accepting is an answer to the alarm too, so it need not be acknowledged separately."""
    for alarm in db.execute("SELECT id FROM alarms WHERE work_order_id = %s AND status = 'active'", [job["id"]]).fetchall():
        acknowledge_alarm(db, session.tenant_id, session.user_id, alarm["id"])
    if not job["assignee_id"] and session.role == "technician":
        name = technician_name(db, session.tenant_id, session.user_id)
        db.execute("UPDATE work_orders SET assignee_id = %s WHERE id = %s", [session.user_id, job["id"]])
        add_note(db, session.tenant_id, job["id"], session.user_id, "assignment", name, at)
    return {"accepted_at": job["accepted_at"] or at}


def _accept(db, session, job, body, at) -> None:
    _change(db, session, job, at, "status", "accepted", status="accepted", **_take(db, session, job, at))


def _reject(db, session, job, body, at) -> None:
    if not job["assignee_id"]:
        raise HTTPException(409, "Nobody has this work order")
    _change(db, session, job, at, "rejection", body.note.strip(), status="open", assignee_id=None, accepted_at=None,
            arrived_at=None, arrival_scanned=False)
    tell(db, session.tenant_id, "job_rejected", SEVERITY[job["priority"]], _titles(job), office=True, work_order_id=job["id"])


def _start(db, session, job, body, at) -> None:
    if body.scanned_asset_id and body.scanned_asset_id != job["asset_id"]:
        raise HTTPException(422, "The label belongs to another asset")
    _change(db, session, job, at, "status", "in_progress", status="in_progress", arrived_at=at,
            arrival_scanned=body.scanned_asset_id is not None, **_take(db, session, job, at))


def _hold(db, session, job, body, at) -> None:
    _change(db, session, job, at, "status", "on_hold", status="on_hold", held_since=at)


def _resume(db, session, job, body, at) -> None:
    status = "in_progress" if job["arrived_at"] else "accepted" if job["accepted_at"] else "open"
    _change(db, session, job, at, "status", status, status=status)


def _close(db, session, job, body, at) -> None:
    if db.execute("SELECT 1 FROM work_order_checks WHERE work_order_id = %s AND done_at IS NULL", [job["id"]]).fetchone():
        raise HTTPException(422, "Finish the checklist first")
    if job["photo_required"] and not db.execute(
            """SELECT 1 FROM work_order_attachments WHERE work_order_id = %(id)s AND kind = 'photo' AND created_at > coalesce(
                 (SELECT max(created_at) FROM work_order_notes WHERE work_order_id = %(id)s AND kind = 'status' AND body = 'reopened'),
                 '-infinity')""", {"id": job["id"]}).fetchone():
        raise HTTPException(422, "This work order needs a photo before it is closed")
    signed = body.signed_by.strip()
    if signed:
        add_note(db, session.tenant_id, job["id"], session.user_id, "signature", signed, at)
    _change(db, session, job, at, "status", "closed", status="closed", closed_at=at, signed_by=signed or None)


def _reopen(db, session, job, body, at) -> None:
    now, target = datetime.now(UTC), targets(db, session.tenant_id)[job["priority"]]
    try:
        with db.transaction():
            _change(db, session, job, at, "status", "reopened", status="open", closed_at=None, accepted_at=None, arrived_at=None,
                    arrival_scanned=False, signed_by=None, respond_late=False, resolve_late=False,
                    respond_by=now + timedelta(seconds=target["respond_s"]), resolve_by=now + timedelta(seconds=target["resolve_s"]))
    except UniqueViolation as exc:
        raise HTTPException(409, "The problem came back and already has a newer work order") from exc
    tell(db, session.tenant_id, "job_reopened", SEVERITY[job["priority"]], _titles(job), people=[job["assignee_id"]],
         work_order_id=job["id"])


def _check(db, session, job, body, at) -> None:
    done = body.kind == "check"
    row = db.execute(
        """UPDATE work_order_checks SET done_at = %s, done_by = %s WHERE id = %s AND work_order_id = %s
           AND (done_at IS NULL) = %s RETURNING id""",
        [at if done else None, session.user_id if done else None, body.check_id, job["id"], done]).fetchone()
    if row:
        add_note(db, session.tenant_id, job["id"], session.user_id, body.kind, str(row["id"]), at)
    elif not db.execute("SELECT 1 FROM work_order_checks WHERE id = %s AND work_order_id = %s", [body.check_id, job["id"]]).fetchone():
        raise HTTPException(404, "Not found")


STEPS = {"assign": _assign, "accept": _accept, "reject": _reject, "start": _start, "hold": _hold, "resume": _resume,
         "close": _close, "reopen": _reopen, "check": _check, "uncheck": _check}

# Photos and signatures ------------------------------------------------------------------------------------------------

MAX_BYTES, MAX_PIXELS, MAX_PICTURES, LONG_SIDE = 12 * 1024 * 1024, 25_000_000, 30, 2000


async def _body(request: Request, session: Technician) -> bytes:
    """Depends on the session, so that nobody can send a large body without signing in."""
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_BYTES:
            raise HTTPException(413, "The picture is too large")
    return bytes(data)


def _picture(data: bytes) -> bytes:
    """Draws the picture anew. That proves it is one, and leaves behind the place and phone details hidden in a photo."""
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as image:
            if image.width * image.height > MAX_PIXELS:
                raise HTTPException(413, "The picture is too large")
            upright = ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "This file is not a picture that can be used") from exc
    upright.thumbnail((LONG_SIDE, LONG_SIDE))
    page = Image.new("RGB", upright.size, "white")
    page.paste(upright, mask=upright.getchannel("A"))
    out = io.BytesIO()
    page.save(out, "JPEG", quality=85, optimize=True)
    return out.getvalue()


@router.post("/work-orders/{work_order_id}/pictures", status_code=201)
def add_picture(work_order_id: UUID, session: Technician, db: Db, data: Annotated[bytes, Depends(_body)], id: UUID,
                kind: Literal["photo", "signature"] = "photo", age_s: Annotated[float, Field(ge=0, le=MAX_AGE_S)] = 0):
    """The request body is the image file itself."""
    picture = _picture(data)
    job = _lock(db, work_order_id, session)
    if _first_time(db, id, work_order_id, session):
        at = _when(age_s, job)
        _still_welcome(job, at)
        if db.execute("SELECT count(*) AS n FROM work_order_attachments WHERE work_order_id = %s", [work_order_id]).fetchone()["n"] >= MAX_PICTURES:
            raise HTTPException(409, "This work order already has the most pictures it can hold")
        digest = hashlib.sha256(picture).hexdigest()
        db.execute(
            """INSERT INTO work_order_attachments (id, tenant_id, work_order_id, kind, content_type, size, sha256, data, created_by, taken_at)
               VALUES (%s,%s,%s,%s,'image/jpeg',%s,%s,%s,%s,%s)""",
            [id, session.tenant_id, work_order_id, kind, len(picture), digest, picture, session.user_id, at])
        if kind == "photo":
            add_note(db, session.tenant_id, work_order_id, session.user_id, "photo", str(id), at)
        audit(db, session.tenant_id, session.user_id, "work_order.picture", work_order_id, {"id": str(id), "sha256": digest})
    return work_order(work_order_id, session, db)


@router.get("/pictures/{picture_id}")
def picture(picture_id: UUID, session: Current, db: Db):
    row = db.execute("SELECT data FROM work_order_attachments WHERE id = %s AND tenant_id = %s",
                     [picture_id, session.tenant_id]).fetchone()
    if not row:
        raise HTTPException(404, "Not found")
    return Response(bytes(row["data"]), media_type="image/jpeg", headers={
        "Cache-Control": "private, max-age=86400, immutable", "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'"})
