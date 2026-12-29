"""The method for choosing between ways to respond: what each one is expected to cost, with what is lost until it works."""

from __future__ import annotations

from typing import Any, Self

from pydantic import Field, model_validator

from .base import Example, Inputs, Method, Number

CLOSE = 0.1  # two options whose costs differ by less than this share are as good as each other


class Choice(Inputs):
    name: str = Field(min_length=1, description="The option, in the words people know it by")
    hours: Number = Field(ge=0, description="How many hours it most likely takes until nothing more is lost")
    hours_low: Number | None = Field(None, ge=0, description="The fewest hours it takes; hours when left out")
    hours_high: Number | None = Field(None, ge=0, description="The most hours it takes; hours when left out")
    costs: Number = Field(ge=0, description="What doing it costs in money, beside what is lost meanwhile")
    works: Number = Field(gt=0, le=1, description="The chance that it works, from 0 to 1")
    otherwise: str | None = Field(None, description="The option that follows when it doesn't work. Needed below 1")

    @model_validator(mode="after")
    def _sense(self) -> Self:
        if not self.low <= self.hours <= self.high:
            raise ValueError(f"{self.name}: hours_low, hours and hours_high go from the fewest to the most")
        if (self.works < 1) != (self.otherwise is not None):
            raise ValueError(f"{self.name}: say what follows, in otherwise, when it doesn't always work, and only then")
        return self

    @property
    def low(self) -> float:
        return self.hours if self.hours_low is None else self.hours_low

    @property
    def high(self) -> float:
        return self.hours if self.hours_high is None else self.hours_high


class CompareIn(Inputs):
    ways: list[Choice] = Field(min_length=2, max_length=20, description="The options, each with what is expected of it")
    worth: Number = Field(gt=0, description="What losing one unit for one hour costs, in the same money as costs")
    losing: Number | None = Field(None, ge=0, description="How much is being lost now, in units. Left out when nobody knows")
    unit: str = Field("", max_length=40, description="What the loss is counted in, such as bbl/d")
    money: str = Field("", max_length=10, description="The currency, such as $ or EUR")

    @model_validator(mode="after")
    def _follow(self) -> Self:
        by = {w.name: w for w in self.ways}
        if len(by) != len(self.ways):
            raise ValueError("two options have the same name")
        for w in self.ways:
            seen = [w.name]
            while (then := by[seen[-1]].otherwise) is not None:
                if then not in by:
                    raise ValueError(f"{seen[-1]} is followed by {then}, which isn't one of the options")
                if then in seen:
                    raise ValueError(f"the options after {w.name} go round in a circle: one of them has to always work")
                seen.append(then)
        return self


class _Sum:
    """One option with all that may follow it: money and hours, as expected, at best and at worst."""

    def __init__(self, way: Choice, by: dict[str, Choice]) -> None:
        self.way, self.money, self.hours = way, way.costs, (way.low + 4 * way.hours + way.high) / 6
        self.best, self.worst = (way.costs, way.low), (way.costs, way.high)
        if way.otherwise is not None:
            then, fails = _Sum(by[way.otherwise], by), 1 - way.works
            self.money, self.hours = self.money + fails * then.money, self.hours + fails * then.hours
            self.worst = (self.worst[0] + then.worst[0], self.worst[1] + then.worst[1])

    def at(self, rate: float) -> float:
        return self.money + rate * self.hours


def _cheapest(sums: list[_Sum], rate: float) -> list[_Sum]:
    return sorted(sums, key=lambda s: (s.at(rate), s.hours))


def _ranges(sums: list[_Sum]) -> list[tuple[_Sum, float, float | None]]:
    """Which option costs least from which rate of loss to which, in money an hour. Exact: each cost is a straight line."""
    now, since = _cheapest(sums, 0)[0], 0.0
    out: list[tuple[_Sum, float, float | None]] = []
    while faster := [s for s in sums if s.hours < now.hours - 1e-9]:  # sums that differ by rounding are the same
        until, then = min((((s.money - now.money) / (now.hours - s.hours), s) for s in faster), key=lambda x: (x[0], x[1].hours))
        if until > since:
            out.append((now, since, until))
        now, since = then, max(until, since)
    return [*out, (now, since, None)]


def _short(x: float) -> str:
    x = float(f"{x:.3g}")
    return f"{x:,.0f}" if x >= 100 or x == int(x) else f"{x:g}"


def _in(money: str, x: float) -> str:
    return f"{money}{_short(x)}" if len(money) == 1 else f"{_short(x)} {money}".strip()


def compare_options(x: CompareIn) -> dict[str, Any]:
    by = {w.name: w for w in x.ways}
    sums = [_Sum(w, by) for w in x.ways]
    unit = f" {x.unit}" if x.unit else ""
    ranges = [(s, lo / x.worth, None if hi is None else hi / x.worth) for s, lo, hi in _ranges(sums)]
    detail: dict[str, Any] = {
        "cheapest_by_loss": [{"option": s.way.name, "from": lo, "to": hi} for s, lo, hi in ranges],
        "options": [{"option": s.way.name, "spent": s.money, "hours": s.hours, "hours_low": s.best[1], "hours_high": s.worst[1]}
                    for s in sums],
    }  # fmt: skip
    basis = "each option's own cost plus what is lost until things are back, then what follows it, by the chance that it fails. "
    basis += "The time expected is a sixth of the shortest, four likely ones and the longest. The low end is when it works at "
    basis += "once, in the shortest time. The high end is when all fail but the last, and each takes longest. The loss is taken "
    basis += "to stay as it is"
    if x.losing is None:
        parts = [f"{s.way.name} {'at any loss' if hi is None and not lo else _where(lo, hi, unit)}" for s, lo, hi in ranges]
        says = f"What is being lost isn't known, so there is no total. Cheapest: {'; '.join(parts)}."
        return {"flag": "loss_unknown", "says": says, "basis": basis, "detail": detail}
    rate = x.losing * x.worth
    order = _cheapest(sums, rate)
    for row, s in zip(detail["options"], sums, strict=True):
        row |= {"expected": s.at(rate), "lost": rate * s.hours}
        row |= {"low": s.best[0] + rate * s.best[1], "high": s.worst[0] + rate * s.worst[1]}
    first, second = order[0], order[1]
    close = second.at(rate) - first.at(rate) <= CLOSE * second.at(rate)
    lo, hi = next((lo, hi) for s, lo, hi in ranges if lo <= x.losing and (hi is None or x.losing <= hi))
    detail |= {"cheapest": first.way.name, "next": second.way.name, "holds_from": lo, "holds_to": hi}
    says = f"{first.way.name} costs least: about {_in(x.money, first.at(rate))}, against {_in(x.money, second.at(rate))} for "
    says += f"{second.way.name}."
    if close:
        says += " That is too close to call on cost."
    elif lo or hi is not None:
        says += f" That holds {_where(lo, hi, unit)}."
    return {
        "value": first.at(rate),
        "unit": x.money,
        "low": first.best[0] + rate * first.best[1],
        "high": first.worst[0] + rate * first.worst[1],
        "flag": "close" if close else None,
        "says": says,
        "basis": basis,
        "detail": detail,
    }


def _where(lo: float, hi: float | None, unit: str) -> str:
    if hi is None:
        return f"above a loss of {_short(lo)}{unit}"
    return f"between losses of {_short(lo)} and {_short(hi)}{unit}" if lo else f"below a loss of {_short(hi)}{unit}"


CHOOSING = (
    Method(
        name="compare_options",
        title="What each way to respond is expected to cost, with what is lost until it works",
        takes=CompareIn,
        run=compare_options,
        standard="Expected value over a decision tree (Raiffa, 1968); three-point times (PERT, 1959)",
        holds="For options that all end the same loss, which stays as it is until then. It counts money and nothing else: what "
        "is unsafe or not allowed has to be left out first.",
        needs="For each option how long it takes, what it costs and how often it works, and what the loss is worth.",
        examples=(
            Example(
                "Losing 10 at 100 an hour. A visit: 900 + 2 h x 1000 = 2900. A restart, 1 h, works half the time, else the "
                "visit: 1000 + 2900 / 2 = 2450. Both take 2 h on average, so the restart costs less at any loss.",
                {
                    "ways": [
                        {"name": "Restart", "hours": 1, "costs": 0, "works": 0.5, "otherwise": "Visit"},
                        {"name": "Visit", "hours": 2, "costs": 900, "works": 1},
                    ],
                    "worth": 100,
                    "losing": 10,
                },
                {"value": 2450, "low": 1000, "high": 3900, "flag": None, "detail": {"cheapest": "Restart", "holds_to": None}},
            ),
        ),
    ),
)
