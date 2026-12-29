"""The methods: known answers, refusals, and that a model can only call them, not replace them."""

from __future__ import annotations

import json
import math
import random
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from seer.app import create_app
from seer.bus import MemoryBus
from seer.config import Config
from seer.db import Database
from seer.methods import Example, Inputs, Method, Refusal, Register, Series
from seer.methods.register import OWN
from seer.methods.stats import chi_square, student_t, weibull
from seer.neighbors import Neighbor
from seer.providers import AnthropicProvider
from seer.recall import Connections
from seer.service import PieceAway, SeerService

from .conftest import config
from .test_tools import Scripted, text, use

START = datetime(2026, 1, 1, tzinfo=UTC)


def series(values: list[float], every: float = 1, start: datetime = START) -> dict[str, Any]:
    """Readings ``every`` so many days."""
    return {"readings": [{"at": (start + timedelta(days=i * every)).isoformat(), "value": v} for i, v in enumerate(values)]}


async def run(name: str, **inputs: Any) -> Any:
    return await Register(more=[]).run(name, inputs)


def close(got: Any, want: Any) -> None:
    if isinstance(want, dict):
        for k, v in want.items():
            close(got[k], v)
    else:
        assert got == (pytest.approx(want, rel=1e-3) if isinstance(want, float | int) else want)


@pytest.mark.parametrize("m", OWN, ids=lambda m: m.name)
async def test_each_method_gives_its_worked_example(m: Method) -> None:
    assert m.examples
    for x in m.examples:
        got = (await run(m.name, **x.inputs)).model_dump()
        assert got["refused"] is None, got["says"]
        close(got, x.gives)
        assert got["basis"] and got["standard"] and got["says"]
        assert await run(m.name, **x.inputs) == await run(m.name, **x.inputs)


def test_the_statistics_match_the_printed_tables() -> None:
    assert [round(student_t(n), 3) for n in (1, 2, 5, 10, 30)] == [6.314, 2.92, 2.015, 1.812, 1.697]
    assert round(student_t(7, 0.95), 3) == 2.365
    assert [round(chi_square(n, 0.95), 2) for n in (1, 4, 10)] == [5.99, 15.51, 31.41]
    assert round(chi_square(5, 0.05), 3) == 3.940
    shape, life = weibull([37.2608, 61.4871, 83.2555, 107.5068, 142.9361])  # on the median-rank line of shape 2 and life 100
    assert shape == pytest.approx(2, rel=1e-3) and life == pytest.approx(100, rel=1e-3)


# -- decline
def falling(n: int = 24, b: float = 0.0, d: float = 0.5, noise: float = 0.03, seed: int = 1) -> list[float]:
    rng = random.Random(seed)
    ts = [i * 30 / 365.25 for i in range(n)]
    clean = [500 * (math.exp(-d * t) if b == 0 else (1 + b * d * t) ** (-1 / b)) for t in ts]
    return [q * math.exp(rng.gauss(0, noise)) for q in clean]


async def test_a_hyperbolic_decline_is_found_and_its_volume_adds_up() -> None:
    r = await run("decline", rate=series(falling(60, b=0.5, d=1.2, noise=0), 30), lowest_rate=10)
    assert r.detail["model"] == "hyperbolic" and r.detail["b"] == 0.5
    assert r.detail["initial_decline_per_year"] == pytest.approx(1.2, rel=1e-3)
    low = r.detail["lowest_rate"]
    t0, t1 = 59 * 30 / 365.25, (500 / 10) ** 0.5 / 0.6 - 1 / 0.6
    q = [500 * (1 + 0.6 * (t0 + (t1 - t0) * (i + 0.5) / 5000)) ** -2 for i in range(5000)]
    assert low["volume_until_then"] == pytest.approx(sum(q) / 5000 * (t1 - t0) * 365.25, rel=1e-3)
    assert low["reached"] == (START + timedelta(days=t1 * 365.25)).date().isoformat()


async def test_a_rate_under_its_decline_is_flagged_and_one_in_the_scatter_is_not() -> None:
    rates = falling(seed=2)
    fine = await run("decline", rate=series(rates, 30), unit="bbl/d")
    assert fine.flag is None and fine.low < fine.value < fine.high and "within its scatter" in fine.says
    low = await run("decline", rate=series([*rates[:-1], rates[-1] * 0.82], 30), unit="bbl/d")
    assert low.flag == "below_decline" and low.value < low.low and "% below" in low.says


async def test_a_step_starts_the_decline_again() -> None:
    rates = falling()
    fixed = [*rates[:12], *(q * 1.6 for q in rates[12:])]
    r = await run("decline", rate=series(fixed, 30))
    assert r.detail["steps"] == ["2026-12-27"] and r.detail["since"] == "2026-12-27" and r.detail["readings_fitted"] == 12
    assert (await run("decline", rate=series(fixed[:13], 30))).flag == "step_up"
    soon = await run("decline", rate=series(fixed[:15], 30))
    assert soon.refused == "too_little_data" and "3 readings since the rate stepped" in soon.says and soon.value is None


async def test_a_long_gap_between_tests_is_not_a_step() -> None:
    rates = series(falling(36, noise=0.01), 30)["readings"]
    r = await run("decline", rate={"readings": [*rates[:12], *rates[24:]]})
    assert r.detail["steps"] == []


async def test_a_forecast_range_holds_nine_in_ten() -> None:
    held, at = 0, (START + timedelta(days=30 * 30)).isoformat()
    for seed in range(300):
        rates = falling(31, noise=0.05, seed=seed)
        f = (await run("decline", rate=series(rates[:24], 30), forecast_at=at)).detail.get("forecast")
        held += bool(f and f["low"] <= rates[30] <= f["high"])
    assert 0.8 <= held / 300 <= 0.97


async def test_decline_refuses_what_it_cannot_say() -> None:
    assert (await run("decline", rate=series([5, 4, 0, 0, 0]))).refused == "too_little_data"
    rising = await run("decline", rate=series([100, 104, 109, 113, 118], 30))
    assert rising.refused == "not_applicable" and "level or rising" in rising.says
    with pytest.raises(ValueError, match="after the last reading"):
        await run("decline", rate=series(falling(), 30), forecast_at="2026-02-01")


# -- against a curve
async def test_a_worn_pump_runs_below_its_curve() -> None:
    rng = random.Random(3)
    flow = [rng.uniform(300, 700) if i % 5 else 0.0 for i in range(200)]
    curve = [[0, 300], [400, 260], [600, 220], [800, 160]]

    def head(q: float) -> float:
        return next(y0 + (y1 - y0) * (q - x0) / (x1 - x0) for (x0, y0), (x1, y1) in pairwise(curve) if q <= x1)

    across = [head(q) * (1 - 0.04 * i / 100) * 0.85 / 2.31 for i, q in enumerate(flow)]
    r = await run("against_curve", x=series(flow, 1 / 24), y=series([p + 40 for p in across], 1 / 24),
                  less=series([40.0] * 200, 1 / 24),
                  scale=2.31 / 0.85, curve=curve, lowest_x=50, best_x=600, unit="ft", tolerance_pct=3)  # fmt: skip
    assert r.flag == "below_curve" and r.detail["off_curve_pct"] == pytest.approx(-4, abs=0.3)
    assert r.detail["readings_compared"] == 160 and r.detail["later_half_pct"] < r.detail["earlier_half_pct"]
    assert "best point" in r.says and r.expected > r.value


async def test_readings_are_paired_only_when_close_in_time_and_on_the_curve() -> None:
    curve = [[0, 300], [600, 220]]
    late = START + timedelta(hours=3)
    apart = await run("against_curve", x=series([500.0] * 30, 1, late), y=series([230.0] * 30, 1), curve=curve)
    assert apart.refused == "too_little_data" and "Only 0 readings" in apart.says
    near = await run("against_curve", x=series([500.0] * 30, 1, late), y=series([230.0] * 30, 1), curve=curve, pair_within=200)
    assert near.refused is None
    off = await run("against_curve", x=series([900.0] * 30), y=series([230.0] * 30), curve=curve)
    assert off.refused and "30 were past the ends of the curve" in off.says


# -- remaining life
async def test_remaining_life_gives_a_date_with_its_range_and_judges_the_next_stop() -> None:
    rng = random.Random(5)
    wear = [2 + 0.02 * i + rng.gauss(0, 0.05) for i in range(60)]
    soon = await run("remaining_life", condition=series(wear), limit=4.5, side="high", unit="mm/s", needed_until="2027-01-01")
    assert soon.value == pytest.approx(66, abs=6) and soon.low < soon.value < soon.high and soon.flag == "too_short"
    fine = await run("remaining_life", condition=series(wear), limit=4.5, side="high", needed_until="2026-03-20")
    assert fine.flag is None and "should last" in fine.says
    past = await run("remaining_life", condition=series(wear), limit=3, side="high")
    assert past.flag == "past_limit" and past.value == 0


async def test_scatter_is_not_a_trend() -> None:
    rng = random.Random(8)
    flat = await run("remaining_life", condition=series([2 + rng.gauss(0, 0.1) for _ in range(40)]), limit=4, side="high")
    assert flat.refused is None and flat.value is None and "No end of life" in flat.says
    better = await run("remaining_life", condition=series([3 - 0.01 * i for i in range(40)]), limit=4, side="high")
    assert better.value is None and "away from the limit" in better.says


async def test_many_readings_a_day_do_not_make_it_surer() -> None:
    rng = random.Random(2)
    by_day = [2 + 0.02 * i + rng.gauss(0, 0.1) for i in range(30)]
    once = await run("remaining_life", condition=series(by_day), limit=4, side="high")
    often = await run("remaining_life", condition=series([v for v in by_day for _ in range(24)], 1 / 24), limit=4, side="high")
    assert often.detail["points"] == 30
    assert often.high - often.low == pytest.approx(once.high - once.low, rel=0.01)


# -- failure history
def dates(*days: float) -> list[str]:
    return [(START + timedelta(days=d)).isoformat() for d in days]


async def test_failures_that_come_faster_are_told_from_wear() -> None:
    span = {"since": START.isoformat(), "until": dates(1000)[0]}
    faster = await run("failure_history", failures={"a": dates(500, 700, 800, 870, 920, 950, 975, 990)}, **span)
    assert faster.flag == "more_often" and faster.detail["trend"]["low"] > 1 and "pattern" not in faster.detail
    rng = random.Random(4)
    worn: dict[str, list[str]] = {}
    for unit in "abcdef":
        t, at = 0.0, []
        while (t := t + rng.weibullvariate(100, 5)) < 1000:
            at.append(t)
        worn[unit] = dates(*at)
    wear = await run("failure_history", failures=worn, **span)
    assert wear.flag == "wears_out" and wear.detail["pattern"]["characteristic_life_days"] == pytest.approx(100, rel=0.05)


async def test_three_failures_prove_no_pattern() -> None:
    r = await run("failure_history", failures={"a": dates(100, 130, 290, 400), "b": []}, since=dates(0)[0], until=dates(500)[0])
    assert r.flag is None and r.value == 250 and "can't be told from chance" in r.says
    few = await run("failure_history", failures={"a": dates(100, 200)}, since=dates(0)[0], until=dates(500)[0])
    assert few.refused == "too_little_data"
    with pytest.raises(ValueError, match="after since"):
        await run("failure_history", failures={"a": dates(100, 200, 600)}, since=dates(0)[0], until=dates(500)[0])


# -- readings from Sigint
def sigint(asked: list[httpx.Request], note: str | None = None) -> httpx.MockTransport:
    def reply(req: httpx.Request) -> httpx.Response:
        asked.append(req)
        if req.url.params["since"] == "90D":
            return httpx.Response(422, json={"detail": "since must be from an hour to 31 days"})
        rows = [{"tag": t, "before": {"at": "2025-12-30T00:00:00+00:00", "value": 230.0} if t == "same" else None,
                 "drawn": [] if t in ("gone", "same") else [
            [(START + timedelta(hours=i)).isoformat(), 0, 9e9, 500.0 if t == "flow" else 230.0] for i in range(48)]}
            for t in req.url.params.get_list("tag")]  # fmt: skip
        return httpx.Response(200, json={"note": note, "tags": rows})

    return httpx.MockTransport(reply)


def linked(asked: list[httpx.Request], note: str | None = None, **more: Any) -> tuple[Config, SeerService]:
    cfg = config(sigint={"url": "http://sigint"}, **more)
    return cfg, SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), links=Connections(cfg, sigint(asked, note)))


PUMP = {"x": {"tag": "flow"}, "y": {"tag": "head"}, "curve": [[0, 300], [400, 260], [600, 220]]}


async def test_tags_are_read_from_sigint_together() -> None:
    asked: list[httpx.Request] = []
    _, svc = linked(asked)
    r = await svc.run_method("against_curve", PUMP)
    assert len(asked) == 1 and asked[0].url.params.get_list("tag") == ["flow", "head"]
    assert r.expected == 240 and r.value == 230  # what each last said, not the highest in between
    assert r.used["x"] == {"from": "sigint:flow", "readings": 48, "first": START.isoformat(), "last": "2026-01-02T23:00:00+00:00"}
    same = await svc.run_method("against_curve", {"x": {"readings": [{"at": "2025-12-30T00:00:00Z", "value": 500}]},
                                                  "y": {"tag": "same"}, "curve": PUMP["curve"]})  # fmt: skip
    assert same.used["y"]["last"] == "2025-12-30T00:00:00+00:00", "it changed nothing since, and that is said"
    gone = await svc.run_method("against_curve", PUMP | {"y": {"tag": "gone"}})
    assert gone.refused == "missing_input" and "no readings of gone" in gone.says


async def test_a_sigint_that_takes_too_long_is_said_to(svc: SeerService) -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("")

    cfg = svc.cfg.model_copy(update={"sigint": type(svc.cfg.sigint)(url="http://sigint")})
    away = SeerService(cfg, svc.db, svc.bus, links=Connections(cfg, httpx.MockTransport(slow)))
    with pytest.raises(PieceAway, match="Sigint didn't answer: ReadTimeout"):
        await away.history(["a.b"], "1D")


async def test_without_sigint_a_tag_is_refused(svc: SeerService) -> None:
    r = await svc.run_method("against_curve", PUMP)
    assert r.refused == "missing_input" and "sigint.url" in r.says and r.used["x"] == {"from": "sigint:flow"}


def test_the_api_lists_and_runs_them() -> None:
    cfg, svc = linked([])
    with TestClient(create_app(cfg, svc)) as c:
        names = [m["name"] for m in c.get("/methods").json()]
        assert names == sorted(m.name for m in OWN) and "decline" in names
        one = c.get("/methods/decline").json()
        assert one["inputs"]["properties"]["rate"] and one["examples"] and "Arps" in one["standard"]
        assert c.post("/methods/against_curve", json={"inputs": PUMP}).json()["value"] == 230
        assert c.post("/methods/nope", json={"inputs": {}}).status_code == 404 == c.get("/methods/nope").status_code
        assert c.post("/methods/decline", json={"inputs": {"rate": {}}}).status_code == 422
        bad = c.post("/methods/against_curve", json={"inputs": PUMP | {"x": {"tag": "flow", "since": "90D"}}})
        assert bad.status_code == 422 and "31 days" in bad.json()["detail"]
    cfg, svc = linked([], note="the historian can't be read")
    with TestClient(create_app(cfg, svc)) as c:
        assert c.post("/methods/against_curve", json={"inputs": PUMP}).status_code == 502


async def test_mcp_runs_them() -> None:
    from fastmcp import Client

    from seer.mcp_server import build_server

    _, svc = linked([])
    async with Client(build_server(svc)) as c:
        got = (await c.call_tool("run_method", {"name": "against_curve", "inputs": PUMP})).structured_content
        assert got and got["value"] == 230
        assert "remaining_life" in str((await c.call_tool("list_methods", {})).data)


# -- the model
async def test_a_model_calls_a_method_and_the_answer_keeps_the_result() -> None:
    script = Scripted([use("method__against_curve", PUMP, 1), use("method__decline", {"rate": series([5, 4])}, 2),
                       use("method__decline", {"rates": 1}, 3)], [text("4 % below its curve, by against_curve.")])  # fmt: skip
    _, svc = linked([])
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=script)))
    ans = await svc.ask("Is the pump worn?")
    first = script.calls[0]
    assert [t["name"] for t in first["tools"]] == [f"method__{m.name}" for m in svc.methods.all()]
    assert "method__<name>" in first["system"] and "<piece>__<tool>" not in first["system"]
    ran, refused, wrong = ans.steps
    assert ran["ok"] and ran["result"]["value"] == 230 and ran["result"]["used"]["y"]["from"] == "sigint:head"
    assert not refused["ok"] and refused["note"].startswith("refused") and refused["result"]["refused"] == "too_little_data"
    assert not wrong["ok"] and "result" not in wrong
    told = script.calls[1]["messages"][2]["content"]
    assert json.loads(told[0]["content"])["value"] == 230 and told[1]["is_error"] and "rates" in told[2]["content"]


def test_no_neighbor_can_pose_as_a_method() -> None:
    with pytest.raises(ValueError):
        Neighbor(name="method", url="http://x")
    assert Neighbor(name="methods", url="http://x").name == "methods"


# -- methods of other packages
class Two(Inputs):
    a: Series


async def test_another_package_can_bring_one_and_a_broken_one_is_left_out(monkeypatch: pytest.MonkeyPatch) -> None:
    from seer.methods import register

    def refuse(x: Two) -> dict[str, Any]:
        raise Refusal("missing_input", "No curve.")

    mine = Method("choke", "A choke", Two, refuse, "Practice", "Always", "A curve", (Example("", {}, {}),))
    entry = SimpleNamespace(name="choke", value="pack:choke", load=lambda: mine, dist=SimpleNamespace(name="oil-gas"))
    broken = SimpleNamespace(name="bad", value="pack:bad", load=lambda: 1 / 0)
    odd = SimpleNamespace(name="odd", value="pack:odd", load=lambda: "not a method")
    monkeypatch.setattr(register, "entry_points", lambda group: [entry, broken, odd] if group == "seer.methods" else [])
    reg = Register()
    assert "choke" in [m.name for m in reg.all()] and len(reg.all()) == len(OWN) + 1
    r = await reg.run("choke", {"a": series([1.0])})
    assert r.refused == "missing_input" and r.says == "No curve." and r.used["a"]["readings"] == 1
