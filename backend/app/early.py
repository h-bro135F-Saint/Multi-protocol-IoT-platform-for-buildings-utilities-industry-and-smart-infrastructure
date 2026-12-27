"""Early warnings: readings that are not as usual for this device, wear that is heading for an alarm limit, and sensors
that stopped moving. The statistics are in patterns.py; docs/early-warnings.md explains them.

A warning is a hint, not an alarm: it opens no work order by itself, nobody is reminded, and it ends by itself."""

from collections import defaultdict
from datetime import datetime, timedelta
from statistics import mean
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException
from psycopg import Connection
from pydantic import BaseModel

from adapters.registry import metric_dictionary
from app import patterns
from app.auth import Current, Db, Operator
from app.db import audit
from app.devices import owned
from app.engine import silenced
from app.notices import tell
from app.usage import HOUR, read_counters
from app.work import create_job

router = APIRouter(prefix="/early-warnings", tags=["early warnings"])

# metric: (smallest difference that matters, the same as a share of the usual, whether too low matters as well)
WATCHED = {
    "energy_import_kwh": (0.5, 0.25, False),
    "water_volume_m3": (0.05, 0.25, False),
    "temperature_c": (3, 0, True),
    "supply_air_temperature_c": (2, 0, True),
    "return_air_temperature_c": (3, 0, True),
    "chilled_water_supply_temperature_c": (1.5, 0, True),
    "duct_static_pressure_pa": (30, 0.3, True),
    "vibration_mm_s": (0.5, 0.25, False),
    "bearing_temperature_c": (5, 0, False),
}
# Readings that wear, dust or age move slowly one way. A tank or a bin fills and empties, so it is not here.
WEARS = ["vibration_mm_s", "bearing_temperature_c", "differential_pressure_pa", "duct_static_pressure_pa", "air_velocity_m_s",
         "supply_air_temperature_c", "chilled_water_supply_temperature_c", "thd_current_pct", "thd_voltage_pct", "battery_pct"]
STUCK = [*WATCHED, "humidity_pct", "co2_ppm", "differential_pressure_pa", "air_velocity_m_s"]
BATTERY_LOW = 15             # used where no alarm rule says otherwise
# Temperatures of rooms and air ducts. A meter's own temperature, or that of the weather, says nothing about a fault.
INDOORS = ("thermostat", "iaq", "hvac")
OUTDOORS = "iaq_7in1_outdoor"
LATE = timedelta(minutes=10)      # readings may still be on their way
DAY = timedelta(days=1)
QUIET = timedelta(days=30)
SOON = timedelta(days=14)
BATCH = 50


def counts(metric: str) -> bool:
    return metric_dictionary()[metric]["kind"] == "counter"


def wanted(device: dict, metric: str) -> bool:
    return metric != "temperature_c" or (device["model_key"].startswith(INDOORS) and device["model_key"] != OUTDOORS)


# Reading ---------------------------------------------------------------------------------------------------------------


def hours_of(db, tenant_id, devices: list[dict], metrics: list[str], start: datetime, end: datetime) -> dict:
    """{(device id, metric, channel): {hour: (value, whether it did not move)}}. For a meter the value is what it counted."""
    out = defaultdict(dict)
    counters = [m for m in metrics if counts(m)]
    by_id = {d["id"]: d for d in devices}
    for r in db.execute(
            """SELECT device_id, metric, channel, hour, avg, min = max AS flat FROM telemetry_hourly
               WHERE tenant_id = %s AND device_id = ANY(%s) AND metric = ANY(%s) AND hour >= %s AND hour < %s AND avg IS NOT NULL ORDER BY hour""",
            [tenant_id, list(by_id), [m for m in metrics if m not in counters], start, end]):
        if wanted(by_id[r["device_id"]], r["metric"]):
            out[r["device_id"], r["metric"], r["channel"]][r["hour"]] = (r["avg"], r["flat"])
    if not counters:
        return out
    for key, counted in read_counters(db, tenant_id, devices, counters, start, end).items():
        amounts = defaultdict(lambda: [0.0, 0.0])        # hour: amount, seconds covered
        for part in counted.parts:
            # An amount spread over a long silence says nothing about the single hours.
            if part.end - part.start > 3 * HOUR:
                continue
            at = part.start.replace(minute=0, second=0, microsecond=0)
            while at < part.end:
                amounts[at][0] += part.within(at, at + HOUR)
                amounts[at][1] += (min(part.end, at + HOUR) - max(part.start, at)).total_seconds()
                at += HOUR
        out[key] = {at: (amount * 3600 / seconds, amount == 0) for at, (amount, seconds) in sorted(amounts.items())
                    if start <= at < end and seconds >= 2700}
    return out


# Learning and checking -------------------------------------------------------------------------------------------------


def learn(db, tenant_id, devices: list[dict], hour: datetime) -> None:
    """Once a day: what each reading of these devices usually is."""
    ids = [d["id"] for d in devices]
    zones = {d["id"]: ZoneInfo(d["timezone"]) for d in devices}
    # A reading that is being warned about is not learned from, neither now nor later, unless someone said it is fine.
    odd = defaultdict(list)
    fresh = {}
    for f in db.execute("SELECT * FROM early_findings WHERE device_id = ANY(%s) AND kind <> 'trend' ORDER BY since", [ids]):
        key = f["device_id"], f["metric"], f["channel"]
        if f["answer"] == "normal_now":
            fresh[key] = f["since"]
        elif f["answer"] is None:
            odd[key].append((f["since"], f["ended_at"] or hour))
    learned = []
    for key, past in hours_of(db, tenant_id, devices, sorted({*WATCHED, *STUCK}), hour - patterns.LEARN_DAYS * DAY, hour).items():
        good = {at: v for at, v in past.items() if at >= fresh.get(key, at) and not any(a <= at < b for a, b in odd[key])}
        usual = None
        if good and len({at.date() for at in good}) >= patterns.LEAST_DAYS:
            floor, share, _ = WATCHED.get(key[1], (0, 0, False))
            values = [(patterns.slot(at.astimezone(zones[key[0]])), v) for at, (v, _) in good.items()]
            usual = patterns.learn(values, floor, share, mean(f for _, f in good.values()))
        learned.append([tenant_id, *key, hour, *(usual or (None, None, None, None, 1))])
    with db.cursor() as cur:
        cur.executemany(
            """INSERT INTO early_usual (tenant_id, device_id, metric, channel, learned_at, middle, low, high, day, flat) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
               ON CONFLICT (device_id, metric, channel) DO UPDATE SET learned_at = excluded.learned_at, middle = excluded.middle,
                 low = excluded.low, high = excluded.high, day = excluded.day, flat = excluded.flat""", learned)


def check(db, tenant_id, devices: list[dict], hour: datetime) -> None:
    """Looks at the hours up to `hour`, which has not begun to count."""
    by_id = {d["id"]: d for d in devices}
    ids = list(by_id)
    usual = {(u["device_id"], u["metric"], u["channel"]): u for u in db.execute(
        "SELECT * FROM early_usual WHERE device_id = ANY(%s) AND middle IS NOT NULL", [ids])}
    open_ = {(f["device_id"], f["metric"], f["channel"], f["kind"]): f for f in db.execute(
        "SELECT * FROM early_findings WHERE device_id = ANY(%s) AND ended_at IS NULL", [ids])}
    quiet = {(f["device_id"], f["metric"], f["channel"], f["kind"]) for f in db.execute(
        "SELECT * FROM early_findings WHERE device_id = ANY(%s) AND quiet_until > %s", [ids, hour])}
    alarmed = {(a["device_id"], a["metric"], a["channel"]) for a in db.execute(
        """SELECT a.device_id, r.metric, a.channel FROM alarms a JOIN rules r ON r.id = a.rule_id
           WHERE a.device_id = ANY(%s) AND a.status <> 'cleared' AND r.kind = 'threshold'""", [ids])}
    recent = hours_of(db, tenant_id, devices, sorted({*WATCHED, *STUCK}), hour - 7 * DAY, hour)
    # A reading that has gone silent keeps its warning: silence is not the same as being well again.
    for key, past in recent.items():
        if key not in usual or not past:
            continue
        u = patterns.Usual(usual[key]["middle"], usual[key]["low"], usual[key]["high"], usual[key]["day"], usual[key]["flat"])
        device, metric = by_id[key[0]], key[1]
        zone = ZoneInfo(device["timezone"])
        last = [past.get(hour - n * HOUR) for n in range(24, 0, -1)]

        moving = [v for v in last if v is not None and not v[1]]
        still = [v for v in last if v is not None]
        stopped = len(still) >= 20 and not moving and len({v for v, _ in still}) == 1 and u.flat < 0.05 and (counts(metric) or still[-1][0] != 0)
        finding = open_.get((*key, "stuck"))
        if stopped and not finding and (*key, "stuck") not in quiet and not silenced(db, device, hour):
            begun = next((at + HOUR for at in sorted(past, reverse=True) if not past[at][1]), min(past))
            _open(db, device, key, "stuck", hour, since=begun, rising=False, value=still[-1][0])
        elif finding and len(moving) >= patterns.RUN:
            _end(db, finding, hour)

        if metric not in WATCHED:
            continue
        both = WATCHED[metric][2]
        def side(at: datetime) -> int:
            way = patterns.side(u, patterns.slot(at.astimezone(zone)), past[at][0])  # noqa: B023
            return way if both or way > 0 else 0  # noqa: B023
        # A reading that comes late or seldom leaves hours out.
        known = [at for n in range(24, 0, -1) if (at := hour - n * HOUR) in past]
        if not known:
            continue
        sides, latest = [side(at) for at in known], known[-1]
        value, middle = past[latest][0], u.middle[patterns.slot(latest.astimezone(zone))]
        day, day_before = ([(patterns.slot(at.astimezone(zone)), past[at][0]) for n in range(24) if (at := end - n * HOUR) in past]
                           for end in (hour - HOUR, hour - 25 * HOUR))
        off = patterns.drift(u, day, day_before)
        off = off if both or off > 0 else 0
        if finding["whole_day"] if finding else off and not patterns.outside(sides):
            value = mean(v for _, v in day)
            middle = mean(u.middle[at] for at, _ in day if u.middle[at] is not None)
        finding = open_.get((*key, "unusual"))
        if finding:
            # Lamps left on at night are only odd at night, so it takes a whole day to be sure that it is over.
            if stopped or (*key, "trend") in open_ or (len(still) >= 12 and sum(map(bool, sides)) < patterns.RUN and not off):
                _end(db, finding, hour)
            elif sides[-1] or off:
                db.execute("UPDATE early_findings SET value = %s, usual = %s WHERE id = %s", [value, middle, finding["id"]])
        elif (way := patterns.outside(sides) or (off > 0) - (off < 0)) and not stopped and key not in alarmed and (*key, "trend") not in open_ \
                and (*key, "unusual") not in quiet and not silenced(db, device, hour):
            whole_day = not patterns.outside(sides)
            since = hour - 2 * DAY if whole_day else latest
            for at in () if whole_day else sorted(past, reverse=True):
                if side(at) != way:
                    break
                since = at
            _open(db, device, key, "unusual", hour, since=since, rising=way > 0, value=value, usual=middle, whole_day=whole_day)


def limits_of(db, devices: list[dict]) -> dict:
    """{(device id, metric): [(limit, whether it is reached by rising)]}, from the alarm rules people have set."""
    out = defaultdict(list)
    for r in db.execute(
            """SELECT d.id, r.metric, r.threshold, r.comparator = 'gt' AS rising FROM devices d JOIN rules r ON r.tenant_id = d.tenant_id
                 AND (r.device_id = d.id OR r.asset_id = d.asset_id)
               WHERE d.id = ANY(%s) AND r.enabled AND r.kind = 'threshold' AND r.metric = ANY(%s)
                 AND NOT EXISTS (SELECT 1 FROM rule_conditions c WHERE c.rule_id = r.id)""", [[d["id"] for d in devices], WEARS]):
        out[r["id"], r["metric"]].append((r["threshold"], r["rising"]))
    return out


def daily(db, tenant_id, devices: list[dict], hour: datetime, days: int = patterns.LEARN_DAYS) -> dict:
    """{(device id, metric, channel): [(local day, middle value)]} for whole days."""
    out = defaultdict(list)
    for r in db.execute(
            """SELECT h.device_id, h.metric, h.channel, (h.hour AT TIME ZONE s.timezone)::date AS day,
                 percentile_cont(0.5) WITHIN GROUP (ORDER BY h.avg) AS value
               FROM telemetry_hourly h JOIN devices d ON d.id = h.device_id JOIN sites s ON s.id = d.site_id
               WHERE h.tenant_id = %(t)s AND h.device_id = ANY(%(ids)s) AND h.metric = ANY(%(m)s) AND h.avg IS NOT NULL
                 AND h.hour >= %(from)s AND h.hour < %(to)s
                 AND (h.hour AT TIME ZONE s.timezone)::date < (%(to)s AT TIME ZONE s.timezone)::date
               GROUP BY 1, 2, 3, 4 HAVING count(*) >= 6 ORDER BY 1, 2, 3, 4""",
            {"t": tenant_id, "ids": [d["id"] for d in devices], "m": WEARS, "from": hour - days * DAY, "to": hour}):
        out[r["device_id"], r["metric"], r["channel"]].append((r["day"], r["value"]))
    return out


def look_ahead(db, tenant_id, devices: list[dict], hour: datetime) -> None:
    """Once a day: which slowly changing readings will reach their alarm limit, and when."""
    by_id = {d["id"]: d for d in devices}
    limits = limits_of(db, devices)
    series = daily(db, tenant_id, devices, hour)
    open_ = {(f["device_id"], f["metric"], f["channel"]): f for f in db.execute(
        "SELECT * FROM early_findings WHERE device_id = ANY(%s) AND kind = 'trend' AND ended_at IS NULL", [list(by_id)])}
    quiet = {(f["device_id"], f["metric"], f["channel"]) for f in db.execute(
        "SELECT * FROM early_findings WHERE device_id = ANY(%s) AND kind = 'trend' AND quiet_until > %s", [list(by_id), hour])}
    for key, days in series.items():
        device, finding = by_id[key[0]], open_.get(key)
        # Once found, a trend that slows down a little is still a trend.
        ahead = patterns.AHEAD_DAYS * (1.5 if finding else 1)
        found = [(h, limit, rising) for limit, rising in limits[key[0], key[1]] or ([(BATTERY_LOW, False)] if key[1] == "battery_pct" else [])
                 if (h := patterns.heading(days, limit, rising, ahead))]
        if not found:
            if finding:
                _end(db, finding, hour)
            continue
        h, limit, rising = min(found, key=lambda f: f[0].days)
        noon = datetime.combine(days[-1][0], datetime.min.time(), ZoneInfo(device["timezone"])) + timedelta(hours=12)
        # Far off, the slow end can lie years away; that is no use to anyone.
        latest = noon + h.latest * DAY if h.latest is not None and h.latest < 365 else None
        values = {"value": h.now, "limit_value": limit, "per_day": h.per_day, "reaches_at": noon + h.days * DAY,
                  "soonest_at": noon + h.soonest * DAY, "latest_at": latest}
        if finding:
            db.execute(f"UPDATE early_findings SET {', '.join(f'{k} = %s' for k in values)} WHERE id = %s", [*values.values(), finding["id"]])
        elif key not in quiet and not silenced(db, device, hour):
            since = datetime.combine(h.since, datetime.min.time(), ZoneInfo(device["timezone"]))
            _open(db, device, key, "trend", hour, since=since, rising=rising, **values)


# These say what was seen, never what is wrong: the platform cannot know that. In Arabic the reading comes before a comma, so
# that the sentence fits a masculine and a feminine name alike.
SAYS = {("unusual", True): ("is higher than usual", "القراءة أعلى من المعتاد"), ("unusual", False): ("is lower than usual", "القراءة أقل من المعتاد"),
        ("trend", True): ("is rising towards its limit", "القراءة ترتفع نحو الحد"), ("trend", False): ("is falling towards its limit", "القراءة تنخفض نحو الحد"),
        ("stuck", False): ("has not changed for a day", "القراءة لم تتغير منذ يوم")}


def title(device: dict, metric: str, kind: str, rising: bool) -> tuple[str, str]:
    name, (en, ar) = metric_dictionary()[metric], SAYS[kind, rising]
    return f"{device['name_en']}: {name['en']} {en}", f"{device['name_ar']}: {name['ar']}، {ar}"


def _open(db, device: dict, key: tuple, kind: str, now: datetime, *, rising: bool, **values) -> None:
    columns = ["tenant_id", "device_id", "metric", "channel", "kind", "found_at", "rising", *values]
    db.execute(f"INSERT INTO early_findings ({', '.join(columns)}) VALUES ({', '.join(['%s'] * len(columns))})",
               [device["tenant_id"], *key, kind, now, rising, *values.values()])
    soon = kind == "trend" and values["reaches_at"] - now < SOON
    tell(db, device["tenant_id"], "early_warning", "warning" if soon else "info", title(device, key[1], kind, rising), office=True)


def _end(db, finding: dict, now: datetime) -> None:
    db.execute("UPDATE early_findings SET ended_at = %s WHERE id = %s", [now, finding["id"]])


def watch(pool, now: datetime) -> int:
    """Looks at every customer's last whole hour, once. Returns how many customers it looked at."""
    hour = (now - LATE).replace(minute=0, second=0, microsecond=0)
    with pool.connection(timeout=5) as conn:
        waiting = conn.execute(
            "SELECT t.id, c.hour FROM tenants t LEFT JOIN early_checked c ON c.tenant_id = t.id WHERE c.hour IS NULL OR c.hour < %s ORDER BY c.hour NULLS FIRST",
            [hour]).fetchall()
    for tenant in waiting:
        tenant_id = tenant["id"]
        new_day = tenant["hour"] is None or tenant["hour"].date() != hour.date()   # in the night in Riyadh
        with pool.connection(timeout=5) as conn:
            devices = devices_of(conn, tenant_id)
        # In parts, each with its own transaction, so that a large customer holds nothing up.
        for n in range(0, len(devices), BATCH):
            with pool.connection(timeout=5) as conn:
                look(conn, tenant_id, devices[n:n + BATCH], hour, new_day)
        with pool.connection(timeout=5) as conn:
            conn.execute("""INSERT INTO early_checked VALUES (%s, %s) ON CONFLICT (tenant_id) DO UPDATE SET hour = excluded.hour""", [tenant_id, hour])
            conn.execute("UPDATE early_findings f SET ended_at = %s FROM devices d WHERE d.id = f.device_id AND d.retired_at IS NOT NULL AND f.ended_at IS NULL AND f.tenant_id = %s",
                         [hour, tenant_id])
    return len(waiting)


def devices_of(conn: Connection, tenant_id) -> list[dict]:
    return conn.execute("""SELECT d.*, s.timezone FROM devices d JOIN sites s ON s.id = d.site_id
                           WHERE d.tenant_id = %s AND d.retired_at IS NULL ORDER BY d.id""", [tenant_id]).fetchall()


def look(conn: Connection, tenant_id, devices: list[dict], hour: datetime, new_day: bool) -> None:
    if new_day:
        learn(conn, tenant_id, devices, hour)
        look_ahead(conn, tenant_id, devices, hour)
    check(conn, tenant_id, devices, hour)


# Pages -----------------------------------------------------------------------------------------------------------------

SQL = """SELECT f.*, d.name_en AS device_en, d.name_ar AS device_ar, d.asset_id, a.name_en AS asset_en, a.name_ar AS asset_ar, s.timezone,
           w.number AS job_number, w.status AS job_status, u.name AS answered_name
         FROM early_findings f JOIN devices d ON d.id = f.device_id JOIN sites s ON s.id = d.site_id LEFT JOIN assets a ON a.id = d.asset_id
         LEFT JOIN work_orders w ON w.id = f.work_order_id LEFT JOIN users u ON u.id = f.answered_by WHERE f.tenant_id = %s"""


@router.get("")
def warnings(session: Current, db: Db, ended: bool = False, device_id: UUID | None = None):
    # What will cost most to miss comes first: a date that is near, then what has gone on longest.
    order = "f.ended_at DESC" if ended else "f.reaches_at NULLS LAST, f.since"
    rows = db.execute(f"""{SQL} AND f.ended_at IS {'NOT ' * ended}NULL AND (%s::uuid IS NULL OR f.device_id = %s) ORDER BY {order} LIMIT 200""",
                      [session.tenant_id, device_id, device_id]).fetchall()
    # So that an empty page can say whether nothing is wrong or nothing is known yet.
    watched = db.execute("SELECT count(*) AS n, count(middle) AS ready FROM early_usual WHERE tenant_id = %s AND metric = ANY(%s)",
                         [session.tenant_id, list(WATCHED)]).fetchone()
    return {"items": rows, "watched": watched["n"], "ready": watched["ready"]}


@router.get("/{finding_id}/chart")
def chart(finding_id: UUID, session: Current, db: Db):
    """What led to the warning: hours beside their usual range, or days with the line to the limit."""
    f = owned(db, "early_findings", finding_id, session.tenant_id)
    device = db.execute("SELECT d.*, s.timezone FROM devices d JOIN sites s ON s.id = d.site_id WHERE d.id = %s", [f["device_id"]]).fetchone()
    key, zone = (f["device_id"], f["metric"], f["channel"]), ZoneInfo(device["timezone"])
    end = f["ended_at"] or (db.execute("SELECT hour FROM early_checked WHERE tenant_id = %s", [session.tenant_id]).fetchone() or {"hour": f["found_at"]})["hour"]
    if f["kind"] == "trend":
        days = daily(db, session.tenant_id, [device], end).get(key, [])
        noon = [(datetime.combine(d, datetime.min.time(), zone) + timedelta(hours=12), v) for d, v in days]
        points = [{"at": at, "value": v, "low": None, "high": None, "ahead": None} for at, v in noon]
        if points and f["reaches_at"] > noon[-1][0]:
            points[-1]["ahead"] = f["value"]
            points.append({"at": f["reaches_at"], "value": None, "low": None, "high": None, "ahead": f["limit_value"]})
        return {"step": "day", "points": points}
    start = min(max(f["since"] - 2 * DAY, end - 14 * DAY), end - 7 * DAY)
    past = hours_of(db, session.tenant_id, [device], [f["metric"]], start, end).get(key, {})
    u = db.execute("SELECT * FROM early_usual WHERE (device_id, metric, channel) = (%s, %s, %s)", key).fetchone()
    if f["whole_day"]:
        return {"step": "hour", "points": _by_day(past, u, zone, start, end)}
    points, at = [], start
    both = WATCHED.get(f["metric"], (0, 0, False))[2]
    while at < end:
        slot = patterns.slot(at.astimezone(zone))
        low, high = (u["low"][slot], u["high"][slot]) if u and u["middle"] and f["kind"] == "unusual" else (None, None)
        if low is not None and (not both or counts(f["metric"])):
            low = max(low, 0)
        points.append({"at": at, "value": past.get(at, (None,))[0], "low": low, "high": high, "ahead": None})
        at += HOUR
    return {"step": "hour", "points": points}


def _by_day(past: dict, usual: dict | None, zone: ZoneInfo, start: datetime, end: datetime) -> list[dict]:
    """The average of the 24 hours before each hour, beside what it usually is."""
    points, at = [], start + DAY
    while at < end:
        last = [h for n in range(24) if (h := at - n * HOUR) in past]
        point = {"at": at, "value": mean(past[h][0] for h in last) if len(last) >= patterns.WHOLE else None, "low": None, "high": None, "ahead": None}
        if usual and usual["day"] is not None and (middle := [m for h in last if (m := usual["middle"][patterns.slot(h.astimezone(zone))]) is not None]):
            point |= {"low": mean(middle) - usual["day"], "high": mean(middle) + usual["day"]}
        points.append(point)
        at += HOUR
    return points


class Answer(BaseModel):
    answer: Literal["no_fault", "normal_now"]


def _still_open(db, finding_id, session) -> dict:
    f = owned(db, "early_findings", finding_id, session.tenant_id, lock=True)
    if f["ended_at"]:
        raise HTTPException(409, "This warning has already ended")
    return f


@router.post("/{finding_id}/answer")
def answer(finding_id: UUID, body: Answer, session: Operator, db: Db):
    """no_fault: say nothing about this reading for a while. normal_now: something was changed for good, so learn anew."""
    f = _still_open(db, finding_id, session)
    if body.answer == "normal_now" and f["kind"] != "unusual":
        raise HTTPException(422, "Only an unusual reading can become the usual one")
    db.execute("""UPDATE early_findings SET answer = %s, answered_at = now(), answered_by = %s, ended_at = now(),
                    quiet_until = CASE WHEN %s THEN now() + %s END WHERE id = %s""",
               [body.answer, session.user_id, body.answer == "no_fault", QUIET, finding_id])
    if body.answer == "normal_now":
        db.execute("UPDATE early_usual SET middle = NULL, low = NULL, high = NULL, day = NULL WHERE (device_id, metric, channel) = (%s, %s, %s)",
                   [f["device_id"], f["metric"], f["channel"]])
    audit(db, session.tenant_id, session.user_id, "early_warning.answer", finding_id, body.model_dump())
    return db.execute(SQL + " AND f.id = %s", [session.tenant_id, finding_id]).fetchone()


@router.post("/{finding_id}/work-order", status_code=201)
def make_job(finding_id: UUID, session: Operator, db: Db):
    f = _still_open(db, finding_id, session)
    if f["work_order_id"]:
        raise HTTPException(409, "This warning already has a work order")
    device = owned(db, "devices", f["device_id"], session.tenant_id)
    now = db.execute("SELECT now() AS at").fetchone()["at"]
    soon = f["reaches_at"] is not None and f["reaches_at"] - now < SOON
    job = create_job(db, session.tenant_id, title=title(device, f["metric"], f["kind"], f["rising"]), priority="medium" if soon or f["kind"] == "unusual" else "low",
                     at=now, asset_id=device["asset_id"], device_id=device["id"], created_by=session.user_id)
    db.execute("UPDATE early_findings SET work_order_id = %s WHERE id = %s", [job, finding_id])
    audit(db, session.tenant_id, session.user_id, "early_warning.work_order", finding_id, {"work_order_id": str(job)})
    return db.execute(SQL + " AND f.id = %s", [session.tenant_id, finding_id]).fetchone()
