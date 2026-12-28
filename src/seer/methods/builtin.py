"""The methods Seer brings. None knows what it is about: a well, a battery and a sales figure can all decline.

What one trade needs, such as a choke's flow coefficient or a pipe's remaining strength, comes in a package of its own.
"""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any, Literal, Self

from pydantic import Field, model_validator

from .base import Example, Inputs, Method, NotEnough, Number, Refusal, Series, Time
from .stats import LEVEL, Line, chi_square, line, median, quantile, student_t, weibull, weibull_shape_range

DAY = 86400.0
YEAR = 365.25
FURTHEST = 50 * YEAR  # days. A date further off says only that it isn't soon

Points = list[tuple[datetime, float]]


def days(a: datetime, b: datetime) -> float:
    return (b - a).total_seconds() / DAY


def on(t: datetime) -> str:
    return t.date().isoformat()


# -- decline ------------------------------------------------------------------------------------------------------------------
class DeclineIn(Inputs):
    rate: Series = Field(description="The rate at each test or reading. Zeros, such as while it was off, are left out")
    unit: str = Field("", description="The rate's unit, per day, such as bbl/d")
    tolerance_pct: Number = Field(10, ge=0, description="How far off the decline the latest may be before it is flagged")
    forecast_at: Time | None = Field(None, description="Also give the rate expected on this date")
    lowest_rate: Number | None = Field(
        None, gt=0, description="Also say when it falls to this rate, and how much comes until then"
    )


class Arps:
    """Arps' decline: q = qi / (1 + b D t)^(1/b), which is qi exp(-D t) when b is 0. ``t`` in years."""

    def __init__(self, ts: list[float], qs: list[float]) -> None:
        logs = [math.log(q) for q in qs]
        straight = line(ts, logs)
        self.qi, self.d, self.b, left = math.exp(straight.at), -straight.slope, 0.0, straight.left
        best = left * 0.85  # a curve has one more thing to fit with, so it has to be clearly better
        for b in (x / 20 for x in range(1, 21)):
            f = line(ts, [q**-b for q in qs])
            if f.at <= 0 or f.slope <= 0 or min(f(t) for t in ts) <= 0:
                continue
            off = sum((-math.log(f(t)) / b - y) ** 2 for t, y in zip(ts, logs, strict=True))
            if off < best and len(ts) > 3:
                self.qi, self.d, self.b, best, left = f.at ** (-1 / b), f.slope / (f.at * b), b, off, off
        self.n, self.mean, self.spread = len(ts), straight.mean_x, straight.spread
        self.free = max(self.n - (3 if self.b else 2), 1)
        self.error = math.sqrt(left / self.free)

    def __call__(self, t: float) -> float:
        return self.qi * math.exp(-self.d * t) if self.b == 0 else self.qi / (1 + self.b * self.d * t) ** (1 / self.b)

    def range(self, t: float) -> tuple[float, float]:
        """Where a new reading at ``t`` would fall, from the scatter of the others in log rate."""
        k = student_t(self.free) * self.error * math.sqrt(1 + 1 / self.n + (t - self.mean) ** 2 / self.spread)
        return self(t) * math.exp(-k), self(t) * math.exp(k)

    def when(self, q: float) -> float:
        return math.log(self.qi / q) / self.d if self.b == 0 else ((self.qi / q) ** self.b - 1) / (self.b * self.d)

    def volume(self, t0: float, t1: float) -> float:
        """What comes between two times, for a rate per day."""
        q0, q1 = self(t0), self(t1)
        if self.b == 0:
            years = (q0 - q1) / self.d
        else:
            d0 = self.d / (1 + self.b * self.d * t0)
            years = (
                q0 / d0 * math.log(q0 / q1)
                if self.b == 1
                else q0**self.b / (d0 * (1 - self.b)) * (q0 ** (1 - self.b) - q1 ** (1 - self.b))
            )
        return years * YEAR


def steps(ts: list[float], qs: list[float]) -> list[int]:
    """Where the rate jumps, as after a failure or a repair: far more than it usually changes, also for the time between."""
    jumps = [math.log(b / a) for a, b in pairwise(qs)]
    if len(jumps) < 3:
        return []
    gaps = [b - a for a, b in pairwise(ts)]
    usual = median([j / g for j, g in zip(jumps, gaps, strict=True)])
    off = [j - usual * g for j, g in zip(jumps, gaps, strict=True)]
    most = max(0.25, 5 * median([abs(j) for j in jumps]))
    most_off = max(0.25, 5 * median([abs(o) for o in off]))
    return [i + 1 for i, (j, o) in enumerate(zip(jumps, off, strict=True)) if abs(j) > most and abs(o) > most_off]


def decline(x: DeclineIn) -> dict[str, Any]:
    every = x.rate.points()
    pts = [(t, q) for t, q in every if q > 0]
    if len(pts) < 4:
        raise NotEnough(f"There are {len(pts)} readings above zero, and a decline needs at least four.")
    start = pts[0][0]
    ts, qs = [days(start, t) / YEAR for t, _ in pts], [q for _, q in pts]
    cuts = steps(ts, qs)
    stepped = [on(pts[i][0]) for i in cuts]
    last_t, last = pts[-1]
    unit = f" {x.unit}" if x.unit else ""
    if cuts and cuts[-1] == len(pts) - 1:
        before = qs[-2]
        return {
            "value": last, "unit": x.unit, "expected": before, "flag": "step_down" if last < before else "step_up",
            "says": f"The latest rate, {last:g}{unit} on {on(last_t)}, is a step {'down' if last < before else 'up'} from "
            f"{before:g} before it. That is more than a decline explains.",
            "basis": "a change far beyond the usual one between readings; no decline is fitted across it",
            "detail": {"steps": stepped},
        }  # fmt: skip
    first = cuts[-1] if cuts else 0
    if len(pts) - first < 4:
        raise NotEnough(
            f"There are {len(pts) - first} readings since the rate stepped on {stepped[-1]}, and a decline needs four."
        )
    ts, qs = [t - ts[first] for t in ts[first:]], qs[first:]
    start = pts[first][0]
    whole = Arps(ts, qs)
    if whole.d <= 0:
        raise Refusal("not_applicable", f"The rate isn't declining: it has been level or rising since {on(start)}.")
    earlier = Arps(ts[:-1], qs[:-1])
    expected, (low, high) = earlier(ts[-1]), earlier.range(ts[-1])
    off = (last - expected) / expected * 100
    flag = None
    if abs(off) > x.tolerance_pct and not low <= last <= high:
        flag = "below_decline" if off < 0 else "above_decline"
    yearly = (1 - whole(ts[-1] + 1) / whole(ts[-1])) * 100
    kind = "exponential" if whole.b == 0 else "harmonic" if whole.b == 1 else "hyperbolic"
    detail: dict[str, Any] = {
        "model": kind, "initial_rate": whole.qi, "initial_decline_per_year": whole.d, "b": whole.b,
        "decline_pct_next_year": yearly, "off_decline_pct": off, "since": on(start), "readings_fitted": len(ts), "steps": stepped,
        "zeros_left_out": len(every) - len(pts),
    }  # fmt: skip
    side = "below" if off < 0 else "above"
    why = "" if flag else ", which is within its scatter" if low <= last <= high else ", which is too little to flag"
    says = f"The latest rate, {last:g}{unit} on {on(last_t)}, is {abs(off):.0f}% {side} the {expected:.4g} "
    says += f"its decline gives{why}. It falls about {yearly:.0f}% in the next year."
    if x.forecast_at:
        t = days(start, x.forecast_at) / YEAR
        if t < ts[-1]:
            raise ValueError("forecast_at has to be after the last reading")
        a, b = whole.range(t)
        detail["forecast"] = {"at": on(x.forecast_at), "value": whole(t), "low": a, "high": b, "level": LEVEL}
        says += f" On {on(x.forecast_at)} it would be about {whole(t):.4g}{unit} ({a:.4g} to {b:.4g})."
    if x.lowest_rate:
        t = whole.when(x.lowest_rate)
        if whole(ts[-1]) <= x.lowest_rate:
            detail["lowest_rate"] = {"rate": x.lowest_rate, "reached": "already"}
            says += f" It is already at or below {x.lowest_rate:g}{unit}."
        elif (t - ts[-1]) * YEAR > FURTHEST:
            detail["lowest_rate"] = {"rate": x.lowest_rate, "reached": None}
            says += f" It stays above {x.lowest_rate:g}{unit} for more than 50 years."
        else:
            when, much = on(start + timedelta(days=t * YEAR)), whole.volume(ts[-1], t)
            detail["lowest_rate"] = {"rate": x.lowest_rate, "reached": when, "volume_until_then": much}
            says += f" It reaches {x.lowest_rate:g}{unit} around {when}, after about {much:.4g} more."
    return {
        "value": last, "unit": x.unit, "expected": expected, "low": low, "high": high, "level": LEVEL, "flag": flag, "says": says,
        "basis": f"an Arps {kind} decline fitted in log rate since {on(start)}; the latest is compared with one fitted to the "
        f"{len(ts) - 1} readings before it, and the range is where a new reading would fall",
        "detail": detail,
    }  # fmt: skip


# -- against a curve ----------------------------------------------------------------------------------------------------------
class CurveIn(Inputs):
    x: Series = Field(description="What the curve is read at, such as a pump's flow")
    y: Series = Field(description="What the curve gives, as measured, such as a pump's discharge pressure")
    less: Series | None = Field(None, description="Taken from y first, such as the suction pressure")
    scale: Number = Field(1, gt=0, description="Then multiplied by this, to get to the curve's unit. From psi to feet of head "
                          "it is 2.31 divided by the liquid's specific gravity")  # fmt: skip
    curve: list[tuple[Number, Number]] = Field(min_length=2, description="The maker's curve, as [x, y] points")
    lowest_x: Number | None = Field(
        None, description="Only count readings with x above this, so that a stopped machine doesn't count"
    )
    best_x: Number | None = Field(None, gt=0, description="The x it runs best at, to say where it runs against that")
    unit: str = Field("", description="The unit of the curve's y")
    tolerance_pct: Number = Field(5, gt=0, description="How far off the curve it may run before it is flagged")
    pair_within: Number = Field(
        60, gt=0, description="Minutes. A reading counts for this long when the others have none at its time"
    )
    least: int = Field(20, ge=5, description="The fewest readings to judge from")

    @model_validator(mode="after")
    def _rising(self) -> Self:
        if len({p[0] for p in self.curve}) < len(self.curve):
            raise ValueError("two points of the curve have the same x")
        return self


def on_curve(curve: list[tuple[float, float]], x: float) -> float | None:
    """Straight between its points, and None past its ends."""
    for (x0, y0), (x1, y1) in pairwise(curve):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return None


def as_of(pts: Points, t: datetime, within: timedelta) -> float | None:
    i = bisect_right(pts, t, key=lambda p: p[0])
    return pts[i - 1][1] if i and t - pts[i - 1][0] <= within else None


def against_curve(x: CurveIn) -> dict[str, Any]:
    curve, within = sorted(x.curve), timedelta(minutes=x.pair_within)
    ys, less = x.y.points(), x.less.points() if x.less else None
    seen, off_curve = [], 0
    for t, at in x.x.points():
        y, minus = as_of(ys, t, within), 0.0 if less is None else as_of(less, t, within)
        if y is None or minus is None or (x.lowest_x is not None and at <= x.lowest_x):
            continue
        should = on_curve(curve, at)
        if not should:
            off_curve += 1
            continue
        seen.append((t, at, (y - minus) * x.scale, should))
    if len(seen) < x.least:
        more = f" Another {off_curve} were past the ends of the curve." if off_curve else ""
        raise NotEnough(f"Only {len(seen)} readings could be compared with the curve, and it takes {x.least}.{more}")
    pct = [(y - should) / abs(should) * 100 for _, _, y, should in seen]
    off = median(pct)
    typical = median([at for _, at, _, _ in seen])
    should = on_curve(curve, typical)
    assert should is not None  # between readings that are on it
    flag = None if abs(off) < x.tolerance_pct else "below_curve" if off < 0 else "above_curve"
    half = len(pct) // 2
    detail: dict[str, Any] = {
        "off_curve_pct": off, "middle_80_pct": [quantile(pct, 0.1), quantile(pct, 0.9)], "typical_x": typical,
        "earlier_half_pct": median(pct[:half]), "later_half_pct": median(pct[half:]), "readings_compared": len(seen),
        "past_the_curves_ends": off_curve, "first": on(seen[0][0]), "last": on(seen[-1][0]),
    }  # fmt: skip
    unit = f" {x.unit}" if x.unit else ""
    side = "below" if off < 0 else "above"
    says = f"It runs {abs(off):.1f}% {side} its curve, over {len(seen)} readings from {on(seen[0][0])} to "
    says += f"{on(seen[-1][0])}: about {should * (1 + off / 100):.4g}{unit} where the curve gives {should:.4g}."
    if x.best_x:
        detail["pct_of_best_x"] = typical / x.best_x * 100
        says += f" It typically runs at {typical / x.best_x * 100:.0f}% of its best point."
    return {
        "value": should * (1 + off / 100), "unit": x.unit, "expected": should, "flag": flag, "says": says,
        "basis": "each reading against the curve at the same x, straight between the curve's points; the middle one of those "
        "differences, given at the typical x",
        "detail": detail,
    }  # fmt: skip


# -- remaining life -----------------------------------------------------------------------------------------------------------
class RemainingIn(Inputs):
    condition: Series = Field(description="What wears or builds up, such as vibration, a pressure drop or a wall's thickness")
    limit: Number = Field(description="Where its life ends")
    side: Literal["high", "low"] = Field(
        description="high when it is too much above the limit, low when it is too little below it"
    )
    unit: str = ""
    needed_until: Time | None = Field(None, description="When it has to last to, such as the next planned stop")


def daily(pts: Points) -> Points:
    """Each day's middle reading, when there are more than one a day. Readings minutes apart say the same thing many times, and
    would make the range far too narrow."""
    by: dict[str, Points] = defaultdict(list)
    for t, v in pts:
        by[on(t)].append((t, v))
    if len(by) < 3 or len(pts) < 2 * len(by):
        return pts
    return [(day[len(day) // 2][0], median([v for _, v in day])) for day in by.values()]


def crossings(fit: Line, limit: float) -> tuple[float, float] | None:
    """The earliest and latest the line reaches the limit, by Fieller's theorem. None when the slope isn't clear of zero, so
    that it might never."""
    k2 = student_t(max(fit.n - 2, 1)) ** 2 * fit.left / max(fit.n - 2, 1)
    d, b = limit - fit.mean_y, fit.slope
    a = b * b - k2 / fit.spread
    if a <= 0:
        return None
    root = math.sqrt(max((b * d) ** 2 - a * (d * d - k2 / fit.n), 0.0))
    return fit.mean_x + (b * d - root) / a, fit.mean_x + (b * d + root) / a


def remaining_life(x: RemainingIn) -> dict[str, Any]:
    pts = daily(x.condition.points())
    if len(pts) < 3:
        raise NotEnough(f"There are {len(pts)} readings, and a trend needs at least three.")
    end = pts[-1][0]
    ts, vs = [days(end, t) for t, _ in pts], [v for _, v in pts]
    now, up = median(vs[-3:]) if len(vs) >= 7 else vs[-1], x.side == "high"
    unit = f" {x.unit}" if x.unit else ""
    fit = line(ts, vs)
    detail: dict[str, Any] = {"now": now, "limit": x.limit, "per_day": fit.slope, "per_year": fit.slope * YEAR,
                              "points": len(pts),
                              "first": on(pts[0][0]), "last": on(end)}  # fmt: skip
    basis = f"a straight line through {len(pts)} points; the range is where its 90 % band reaches the limit. "
    basis += "It assumes that wear goes on as it has"
    base = {"unit": "days", "basis": basis, "detail": detail}
    if now >= x.limit if up else now <= x.limit:
        return base | {
            "value": 0.0,
            "flag": "past_limit",
            "says": f"It is past its limit now: {now:.4g} against {x.limit:g}{unit}.",
        }
    ends = crossings(fit, x.limit)
    toward = fit.slope > 0 if up else fit.slope < 0
    if ends is None or not toward:
        why = "it moves away from the limit" if ends is not None else "its readings scatter too much to say that it moves at all"
        return base | {"says": f"No end of life can be given: {why}. It is at {now:.4g}{unit}, and the limit is {x.limit:g}."}
    left = max((x.limit - fit.at) / fit.slope, 0.0)
    low, high = max(ends[0], 0.0), max(ends[1], 0.0)

    def date(d: float) -> str | None:
        return on(end + timedelta(days=d)) if d <= FURTHEST else None

    detail |= {"reaches": date(left), "earliest": date(low), "latest": date(high)}
    if left > FURTHEST:
        return base | {"says": f"At its present rate it stays inside its limit of {x.limit:g}{unit} for more than 50 years."}
    flag = None
    says = f"At its present rate it reaches {x.limit:g}{unit} around {date(left)}, in {left:.0f} days (between {date(low)} and "
    says += f"{date(high) or 'more than 50 years on'})."
    if x.needed_until:
        need = days(end, x.needed_until)
        flag = "too_short" if left < need else "may_be_too_short" if low < need else None
        detail["needed_until"] = on(x.needed_until)
        says += {"too_short": " That is before ", "may_be_too_short": " It may not last to ", None: " It should last to "}[flag]
        says += f"{on(x.needed_until)}."
    return base | {"value": left, "low": low, "high": high, "level": LEVEL, "flag": flag, "says": says}


# -- failure history ----------------------------------------------------------------------------------------------------------
class FailuresIn(Inputs):
    failures: dict[str, list[Time]] = Field(min_length=1, description="When each thing failed, by its Lattice id. Give those "
                                            "of a kind that never failed too, with an empty list")  # fmt: skip
    since: Time = Field(description="From when the record is complete: the start of service, or of the record")
    until: Time = Field(description="Up to when it is complete, usually now")

    @model_validator(mode="after")
    def _order(self) -> Self:
        if self.since >= self.until:
            raise ValueError("since has to be before until")
        if any(not self.since < t <= self.until for ts in self.failures.values() for t in ts):
            raise ValueError("every failure has to be after since and not after until")
        return self


def failure_history(x: FailuresIn) -> dict[str, Any]:
    span = days(x.since, x.until)
    each = {k: sorted(set(v)) for k, v in x.failures.items()}
    n = sum(len(v) for v in each.values())
    if n < 3:
        raise NotEnough(f"There are {n} failures on record, and a pattern needs at least three.")
    mean = span * len(each) / n
    logs = sum(math.log(span / days(x.since, t)) for ts in each.values() for t in ts)
    growth = None
    if logs > 0:
        b = n / logs
        growth = (b, b * chi_square(n, 0.5 - LEVEL / 2) / (2 * n), b * chi_square(n, 0.5 + LEVEL / 2) / (2 * n))
    worst = max(each, key=lambda k: len(each[k]))
    detail: dict[str, Any] = {"failures": n, "things": len(each), "most": {"entity": worst, "failures": len(each[worst])}}
    things = "one thing" if len(each) == 1 else f"{len(each)} things"
    says = f"{n} failures of {things} in {span:.0f} days: one every {mean:.0f} days for each."
    basis = "days in service over failures, taking each thing as in service throughout"
    flag = None
    if growth:
        detail["trend"] = {"beta": growth[0], "low": growth[1], "high": growth[2]}
        basis += "; the trend is a power law by maximum likelihood (Crow-AMSAA, IEC 61164), where above 1 is ever more often"
        if growth[1] > 1:
            flag, more = "more_often", " They come more and more often."
        elif growth[2] < 1:
            flag, more = "less_often", " They come less and less often."
        else:
            more = " There is no clear trend in how often."
        says += more
    gaps = [days(a, b) for ts in each.values() for a, b in pairwise(ts)]
    if flag is None and len(gaps) >= 3 and len(set(gaps)) > 1:  # a pattern of the gaps means nothing while they shrink or grow
        shape, life = weibull(gaps)
        low, high = weibull_shape_range(shape, len(gaps))
        kind = "wears_out" if low > 1 else "fails_early" if high < 1 else None
        detail["pattern"] = {"shape": shape, "low": low, "high": high, "characteristic_life_days": life, "gaps": len(gaps)}
        basis += f"; the pattern is a Weibull fit by median ranks (IEC 61649) to the {len(gaps)} times "
        basis += "between failures of the same thing, not counting the time since the last"
        flag = kind
        says += {
            "wears_out": f" The time between them points to wear, with a characteristic life of {life:.0f} days, "
            "so replacing on a schedule can help.",
            "fails_early": " Most come soon after the last one, which points to the repair or the parts, not to age.",
            None: " The time between them can't be told from chance, so there is no case yet for replacing on a schedule.",
        }[kind]
    return {"value": mean, "unit": "days between failures", "flag": flag, "says": says, "basis": basis, "detail": detail}


# -- the list -----------------------------------------------------------------------------------------------------------------
def _yearly(values: list[float], first: int = 2020) -> dict[str, Any]:
    return {"readings": [{"at": f"{first + i}-01-01T00:00:00Z", "value": v} for i, v in enumerate(values)]}


def _hourly(values: list[float]) -> dict[str, Any]:
    return {"readings": [{"at": f"2026-01-{1 + i // 24:02}T{i % 24:02}:00:00Z", "value": v} for i, v in enumerate(values)]}


BUILTIN = (
    Method(
        name="decline",
        title="A falling rate against its own decline curve, and where that leads",
        takes=DeclineIn,
        run=decline,
        standard="Arps, Analysis of Decline Curves (1945)",
        holds="For a rate that falls by itself under steady conditions. It starts again after a step, such as a repair.",
        needs="At least four readings above zero since the last step.",
        examples=(
            Example(
                "A rate of 100 that falls 20 % a year, read once a year, is 44.9 after four years and falls 18.1 % in the next.",
                {"rate": _yearly([100 * math.exp(-0.2 * t / YEAR) for t in (0, 366, 731, 1096, 1461)])},
                {"flag": None, "expected": 44.9329, "detail": {"initial_rate": 100, "initial_decline_per_year": 0.2, "b": 0}},
            ),
        ),
    ),
    Method(
        name="against_curve",
        title="A machine against its maker's curve, such as a pump's head at its flow",
        takes=CurveIn,
        run=against_curve,
        standard="Comparison at the same x with the maker's curve",
        holds="While it runs, on the liquid and at the speed the curve is for. Correct the curve first when they differ.",
        needs="Twenty readings while running, unless least says otherwise, and the maker's curve.",
        examples=(
            Example(
                "A pump at 500 gpm with 100 psi across it on water makes 231 ft. Its curve gives 240 there: 3.75 % low.",
                {
                    "x": _hourly([500.0] * 24),
                    "y": _hourly([130.0] * 24),
                    "less": _hourly([30.0] * 24),
                    "scale": 2.31,
                    "curve": [[0, 300], [400, 260], [600, 220]],
                    "unit": "ft",
                },  # fmt: skip
                {"flag": None, "value": 231, "expected": 240, "detail": {"off_curve_pct": -3.75}},
            ),
        ),
    ),
    Method(
        name="remaining_life",
        title="How long until a worsening condition reaches its limit",
        takes=RemainingIn,
        run=remaining_life,
        standard="ISO 13381-1 (prognostics); Fieller's theorem for the range",
        holds="While it worsens at a steady rate. Wear that speeds up ends sooner than this says.",
        needs="Three readings or days of readings, and more for a useful range.",
        examples=(
            Example(
                "A wall of 0.500 in that loses 0.020 in a year is at 0.420 after four, and reaches 0.300 in after six more.",
                {
                    "condition": _yearly([0.5 - 0.02 * t / YEAR for t in (0, 366, 731, 1096, 1461)]),
                    "limit": 0.3,
                    "side": "low",
                    "unit": "in",
                },  # fmt: skip
                {"flag": None, "value": 2191.5, "unit": "days", "detail": {"per_year": -0.02, "reaches": "2029-12-31"}},
            ),
        ),
    ),
    Method(
        name="failure_history",
        title="How often things fail, whether that changes, and whether they wear out",
        takes=FailuresIn,
        run=failure_history,
        standard="IEC 61649 (Weibull analysis); IEC 61164 (reliability growth, power law)",
        holds="For things of one kind that are repaired and go back to work, with a complete record between the two dates.",
        needs="Three failures, and three times between failures of the same thing for the pattern.",
        examples=(
            Example(
                "Failures 100, 200, 300 and 400 days into 400 are 100 days apart. Beta is 4 / ln(4 x 2 x 4/3) = 1.69.",
                {
                    "failures": {"ent_A": ["2026-04-11", "2026-07-20", "2026-10-28", "2027-02-05"]},
                    "since": "2026-01-01",
                    "until": "2027-02-05",
                },  # fmt: skip
                {"flag": None, "value": 100, "detail": {"failures": 4, "trend": {"beta": 1.68979}}},
            ),
        ),
    ),
)
