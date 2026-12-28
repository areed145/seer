"""Methods for keeping things going: when to replace one before it fails, and how many spares to have."""

from __future__ import annotations

import math
from typing import Any, Self

from pydantic import Field, model_validator

from .base import Example, Inputs, Method, Number, Refusal
from .stats import chi_square

YEAR = 365.25


# -- when to replace ----------------------------------------------------------------------------------------------------------
class ReplaceIn(Inputs):
    shape: Number = Field(gt=0, le=20, description="The Weibull shape of its failures, as failure_history gives it")
    shape_low: Number | None = Field(None, gt=0, description="The low end of the shape's range, as failure_history gives it")
    life_days: Number = Field(gt=0, description="The characteristic life in days, as failure_history gives it")
    planned_cost: Number = Field(gt=0, description="What replacing it on a schedule costs, all in")
    failure_cost: Number = Field(
        gt=0, description="What it costs when it fails first, with the loss it brings, in the same money"
    )
    now_days: Number | None = Field(None, gt=0, description="How often it is replaced today, to compare")

    @model_validator(mode="after")
    def _range(self) -> Self:
        if self.shape_low is not None and self.shape_low > self.shape:
            raise ValueError("shape_low is above shape")
        return self


def replace_when(x: ReplaceIn) -> dict[str, Any]:
    if x.shape <= 1 or (x.shape_low is not None and x.shape_low <= 1):
        why = f"its shape is {x.shape:g}" if x.shape <= 1 else f"its shape may be as low as {x.shape_low:g}"
        raise Refusal(
            "not_applicable",
            f"The failures don't clearly come from wear: {why}, and only above 1 does age make one more "
            "likely. A new one could fail just as soon, so there is no best time to replace it.",
        )
    n, furthest = 4000, 3 * x.life_days
    step = furthest / n

    def survives(t: float) -> float:
        return math.exp(-((t / x.life_days) ** x.shape))

    in_use, was, cost = 0.0, 1.0, [math.inf]  # by how long each one is kept: money for each day of service
    for i in range(1, n + 1):
        now = survives(i * step)
        in_use += (was + now) / 2 * step
        was = now
        cost.append((x.planned_cost * now + x.failure_cost * (1 - now)) / in_use)
    never = x.failure_cost / (x.life_days * math.gamma(1 + 1 / x.shape))
    i = min(range(n + 1), key=cost.__getitem__)
    detail: dict[str, Any] = {"cost_per_year_if_run_to_failure": never * YEAR, "cost_ratio": x.failure_cost / x.planned_cost}
    basis = "age replacement: the cost of a planned and an unplanned replacement, each by its chance, over the mean "
    basis += "time in service. It "
    basis += "takes a replaced one to be as good as new"
    if x.now_days and x.now_days <= furthest:
        detail["cost_per_year_now"] = cost[max(round(x.now_days / step), 1)] * YEAR
    if i == n or cost[i] > 0.98 * never:
        return {
            "unit": "days",
            "flag": "run_to_failure",
            "basis": basis,
            "detail": detail,
            "says": "Replacing it on a schedule saves next to nothing over running it until it fails.",
        }
    if 1 < i < n:  # between the steps, where a parabola through the three lowest has its lowest
        a, b, c = cost[i - 1], cost[i], cost[i + 1]
        best = step * (i + (a - c) / (2 * (a - 2 * b + c)))
    else:
        best = step * i
    near = [k * step for k, c in enumerate(cost) if c <= 1.05 * cost[i]]
    detail |= {
        "cost_per_year": cost[i] * YEAR,
        "saves_pct": (1 - cost[i] / never) * 100,
        "fails_first_pct": (1 - survives(best)) * 100,
    }
    says = f"Replacing it every {best:.0f} days costs least: {cost[i] * YEAR:.4g} a year against {never * YEAR:.4g} when "
    says += "it runs until it "
    says += f"fails. Anywhere from {near[0]:.0f} to {near[-1]:.0f} days is within 5% of that."
    flag = None
    if x.now_days:
        flag = "too_often" if x.now_days < near[0] else "too_seldom" if x.now_days > near[-1] else None
        what = {"too_often": "more often than pays", "too_seldom": "less often than pays", None: "about right"}[flag]
        says += f" Every {x.now_days:g} days, as today, is {what}."
    return {
        "value": best,
        "unit": "days",
        "flag": flag,
        "says": says,
        "basis": basis,
        "detail": detail | {"within_5_pct": [near[0], near[-1]]},
    }


# -- spares -------------------------------------------------------------------------------------------------------------------
class SparesIn(Inputs):
    failures: int = Field(ge=0, le=5000, description="How many were needed, over all things that use this part")
    over_days: Number = Field(gt=0, description="In how many days that was")
    lead_days: Number = Field(gt=0, description="How long a new one takes to come")
    on_hand: int = Field(ge=0, description="How many there are now, with those on order")
    wanted: Number = Field(
        0.95, gt=0, lt=1, description="How sure to be that every failure finds a spare while a new one is on its way"
    )


def _at_most(k: int, needed: float) -> float:
    """The chance of ``k`` or fewer in a Poisson with this mean."""
    if needed == 0:
        return 1.0
    return min(1.0, sum(math.exp(i * math.log(needed) - needed - math.lgamma(i + 1)) for i in range(k + 1)))


def _enough(needed: float, wanted: float) -> int:
    k = 0
    while _at_most(k, needed) < wanted and k < 10 * needed + 100:
        k += 1
    return k


def spares(x: SparesIn) -> dict[str, Any]:
    share = x.lead_days / x.over_days
    needed, worse = x.failures * share, chi_square(x.failures + 1, 0.95) / 2 * share
    if worse > 500:
        raise Refusal("not_applicable", "That many are needed in one lead time that they are stock to reorder, not spares.")
    keep, most, chance = _enough(needed, x.wanted), _enough(worse, x.wanted), _at_most(x.on_hand, needed)
    flag = "too_few" if x.on_hand < keep else "may_be_too_few" if x.on_hand < most else None
    says = f"Keep {keep}. About {needed:.2g} are needed in the {x.lead_days:g} days a new one takes, and with "
    says += f"{x.on_hand} the chance that "
    says += f"every failure finds one is {chance * 100:.0f}%, against {x.wanted * 100:.0f}% wanted."
    if most > keep:
        says += f" Going by only {x.failures} failures, it may take {most}."
    return {
        "value": float(keep),
        "unit": "spares",
        "low": None,
        "high": float(most),
        "flag": flag,
        "says": says,
        "basis": "failures that come at a steady rate and by chance (Poisson), over one lead time; the high end is for "
        "the most that "
        "rate could be, 95% sure, from so many failures",
        "detail": {
            "needed_in_lead_time": needed,
            "at_most": worse,
            "chance_with_on_hand": chance,
            "keep_if_worse": most,
            "per_year": x.failures / x.over_days * YEAR,
        },
    }


KEEPING = (
    Method(
        name="replace_when",
        title="How often to replace something that wears out, before it fails",
        takes=ReplaceIn,
        run=replace_when,
        standard="Barlow and Hunter (1960), age replacement; IEC 60300-3-11",
        holds="For something that wears out and is as good as new once replaced.",
        needs="The Weibull shape and life from failure_history, and what a planned and an unplanned replacement cost.",
        examples=(
            Example(
                "Shape 2, life 1000 days, and a failure 101 times the cost: T^2 - T^4 / 6 = 1 / 100 in lives gives T = 0.10008.",
                {"shape": 2, "life_days": 1000, "planned_cost": 1, "failure_cost": 101},
                {"flag": None, "value": 100.083},
            ),
        ),
    ),
    Method(
        name="spares",
        title="How many spares to keep of a part that fails by chance",
        takes=SparesIn,
        run=spares,
        standard="Poisson demand over the lead time (Palm's theorem)",
        holds="For a part ordered again as each one is used, whose failures don't come together.",
        needs="How many were needed in how long, and how long a new one takes to come.",
        examples=(
            Example(
                "One needed in a lead time on average: the chance of 2 or fewer is 5 / 2e = 92 %, and of 3 or fewer 8 / "
                "3e = 98 %.",
                {"failures": 4, "over_days": 400, "lead_days": 100, "on_hand": 2},
                {"flag": "too_few", "value": 3, "detail": {"needed_in_lead_time": 1, "chance_with_on_hand": 0.919699}},
            ),
        ),
    ),
)
