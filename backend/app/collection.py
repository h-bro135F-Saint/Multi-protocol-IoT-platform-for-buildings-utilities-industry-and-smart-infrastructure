"""Waste collection: which bins need emptying, in what order to visit them, and one work order for the round."""

import itertools
import math
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.auth import Current, Db, Operator
from app.db import audit
from app.devices import owned
from app.reports import emptied, hourly, site_devices
from app.work import create_job, technician_name

router = APIRouter(prefix="/collection", tags=["collection"])
LOOK_BACK = timedelta(days=14)
FULL = 100
MOST_STOPS = 60


def kilometres(a: tuple, b: tuple) -> float:
    """As the crow flies. Streets are longer."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def shortest(stops: list[tuple], start: tuple | None) -> list[int]:
    """A good order, not a proven best one: go to the nearest next stop, then undo crossings until nothing helps."""
    if not stops:
        return []
    points = [start or stops[0], *stops]
    far = [[kilometres(a, b) for b in points] for a in points]
    order, left = [0], set(range(1, len(points)))
    while left:
        order.append(min(left, key=lambda i: (far[order[-1]][i], i)))
        left.remove(order[-1])
    better = True
    while better:
        better = False
        for i in range(1, len(order) - 1):
            for j in range(i + 1, len(order)):
                a, b, c = order[i - 1], order[i], order[j]
                d = order[j + 1] if j + 1 < len(order) else None
                gain = far[a][b] + (far[c][d] if d else 0) - far[a][c] - (far[b][d] if d else 0)
                if gain > 1e-9:
                    order[i:j + 1] = reversed(order[i:j + 1])
                    better = True
    return [i - 1 for i in order[1:]]


def full_at(hours: list[dict]) -> datetime | None:
    """When the bin will be full if it goes on filling as it has since it was last emptied."""
    _, _, since = emptied(hours, "fill_pct")
    hours = [h for h in hours if not since or h["hour"] >= since]
    if len(hours) < 2:
        return None
    first, last = hours[0], hours[-1]
    long, gain = last["last_at"] - first["last_at"], last["last"] - first["last"]
    if long < timedelta(hours=6) or gain < 2:
        return None  # too short or too flat to say anything
    ahead = long * ((FULL - last["last"]) / gain)
    return last["last_at"] + ahead if ahead < timedelta(days=60) else None


def bins(db, tenant_id, site_id, now: datetime) -> list[dict]:
    devices = [d for d in site_devices(db, tenant_id, site_id, ["fill_pct"]) if d["asset_id"] and not d["retired_at"]]
    data = hourly(db, tenant_id, devices, ["fill_pct"], now - LOOK_BACK, now)
    latest = {(r["device_id"], r["metric"]): r for r in db.execute(
        "SELECT * FROM latest_device_state WHERE tenant_id = %s AND metric IN ('fill_pct', 'weight_kg') AND channel = '' AND quality = 'good'", [tenant_id])}
    weights = {d["asset_id"]: latest.get((d["id"], "weight_kg")) for d in site_devices(db, tenant_id, site_id, ["weight_kg"]) if not d["retired_at"]}
    places = {r["id"]: r for r in db.execute("SELECT * FROM assets WHERE tenant_id = %s AND site_id = %s", [tenant_id, site_id])}
    planned = {r["asset_id"]: r for r in db.execute(
        """SELECT c.asset_id, w.id, w.number FROM work_order_checks c JOIN work_orders w ON w.id = c.work_order_id
           WHERE c.tenant_id = %s AND c.asset_id IS NOT NULL AND c.done_at IS NULL AND w.status <> 'closed'""", [tenant_id])}
    out = []
    for d in devices:
        place, now_, weight = places[d["asset_id"]], latest.get((d["id"], "fill_pct")), weights.get(d["asset_id"])
        hours = data.get((d["id"], "fill_pct", ""), [])
        out.append({
            "asset_id": place["id"], "device_id": d["id"], "name_en": place["name_en"], "name_ar": place["name_ar"],
            "latitude": place["latitude"], "longitude": place["longitude"], "fill": now_ and now_["value"], "seen_at": now_ and now_["observed_at"],
            "fresh": bool(now_) and now - now_["observed_at"] <= timedelta(seconds=max(3600, 3 * d["expected_interval_s"])),
            "weight": weight["value"] if weight else None, "full_at": full_at(hours), "emptied_at": emptied(hours, "fill_pct")[2],
            "job": planned.get(place["id"]) and {k: planned[place["id"]][k] for k in ("id", "number")}})
    return sorted(out, key=lambda b: -(b["fill"] or 0))


@router.get("")
def overview(site_id: UUID, session: Current, db: Db):
    site = owned(db, "sites", site_id, session.tenant_id)
    vehicles = db.execute(
        """SELECT d.id, d.name_en, d.name_ar, la.value AS latitude, lo.value AS longitude, la.observed_at FROM devices d
           JOIN latest_device_state la ON la.device_id = d.id AND la.metric = 'latitude_deg' AND la.quality = 'good'
           JOIN latest_device_state lo ON lo.device_id = d.id AND lo.metric = 'longitude_deg' AND lo.quality = 'good'
           WHERE d.tenant_id = %s AND d.site_id = %s AND d.retired_at IS NULL ORDER BY d.name_en""", [session.tenant_id, site_id]).fetchall()
    return {"bins": bins(db, session.tenant_id, site_id, datetime.now(UTC)), "vehicles": vehicles,
            "site": {k: site[k] for k in ("latitude", "longitude", "timezone")}}


class Round(BaseModel):
    site_id: UUID
    asset_ids: list[UUID] = Field(min_length=1, max_length=MOST_STOPS)
    vehicle_id: UUID | None = None


@router.post("/route")
def route(body: Round, session: Current, db: Db):
    found = overview(body.site_id, session, db)
    known = {b["asset_id"]: b for b in found["bins"]}
    if not set(body.asset_ids) <= set(known):
        raise HTTPException(404, "Not found")
    chosen = [known[i] for i in dict.fromkeys(body.asset_ids)]
    placed, lost = [b for b in chosen if b["latitude"] is not None], [b for b in chosen if b["latitude"] is None]
    begin = next((v for v in found["vehicles"] if v["id"] == body.vehicle_id), None) if body.vehicle_id else found["site"]
    if begin is None:
        raise HTTPException(404, "Not found")
    start = (begin["latitude"], begin["longitude"]) if begin["latitude"] is not None else None
    points = [(b["latitude"], b["longitude"]) for b in placed]
    order = shortest(points, start)
    line = ([start] if start else []) + [points[i] for i in order]
    return {"asset_ids": [placed[i]["asset_id"] for i in order] + [b["asset_id"] for b in lost], "without_place": [b["asset_id"] for b in lost],
            "start": start, "kilometres": sum(kilometres(a, b) for a, b in itertools.pairwise(line))}


class RoundJob(BaseModel):
    site_id: UUID
    asset_ids: list[UUID] = Field(min_length=1, max_length=MOST_STOPS)
    assignee_id: UUID | None = None
    priority: Literal["low", "medium", "high"] = "medium"
    photo_required: bool = False


@router.post("/jobs", status_code=201)
def make_job(body: RoundJob, session: Operator, db: Db):
    """The checklist is the round, in the order given."""
    # Locking the site keeps two people from sending two trucks to the same bins.
    owned(db, "sites", body.site_id, session.tenant_id, lock=True)
    known = {b["asset_id"]: b for b in bins(db, session.tenant_id, body.site_id, datetime.now(UTC))}
    stops = list(dict.fromkeys(body.asset_ids))
    if not set(stops) <= set(known):
        raise HTTPException(404, "Not found")
    if any(known[i]["job"] for i in stops):
        raise HTTPException(409, "One of these bins is already in an open work order")
    if body.assignee_id and not technician_name(db, session.tenant_id, body.assignee_id):
        raise HTTPException(422, "Choose a technician from this organisation")
    job = create_job(db, session.tenant_id, title=(f"Empty {len(stops)} bins" if len(stops) > 1 else "Empty 1 bin", f"تفريغ الحاويات ({len(stops)})"),
                     priority=body.priority, at=datetime.now(UTC), site_id=body.site_id, assignee_id=body.assignee_id,
                     photo_required=body.photo_required, created_by=session.user_id,
                     checklist=[{"en": known[i]["name_en"], "ar": known[i]["name_ar"], "asset_id": i} for i in stops])
    audit(db, session.tenant_id, session.user_id, "collection.create", job, body.model_dump(mode="json"))
    return {"id": job}
