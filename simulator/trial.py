"""How well do early warnings work? Invents buildings with and without faults, and counts what is found and what is false.

    python -m simulator.trial [how many of each]

The buildings are invented by the same people who wrote the checks. Real ones will be harder: this shows that the checks
do what they are meant to, not how good they will be at a customer's site."""

import math
import random
import sys
from datetime import date, datetime, timedelta
from multiprocessing import Pool

from app import patterns as p
from app.early import WATCHED

START = datetime(2026, 1, 4)
DAYS = 70
FAULT_DAY = 42


def load(r: random.Random, base: float, extra: float, fault=None) -> list[float]:
    """Energy or water per hour: busy on working days, quieter at weekends, never the same twice."""
    out, wander = [], 0.0
    opens, shuts = r.randint(6, 9), r.randint(16, 22)
    season = r.uniform(-0.004, 0.006)
    late = {r.randrange(DAYS) for _ in range(4)}        # a few evenings with visitors
    holiday = r.randrange(DAYS)
    for day in range(DAYS):
        mood = r.lognormvariate(0, 0.10)
        off = (START + timedelta(days=day)).isoweekday() in p.WEEKEND or day == holiday
        for hour in range(24):
            wander = 0.7 * wander + r.gauss(0, 0.06)
            busy = opens <= hour < shuts + (2 if day in late else 0)
            value = (base + extra * busy * (0.25 if off else 1) * mood) * (1 + season * day) * math.exp(wander)
            out.append(fault(day, hour, value) if fault and day >= FAULT_DAY else value)
    return out


def warm(r: random.Random, level: float, swing: float, noise: float, fault=None) -> list[float]:
    """A temperature or pressure that a controller holds, with some swing over the day."""
    out, wander = [], 0.0
    for day in range(DAYS):
        shift = r.gauss(0, noise)
        for hour in range(24):
            wander = 0.8 * wander + r.gauss(0, noise / 2)
            value = level + shift + swing * math.sin(math.pi * (hour - 7) / 11) * (7 < hour < 18) + wander
            out.append(fault(day, hour, value) if fault and day >= FAULT_DAY else value)
    return out


def wear(r: random.Random, start: float, noise: float, per_day: float, reset: int | None = None) -> list[tuple[date, float]]:
    since = lambda day: day - reset if reset is not None and day >= reset else day
    return [(START.date() + timedelta(days=d), start + per_day * since(d) + r.gauss(0, noise)) for d in range(DAYS)]


def watch(metric: str, values: list[float]) -> tuple[list[int], int]:
    """Goes through the hours as the platform does. Returns the hours at which warnings began."""
    floor, share, both = WATCHED[metric]
    told, open_, sides, usual = [], False, [], None
    for i, value in enumerate(values):
        at = START + timedelta(hours=i)
        if i % 24 == 0 and i >= p.LEAST_DAYS * 24 and not open_:
            first = max(0, i - p.LEARN_DAYS * 24)
            usual = p.learn([(p.slot(START + timedelta(hours=n)), values[n]) for n in range(first, i)], floor, share)
        if not usual:
            continue
        way = p.side(usual, p.slot(at), value)
        sides.append(way if both or way > 0 else 0)
        off = p.drift(usual, *([(p.slot(START + timedelta(hours=n)), values[n]) for n in range(end - 23, end + 1)] for end in (i, i - 24)))
        off = off if both or off > 0 else 0
        if not open_ and (p.outside(sides) or off):
            told.append(i)
            open_ = True
        elif open_ and sum(map(bool, sides[-24:])) < p.RUN and not off:
            open_ = False
    return told


WELL = {
    "energy_import_kwh": lambda r, f=None: load(r, r.uniform(2, 10), r.uniform(5, 60), f),
    "water_volume_m3": lambda r, f=None: load(r, r.uniform(0, 0.05), r.uniform(0.3, 3), f),
    "supply_air_temperature_c": lambda r, f=None: warm(r, 14.5, 0.5, 0.25, f),
    "vibration_mm_s": lambda r, f=None: warm(r, r.uniform(1, 3), 0.1, 0.12, f),
    "bearing_temperature_c": lambda r, f=None: warm(r, 45, 6, 0.8, f),
}
FAULTS = {
    "A pipe leaks day and night (0.25 m³/h)": ("water_volume_m3", lambda d, h, v: v + 0.25),
    "Air conditioning is left on at night": ("energy_import_kwh", lambda d, h, v: max(v, 25)),
    "A machine takes 15% more": ("energy_import_kwh", lambda d, h, v: v * 1.15),
    "A machine takes 50% more": ("energy_import_kwh", lambda d, h, v: v * 1.5),
    "Supply air is 3 °C too warm": ("supply_air_temperature_c", lambda d, h, v: v + 3),
    "Vibration doubles": ("vibration_mm_s", lambda d, h, v: v * 2),
    "A bearing is 10 °C hotter": ("bearing_temperature_c", lambda d, h, v: v + 10),
}
LIMIT = 7.1


def false_ones(r: random.Random, metric: str) -> int:
    return len(watch(metric, WELL[metric](r)))


def delay(r: random.Random, name: str) -> int | None:
    """Hours until the fault was noticed, if that was within a week."""
    metric, fault = FAULTS[name]
    began = FAULT_DAY * 24
    return next((i - began + 1 for i in watch(metric, WELL[metric](r, fault)) if 0 <= i - began < 7 * 24), None)


def trend(r: random.Random, name: str) -> tuple[bool, list[float]]:
    """Whether a limit was announced, and by how many days the forecasts of the last two weeks were wrong."""
    level, noise, rate = r.uniform(1.5, 3), r.uniform(0.05, 0.2), r.uniform(0.06, 0.12)
    if name == "Wear that began in the middle of the weeks looked at":
        began, left = r.randint(8, 20), r.uniform(5, 14)
        days = [(START.date() + timedelta(days=d), level + rate * max(0, d - began) + r.gauss(0, noise)) for d in range(p.LEARN_DAYS)]
        h = p.heading(days, level + rate * (p.LEARN_DAYS - 1 - began + left), True)
        return h is not None, [abs(h.days - left)] if h else []
    reset = 30 if name == "Wear, with a repair on day 30" else None
    rate = 0 if name == "No wear" else rate
    days = wear(r, level, noise, rate, reset)
    found = [(d, h) for d in range(p.LEAST_DAYS if reset is None else reset + 10, DAYS + 1)
             if (h := p.heading(days[max(0, d - p.LEARN_DAYS):d], LIMIT, True))]
    worn = lambda d: level + rate * (d - reset if reset is not None and d >= reset else d)
    return bool(found), [abs(h.days - (LIMIT - worn(d - 1)) / rate) for d, h in found if rate and h.days <= 14]


TRENDS = ["No wear", "Wear", "Wear, with a repair on day 30", "Wear that began in the middle of the weeks looked at"]


def one(job: tuple) -> object:
    what, name, seed = job
    return what(random.Random(f"{name} {seed}"), name)


def trial(n: int) -> dict:
    kinds = [(false_ones, m) for m in WELL] + [(delay, f) for f in FAULTS] + [(trend, t) for t in TRENDS]
    with Pool() as pool:
        results = pool.map(one, [(what, name, seed) for what, name in kinds for seed in range(n)], chunksize=2)
    by_kind = {name: results[i * n:(i + 1) * n] for i, (_, name) in enumerate(kinds)}
    months = n * (DAYS - p.LEAST_DAYS) / 30
    middle = lambda values: sorted(values)[len(values) // 2] if values else None
    return {
        "false": {m: sum(by_kind[m]) / months for m in WELL},
        "found": {f: (sum(d is not None for d in by_kind[f]) / n, middle([d for d in by_kind[f] if d is not None])) for f in FAULTS},
        "trends": {t: (sum(hit for hit, _ in by_kind[t]) / n, middle([e for _, wrong in by_kind[t] for e in wrong])) for t in TRENDS},
    }


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    result = trial(n)
    print(f"{n} invented readings of each kind, {DAYS} days each, the fault begins on day {FAULT_DAY}\n")
    print("False warnings for each reading and month")
    for metric, rate in result["false"].items():
        print(f"  {metric:52} {rate:.2f}")
    print("\nFaults found within a week, and the hours it took in the middle case")
    for name, (share, hours) in result["found"].items():
        print(f"  {name:52} {share:4.0%}  {hours or '-'}")
    print("\nWear announced, and by how many days the forecast was wrong with two weeks or less to go")
    for name, (share, wrong) in result["trends"].items():
        print(f"  {name:52} {share:4.0%}  {'-' if wrong is None else f'{wrong:.1f}'}")
