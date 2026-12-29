"""The options on a case, compared by what each costs (areed145/relay#635).

Dispatch has what a person can choose from at the case's open step, what the site expects of each option, and what is being lost
now. This puts them through the method ``compare_options`` (:mod:`seer.methods.choosing`). No model is asked, and nothing is
kept: the loss changes from one minute to the next, and Dispatch keeps what a person decided and what they went by.
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from .methods import Register, Result

METHOD = "compare_options"
HOURS = {"s": 1 / 3600, "m": 1 / 60, "h": 1.0, "d": 24.0, "w": 168.0}


class ComparedOption(BaseModel):
    """One option: what the site expects of it, as Dispatch has it, and what the method makes of that."""

    name: str
    estimate: dict[str, Any] | None = Field(None, description="As the step in Dispatch says it. Null: listed, and not compared")
    opens: str | None = Field(None, description="The step it opens, when that isn't the next one")
    spent: float | None = Field(None, description="Expected money for doing it, with what may have to follow")
    lost: float | None = Field(None, description="Expected money lost until nothing more is lost")
    expected: float | None = Field(None, description="Both together")
    low: float | None = Field(None, description="When it works at once, in the shortest time")
    high: float | None = Field(None, description="When all fails that can, and each takes longest")
    hours: float | None = Field(None, description="Expected hours until nothing more is lost")
    cheapest: bool = False


class Comparison(BaseModel):
    case_id: str
    task_id: str
    title: str = Field(description="What the step asks")
    losing: dict[str, Any] | None = Field(None, description="The loss that was counted: value and unit")
    losing_said_by: str | None = Field(
        None, description="`case`: its alerts say so now. `site`: what it expects when this happens, as the case says less so far"
    )
    worth: dict[str, Any] | None = Field(None, description="What the site says a loss is worth")
    options: list[ComparedOption]
    result: Result = Field(description="The method's own answer, or why it has none")


def hours(text: str) -> float:
    """A length of time as Dispatch writes it, such as 45m."""
    m = re.fullmatch(r"\s*(\d+)\s*([smhdw])\s*", text)
    if m is None:
        raise ValueError(f"{text!r} isn't a length of time such as 45m")
    return int(m[1]) * HOURS[m[2]]


def _way(name: str, e: dict[str, Any]) -> dict[str, Any]:
    times = {k: hours(e[f]) for k, f in (("hours", "takes"), ("hours_low", "at_least"), ("hours_high", "at_most")) if e.get(f)}
    return {"name": name, **times, "costs": e.get("costs"), "works": e.get("works"), "otherwise": e.get("otherwise")}


async def compare(case: dict[str, Any], methods: Register) -> Comparison:
    """``LookupError`` when the case waits for no decision whose options have estimates."""
    at = next((t for t in case.get("tasks") or [] if (t.get("decision") or {}).get("estimates")), None)
    if at is None:
        raise LookupError(f"case {case['id']!r} has no open step whose options have estimates")
    decision, losing = at["decision"], case.get("loss")
    estimates, worth, opens = decision["estimates"], decision["worth"], decision.get("opens") or {}
    said_by, usual = "case" if losing else None, decision.get("loses")
    if usual and (not losing or losing["unit"] != usual["unit"] or losing["value"] < usual["value"]):
        losing, said_by = usual, "site"
    ways = [_way(o, estimates[o]) for o in decision["options"] if o in estimates]
    if len(ways) < 2:
        result = _refused(methods, "Only one option has an estimate, so there is nothing to compare it with.")
    elif losing and losing["unit"] != worth["unit"]:
        result = _refused(methods, f"The case loses {losing['unit']}, and the step only says what {worth['unit']} is worth.")
    else:
        inputs = {"ways": ways, "worth": worth["value"] / hours(worth["every"]), "unit": worth["unit"], "money": worth["money"]}
        result = await methods.run(METHOD, inputs | ({"losing": losing["value"]} if losing else {}))
    found = {r["option"]: r for r in result.detail.get("options") or []}
    keys = ("spent", "lost", "expected", "low", "high", "hours")
    options = [
        ComparedOption(name=o, estimate=estimates.get(o), opens=opens.get(o, opens.get("*")),
                       cheapest=o == result.detail.get("cheapest"),
                       **{k: found.get(o, {}).get(k) for k in keys})
        for o in decision["options"]
    ]  # fmt: skip
    return Comparison(case_id=case["id"], task_id=at["id"], title=at.get("title") or at.get("step") or "", losing=losing,
                      losing_said_by=said_by, worth=worth, options=options, result=result)  # fmt: skip


def _refused(methods: Register, why: str) -> Result:
    m = methods.get(METHOD)
    return Result(method=m.name, version=m.version, standard=m.standard, refused="missing_input", says=why)
