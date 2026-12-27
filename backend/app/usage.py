"""What meters counted: turns counter readings into amounts per period, and amounts into money."""

from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import NamedTuple

HOUR = timedelta(hours=1)
# How far to look for the reading before or after a period, to share out what was used across its edge.
REACH = timedelta(days=35)


class Part(NamedTuple):
    """An amount counted between two readings."""
    start: datetime
    end: datetime
    amount: float

    def within(self, start: datetime, end: datetime) -> float:
        """The share that falls in a period, taken as even over the time between the readings."""
        if self.end == self.start:
            return self.amount if start <= self.start < end else 0
        return self.amount * max(0, (min(end, self.end) - max(start, self.start)) / (self.end - self.start))


@dataclass
class Counted:
    parts: list[Part]
    interval_s: int

    def total(self, start: datetime, end: datetime) -> float:
        return sum(p.within(start, end) for p in self.parts)

    def hours(self, start: datetime, end: datetime) -> tuple[float, float]:
        """Hours the counter covers, and how many of those are shared out evenly over a long silence."""
        long = max(3 * HOUR, 3 * timedelta(seconds=self.interval_s))
        covered = estimated = 0.0
        for p in self.parts:
            overlap = max(0.0, (min(end, p.end) - max(start, p.start)) / HOUR)
            covered += overlap
            estimated += overlap if p.end - p.start > long else 0
        return covered, estimated


def counted(rows: list[dict], interval_s: int, replaced: list[datetime] = ()) -> Counted:
    """rows: hours of one counter in order, each with first, last, min, max, first_at and last_at.

    A counter that goes down has started again. What it counted before and after is kept, and the step itself is not
    usage. The step between two units is never usage either, whichever way it goes."""
    parts, before = [], None
    for r in rows:
        if before:
            step = r["first"] - before["last"]
            swapped = any(before["last_at"] < at <= r["first_at"] for at in replaced)
            parts.append(Part(before["last_at"], r["first_at"], 0 if swapped or step < 0 else step))
        inside = r["last"] - r["first"]
        if inside < 0 or r["max"] > max(r["first"], r["last"]) or r["min"] < min(r["first"], r["last"]):
            inside = r["max"] - r["first"] + r["last"] - r["min"]
        parts.append(Part(r["first_at"], r["last_at"], inside))
        before = r
    return Counted(parts, interval_s)


def read_counters(db, tenant_id, devices: list[dict], metrics: list[str], start: datetime, end: datetime) -> dict:
    """{(device id, metric, channel): Counted} for the period and the readings next to it."""
    ids = [d["id"] for d in devices]
    args = {"t": tenant_id, "ids": ids, "m": metrics, "s": start, "e": end, "from": start - REACH, "to": end + REACH}
    columns = "device_id, metric, channel, hour, first, last, min, max, first_at, last_at"
    rows = db.execute(
        f"""WITH near AS (SELECT {columns} FROM telemetry_hourly
              WHERE tenant_id = %(t)s AND device_id = ANY(%(ids)s) AND metric = ANY(%(m)s) AND hour >= %(from)s AND hour < %(to)s)
            (SELECT * FROM near WHERE hour >= %(s)s AND hour < %(e)s)
            UNION ALL (SELECT DISTINCT ON (device_id, metric, channel) * FROM near WHERE hour < %(s)s
                       ORDER BY device_id, metric, channel, hour DESC)
            UNION ALL (SELECT DISTINCT ON (device_id, metric, channel) * FROM near WHERE hour >= %(e)s
                       ORDER BY device_id, metric, channel, hour)
            ORDER BY device_id, metric, channel, hour""", args).fetchall()
    rows = _without_glitches(db, tenant_id, rows)
    swaps = defaultdict(list)
    for r in db.execute("SELECT device_id, replaced_at FROM device_replacements WHERE device_id = ANY(%s) ORDER BY replaced_at", [ids]):
        swaps[r["device_id"]].append(r["replaced_at"])
    series = defaultdict(list)
    for r in rows:
        if any(r["first_at"] < at <= r["last_at"] for at in swaps[r["device_id"]]):
            series[r["device_id"], r["metric"], r["channel"]] += _split(db, tenant_id, r, swaps[r["device_id"]])
        else:
            series[r["device_id"], r["metric"], r["channel"]].append(r)
    interval = {d["id"]: d["expected_interval_s"] for d in devices}
    return {key: counted(hours, interval[key[0]], swaps[key[0]]) for key, hours in series.items()}


def _doubtful(rows: list[dict]) -> set[int]:
    """Positions of the hours in which a counter went down, or in which it may have jumped and come back."""
    found = set()
    for i, r in enumerate(rows):
        if r["last"] < r["first"] or r["max"] > r["last"] or r["min"] < r["first"]:
            found.add(i)
        if i and rows[i - 1]["last"] > r["first"]:
            found |= {i - 1, i}
    return found


def _without_glitches(db, tenant_id, rows: list[dict]) -> list[dict]:
    """One wrong reading must not become usage. A reading that jumps away while the next one carries on from the one
    before it is left out. A counter that starts again does not carry on, so nothing of it is lost."""
    series = defaultdict(list)
    for r in rows:
        series[r["device_id"], r["metric"], r["channel"]].append(r)
    for key, hours in series.items():
        if not (doubtful := _doubtful(hours)):
            continue
        # The hours next to them too, because the reading before or after a wrong one can be there.
        near = sorted({n for i in doubtful for n in (i - 1, i, i + 1) if 0 <= n < len(hours)})
        clean = {r["hour"]: r for r in db.execute(
            """WITH r AS (SELECT observed_at, value, lag(value) OVER w AS before, lead(value) OVER w AS after FROM telemetry_readings
                 WHERE tenant_id = %s AND device_id = %s AND metric = %s AND channel = %s AND quality = 'good' AND value IS NOT NULL
                   AND observed_at >= %s AND observed_at < %s AND time_bucket('1 hour', observed_at) = ANY(%s) WINDOW w AS (ORDER BY observed_at))
               SELECT time_bucket('1 hour', observed_at) AS hour, first(value, observed_at) AS first, last(value, observed_at) AS last,
                 min(value) AS min, max(value) AS max, min(observed_at) AS first_at, max(observed_at) AS last_at
               FROM r WHERE NOT coalesce(before <= after AND value NOT BETWEEN before AND after, false) GROUP BY 1""",
            [tenant_id, *key, hours[near[0]]["hour"], hours[near[-1]]["hour"] + HOUR, [hours[n]["hour"] for n in near]])}
        series[key] = [r if i not in doubtful else r | clean[r["hour"]] for i, r in enumerate(hours) if i not in doubtful or r["hour"] in clean]
    return [r for hours in series.values() for r in hours]


def _split(db, tenant_id, hour: dict, swaps: list[datetime]) -> list[dict]:
    """The hour in which a unit was replaced, as one row for each unit."""
    units = defaultdict(list)
    for r in db.execute(
            """SELECT observed_at, value FROM telemetry_readings WHERE tenant_id = %s AND device_id = %s AND metric = %s AND channel = %s
                 AND quality = 'good' AND value IS NOT NULL AND observed_at >= %s AND observed_at < %s ORDER BY observed_at""",
            [tenant_id, hour["device_id"], hour["metric"], hour["channel"], hour["hour"], hour["hour"] + HOUR]):
        units[bisect_right(swaps, r["observed_at"])].append(r)
    return [{"first": u[0]["value"], "last": u[-1]["value"], "min": min(r["value"] for r in u), "max": max(r["value"] for r in u),
             "first_at": u[0]["observed_at"], "last_at": u[-1]["observed_at"]} for u in units.values()]


def cost_per_day(amounts: dict[date, float], prices: list[dict]) -> dict[date, float | None]:
    """amounts must begin on the first day of a month, because a stepped price depends on the month so far.
    A day before the first price has no cost, which is not the same as costing nothing."""
    prices = sorted(prices, key=lambda p: p["valid_from"])
    out, so_far = {}, 0.0
    for day in sorted(amounts):
        so_far = 0.0 if day.day == 1 else so_far
        price = next((p for p in reversed(prices) if p["valid_from"] <= day), None)
        after = so_far + amounts[day]
        if price is None:
            out[day] = None
        elif price["step_above"] is None:
            out[day] = amounts[day] * float(price["price"])
        else:
            step = float(price["step_above"])
            low = max(0.0, min(after, step) - min(so_far, step))
            out[day] = low * float(price["price"]) + (amounts[day] - low) * float(price["step_price"])
        so_far = after
    return out
