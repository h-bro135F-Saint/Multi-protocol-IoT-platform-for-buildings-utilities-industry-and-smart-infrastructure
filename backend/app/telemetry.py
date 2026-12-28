from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import AwareDatetime

from app.auth import Current, Db
from app.devices import owned

router = APIRouter(tags=["telemetry"])
BUCKETS = [5, 10, 30, 60, 300, 900, 3600, 21600, 86400]


@router.get("/overview")
def overview(session: Current, db: Db):
    t = {"tenant": session.tenant_id}
    return {
        "devices": db.execute(
            """SELECT count(*) AS total, count(*) FILTER (WHERE last_seen_at > now()
                 - make_interval(secs => 3 * expected_interval_s)) AS online
               FROM devices WHERE tenant_id = %(tenant)s AND retired_at IS NULL""", t).fetchone(),
        "alarms": db.execute(
            """SELECT count(*) AS open, count(*) FILTER (WHERE severity = 'critical') AS critical
               FROM alarms WHERE tenant_id = %(tenant)s AND status <> 'cleared'""", t).fetchone(),
        "work_orders": db.execute(
            """SELECT count(*) AS open, count(*) FILTER (WHERE assignee_id IS NULL) AS unassigned
               FROM work_orders WHERE tenant_id = %(tenant)s AND status <> 'closed'""", t).fetchone(),
        "messages_24h": db.execute(
            """SELECT count(*) FILTER (WHERE status = 'accepted') AS accepted,
                 count(*) FILTER (WHERE status = 'rejected') AS rejected,
                 coalesce(sum(duplicate_count), 0)::int AS duplicates
               FROM raw_events WHERE tenant_id = %(tenant)s AND received_at > now() - interval '24 hours'""",
            t).fetchone(),
        "ingestion_running": db.execute(
            """SELECT EXISTS (SELECT 1 FROM worker_heartbeat WHERE name = 'ingest' AND broker_connected
                 AND beat_at > now() - interval '30 seconds') AS ok""").fetchone()["ok"],
    }


@router.get("/telemetry/latest")
def latest(session: Current, db: Db):
    return db.execute("""SELECT * FROM latest_device_state l WHERE tenant_id = %s AND NOT EXISTS (
                           SELECT 1 FROM devices d WHERE d.id = l.device_id AND d.retired_at IS NOT NULL)
                         ORDER BY device_id, metric, channel""",
                      [session.tenant_id]).fetchall()


@router.get("/telemetry/query")
def query(device_id: UUID, metric: str, session: Current, db: Db, start: AwareDatetime | None = None,
          end: AwareDatetime | None = None, hours: float = 24, max_points: int = 200):
    """Averages per time bucket, good readings only. Without a start, covers the last
    `hours`. A bucket with no readings has null, never zero."""
    device = owned(db, "devices", device_id, session.tenant_id, past=True)
    end = end or datetime.now(UTC)
    if not 0 < hours <= 366 * 24:
        raise HTTPException(422, "Choose a range between one second and one year")
    start = start or end - timedelta(hours=hours)
    span = (end - start).total_seconds()
    if not 0 < span <= 366 * 86400:
        raise HTTPException(422, "Choose a range between one second and one year")
    # A bucket shorter than the reporting interval would show gaps that are not real.
    smallest = max(span / min(max(max_points, 10), 1000), device["expected_interval_s"])
    bucket = next((b for b in BUCKETS if b >= smallest), BUCKETS[-1])
    rows = db.execute(
        """SELECT channel, time_bucket(make_interval(secs => %(b)s), observed_at) AS at,
             avg(value) AS avg, min(value) AS min, max(value) AS max
           FROM telemetry_readings
           WHERE tenant_id = %(t)s AND device_id = %(d)s AND metric = %(m)s AND quality = 'good'
             AND observed_at >= %(s)s AND observed_at < %(e)s
           GROUP BY 1, 2 ORDER BY 1, 2""",
        {"b": bucket, "s": start, "e": end, "t": session.tenant_id, "d": device_id, "m": metric}).fetchall()
    found: dict[str, dict] = {}
    for r in rows:
        found.setdefault(r["channel"], {})[r["at"]] = {k: r[k] for k in ("at", "avg", "min", "max")}
    # The same grid as time_bucket, which counts from Monday 2000-01-03.
    step, origin = timedelta(seconds=bucket), datetime(2000, 1, 3, tzinfo=UTC)
    first = origin + (start - origin) // step * step
    grid = [first + n * step for n in range(-((first - end) // step))]
    series = {channel: [points.get(at, {"at": at, "avg": None, "min": None, "max": None}) for at in grid]
              for channel, points in found.items()}
    return {"metric": metric, "bucket_s": bucket, "start": start, "end": end,
            "series": [{"channel": c, "points": p} for c, p in series.items()]}
