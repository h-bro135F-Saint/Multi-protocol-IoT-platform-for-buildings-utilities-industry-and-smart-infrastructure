"""Reports per site and period: energy, water, air, air conditioning, streetlights, waste, and operations."""

import csv
import io
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, model_validator

from adapters.registry import metric_dictionary
from app.auth import Current, Db, Manager
from app.db import audit
from app.devices import owned
from app.report_words import FIGURES, KINDS, NOTES, PERIODS, TABLES
from app.sun import sun
from app.usage import HOUR, cost_per_day, read_counters

router = APIRouter(prefix="/reports", tags=["reports"])
Kind = Literal["energy", "water", "air", "hvac", "lighting", "waste", "operations"]
Period = Literal["day", "week", "month"]
DAY = timedelta(days=1)

# metric: (lowest, highest, hours the average is taken over). Sources are in docs/reports.md.
AIR_LIMITS = {
    "co2_ppm": (None, 1000, 1), "temperature_c": (20, 26, 1), "humidity_pct": (30, 60, 1), "pm2_5_ug_m3": (None, 15, 24),
    "pm10_ug_m3": (None, 45, 24), "o3_ppb": (None, 51, 8), "no2_ppb": (None, 13, 24), "co_ppm": (None, 3.5, 24),
    "tvoc_ppb": (None, None, 1),
}
AIR_MARKS = {"co2_ppm", "pm2_5_ug_m3", "pm10_ug_m3", "tvoc_ppb", "o3_ppb", "no2_ppb", "co_ppm"}


# Periods ------------------------------------------------------------------------------------------------------------


def month_after(day: date, months: int = 1) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def bounds(period: str, day: date) -> tuple[date, date]:
    """First day and the day after the last. A week begins on Sunday, as in Saudi Arabia."""
    if period == "day":
        return day, day + DAY
    if period == "week":
        first = day - timedelta(days=day.isoweekday() % 7)
        return first, first + 7 * DAY
    return day.replace(day=1), month_after(day)


def midnight(day: date, zone: ZoneInfo) -> datetime:
    return datetime.combine(day, time(), zone).astimezone(UTC)


class Span:
    """The period of a report in the site's own time, and the one before it."""

    def __init__(self, period: str, day: date, zone: str, now: datetime):
        self.zone, self.period, self.now = ZoneInfo(zone), period, now
        self.first, self.after = bounds(period, day)
        self.start, self.end = midnight(self.first, self.zone), midnight(self.after, self.zone)
        self.until = min(self.end, max(now, self.start))
        self.over = now >= self.end
        before, _ = bounds(period, self.first - DAY)
        self.before = midnight(before, self.zone)
        # A running period is compared with as much of the last one.
        self.before_until = self.start if self.over else min(self.start, self.before + (self.until - self.start))

    @property
    def hours(self) -> float:
        return (self.until - self.start) / HOUR

    def steps(self) -> list[tuple[datetime, datetime]]:
        if self.period == "day":
            count = round((self.end - self.start) / HOUR)
            return [(self.start + i * HOUR, self.start + (i + 1) * HOUR) for i in range(count)]
        return self.days(self.first)

    def days(self, first: date) -> list[tuple[datetime, datetime]]:
        return [(midnight(first + i * DAY, self.zone), midnight(first + (i + 1) * DAY, self.zone))
                for i in range((self.after - first).days)]

    def local(self, at: datetime) -> datetime:
        return at.astimezone(self.zone)


# Reading ------------------------------------------------------------------------------------------------------------


def site_devices(db, tenant_id, site_id, metrics=None) -> list[dict]:
    """Devices of the site, or only those that ever reported one of the metrics."""
    return db.execute(
        """SELECT d.id, d.name_en, d.name_ar, a.name_en AS place_en, a.name_ar AS place_ar, d.asset_id, d.expected_interval_s,
             d.created_at, d.retired_at, d.in_site_total, d.model_key
           FROM devices d LEFT JOIN assets a ON a.id = d.asset_id
           WHERE d.tenant_id = %(t)s AND d.site_id = %(s)s AND (%(m)s::text[] IS NULL OR EXISTS (
             SELECT 1 FROM latest_device_state l WHERE l.device_id = d.id AND l.metric = ANY(%(m)s)))
           ORDER BY d.name_en""", {"t": tenant_id, "s": site_id, "m": metrics}).fetchall()


def hourly(db, tenant_id, devices: list[dict], metrics, start: datetime, end: datetime) -> dict:
    """{(device id, metric, channel): hours in order}. `covered` is how many hours the readings of an hour speak for."""
    interval = {d["id"]: d["expected_interval_s"] for d in devices}
    out = defaultdict(list)
    for r in db.execute(
            """SELECT * FROM telemetry_hourly WHERE tenant_id = %s AND device_id = ANY(%s) AND metric = ANY(%s) AND hour >= %s AND hour < %s
               ORDER BY hour""", [tenant_id, list(interval), list(metrics), start, end]):
        every = interval[r["device_id"]]
        r["covered"] = min(max(3600, every), (r["last_at"] - r["first_at"]).total_seconds() + every) / 3600
        out[r["device_id"], r["metric"], r["channel"]].append(r)
    return out


def mean(hours: list[dict]) -> float | None:
    weight = sum(h["covered"] for h in hours)
    return sum(h["avg"] * h["covered"] for h in hours) / weight if weight else None


def time_on(hours: list[dict]) -> float | None:
    """Hours that an on/off reading was on."""
    return sum(h["avg"] * h["covered"] for h in hours) if hours else None


def who(device: dict) -> dict:
    return {k: device[k] for k in ("name_en", "name_ar", "place_en", "place_ar")} | {"device_id": device["id"]}


def shift(now_value: float | None, before: float | None) -> float | None:
    return None if now_value is None or not before else (now_value / before - 1) * 100


def chart(label_en: str, label_ar: str, unit: str, points, bars=False, limit=None) -> dict:
    return {"label_en": label_en, "label_ar": label_ar, "unit": unit, "bars": bars, "limit": limit,
            "points": [{"at": at, "value": value} for at, value in points]}


def per_step(span: Span, hours: list[dict], pick) -> list[tuple[datetime, float | None]]:
    out = []
    for start, end in span.steps():
        inside = [h for h in hours if start <= h["hour"] < end]
        out.append((start, pick(inside) if inside else None))
    return out


# Energy and water ---------------------------------------------------------------------------------------------------


def prices(db, site_id, utility: str) -> list[dict]:
    return db.execute("SELECT * FROM prices WHERE site_id = %s AND utility = %s ORDER BY valid_from", [site_id, utility]).fetchall()


def meters(db, tenant_id, site: dict, span: Span, kind: str) -> dict:
    metric, utility, unit = {"energy": ("energy_import_kwh", "electricity", "kWh"), "water": ("water_volume_m3", "water", "m³")}[kind]
    devices = site_devices(db, tenant_id, site["id"], [metric])
    # From the first of the month, because a stepped price depends on what was used earlier in it.
    begin = midnight(span.local(span.before).date().replace(day=1), span.zone)
    counters = read_counters(db, tenant_id, devices, [metric, "energy_export_kwh"], begin, span.end)
    extra = hourly(db, tenant_id, devices, ["active_power_kw", "power_factor", "flow_m3_h", "leak_detected"], span.start, span.end)
    tariff, notes, rows, main = prices(db, site["id"], utility), set(), [], []
    days = span.days(span.local(span.before).date().replace(day=1))

    def used(counts, start, end):
        return sum(c.total(start, end) for c in counts)

    def cost(counts, start, end) -> float | None:
        if not tariff:
            return None
        first = span.local(start).date().replace(day=1)
        amounts = {span.local(a).date(): used(counts, a, min(b, end)) for a, b in days if midnight(first, span.zone) <= a < end}
        wanted = [v for day, v in cost_per_day(amounts, tariff).items() if day >= span.local(start).date()]
        if None in wanted:
            notes.add("part_price")
            return None
        return sum(wanted)

    for d in devices:
        # A meter that reports a total and its phases is counted by its total.
        own = {key[2]: c for key, c in counters.items() if key[:2] == (d["id"], metric)}
        counts = [own[""]] if "" in own else list(own.values())
        covered, guessed = max((c.hours(span.start, span.until) for c in counts), default=(0, 0))
        before_covered = max((c.hours(span.before, span.before_until)[0] for c in counts), default=0)
        amount = used(counts, span.start, span.until) if covered else None
        before = used(counts, span.before, span.before_until)
        # A comparison with a period that was half measured would mislead.
        fair = covered >= 0.9 * span.hours and before_covered >= 0.9 * (span.before_until - span.before) / HOUR
        d["counts"], d["used"], d["before"], d["fair"] = counts, amount, before, fair
        if guessed:
            notes.add("gaps")
        if d["in_site_total"]:
            main.append(d)
        power = [h["max"] for h in extra.get((d["id"], "active_power_kw", ""), [])]
        row = who(d) | {kind: amount, "change": shift(amount, before) if fair else None, "in_total": d["in_site_total"],
                        "unmeasured": max(0, span.hours - covered), "estimated": guessed}
        if kind == "energy":
            given = [c for key, c in counters.items() if key[:2] == (d["id"], "energy_export_kwh")]
            row |= {"peak": max(power, default=None), "factor": mean(extra.get((d["id"], "power_factor", ""), [])),
                    "exported": used(given, span.start, span.until) if given else None}
        else:
            nights = defaultdict(list)
            for h in extra.get((d["id"], "flow_m3_h", ""), []):
                if 1 <= span.local(h["hour"]).hour < 5:
                    nights[span.local(h["hour"]).date()].append(h["min"])
            row |= {"night_flow": sum(map(min, nights.values())) / len(nights) if nights else None,
                    "leak_hours": time_on(extra.get((d["id"], "leak_detected", ""), []))}
        rows.append(row)

    counts = [c for d in main for c in d["counts"]]
    total = sum(d["used"] or 0 for d in main) if any(d["used"] is not None for d in main) else None
    fair = bool(main) and all(d["fair"] for d in main)
    money = cost(counts, span.start, span.until) if total is not None else None
    for row in rows:  # every meter pays the site's average price
        row["cost"] = row[kind] * money / total if money is not None and total and row[kind] is not None else None
    notes |= {"no_price"} if not tariff else {"cost"} if money is not None else set()
    notes |= {"total"} if len(main) < len(devices) else set()
    notes |= set() if span.over else {"running"}
    columns = ["name", "place", kind, "change", "cost", *(["peak", "factor", "exported"] if kind == "energy" else ["night_flow", "leak_hours"]),
               "in_total", "unmeasured", "estimated"]
    return {
        "summary": {kind: total, "cost": money, "change": shift(total, sum(d["before"] for d in main)) if fair else None},
        "charts": [chart(*FIGURES[kind][:2], unit, [(a, used(counts, a, min(b, span.until)) if a < span.until else None)
                                                    for a, b in span.steps()], bars=True)] if total is not None else [],
        "tables": [("meters", columns, rows)], "notes": notes}


# Air ----------------------------------------------------------------------------------------------------------------


def air_limits(db, site_id) -> dict[str, dict]:
    own = {r["metric"]: r for r in db.execute("SELECT * FROM air_limits WHERE site_id = %s", [site_id])}
    return {m: {"low": own[m]["low"] if m in own else low, "high": own[m]["high"] if m in own else high, "over_h": over, "own": m in own}
            for m, (low, high, over) in AIR_LIMITS.items()}


def averages(span: Span, hours: list[dict], over: int) -> list[float]:
    """The averages that a limit speaks about: per hour, per day, or the highest 8 hours of each day.
    A day counts when three quarters of it was measured."""
    if over == 1:
        return [h["avg"] for h in hours]
    by_day = defaultdict(dict)
    for h in hours:
        by_day[span.local(h["hour"]).date()][span.local(h["hour"]).hour] = h["avg"]
    out = []
    for day in by_day.values():
        if over == 24 and len(day) >= 18:
            out.append(sum(day.values()) / len(day))
        elif over == 8:
            runs = [[day[i] for i in range(s, s + 8) if i in day] for s in range(17)]
            if good := [sum(r) / len(r) for r in runs if len(r) >= 6]:
                out.append(max(good))
    return out


def air(db, tenant_id, site: dict, span: Span) -> dict:
    limits, words = air_limits(db, site["id"]), metric_dictionary()
    # Only rooms and outdoor stations: a duct's temperature is not what people breathe or feel.
    devices = [d for d in site_devices(db, tenant_id, site["id"], sorted(AIR_MARKS)) if not d["model_key"].startswith("hvac_")]
    data = hourly(db, tenant_id, devices, limits, span.start, span.end)
    rows, charts, checked, bad, outdoor = [], [], 0, 0, set()
    for d in devices:
        if "outdoor" in d["model_key"]:
            outdoor.add(d["id"])
        for metric, limit in limits.items():
            hours = data.get((d["id"], metric, ""), [])
            if not hours:
                continue
            low, high, over = limit["low"], limit["high"], limit["over_h"]
            if d["id"] in outdoor and metric in ("temperature_c", "humidity_pct"):
                low = high = None  # nobody sets the weather a limit
            judged = averages(span, hours, over) if (low, high) != (None, None) else []
            out = sum((low is not None and v < low) or (high is not None and v > high) for v in judged)
            checked, bad = checked + len(judged) * (over if over == 1 else 24), bad + out * (over if over == 1 else 24)
            unit = words[metric]["unit"]
            text = f"{low:g} – {high:g}" if None not in (low, high) else f"≤ {high:g}" if high is not None else f"≥ {low:g}" if low is not None else None
            rows.append(who(d) | {
                "measure_en": words[metric]["en"], "measure_ar": words[metric]["ar"], "unit": unit, "average": mean(hours),
                "lowest": min(h["min"] for h in hours), "highest": max(h["max"] for h in hours), "limits": text and f"{text} {unit}",
                "outside_en": f"{out} of {len(judged)} {('hour' if over == 1 else 'day') + 's' * (len(judged) != 1)}" if judged else None,
                "outside_ar": f"{out} من {len(judged)} {'ساعة' if over == 1 else 'يوم'}" if judged else None,
                "outside_share": out / len(judged) * 100 if judged else None})
        shown = next((m for m in ("co2_ppm", "pm2_5_ug_m3") if data.get((d["id"], m, ""))), None)
        if shown:
            charts.append(chart(f"{d['name_en']}: {words[shown]['en']}", f"{d['name_ar']}: {words[shown]['ar']}", words[shown]["unit"],
                                per_step(span, data[d["id"], shown, ""], mean), limit=limits[shown]["high"]))
    return {"summary": {"sensors": len({r["device_id"] for r in rows}) or None, "within_share": (1 - bad / checked) * 100 if checked else None},
            "charts": charts,
            "tables": [("air", ["name", "place", "measure", "average", "lowest", "highest", "limits", "outside", "outside_share"], rows)],
            "notes": {"who", "co2"} if rows else set()}


# Air conditioning ---------------------------------------------------------------------------------------------------

RUNS = ("running", "fan_running")
POSITIONS = ("valve_position_pct", "damper_position_pct", "output_level_pct", "fan_speed_pct")
CHILLED = ("chilled_water_supply_temperature_c", "chilled_water_return_temperature_c")


def hvac(db, tenant_id, site: dict, span: Span) -> dict:
    metrics = [*RUNS, *POSITIONS, *CHILLED, "equipment_fault", "filter_dirty", "temperature_c", "setpoint_c", "hvac_mode"]
    devices, words = site_devices(db, tenant_id, site["id"], metrics), metric_dictionary()
    data = hourly(db, tenant_id, devices, metrics, span.start, span.end)
    running, positions, chilled, rooms, charts = [], [], [], [], []
    for d in devices:
        def get(metric, d=d):
            return data.get((d["id"], metric, ""), [])
        run = get("running") or get("fan_running")
        if run or get("equipment_fault") or get("filter_dirty"):
            running.append(who(d) | {"run_hours": time_on(run), "fault_hours": time_on(get("equipment_fault")),
                                     "filter_hours": time_on(get("filter_dirty"))})
        for metric in POSITIONS:
            if hours := get(metric):
                positions.append(who(d) | {"measure_en": words[metric]["en"], "measure_ar": words[metric]["ar"], "position": mean(hours),
                                           "lowest": min(h["min"] for h in hours), "highest": max(h["max"] for h in hours),
                                           "open_hours": sum(h["covered"] for h in hours if h["avg"] >= 95)})
        supply, back = ({h["hour"]: h for h in get(m)} for m in CHILLED)
        both = [supply[at] | {"avg": back[at]["avg"] - supply[at]["avg"]} for at in supply if at in back]
        if both:
            chilled.append(who(d) | {"supply": mean(list(supply.values())), "return": mean(list(back.values())), "delta": mean(both),
                                     "delta_low": min(h["avg"] for h in both)})
            charts.append(chart(f"{d['name_en']}: chilled water, return minus supply", f"{d['name_ar']}: الماء المبرد، الرجوع ناقص التغذية", "°C",
                                per_step(span, both, mean)))
        wanted, mode = {h["hour"]: h["avg"] for h in get("setpoint_c")}, {h["hour"]: h["avg"] for h in get("hvac_mode")}
        # While switched off or only moving air, a thermostat is not expected to hold its setpoint.
        held = [h for h in get("temperature_c") if h["hour"] in wanted and 0 < mode.get(h["hour"], 1) <= 2]
        if wanted and get("temperature_c"):
            rooms.append(who(d) | {"temperature": mean(get("temperature_c")), "setpoint": mean(get("setpoint_c")),
                                   "away_hours": sum(h["covered"] for h in held if abs(h["avg"] - wanted[h["hour"]]) > 1.5) if held else None})
    return {"summary": {key: sum(r[key] or 0 for r in running) if running else None for key in ("run_hours", "fault_hours", "filter_hours")},
            "charts": charts, "notes": set(),
            "tables": [("running", ["name", "place", "run_hours", "fault_hours", "filter_hours"], running),
                       ("positions", ["name", "place", "measure", "position", "lowest", "highest", "open_hours"], positions),
                       ("chilled", ["name", "place", "supply", "return", "delta", "delta_low"], chilled),
                       ("rooms", ["name", "place", "temperature", "setpoint", "away_hours"], rooms)]}


# Streetlights -------------------------------------------------------------------------------------------------------


def lighting(db, tenant_id, site: dict, span: Span) -> dict:
    metrics = ["lamp_on", "dimming_pct", "lamp_fault"]
    devices = site_devices(db, tenant_id, site["id"], ["lamp_on"])
    data = hourly(db, tenant_id, devices, metrics, span.start, span.end)
    counters = read_counters(db, tenant_id, devices, ["lamp_energy_kwh"], span.start, span.end)
    tariff, placed = prices(db, site["id"], "electricity"), site["latitude"] is not None
    bright = []  # an hour each side of sunrise and sunset is left out: lamps may be early or late with reason
    if placed:
        for start, _ in span.days(span.first):
            if times := sun(span.local(start).date(), site["latitude"], site["longitude"]):
                bright.append((times[0] + HOUR, times[1] - HOUR))
    rows, counts = [], []
    for d in devices:
        for channel in sorted({k[2] for k in data if k[0] == d["id"] and k[1] == "lamp_on"}):
            on = data[d["id"], "lamp_on", channel]
            lit, count = time_on(on), counters.get((d["id"], "lamp_energy_kwh", channel))
            level = data.get((d["id"], "dimming_pct", channel), [])
            days = {span.local(a).date(): count.total(a, min(b, span.until)) for a, b in span.days(span.first) if a < span.until} if count else {}
            money = cost_per_day(days, [p | {"step_above": None} for p in tariff]) if tariff else {}
            counts += [count] if count else []
            rows.append(who(d) | {
                "output_en": f"Lamp {channel}" if channel else None, "output_ar": f"المصباح {channel}" if channel else None,
                "lit_hours": lit, "dimming": time_on(level) / lit if lit and level else None, "energy": sum(days.values()) if count else None,
                "cost": sum(money.values()) if money and None not in money.values() else None,
                "fault_hours": time_on(data.get((d["id"], "lamp_fault", channel), [])),
                "daylight_hours": sum(h["avg"] * h["covered"] for h in on if any(a <= h["hour"] and h["hour"] + HOUR <= b for a, b in bright))
                if placed else None})
    energy = [r["energy"] for r in rows if r["energy"] is not None]
    costs = [r["cost"] for r in rows]
    notes = set() if not rows else ({"lamp_cost"} if tariff else {"no_price"}) | (set() if placed else {"no_place"})
    return {"summary": {"lamps": len(rows) or None, "energy": sum(energy) if energy else None,
                        "cost": sum(costs) if costs and None not in costs else None,
                        "lamps_fault": sum((r["fault_hours"] or 0) > 0 for r in rows) if rows else None},
            "charts": [chart(*FIGURES["energy"][:2], "kWh", [(a, sum(c.total(a, min(b, span.until)) for c in counts) if a < span.until else None)
                                                             for a, b in span.steps()], bars=True)] if counts else [],
            "tables": [("lamps", ["name", "place", "output", "lit_hours", "dimming", "energy", "cost", "daylight_hours", "fault_hours"], rows)],
            "notes": notes}


# Waste --------------------------------------------------------------------------------------------------------------


def emptied(hours: list[dict], metric: str) -> tuple[int, float, datetime | None]:
    """Times emptied, how much went, and when the last time was seen."""
    times, gone, seen, top = 0, 0.0, None, None
    for h in hours:
        now = h["last"]
        if top is not None and (top - now >= 25 if metric == "fill_pct" else top - now >= 10 and now < top / 2):
            times, gone, seen, top = times + 1, gone + top - now, h["hour"], now
        top = max(now, h["last"] if top is None else top)
    return times, gone, seen


def waste(db, tenant_id, site: dict, span: Span) -> dict:
    devices = site_devices(db, tenant_id, site["id"], ["fill_pct", "weight_kg"])
    data = hourly(db, tenant_id, devices, ["fill_pct", "weight_kg"], span.start, span.end)
    rows, charts = [], []
    for d in devices:
        fill, weight = data.get((d["id"], "fill_pct", ""), []), data.get((d["id"], "weight_kg", ""), [])
        for metric, hours in (("fill_pct", fill), ("weight_kg", weight)):
            if not hours:
                continue
            times, gone, _ = emptied(hours, metric)
            spec = metric_dictionary()[metric]
            rows.append(who(d) | {"measure_en": spec["en"], "measure_ar": spec["ar"], "unit": spec["unit"], "average": mean(hours),
                                  "highest": max(h["max"] for h in hours), "emptied": times, "collected": gone if metric == "weight_kg" else None})
            charts.append(chart(f"{d['name_en']}: {spec['en']}", f"{d['name_ar']}: {spec['ar']}", spec["unit"],
                                per_step(span, hours, lambda inside: max(h["max"] for h in inside))))
    weights = [r["collected"] for r in rows if r["collected"] is not None]
    return {"summary": {"bins": len({r["place_en"] or r["device_id"] for r in rows}) or None,
                        "emptied": sum(r["emptied"] for r in rows if r["collected"] is None) if rows else None,
                        "collected": sum(weights) if weights else None},
            "charts": charts, "notes": {"emptied"} if rows else set(),
            "tables": [("bins", ["name", "place", "measure", "average", "highest", "emptied", "collected"], rows)]}


# Alarms, work orders, and whether the data can be trusted ---------------------------------------------------------------


def operations(db, tenant_id, site: dict, span: Span) -> dict:
    args = {"t": tenant_id, "s": site["id"], "a": span.start, "b": span.end, "until": span.until, "first": span.first, "after": span.after,
            "zone": site["timezone"]}
    alarms = db.execute(
        """SELECT a.device_id, a.severity, a.opened_at, d.name_en, d.name_ar, p.name_en AS place_en, p.name_ar AS place_ar,
             extract(epoch FROM least(coalesce(a.cleared_at, %(until)s), %(until)s) - a.opened_at) / 3600 AS hours,
             (SELECT extract(epoch FROM min(e.at) - a.opened_at) / 60 FROM alarm_events e WHERE e.alarm_id = a.id AND e.event = 'acknowledged') AS seen
           FROM alarms a JOIN devices d ON d.id = a.device_id LEFT JOIN assets p ON p.id = d.asset_id
           WHERE a.tenant_id = %(t)s AND d.site_id = %(s)s AND a.opened_at >= %(a)s AND a.opened_at < %(b)s""", args).fetchall()
    jobs = db.execute(
        """SELECT w.*, d.name_en, d.name_ar, coalesce(p.name_en, d.name_en) AS place_en, coalesce(p.name_ar, d.name_ar) AS place_ar
           FROM work_orders w LEFT JOIN devices d ON d.id = w.device_id LEFT JOIN assets p ON p.id = w.asset_id
           WHERE w.tenant_id = %(t)s AND coalesce(w.site_id, d.site_id, p.site_id) = %(s)s AND (
             (w.created_at >= %(a)s AND w.created_at < %(b)s) OR (w.closed_at >= %(a)s AND w.closed_at < %(b)s)
             OR (w.planned_for >= %(first)s AND w.planned_for < %(after)s))""", args).fetchall()
    closed = [j for j in jobs if j["closed_at"] and span.start <= j["closed_at"] < span.end]
    planned = [j for j in jobs if j["planned_for"] and span.first <= j["planned_for"] < span.after]
    today = span.local(span.now).date()
    # Work that is not due yet is neither on time nor late.
    due = [j for j in planned if j["closed_at"] or j["planned_for"] < today]
    on_time = [j for j in due if j["closed_at"] and span.local(j["closed_at"]).date() <= j["planned_for"]]
    waits = sorted(a["seen"] for a in alarms if a["seen"] is not None)

    by_device = defaultdict(list)
    for a in alarms:
        by_device[a["device_id"]].append(a)
    alarm_rows = sorted((who(list_[0] | {"id": device}) | {"alarms": len(list_), "critical": sum(a["severity"] == "critical" for a in list_),
                                                         "alarm_hours": float(sum(a["hours"] for a in list_))}
                         for device, list_ in by_device.items()), key=lambda r: -r["alarms"])

    devices = site_devices(db, tenant_id, site["id"])
    got = {r["device_id"]: r["n"] for r in db.execute(
        """SELECT device_id, max(n) AS n FROM (SELECT device_id, sum(n) AS n FROM telemetry_hourly WHERE tenant_id = %(t)s
             AND hour >= %(a)s AND hour < %(b)s GROUP BY device_id, metric, channel) x GROUP BY device_id""", args)}
    data_rows = []
    for d in devices:
        expected = (min(span.until, d["retired_at"] or span.until) - max(span.start, d["created_at"])).total_seconds() / d["expected_interval_s"]
        if expected >= 1:
            data_rows.append(who(d) | {"complete": min(100.0, float(got.get(d["id"], 0)) / expected * 100)})
    data_rows.sort(key=lambda r: r["complete"])
    return {
        "summary": {"alarms": len(alarms), "critical": sum(a["severity"] == "critical" for a in alarms),
                    "acknowledge_min": float(waits[len(waits) // 2]) if waits else None, "jobs_opened": sum(span.start <= j["created_at"] < span.end for j in jobs),
                    "jobs_closed": len(closed), "jobs_on_time": sum(not j["resolve_late"] for j in closed) / len(closed) * 100 if closed else None,
                    "planned": len(planned), "planned_on_time": len(on_time) / len(due) * 100 if due else None,
                    "complete": sum(r["complete"] for r in data_rows) / len(data_rows) if data_rows else None},
        "charts": [chart(*FIGURES["alarms"][:2], "", [(a, sum(a <= x["opened_at"] < b for x in alarms) if a < span.until else None)
                                                      for a, b in span.steps()], bars=True)],
        "tables": [("assets", ["name", "place", "alarms", "critical", "alarm_hours"], alarm_rows),
                   ("planned", ["title", "place", "planned_for", "closed_at"],
                    [{k: j[k] for k in ("title_en", "title_ar", "place_en", "place_ar", "planned_for", "closed_at")} | {"job_id": j["id"]}
                     for j in sorted(planned, key=lambda j: j["planned_for"])]),
                   ("data", ["name", "place", "complete"], data_rows)],
        "notes": set()}


# Putting a report together ---------------------------------------------------------------------------------------------

BUILD = {"energy": lambda *a: meters(*a, "energy"), "water": lambda *a: meters(*a, "water"), "air": air, "hvac": hvac, "lighting": lighting,
         "waste": waste, "operations": operations}


def figure(key: str) -> dict:
    en, ar, unit, digits = FIGURES[key]
    return {"key": key, "en": en, "ar": ar, "unit": unit, "digits": digits}


def build(db, tenant_id, site: dict, kind: str, period: str, day: date, now: datetime | None = None) -> dict:
    span = Span(period, day, site["timezone"], now or datetime.now(UTC))
    made = BUILD[kind](db, tenant_id, site, span)
    tables = [{"key": key, "en": TABLES[key][0], "ar": TABLES[key][1], "rows": rows,
               # A column that no row can fill says nothing.
               "columns": [figure(c) for c in columns if any(r.get(c, r.get(f"{c}_en")) is not None for r in rows)]}
              for key, columns, rows in made["tables"] if rows]
    notes = made["notes"] if tables else {"empty"}
    return {"kind": kind, "title_en": KINDS[kind][0], "title_ar": KINDS[kind][1], "site_id": site["id"], "site_en": site["name_en"],
            "site_ar": site["name_ar"], "timezone": site["timezone"], "period": period, "first": span.first, "last": span.after - DAY,
            "over": span.over, "previous": bounds(period, span.first - DAY)[0], "next": span.after if now_or_past(span) else None,
            "summary": [figure(k) | {"value": v} for k, v in made["summary"].items() if v is not None], "charts": made["charts"], "tables": tables,
            "notes": [{"en": NOTES[n][0], "ar": NOTES[n][1]} for n in NOTES if n in notes]}


def now_or_past(span: Span) -> bool:
    return span.now >= span.end


def shown(value, column: dict, lang: str, zone: ZoneInfo) -> str:
    """For a spreadsheet: plain numbers, and dates that every program reads."""
    if value is None:
        return ""
    if column["unit"] == "yes":
        return {"en": ("no", "yes"), "ar": ("لا", "نعم")}[lang][bool(value)]
    if isinstance(value, datetime):
        return value.astimezone(zone).strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        # A name that begins like a formula must not run as one when the file is opened.
        return f"'{value}" if value[:1] in "=+-@\t\r" else value
    return f"{float(value):.{max(column['digits'], 0)}f}"


def heading(column: dict, lang: str) -> str:
    unit = {"share": "%", "change": "%"}.get(column["unit"], column["unit"])
    unit = {"h": "ساعة", "min": "دقيقة"}.get(unit, unit) if lang == "ar" else unit
    return column[lang] if unit in ("", "text", "date", "time", "yes") else f"{column[lang]} ({unit})"


def as_csv(report: dict, lang: str) -> bytes:
    zone, out = ZoneInfo(report["timezone"]), io.StringIO()
    write = csv.writer(out).writerow
    plain = {"unit": "text", "digits": 0}
    write([shown(report[f"site_{lang}"], plain, lang, zone)])
    write([report[f"title_{lang}"], report["first"].isoformat(), report["last"].isoformat()])
    write([])
    for item in report["summary"]:
        write([heading(item, lang), shown(item["value"], item, lang, zone)])
    for table in report["tables"]:
        write([])
        write([table[lang]])
        write([heading(c, lang) for c in table["columns"]])
        for row in table["rows"]:
            write([shown(row.get(c["key"], row.get(f"{c['key']}_{lang}")), c, lang, zone) for c in table["columns"]])
    write([])
    for note in report["notes"]:
        write([note[lang]])
    return out.getvalue().encode("utf-8-sig")  # the mark at the start is what makes Excel show Arabic


def filename(report: dict) -> str:
    return f"{report['kind']}-{report['period']}-{report['first']}.csv"


def _day(site: dict, day: date | None) -> date:
    today = datetime.now(ZoneInfo(site["timezone"])).date()
    if day and not date(2000, 1, 1) <= day <= today:
        raise HTTPException(422, "Choose a day that has begun")
    return day or today


@router.get("/view/{kind}")
def report(kind: Kind, site_id: UUID, session: Current, db: Db, period: Period = "month", day: date | None = None):
    site = owned(db, "sites", site_id, session.tenant_id)
    return build(db, session.tenant_id, site, kind, period, _day(site, day))


@router.post("/export/{kind}")
def export(kind: Kind, site_id: UUID, session: Current, db: Db, period: Period = "month", day: date | None = None,
           lang: Literal["en", "ar"] = "en"):
    """A file leaves the platform, so it is on record who took it. That is why this is not a plain link."""
    site = owned(db, "sites", site_id, session.tenant_id)
    made = build(db, session.tenant_id, site, kind, period, _day(site, day))
    audit(db, session.tenant_id, session.user_id, "report.export", site_id, {"kind": kind, "period": period, "first": made["first"].isoformat()})
    return Response(as_csv(made, lang), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{filename(made)}"', "Cache-Control": "no-store"})


# Settings -----------------------------------------------------------------------------------------------------------


@router.get("/settings")
def report_settings(site_id: UUID, session: Current, db: Db):
    site = owned(db, "sites", site_id, session.tenant_id)
    words = metric_dictionary()
    counting = site_devices(db, session.tenant_id, site_id, ["energy_import_kwh", "water_volume_m3"])
    return {
        "latitude": site["latitude"], "longitude": site["longitude"],
        "prices": db.execute("SELECT utility, valid_from, price::float, step_above::float, step_price::float FROM prices WHERE site_id = %s "
                             "ORDER BY utility, valid_from DESC", [site_id]).fetchall(),
        "limits": [{"metric": m, "en": words[m]["en"], "ar": words[m]["ar"], "unit": words[m]["unit"]} | limit
                   for m, limit in air_limits(db, site_id).items()],
        "meters": [{k: d[k] for k in ("id", "name_en", "name_ar", "place_en", "place_ar", "in_site_total")} for d in counting],
    }


class Place(BaseModel):
    latitude: float | None = Field(None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(None, ge=-180, le=180, allow_inf_nan=False)

    @model_validator(mode="after")
    def both(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Give both the latitude and the longitude")
        return self


def set_place(db, session, table: str, row_id: UUID, body: Place) -> None:
    owned(db, table, row_id, session.tenant_id)
    db.execute(f"UPDATE {table} SET latitude = %s, longitude = %s WHERE id = %s", [body.latitude, body.longitude, row_id])
    audit(db, session.tenant_id, session.user_id, f"{table[:-1]}.place", row_id, body.model_dump())


@router.put("/places/sites/{site_id}", status_code=204)
def place_site(site_id: UUID, body: Place, session: Manager, db: Db):
    set_place(db, session, "sites", site_id, body)


@router.put("/places/assets/{asset_id}", status_code=204)
def place_asset(asset_id: UUID, body: Place, session: Manager, db: Db):
    set_place(db, session, "assets", asset_id, body)


Money = Annotated[float, Field(ge=0, le=1_000_000, allow_inf_nan=False)]


class Price(BaseModel):
    site_id: UUID
    utility: Literal["electricity", "water"]
    valid_from: date
    price: Money
    step_above: float | None = Field(None, gt=0, le=1e9, allow_inf_nan=False)
    step_price: Money | None = None

    @model_validator(mode="after")
    def whole_step(self):
        if (self.step_above is None) != (self.step_price is None):
            raise ValueError("Give both the monthly amount and the price above it")
        return self


@router.put("/prices", status_code=204)
def set_price(body: Price, session: Manager, db: Db):
    """Prices are kept with the day they begin, so an old report still shows what was paid then."""
    owned(db, "sites", body.site_id, session.tenant_id)
    db.execute("""INSERT INTO prices (tenant_id, site_id, utility, valid_from, price, step_above, step_price) VALUES (%s,%s,%s,%s,%s,%s,%s)
                  ON CONFLICT (site_id, utility, valid_from) DO UPDATE SET price = excluded.price, step_above = excluded.step_above,
                    step_price = excluded.step_price""", [session.tenant_id, *body.model_dump().values()])
    audit(db, session.tenant_id, session.user_id, "price.set", body.site_id, body.model_dump(mode="json"))


@router.delete("/prices", status_code=204)
def drop_price(site_id: UUID, utility: Literal["electricity", "water"], valid_from: date, session: Manager, db: Db):
    owned(db, "sites", site_id, session.tenant_id)
    gone = db.execute("DELETE FROM prices WHERE site_id = %s AND utility = %s AND valid_from = %s RETURNING price::float",
                      [site_id, utility, valid_from]).fetchone()
    if not gone:
        raise HTTPException(404, "Not found")
    audit(db, session.tenant_id, session.user_id, "price.delete", site_id, {"utility": utility, "valid_from": str(valid_from), **gone})


class Limit(BaseModel):
    low: float | None = Field(None, allow_inf_nan=False)
    high: float | None = Field(None, allow_inf_nan=False)

    @model_validator(mode="after")
    def in_order(self):
        if None not in (self.low, self.high) and self.low >= self.high:
            raise ValueError("The lowest value must be below the highest")
        return self


@router.put("/limits/{site_id}/{metric}", status_code=204)
def set_limit(site_id: UUID, metric: str, body: Limit, session: Manager, db: Db):
    owned(db, "sites", site_id, session.tenant_id)
    if metric not in AIR_LIMITS:
        raise HTTPException(404, "Not found")
    db.execute("""INSERT INTO air_limits VALUES (%s,%s,%s,%s,%s) ON CONFLICT (site_id, metric)
                  DO UPDATE SET low = excluded.low, high = excluded.high""", [session.tenant_id, site_id, metric, body.low, body.high])
    audit(db, session.tenant_id, session.user_id, "air_limit.set", site_id, {"metric": metric} | body.model_dump())


@router.delete("/limits/{site_id}/{metric}", status_code=204)
def standard_limit(site_id: UUID, metric: str, session: Manager, db: Db):
    """Back to the limit the platform suggests."""
    owned(db, "sites", site_id, session.tenant_id)
    db.execute("DELETE FROM air_limits WHERE site_id = %s AND metric = %s", [site_id, metric])
    audit(db, session.tenant_id, session.user_id, "air_limit.reset", site_id, {"metric": metric})


class InTotal(BaseModel):
    counts: bool


@router.put("/meters/{device_id}", status_code=204)
def count_meter(device_id: UUID, body: InTotal, session: Manager, db: Db):
    owned(db, "devices", device_id, session.tenant_id, past=True)
    db.execute("UPDATE devices SET in_site_total = %s WHERE id = %s", [body.counts, device_id])
    audit(db, session.tenant_id, session.user_id, "device.in_site_total", device_id, {"counts": body.counts})


assert set(BUILD) == set(KINDS) and set(PERIODS) == {"day", "week", "month"}
