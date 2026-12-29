"""The options on a case, compared by what each costs (areed145/relay#635)."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.options import hours
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config
from .test_methods import run

START, SEND, RENT, WAIT = "Start it from here", "Send a mechanic", "Rent a unit", "Wait for Monday"
WAYS: list[dict[str, Any]] = [
    {"name": START, "hours": 0.75, "hours_high": 2, "costs": 0, "works": 0.6, "otherwise": SEND},
    {"name": SEND, "hours": 4, "hours_low": 3, "hours_high": 8, "costs": 900, "works": 0.9, "otherwise": RENT},
    {"name": RENT, "hours": 36, "hours_low": 24, "hours_high": 60, "costs": 14000, "works": 1},
    {"name": WAIT, "hours": 60, "costs": 0, "works": 1},
]


# -- the method
async def compared(ways: list[dict[str, Any]] = WAYS, **more: Any) -> Any:
    return await run("compare_options", ways=ways, **{"worth": 2.5, "unit": "bbl/d", "money": "$"} | more)


async def test_what_may_follow_counts_by_its_chance() -> None:
    r = await compared(losing=400)  # $1000 an hour
    rent = 14000 + 1000 * (24 + 4 * 36 + 60) / 6
    send = 900 + 1000 * 4.5 + 0.1 * rent
    assert r.value == pytest.approx(1000 * 5.75 / 6 + 0.4 * send, rel=1e-4) and r.detail["cheapest"] == START  # 0.75 to 2 h
    assert (r.low, r.high) == (750, pytest.approx(2000 + 900 + 8000 + 14000 + 60000))
    assert r.says.startswith("Start it from here costs least: about $5,")


async def test_it_says_at_which_loss_another_option_is_cheaper() -> None:
    r = await compared(losing=400)
    turn = r.detail["holds_from"]
    assert r.detail["holds_to"] is None and f"That holds above a loss of {turn:.2g}" in r.says
    assert (await compared(losing=turn * 0.7)).detail["cheapest"] == WAIT
    assert (await compared(losing=turn * 1.4)).detail["cheapest"] == START
    near = await compared(losing=turn)
    assert near.flag == "close" and "too close to call on cost" in near.says


async def test_each_range_has_the_option_that_is_cheapest_there() -> None:
    ways = [{"name": f"w{n}", "hours": 40 / n, "costs": 100 * n * n, "works": 1} for n in range(1, 8)]
    ranges = (await compared(ways)).detail["cheapest_by_loss"]
    assert ranges[0]["from"] == 0 and ranges[-1]["to"] is None
    assert all(a["to"] == b["from"] for a, b in zip(ranges, ranges[1:], strict=False))
    for x in ranges:
        inside = (x["from"] + (x["to"] or x["from"] * 2 + 2)) / 2
        assert (await compared(ways, losing=inside)).detail["cheapest"] == x["option"]


async def test_without_the_loss_there_is_no_total() -> None:
    r = await compared()
    assert (r.value, r.flag) == (None, "loss_unknown") and "Wait for Monday below" in r.says
    assert "expected" not in r.detail["options"][0]
    never = await compared([WAYS[2], {"name": "Lift", "hours": 1, "costs": 10, "works": 1}])
    assert never.says.endswith("Lift at any loss.")


@pytest.mark.parametrize(
    ("ways", "why"),
    [
        ([WAYS[0], WAYS[2]], "isn't one of the options"),
        ([WAYS[2], WAYS[2]], "same name"),
        ([WAYS[2], {"name": "x", "hours": 1, "costs": 0, "works": 0.5}], "say what follows"),
        ([WAYS[2], {"name": "x", "hours": 1, "works": 1}], "costs"),
        ([WAYS[2], {"name": "x", "hours": 1, "costs": 0}], "works"),
        ([WAYS[2], {"name": "x", "hours": 3, "hours_high": 1, "costs": 0, "works": 1}], "fewest to the most"),
        ([WAYS[2], *({"name": a, "hours": 1, "costs": 0, "works": 0.5, "otherwise": b} for a, b in ("xy", "yx"))], "circle"),
    ],
)
async def test_what_isnt_said_is_never_made_up(ways: list[dict[str, Any]], why: str) -> None:
    with pytest.raises(ValueError, match=why):
        await compared(ways)


# -- on a case
DECIDES: dict[str, Any] = {
    "options": [START, SEND, "Something else"],
    "worth": {"unit": "bbl/d", "value": 60, "money": "$", "every": "1d"},
    "estimates": {
        START: {"takes": "45m", "at_most": "2h", "costs": 0, "works": 0.6, "otherwise": SEND, "risk": "It trips"},
        SEND: {"takes": "4h", "costs": 900, "works": 1, "needs": [], "risk": ""},
    },
    "opens": {START: "start"},
}


def seer(case: dict[str, Any] | None) -> SeerService:
    cfg = config(dispatch={"url": "http://dispatch"})
    answers = httpx.MockTransport(lambda _: httpx.Response(200, json=case) if case else httpx.Response(404))
    return SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), links=Connections(cfg, answers))


def a_case(**more: Any) -> dict[str, Any]:
    tasks = [{"id": "task_1", "decision": None}, {"id": "task_2", "title": "What do we do?", "decision": DECIDES}]
    return {"id": "case_1", "tasks": tasks, "loss": {"value": 400, "unit": "bbl/d"}} | more


async def test_a_case_gives_its_loss_and_its_steps_estimates() -> None:
    c = await seer(a_case()).options_for("case_1")
    assert (c.task_id, c.title, c.losing) == ("task_2", "What do we do?", {"value": 400, "unit": "bbl/d"})
    start, send, other = c.options
    assert send.expected == 4900 and (send.spent, send.lost) == (900, 4000)  # $1000 an hour
    assert start.cheapest and not send.cheapest and start.opens == "start" and start.estimate == DECIDES["estimates"][START]
    assert start.expected == pytest.approx(1000 * 5.75 / 6 + 0.4 * 4900, rel=1e-4)
    assert (other.estimate, other.expected, other.cheapest) == (None, None, False)


@pytest.mark.parametrize(
    ("more", "why"),
    [
        ({"loss": {"value": 3, "unit": "wells"}}, "only says what bbl/d is worth"),
        ({"tasks": [{"id": "t", "decision": DECIDES | {"estimates": {SEND: DECIDES["estimates"][SEND]}}}]}, "nothing to compare"),
    ],
)
async def test_what_cant_be_compared_says_why(more: dict[str, Any], why: str) -> None:
    c = await seer(a_case(**more)).options_for("case_1")
    assert c.result.refused == "missing_input" and why in c.result.says
    assert all(o.expected is None for o in c.options) and c.options[1].estimate


async def test_what_the_site_expects_counts_until_the_case_says_as_much() -> None:
    decides = DECIDES | {"loses": {"value": 400, "unit": "bbl/d"}}
    tasks = [{"id": "t", "decision": decides}]
    for loss, used, by in ((None, 400, "site"), (80, 400, "site"), (400, 400, "case"), (500, 500, "case")):
        said = {"value": loss, "unit": "bbl/d"} if loss else None
        c = await seer(a_case(tasks=tasks, loss=said)).options_for("case_1")
        assert c.losing and (c.losing["value"], c.losing_said_by) == (used, by) and c.result.value


async def test_a_loss_in_another_unit_leaves_what_the_site_expects() -> None:
    decides = DECIDES | {"loses": {"value": 400, "unit": "bbl/d"}, "opens": {START: "start", "*": "send"}}
    tasks = [{"id": "t", "decision": decides}]
    c = await seer(a_case(tasks=tasks, loss={"value": 3, "unit": "wells"})).options_for("case_1")
    assert (c.losing_said_by, c.losing) == ("site", {"value": 400, "unit": "bbl/d"}) and c.result.value
    assert [o.opens for o in c.options] == ["start", "send", "send"]


async def test_sums_that_differ_by_rounding_are_the_same() -> None:
    """Three times 0.1 h, and 0.3 h: the second is less by rounding only, so no loss makes its price worth it."""
    ways = [{"name": "A", "hours": 0.1 + 0.2, "costs": 0, "works": 1}, {"name": "B", "hours": 0.3, "costs": 100, "works": 1}]
    r = await run("compare_options", ways=ways, worth=2.5, unit="bbl/d", money="$", losing=400)
    assert [x["option"] for x in r.detail["cheapest_by_loss"]] == ["A"]


async def test_a_case_that_says_no_loss_has_no_total() -> None:
    c = await seer(a_case(loss=None)).options_for("case_1")
    assert c.result.flag == "loss_unknown" and c.options[1].hours == 4 and c.options[1].expected is None


GAS = {"alarm": "gas", "title": "Gas at the station", "why": "Starting a unit can set it off", "case_id": "case_2"}
WAIT_ = {"takes": "2d", "costs": 0, "works": 1}


def a_step(unsafe: dict[str, Any], **more: Any) -> list[dict[str, Any]]:
    estimates = DECIDES["estimates"] | {WAIT: WAIT_} | more
    return [{"id": "t", "decision": DECIDES | {"options": [*DECIDES["options"], WAIT], "estimates": estimates}, "unsafe": unsafe}]


async def test_what_isnt_safe_now_has_no_price_and_is_never_the_cheapest() -> None:
    c = await seer(a_case(tasks=a_step({}))).options_for("case_1")
    assert next(o for o in c.options if o.cheapest).name == START
    c = await seer(a_case(tasks=a_step({START: [GAS]}))).options_for("case_1")
    start = c.options[0]
    assert (start.expected, start.spent, start.low, start.cheapest, start.unsafe) == (None, None, None, False, [GAS])
    assert next(o for o in c.options if o.cheapest).name == SEND
    assert c.result.says.startswith(f"Not {START} now: Gas at the station. Starting a unit can set it off. {SEND} costs least")


async def test_what_falls_back_on_something_unsafe_has_no_price_either() -> None:
    c = await seer(a_case(tasks=a_step({SEND: [GAS]}))).options_for("case_1")
    start, send, _, wait = c.options
    assert (start.expected, start.falls_back_on, start.unsafe) == (None, SEND, []) and send.expected is None
    assert c.result.refused and c.result.says.endswith(f"Only {WAIT} can be priced, so there is nothing to compare it with.")
    assert wait.expected is None and not any(o.cheapest for o in c.options)


async def test_when_nothing_is_safe_it_says_so() -> None:
    c = await seer(a_case(tasks=a_step({o: [GAS] for o in (START, SEND, WAIT)}))).options_for("case_1")
    assert c.result.says.endswith("No option can be priced while that stands.") and not any(o.cheapest for o in c.options)


async def test_the_risk_of_the_cheapest_is_said_with_it() -> None:
    risky = DECIDES["estimates"][START] | {"risk": "It can break the unit"}
    c = await seer(a_case(tasks=a_step({}, **{START: risky}))).options_for("case_1")
    assert c.result.says.startswith(f"{START} costs least") and c.result.says.endswith("But mind: It can break the unit.")


def test_the_route() -> None:
    def get(case: dict[str, Any] | None) -> httpx.Response:
        svc = seer(case)
        return TestClient(create_app(svc.cfg, svc)).get("/cases/case_1/options")

    assert get(a_case()).json()["result"]["method"] == "compare_options"
    assert get(None).status_code == 404
    nothing = get(a_case(tasks=[{"id": "t", "decision": {"options": [START]}}]))
    assert nothing.status_code == 404 and "no open step whose options have estimates" in nothing.json()["detail"]


def test_lengths_of_time_are_dispatchs() -> None:
    assert [hours(x) for x in ("90s", "45m", "2h", "1d", "1w")] == [0.025, 0.75, 2, 24, 168]
    with pytest.raises(ValueError, match="isn't a length of time"):
        hours("soon")
