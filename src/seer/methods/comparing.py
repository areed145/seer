"""Methods that compare: with a baseline, before and after, with others of the kind, and one instrument with another.

Readings minutes apart say nearly the same thing many times, so each comparison is of days, and the days count for less when they
follow each other. Without that a range would be far too narrow, and every small difference would look real.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any, Self

from pydantic import Field, model_validator

from .base import Example, Inputs, Method, NotEnough, Number, Refusal, Series, Time
from .builtin import Points, as_of, on
from .stats import LEVEL, line, median, solve, student_t

DAYS = 5  # the fewest to judge a usual spread from
NOTED = 3.5  # Iglewicz and Hoaglin's limit for the modified z


def by_day(pts: Points) -> list[tuple[str, float]]:
    """Each day's middle reading."""
    days: dict[str, list[float]] = defaultdict(list)
    for t, v in pts:
        days[on(t)].append(v)
    return [(d, median(vs)) for d, vs in days.items()]


def mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs)


def spread(xs: Sequence[float]) -> tuple[float, float]:
    """The variance of the mean of days that follow each other, and how many independent days they are worth."""
    n, m = len(xs), mean(xs)
    each = sum((x - m) ** 2 for x in xs)
    if each == 0:
        return 0.0, n
    alike = min(max(sum((a - m) * (b - m) for a, b in pairwise(xs)) / each, 0.0), 0.9)
    worth = max(n * (1 - alike) / (1 + alike), 2.0)
    return each / (n - 1) / worth, worth


def difference(before: Sequence[float], after: Sequence[float]) -> tuple[float, float]:
    """By how much the mean changed, and how far either side of that the truth may be (Welch)."""
    (va, na), (vb, nb) = spread(before), spread(after)
    v = va + vb
    if v == 0:
        return mean(after) - mean(before), 0.0
    dof = v**2 / (va**2 / (na - 1) + vb**2 / (nb - 1))
    return mean(after) - mean(before), student_t(max(int(dof), 1)) * math.sqrt(v)


def judged(off: float, give: float, tolerance: float) -> bool:
    """Whether a difference is both clear of chance and big enough to matter."""
    return abs(off) > give and abs(off) > tolerance


def with_unit(x: float, unit: str) -> str:
    return f"{x:.4g}{f' {unit}' if unit else ''}"


TOLERANCE = Field(0, ge=0, description="The smallest difference that matters, in the readings' unit")


# -- against its own baseline -------------------------------------------------------------------------------------------------
class BaselineIn(Inputs):
    y: Series = Field(
        description="What gets worse, such as a filter's pressure drop, a cooler's outlet temperature or energy used"
    )
    drivers: dict[str, Series] = Field(
        default_factory=dict,
        max_length=3,
        description="What moves it even when all is well, by name, such as the flow or the outdoor temperature",
    )
    clean_from: Time = Field(description="From when it was known to be good, such as after a cleaning")
    clean_until: Time = Field(description="Up to when it was. What comes later is judged")
    recent_days: int = Field(7, ge=2, description="How many of the last days to judge it by")
    tolerance: Number = TOLERANCE
    unit: str = ""
    pair_within: Number = Field(
        60, gt=0, description="Minutes. A driver's reading counts for this long when it has none at the time"
    )

    @model_validator(mode="after")
    def _order(self) -> Self:
        if self.clean_from >= self.clean_until:
            raise ValueError("clean_from has to be before clean_until")
        return self


def against_baseline(x: BaselineIn) -> dict[str, Any]:
    within = timedelta(minutes=x.pair_within)
    drivers = {k: s.points() for k, s in x.drivers.items()}
    rows: list[tuple[datetime, float, dict[str, float]]] = []
    for t, y in x.y.points():
        at = {k: as_of(pts, t, within) for k, pts in drivers.items()}
        if t >= x.clean_from and all(v is not None for v in at.values()):
            rows.append((t, y, {k: v for k, v in at.items() if v is not None}))
    clean = [r for r in rows if r[0] <= x.clean_until]
    clean_days = {on(t) for t, _, _ in clean}
    if len(clean_days) < DAYS:
        raise NotEnough(f"There are {len(clean_days)} days with readings while it was clean, and a baseline needs {DAYS}.")
    ends = {k: (min(r[2][k] for r in clean), max(r[2][k] for r in clean)) for k in drivers}
    moved = [k for k, (low, high) in ends.items() if high > low]  # one that stood still explains nothing
    if len(clean) < 10 * (len(moved) + 1):
        raise NotEnough(f"There are {len(clean)} readings while it was clean, and {10 * (len(moved) + 1)} are needed.")
    middle = {k: mean([r[2][k] for r in clean]) for k in moved}
    scale = {k: ends[k][1] - ends[k][0] for k in moved}
    table = [[1.0, *((r[2][k] - middle[k]) / scale[k] for k in moved)] for r in clean]
    fit = solve(table, [r[1] for r in clean])
    if fit is None:
        raise Refusal(
            "not_applicable",
            f"{' and '.join(moved)} moved together while it was clean, so what each does can't be told. Leave one out.",
        )

    def should(at: dict[str, float]) -> float:
        return fit[0] + sum(f * (at[k] - middle[k]) / scale[k] for f, k in zip(fit[1:], moved, strict=True))

    def known(at: dict[str, float]) -> bool:
        """Whether the baseline has seen something like it: within its ends, or a tenth past them."""
        return all(low - 0.1 * (high - low) <= at[k] <= high + 0.1 * (high - low) for k, (low, high) in ends.items())

    later = [r for r in rows if r[0] > x.clean_until]
    if not later:
        raise NotEnough("There are no readings after clean_until to judge.")
    start = later[-1][0] - timedelta(days=x.recent_days)
    recent = [r for r in later if r[0] > start]
    seen = [r for r in recent if known(r[2])]
    off_days = by_day([(t, y - should(at)) for t, y, at in seen])
    if len(off_days) < 2:
        why = f" {len(recent) - len(seen)} more were at conditions it never saw while clean." if len(seen) < len(recent) else ""
        raise NotEnough(f"There are {len(off_days)} recent days to compare with the baseline, and it takes two.{why}")
    was = [v for _, v in by_day([(t, y - should(at)) for t, y, at in clean])]
    off, give = difference(was, [v for _, v in off_days])
    expected = mean([should(at) for _, _, at in seen])
    flag = None if not judged(off, give, x.tolerance) else "above_baseline" if off > 0 else "below_baseline"
    all_later = by_day([(t, y - should(at)) for t, y, at in later if known(at)])
    half = len(all_later) // 2
    detail: dict[str, Any] = {
        "off_baseline": off,
        "off_low": off - give,
        "off_high": off + give,
        "clean_readings": len(clean),
        "clean_days": len(clean_days),
        "recent_days": len(off_days),
        "at_conditions_not_seen_clean": len(recent) - len(seen),
        "effect": {k: f / scale[k] for f, k in zip(fit[1:], moved, strict=True)},
        "stood_still": sorted(set(drivers) - set(moved)),
        "earlier_half": median([v for _, v in all_later[:half]]) if half else None,
        "later_half": median([v for _, v in all_later[half:]]),
        "first": on(seen[0][0]),
        "last": on(seen[-1][0]),
    }
    given = f" at the same {' and '.join(moved)}" if moved else ""
    says = f"It runs {with_unit(abs(off), x.unit)} {'above' if off > 0 else 'below'} what it did while clean{given}"
    says += f" ({off - give:.4g} to {off + give:.4g}), over {len(off_days)} days up to {on(seen[-1][0])}."
    if flag is None:
        says += " That is within its usual spread." if abs(off) <= give else " That is too little to matter."
    return {
        "value": expected + off,
        "unit": x.unit,
        "expected": expected,
        "low": expected - give,
        "high": expected + give,
        "level": LEVEL,
        "flag": flag,
        "says": says,
        "basis": f"a straight-line fit to {len(clean)} readings from {on(x.clean_from)} to {on(x.clean_until)}"
        f"{' on ' + ', '.join(moved) if moved else ''}; the range is of the mean of recent days against the clean ones, "
        "from how much "
        "days differ by themselves",
        "detail": detail,
    }


# -- before and after ---------------------------------------------------------------------------------------------------------
class ChangeIn(Inputs):
    y: Series = Field(description="What may have changed")
    changed: Time = Field(description="When the change was made")
    settle_hours: Number = Field(0, ge=0, description="How long after that to leave out, while it settled")
    better: str | None = Field(None, pattern="^(lower|higher)$", description="Which way is better: lower or higher")
    tolerance: Number = TOLERANCE
    unit: str = ""


def before_and_after(x: ChangeIn) -> dict[str, Any]:
    pts = x.y.points()
    settled = x.changed + timedelta(hours=x.settle_hours)
    a, b = by_day([p for p in pts if p[0] < x.changed]), by_day([p for p in pts if p[0] >= settled])
    if min(len(a), len(b)) < DAYS:
        raise NotEnough(
            f"There are {len(a)} days with readings before the change and {len(b)} after, and it takes {DAYS} of each."
        )
    before, after = [v for _, v in a], [v for _, v in b]
    off, give = difference(before, after)
    was, now = mean(before), mean(after)
    real = judged(off, give, x.tolerance)
    good = x.better and (off < 0) == (x.better == "lower")
    flag = None if not real else ("better" if good else "worse") if x.better else "higher" if off > 0 else "lower"
    pct = f", {abs(off) / abs(was) * 100:.0f}%" if was else ""
    says = f"It averaged {with_unit(now, x.unit)} over {len(b)} days after the change and {with_unit(was, x.unit)} over "
    says += f"{len(a)} before: "
    says += f"{abs(off):.4g}{pct} {'higher' if off > 0 else 'lower'} (the difference is {off - give:.4g} to {off + give:.4g})."
    if not real:
        says += " That can be chance." if abs(off) <= give else " That is too little to matter."
    return {
        "value": now,
        "unit": x.unit,
        "expected": was,
        "low": was - give,
        "high": was + give,
        "level": LEVEL,
        "flag": flag,
        "says": says,
        "basis": "the means of each day's middle reading, by Welch's t with days that follow each other counted for "
        "less. It shows "
        "that something changed then, not that the change did it: season, load or weather can too",
        "detail": {
            "change": off,
            "change_low": off - give,
            "change_high": off + give,
            "change_pct": off / abs(was) * 100 if was else None,
            "days_before": len(a),
            "days_after": len(b),
            "first": a[0][0],
            "last": b[-1][0],
        },
    }


# -- one of a kind against the others -----------------------------------------------------------------------------------------
class PeersIn(Inputs):
    things: dict[str, Series] = Field(
        min_length=4,
        max_length=200,
        description="The same reading of each thing of a kind, by its Lattice id. They should do the same work",
    )
    tolerance: Number = TOLERANCE
    unit: str = ""
    least: int = Field(5, ge=1, description="The fewest readings of a thing to count it")


def against_peers(x: PeersIn) -> dict[str, Any]:
    every = {k: pts for k, s in x.things.items() if len(pts := s.points()) >= x.least}
    length = {k: pts[-1][0] - pts[0][0] for k, pts in every.items()}
    usually = sorted(length.values())[len(length) // 2] if length else timedelta(0)
    every = {k: pts for k, pts in every.items() if length[k] >= usually / 2}  # a new one, or one that stopped, says too little
    first = max((pts[0][0] for pts in every.values()), default=None)
    last = min((pts[-1][0] for pts in every.values()), default=None)
    at = {k: [v for t, v in pts if first and last and first <= t <= last] for k, pts in every.items()}
    mids = {k: median(vs) for k, vs in at.items() if len(vs) >= x.least}
    out = sorted(set(x.things) - set(mids))
    if len(mids) < 4:
        raise NotEnough(f"Only {len(mids)} things have {x.least} readings over the same time, and it takes four.")
    assert first and last
    usual = median(list(mids.values()))
    offs = [abs(v - usual) for v in mids.values()]
    unit = median(offs) / 0.6745 or mean(offs) * 1.253314  # the second when more than half are the same
    score = {k: (v - usual) / unit if unit else 0.0 for k, v in mids.items()}
    odd = sorted(
        (k for k, z in score.items() if abs(z) > NOTED and abs(mids[k] - usual) > x.tolerance), key=lambda k: -abs(score[k])
    )
    most = max(score, key=lambda k: abs(score[k]))
    says = f"The middle one of {len(mids)} is at {with_unit(usual, x.unit)}. "
    if odd:
        says += "Out of line: " + ", ".join(f"{k} at {mids[k]:.4g}" for k in odd[:5])
        says += f", and {len(odd) - 5} more." if len(odd) > 5 else "."
    else:
        says += f"None is out of line. The furthest off is {most}, at {mids[most]:.4g}."
    if out:
        says += f" {len(out)} had too few readings to count."
    return {
        "value": mids[most],
        "unit": x.unit,
        "expected": usual,
        "flag": "out_of_line" if odd else None,
        "says": says,
        "basis": f"each thing's middle reading from {on(first)} to {on(last)}, when all have some, against the middle of "
        "them all; out of "
        f"line is a modified z over {NOTED}",
        "detail": {"furthest": most, "out_of_line": odd, "middle": mids, "score": score, "left_out": out},
    }


# -- two instruments ----------------------------------------------------------------------------------------------------------
class AgreeIn(Inputs):
    a: Series = Field(description="What the one says")
    b: Series = Field(description="What the other says about the same thing, in the same unit")
    tolerance: Number = Field(gt=0, description="How far apart they may be, in their unit, such as their accuracies together")
    unit: str = ""
    pair_within: Number = Field(60, gt=0, description="Minutes. A reading of b counts for this long when it has none at a's time")


def agreement(x: AgreeIn) -> dict[str, Any]:
    within, other = timedelta(minutes=x.pair_within), x.b.points()
    pairs = [(t, v - w) for t, v in x.a.points() if (w := as_of(other, t, within)) is not None]
    each = by_day(pairs)
    if len(each) < DAYS:
        raise NotEnough(f"There are {len(each)} days on which both have readings, and it takes {DAYS}.")
    offs = [v for _, v in each]
    var, worth = spread(offs)
    off, give = mean(offs), student_t(max(int(worth) - 1, 1)) * math.sqrt(var)
    ts = [float(datetime.fromisoformat(d).toordinal()) for d, _ in each]
    fit = line(ts, offs)
    slack = student_t(max(int(worth) - 2, 1)) * math.sqrt(fit.left / (len(ts) - 2) / fit.spread * len(ts) / worth)
    apart = (ts[-1] - ts[0]) * fit.slope
    drifts = abs(fit.slope) > slack and abs(apart) > x.tolerance
    flag = "drifting_apart" if drifts else "disagree" if judged(off, give, x.tolerance) else None
    says = f"The first reads {with_unit(abs(off), x.unit)} {'above' if off > 0 else 'below'} the second ({off - give:.4g} to "
    says += f"{off + give:.4g}), over {len(each)} days, against {x.tolerance:g} allowed."
    if drifts:
        says += f" The difference moved by {apart:.4g} over that time."
    says += " This can't tell which one is off." if flag else " They agree."
    return {
        "value": off,
        "unit": x.unit,
        "expected": 0.0,
        "low": off - give,
        "high": off + give,
        "level": LEVEL,
        "flag": flag,
        "says": says,
        "basis": "the mean of each day's middle difference between readings at the same time (Bland and Altman), with "
        "days that follow "
        "each other counted for less; a drift is a straight line through them whose slope is clear of zero",
        "detail": {
            "per_day": fit.slope,
            "moved": apart,
            "days": len(each),
            "pairs": len(pairs),
            "first": each[0][0],
            "last": each[-1][0],
        },
    }


def _days(values: Sequence[float], first: int = 1) -> dict[str, Any]:
    return {"readings": [{"at": f"2026-01-{first + i:02}T12:00:00Z", "value": v} for i, v in enumerate(values)]}


def _twice(values: Sequence[float]) -> dict[str, Any]:
    return {
        "readings": [{"at": f"2026-01-{1 + i // 2:02}T{6 + 12 * (i % 2):02}:00:00Z", "value": v} for i, v in enumerate(values)]
    }


FLOW = [float(100 + 10 * (i % 6)) for i in range(40)]

COMPARING = (
    Method(
        name="against_baseline",
        title="A thing against how it ran while it was clean, at the same conditions",
        takes=BaselineIn,
        run=against_baseline,
        standard="Least squares baseline, as for energy in ISO 50006",
        holds="When what moves it is among the drivers, and about in a straight line. Give a squared flow for a pressure drop.",
        needs="Five days while clean, ten readings for each driver and ten more, and two recent days at conditions seen "
        "while clean.",
        examples=(
            Example(
                "A pressure drop of 2 + 0.05 x flow while clean, and 1.5 more than that in the last week.",
                {
                    "y": _twice([2 + 0.05 * f + (1.5 if i >= 26 else 0) for i, f in enumerate(FLOW)]),
                    "drivers": {"flow": _twice(FLOW)},
                    "clean_from": "2026-01-01",
                    "clean_until": "2026-01-14",
                    "unit": "psi",
                },
                {"flag": "above_baseline", "detail": {"off_baseline": 1.5, "effect": {"flow": 0.05}}},
            ),
        ),
    ),
    Method(
        name="before_and_after",
        title="Whether something changed when a change was made, such as a repair or a new setting",
        takes=ChangeIn,
        run=before_and_after,
        standard="Welch's t-test, on days",
        holds="When nothing else changed at the time. When load or weather did, use against_baseline with those as "
        "drivers, and the time "
        "before the change as clean.",
        needs="Five days with readings before the change and five after.",
        examples=(
            Example(
                "Days of 10 and 12 by turns average 11. After the change, days of 7 and 9 average 8: 3 lower.",
                {"y": _days([10, 12, 10, 12, 10, 12, 7, 9, 7, 9, 7, 9]), "changed": "2026-01-07", "better": "lower"},
                {"flag": "better", "value": 8, "expected": 11, "detail": {"change": -3}},
            ),
        ),
    ),
    Method(
        name="against_peers",
        title="Which of several things of a kind is out of line with the others",
        takes=PeersIn,
        run=against_peers,
        standard="Iglewicz and Hoaglin (1993), modified z score",
        holds="For things that are alike and do the same work. When all of them are bad, none is out of line.",
        needs="Four things with readings over the same time.",
        examples=(
            Example(
                "Of 10, 11, 12, 13 and 30 the middle is 12, and the middle distance from it 1. 30 scores 0.6745 x 18 = 12.1.",
                {"things": {k: _days([v] * 5) for k, v in {"a": 10, "b": 11, "c": 12, "d": 13, "e": 30}.items()}},
                {
                    "flag": "out_of_line",
                    "expected": 12,
                    "value": 30,
                    "detail": {"furthest": "e", "score": {"e": 12.141, "a": -1.349}},
                },
            ),
        ),
    ),
    Method(
        name="agreement",
        title="Whether two instruments that measure the same thing agree, and whether they drift apart",
        takes=AgreeIn,
        run=agreement,
        standard="Bland and Altman (1986)",
        holds="When both measure the same thing at the same time, in the same unit. It can't tell which one is wrong.",
        needs="Five days on which both have readings.",
        examples=(
            Example(
                "One that reads 2 above the other every day, with 1 allowed.",
                {"a": _days([52, 57, 51, 55, 60]), "b": _days([50, 55, 49, 53, 58]), "tolerance": 1},
                {"flag": "disagree", "value": 2, "detail": {"per_day": 0}},
            ),
        ),
    ),
)
