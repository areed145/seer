"""The methods that compare and those that keep things going, on data whose truth is known."""

from __future__ import annotations

import math
import random
from datetime import timedelta
from typing import Any

import httpx
import pytest

from .test_methods import START, linked, run, series


def noisy(n: int, at: float = 0.0, by: float = 1.0, seed: int = 1, alike: float = 0.0) -> list[float]:
    """Around ``at``, each one ``alike`` the one before it."""
    rng, out, x = random.Random(seed), [], 0.0
    for _ in range(n):
        x = alike * x + math.sqrt(1 - alike**2) * rng.gauss(0, by)
        out.append(at + x)
    return out


def day(n: float) -> str:
    return (START + timedelta(days=n)).isoformat()


# -- against a baseline
async def filter_drop(worse: float, seed: int = 1, hot: float = 0.0, **more: Any) -> Any:
    """Sixty days of a pressure drop, four times a day. It follows the flow, and is ``worse`` in the last ten."""
    rng = random.Random(seed)
    flow = [rng.uniform(100, 200) + (hot if i >= 200 else 0) for i in range(240)]
    drop = [1 + 0.03 * f + rng.gauss(0, 0.1) + (worse if i >= 200 else 0) for i, f in enumerate(flow)]
    given = {"y": series(drop, 0.25), "drivers": {"flow": series(flow, 0.25)}, "clean_from": day(0), "clean_until": day(30)}
    return await run("against_baseline", **given | more)


async def test_a_dirty_filter_is_told_from_more_flow() -> None:
    r = await filter_drop(1.0)
    assert r.flag == "above_baseline" and r.detail["off_baseline"] == pytest.approx(1.0, abs=0.1)
    assert r.detail["effect"]["flow"] == pytest.approx(0.03, rel=0.05) and "same flow" in r.says
    assert (await filter_drop(0.0, hot=5)).flag is None, "more flow alone is no fault"
    r = await filter_drop(1.0, tolerance=2)
    assert r.flag is None and "too little to matter" in r.says


async def test_a_clean_one_is_seldom_flagged() -> None:
    flagged = len([s for s in range(60) if (await filter_drop(0.0, seed=s)).flag])
    assert flagged <= 14, "one in ten or so is chance"


async def test_a_baseline_isnt_stretched_to_what_it_never_saw() -> None:
    r = await filter_drop(1.0, hot=300)
    assert r.refused == "too_little_data" and "never saw while clean" in r.says and r.value is None


async def test_what_a_baseline_cant_be_made_from_is_refused() -> None:
    flow = noisy(120, 100, 10)
    given: dict[str, Any] = {"y": series(flow, 0.5), "clean_from": day(0), "clean_until": day(30)}
    same = {"flow": series(flow, 0.5), "speed": series([f * 2 + 1 for f in flow], 0.5)}
    r = await run("against_baseline", **given, drivers=same)
    assert r.refused == "not_applicable" and "moved together" in r.says
    assert (await run("against_baseline", **given | {"clean_until": day(2)})).refused == "too_little_data"
    assert (await run("against_baseline", **given | {"clean_until": day(300)})).refused == "too_little_data"
    still = await run("against_baseline", **given, drivers={"valve": series([5.0] * 120, 0.5)})
    assert still.refused is None and still.detail["stood_still"] == ["valve"]


# -- before and after
async def test_a_change_is_found_and_chance_isnt() -> None:
    lower = series(noisy(30, 20) + noisy(30, 17, seed=2))
    r = await run("before_and_after", y=lower, changed=day(30), better="lower", unit="kWh")
    assert r.flag == "better" and r.detail["change_low"] < -3 < r.detail["change_high"]
    assert (await run("before_and_after", y=lower, changed=day(30), better="higher")).flag == "worse"
    assert (await run("before_and_after", y=lower, changed=day(30))).flag == "lower"
    assert (await run("before_and_after", y=lower, changed=day(30), tolerance=5)).flag is None
    assert (await run("before_and_after", y=lower, changed=day(57))).refused == "too_little_data"
    settling = series([10.0] * 10 + [99.0] * 2 + [10.0] * 10)
    assert (await run("before_and_after", y=settling, changed=day(10), settle_hours=48)).flag is None


async def test_days_that_follow_each_other_dont_make_it_surer() -> None:
    """Weather lasts for days. Taken as independent, such days would show a change about half the time."""
    wrong = 0
    for s in range(100):
        r = await run("before_and_after", y=series(noisy(60, 50, 5, seed=s, alike=0.7)), changed=day(30))
        wrong += r.flag is not None
    assert wrong <= 25


# -- against others
async def test_the_odd_one_out_is_named() -> None:
    things = {f"ent_{i}": series(noisy(20, 50 + i, 0.5, seed=i)) for i in range(6)}
    assert (await run("against_peers", things=things)).flag is None
    r = await run("against_peers", things=things | {"ent_BAD": series(noisy(20, 90)), "ent_NEW": series([50.0] * 2)})
    assert r.detail["out_of_line"] == ["ent_BAD"] and "ent_BAD at" in r.says
    assert (await run("against_peers", things=dict(list(things.items())[:3]) | {"x": series([1.0])})).refused == "too_little_data"
    same = {k: series([5.0] * 9) for k in "abcde"}
    assert (await run("against_peers", things=same)).flag is None
    assert (await run("against_peers", things=same | {"f": series([7.0] * 9)})).detail["out_of_line"] == ["f"]


async def test_peers_are_compared_over_the_same_time() -> None:
    """All of them warmed up. The one with only late readings isn't the odd one."""
    warm = [float(i) for i in range(30)]
    late = {"readings": series(warm)["readings"][12:]}
    r = await run("against_peers", things={**{k: series([w + n for w in warm]) for n, k in enumerate("abcde")}, "f": late})
    assert r.flag is None and r.detail["left_out"] == []


# -- two instruments
async def test_two_that_agree_disagree_and_drift() -> None:
    truth = noisy(60, 100, 20, seed=3)
    a = [t + e for t, e in zip(truth, noisy(60, 0, 0.3, seed=4), strict=True)]
    r = await run("agreement", a=series(a), b=series(truth), tolerance=1)
    assert r.flag is None and "They agree" in r.says
    assert (await run("agreement", a=series([x + 3 for x in a]), b=series(truth), tolerance=1)).flag == "disagree"
    r = await run("agreement", a=series([x + 0.1 * i for i, x in enumerate(a)]), b=series(truth), tolerance=1)
    assert r.flag == "drifting_apart" and r.detail["per_day"] == pytest.approx(0.1, rel=0.1)
    apart = series(truth, start=START + timedelta(hours=6))
    assert (await run("agreement", a=series(a), b=apart, tolerance=1)).refused == "too_little_data"


# -- when to replace
async def test_the_best_time_to_replace_costs_least() -> None:
    given: dict[str, Any] = {"shape": 3, "life_days": 500, "planned_cost": 200, "failure_cost": 2000}
    r = await run("replace_when", **given, now_days=400)
    assert r.flag == "too_seldom" and r.value is not None

    def cost(t: float) -> float:
        n = 20_000
        alive = [math.exp(-((t * (i + 0.5) / n / 500) ** 3)) for i in range(n)]
        end = math.exp(-((t / 500) ** 3))
        return (200 * end + 2000 * (1 - end)) / (sum(alive) * t / n)

    assert cost(r.value) < min(cost(r.value * 0.9), cost(r.value * 1.1))
    assert r.detail["cost_per_year"] == pytest.approx(cost(r.value) * 365.25, rel=1e-3)
    assert r.detail["cost_per_year_now"] == pytest.approx(cost(400) * 365.25, rel=1e-3)
    assert (await run("replace_when", **given, now_days=20)).flag == "too_often"
    assert (await run("replace_when", **given, now_days=r.value)).flag is None


async def test_a_schedule_isnt_offered_when_it_doesnt_help() -> None:
    given: dict[str, Any] = {"life_days": 500, "planned_cost": 200, "failure_cost": 2000}
    for shape in ({"shape": 0.8}, {"shape": 1}, {"shape": 1.5, "shape_low": 0.9}):
        r = await run("replace_when", **given, **shape)
        assert r.refused == "not_applicable" and r.value is None
    r = await run("replace_when", shape=2, **given | {"failure_cost": 200})
    assert r.flag == "run_to_failure" and r.value is None


# -- spares
async def test_spares_cover_the_time_a_new_one_takes() -> None:
    given: dict[str, Any] = {"failures": 4, "over_days": 400, "lead_days": 100}
    r = await run("spares", **given, on_hand=3)
    assert r.flag == "may_be_too_few" and r.value == 3 < r.high
    assert (await run("spares", **given, on_hand=9)).flag is None
    none = await run("spares", failures=0, over_days=1000, lead_days=30, on_hand=0)
    assert none.value == 0 and none.detail["at_most"] == pytest.approx(3 * 0.03, rel=0.01), "the rule of three"
    assert (await run("spares", failures=4000, over_days=400, lead_days=100, on_hand=3)).refused == "not_applicable"


async def test_several_tags_under_one_name_are_read_together() -> None:
    asked: list[httpx.Request] = []
    _, svc = linked(asked)
    things = {"a": {"tag": "flow"}, "b": {"tag": "head"}, "c": {"tag": "flow"}, "d": {"tag": "head"}}
    r = await svc.methods.run("against_peers", {"things": things})
    assert set(r.used) == {"things.a", "things.b", "things.c", "things.d"} and len(asked) == 1
