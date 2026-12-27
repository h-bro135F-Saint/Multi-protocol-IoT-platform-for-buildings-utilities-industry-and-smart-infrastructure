"""What is usual for a reading, what is not, and where it is heading. Plain statistics on lists of numbers; no database here.

Everything is judged against the same device's own past, so nobody has to type in limits. It cannot see a fault that was
there from the first day."""

import math
from datetime import date, datetime
from itertools import pairwise
from statistics import mean, median
from typing import NamedTuple

SLOTS = 48                   # each hour of a working day, then each hour of a weekend day
WEEKEND = {5, 6}             # Friday and Saturday
LEARN_DAYS = 35
LEAST_DAYS = 14
LEAST_VALUES = 4             # per slot; 14 days hold four weekend days
WIDTH = 5                    # how many times the usual spread a value may be away
SURE = 4.5                   # how wide the range beside a forecast is
RUN = 3                      # hours in a row outside before anyone is told
WEEKS_OF_DAYS = 20           # whole days needed before a day's average is judged
WHOLE = 20                   # hours that make a day; some readings always go missing
AHEAD_DAYS = 60              # look no further ahead than this, and never more than twice as far as was looked back


class Usual(NamedTuple):
    middle: list[float | None]
    low: list[float | None]
    high: list[float | None]
    day: float | None         # how far the average of 24 hours may be from what it usually is
    flat: float               # share of hours in which the reading did not move at all


class Heading(NamedTuple):
    now: float
    per_day: float
    days: float               # until the limit
    soonest: float
    latest: float | None      # None: at the slow end it might not get there at all
    since: date


def slot(local: datetime) -> int:
    return local.hour + 24 * (local.isoweekday() in WEEKEND)


def spread(values: list[float], middle: float) -> float:
    """Like a standard deviation, but a few odd values do not move it."""
    return 1.4826 * median(abs(v - middle) for v in values)


def learn(hours: list[tuple[int, float]], floor: float, share: float, flat: float = 0) -> Usual | None:
    """hours: (slot, value) of the past weeks, in order. floor and share: a difference smaller than this is of no interest to anyone,
    as an amount and as a part of the usual value."""
    slots: list[list[float]] = [[] for _ in range(SLOTS)]
    for at, value in hours:
        slots[at].append(value)
    middles = [median(v) if len(v) >= LEAST_VALUES else None for v in slots]
    spreads = [spread(v, m) for v, m in zip(slots, middles, strict=True) if m is not None]
    if not spreads:
        return None
    # With few values an hour can look steadier than it is, so none is taken to be steadier than most.
    common = median(spreads)
    # A steady reading beside a busy one: what matters is seen against the size of the whole.
    size = median(abs(m) for m in middles if m is not None)
    low, high, i = [], [], 0
    for m in middles:
        if m is None:
            low.append(None)
            high.append(None)
            continue
        room = max(WIDTH * max(spreads[i], common), floor, share * max(abs(m), size))
        low.append(m - room)
        high.append(m + room)
        i += 1
    # Much of what makes single hours differ cancels out over a day, so a day shows smaller changes than an hour does.
    off = [value - middles[at] for at, value in hours if middles[at] is not None]
    days = [mean(off[n:n + 24]) for n in range(0, len(off) - 23, 24)]
    day = None
    if len(days) >= WEEKS_OF_DAYS:
        # Two odd days, such as a holiday or the first days of a fault, do not count. The rest show how much days differ.
        third = sorted(abs(d) for d in days)[-3]
        day = max(WIDTH * spread(days, median(days)), 1.3 * third, floor / 2, 0.6 * share * mean(abs(m) for m in middles if m is not None))
    return Usual(middles, low, high, day, flat)


def drift(usual: Usual, *days: list[tuple[int, float]]) -> float:
    """How far the average of the last 24 hours is from the usual, if both that and the 24 hours before are too far off to the
    same side. Otherwise, or if it is not known, 0. One busy day is no fault."""
    if usual.day is None:
        return 0
    off = [[value - usual.middle[at] for at, value in day if usual.middle[at] is not None] for day in days]
    if any(len(day) < WHOLE for day in off):
        return 0
    first, *rest = map(mean, off)
    return first if all(abs(d) > usual.day and d * first > 0 for d in (first, *rest)) else 0


def side(usual: Usual, at: int, value: float) -> int:
    """1 above what is usual, -1 below, 0 as usual or not known."""
    if usual.middle[at] is None:
        return 0
    return 1 if value > usual.high[at] else -1 if value < usual.low[at] else 0


def outside(sides: list[int]) -> int:
    """The side on which the last hours all are, or 0."""
    last = sides[-RUN:]
    return last[0] if len(last) == RUN and len(set(last)) == 1 else 0


def heading(days: list[tuple[date, float]], limit: float, rising: bool, ahead: float = AHEAD_DAYS) -> Heading | None:
    """When a slowly changing reading will reach its limit, if it goes on as it has. days: the middle value of each day."""
    if not rising:
        found = heading([(d, -v) for d, v in days], -limit, True, ahead)
        return found and found._replace(now=-found.now, per_day=-found.per_day)
    days = _since_reset(days)
    found = None
    for length in (len(days), 28, 21, 14, 10):
        if 10 <= length <= len(days):
            found, fits = _line(days[-length:], limit, ahead)
            if fits:
                break
    return found


def _line(days: list[tuple[date, float]], limit: float, ahead: float) -> tuple[Heading | None, bool]:
    """The forecast from these days, and whether a straight line describes them up to the last. Wear that began halfway does
    not follow the line through all days, and is seen in fewer of them."""
    x = [(d - days[0][0]).days for d, _ in days]
    y = [v for _, v in days]
    pairs = [(i, j) for i in range(len(x)) for j in range(i + 1, len(x))]
    slopes = sorted((y[j] - y[i]) / (x[j] - x[i]) for i, j in pairs)
    slope = median(slopes)
    start = median(v - slope * at for v, at in zip(y, x, strict=True))
    steps = [b - a for a, b in pairwise(y)]
    noise = spread(steps, median(steps)) / math.sqrt(2)
    fits = abs(median(v - start - slope * at for v, at in zip(y[-7:], x[-7:], strict=True))) <= 0.7 * noise
    # Is there a trend at all? Counts how often a later day is above an earlier one (Mann-Kendall).
    n = len(x)
    ups = sum((y[j] > y[i]) - (y[j] < y[i]) for i, j in pairs)
    now = start + slope * x[-1]
    if ups <= 3.5 * math.sqrt(n * (n - 1) * (2 * n + 5) / 18) or slope <= 0 or now >= limit:
        return None, fits
    left = (limit - now) / slope
    if left > min(ahead, 2 * (x[-1] + 1)):
        return None, fits
    # How far the date can be off, from how much the days scatter about the line. A line drawn far beyond its days sways more.
    # The factor was chosen so that nine in ten invented cases fall inside; see docs/early-warnings.md.
    centre = mean(x)
    sway = math.sqrt(1 / n + (x[-1] + left - centre) ** 2 / sum((at - centre) ** 2 for at in x))
    off = SURE * noise * sway / slope
    return Heading(now, slope, left, max(0.0, left - off), left + off if off < left else None, days[0][0]), fits


def _since_reset(days: list[tuple[date, float]]) -> list[tuple[date, float]]:
    """Leaves out what was before the last filter change or repair, which shows as a sudden step back."""
    y = [v for _, v in days]
    if len(y) < 6:
        return days
    steps = [b - a for a, b in pairwise(y)]
    usual = spread(steps, median(steps)) or 1e-9
    for i in range(len(y) - 3, 2, -1):
        before, after = y[i - 3:i], y[i:i + 3]
        if min(before) - max(after) > max(4 * usual, 0.15 * (max(y) - min(y))) and steps[i - 1] == min(steps[i - 3:i + 2]):
            return days[i:]
    return days
