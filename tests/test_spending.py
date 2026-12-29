"""The monthly limit, against a stand-in for Anthropic's API that charges as much as it can. The SDK is the real one, and nothing
is paid."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from anthropic import AsyncAnthropic
from fastapi.testclient import TestClient

from seer import providers, spending
from seer.app import create_app
from seer.bus import MemoryBus
from seer.config import Price, SpendingConfig
from seer.console import attention
from seer.db import Database
from seer.neighbors import Toolbox
from seer.providers import AnthropicProvider, CannotFill, SpendingLimit
from seer.service import SeerService
from seer.spending import Spending, Tokens

from .conftest import config

SONNET = {"type": "anthropic", "model": "claude-sonnet-5-6", "effort": "medium", "max_tokens": 16000}
FORM = {"type": "object", "additionalProperties": False, "required": ["ok"], "properties": {"ok": {"type": "string"}}}
IN, OUT, WRITE = 2, 10, 2.5  # what Sonnet costs, in millionths of a dollar a token


class Api:
    """The Messages API as Claude Sonnet 5.6 answers it. It keeps its own bill, and every token it can charge for is on it."""

    def __init__(self, reply: str = '{"ok": "yes"}') -> None:
        self.reply, self.asked, self.bill = reply, [], 0.0  # type: ignore[var-annotated]
        self.answers: list[Callable[[httpx2.Request], httpx2.Response]] = []  # what to do instead, for the next requests
        self.tool_turns = 0
        self.greedy = True

    def refuses(self, b: dict[str, Any]) -> str:
        """What the real one answers 400 to."""
        if b.get("thinking", {"type": "adaptive"})["type"] != "adaptive":
            return "thinking can't be turned off"
        if {"temperature", "top_p", "top_k"} & set(b) or b.get("tool_choice", {}).get("type") in ("any", "tool"):
            return "not on this model"
        if b["messages"][-1]["role"] != "user":
            return "no prefill"
        if b["output_config"]["effort"] not in ("low", "medium", "high", "xhigh", "max"):
            return "no such effort"
        if b.get("inference_geo") != "global":
            return "a workspace of its own could send this one elsewhere, for a tenth more"
        return ""

    async def __call__(self, req: httpx2.Request) -> httpx2.Response:
        body = json.loads(await req.aread())
        await asyncio.sleep(0)
        self.asked.append(body)
        if self.answers:
            return self.answers.pop(0)(req)
        if why := self.refuses(body):
            return httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": why}})
        out = body["max_tokens"] if self.greedy else 1000
        read = len(req.content) if self.greedy else 2000  # a token for each byte
        used = {"input_tokens": 0, "cache_creation_input_tokens": read, "cache_read_input_tokens": 0, "output_tokens": out}
        tried = [{"type": "message", "model": "claude-sonnet-5-6", **used}]
        model = "claude-sonnet-5-6"
        if self.greedy and body.get("fallbacks") == "default":  # it declined at the very end, and another model answered
            tried.append({"type": "fallback_message", "model": (model := "claude-sonnet-5"), **used})
        self.bill += len(tried) * (read * WRITE + out * OUT)
        content: list[dict[str, Any]] = [{"type": "thinking", "thinking": "", "signature": "sealed"}]
        stop = "end_turn"
        if self.tool_turns and body.get("tools") and body.get("tool_choice", {}).get("type") != "none":
            self.tool_turns -= 1
            stop = "tool_use"
            content.append({"type": "tool_use", "id": f"toolu_{len(self.asked)}", "name": "method__list", "input": {}})
        else:
            content.append({"type": "text", "text": self.reply})
        said = {"id": "msg_1", "type": "message", "role": "assistant", "model": model, "content": content, "stop_reason": stop}
        return httpx2.Response(200, json=said | {"stop_sequence": None, "usage": used | {"iterations": tried}})


def service(
    api: Api, monthly: float | None = 9, db: Database | None = None, tools: Toolbox | None = None, **kw: Any
) -> SeerService:
    cfg = config(provider=SONNET, **({"spending": {"monthly": monthly}} if monthly else {}), **kw)
    s = SeerService(cfg, db or Database("memory"), MemoryBus("seer", "lake"), tools=tools)
    client = AsyncAnthropic(api_key="made-up", max_retries=0, http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(api)))
    s.provider._client = client  # type: ignore[attr-defined]
    return s


def money(s: SeerService) -> dict[str, Any]:
    got = s.spending()
    assert got is not None
    return got


async def until_refused(s: SeerService) -> None:
    for _ in range(500):
        try:
            await s.fill("Say yes", "Is it?", FORM)
        except SpendingLimit:
            return
    raise AssertionError("never refused")


# -- the limit ---------------------------------------------------------------------------------------------------


async def test_the_dearest_answers_never_go_past_the_limit() -> None:
    api = Api()
    s = service(api)
    await until_refused(s)
    assert 8.0 < api.bill / 1e6 <= 9
    assert money(s)["spent"] == pytest.approx(api.bill / 1e6, abs=0.001) and money(s)["reached"]
    n = len(api.asked)
    with pytest.raises(SpendingLimit, match=r"may cost \$9.00 a month"):
        await s.fill("Say yes", "Is it?", FORM)
    assert len(api.asked) == n


async def test_many_at_once_never_go_past_it() -> None:
    api = Api()
    s = service(api, 3)
    got = await asyncio.gather(*(s.fill("Say yes", "Is it? " * 200, FORM) for _ in range(60)), return_exceptions=True)
    assert any(isinstance(x, SpendingLimit) for x in got) and any(not isinstance(x, Exception) for x in got)
    assert 0 < api.bill / 1e6 <= 3


async def test_a_question_with_tools_is_held_to_it_at_every_turn() -> None:
    class Tools(Toolbox):
        async def specs(self) -> list[dict[str, Any]]:
            return [{"name": "method__list", "description": "Lists", "input_schema": {"type": "object", "properties": {}}}]

        async def call(self, name: str, args: dict[str, Any], *, context: dict[str, Any] | None = None, **_: Any) -> Any:
            class Record:
                ok = True

                def as_dict(self) -> dict[str, Any]:
                    return {"tool": name}

            return "a long reading " * 2000, Record()

        def __bool__(self) -> bool:
            return True

    api = Api()
    api.tool_turns = 99
    s = service(api, 3, tools=Tools([]))
    s.add_lesson("The pump cycles", "Clean the float switch of the pump.")
    ans = await s.ask("Why does the pump cycle?")
    assert 1 < len(api.asked) < 12 and api.bill / 1e6 <= 3
    assert ans.text.startswith("Seer couldn't ask its model: the model may cost $3.00 a month") and "The pump cycles" in ans.text
    assert len(ans.steps) == len(api.asked) == ans.usage["turns"] and ans.usage["usd"] > 1
    # What went before is sent back as it was, or Sonnet 5.6 turns it away.
    for was, then in zip(api.asked, api.asked[1:], strict=False):
        assert then["messages"][: len(was["messages"])] == was["messages"]


async def test_it_holds_after_a_restart_and_starts_again_next_month(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    api, url = Api(), f"sqlite:///{tmp_path}/seer.db"
    s = service(api, 2, Database(url))
    await until_refused(s)
    s.db.close()
    s = service(api, 2, Database(url))
    with pytest.raises(SpendingLimit):
        await s.fill("Say yes", "Is it?", FORM)
    after = datetime(2099, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(spending, "now", lambda: after)
    assert (await s.fill("Say yes", "Is it?", FORM)).data == {"ok": "yes"}


async def test_two_processes_share_one_month(tmp_path: Path) -> None:
    api, url = Api(), f"sqlite:///{tmp_path}/seer.db"
    a, b = service(api, 2, Database(url)), service(api, 2, Database(url))
    await until_refused(a)
    with pytest.raises(SpendingLimit):
        await b.fill("Say yes", "Is it?", FORM)
    assert api.bill / 1e6 <= 2


def test_months_end_in_utc() -> None:
    assert spending.next_month(datetime(2026, 12, 31, 23, 59, tzinfo=UTC)) == datetime(2027, 1, 1, tzinfo=UTC)
    assert spending.next_month(datetime(2027, 1, 31, tzinfo=UTC)) == datetime(2027, 2, 1, tzinfo=UTC)


# -- what a request costs ----------------------------------------------------------------------------------------


async def test_what_it_cost_takes_the_place_of_the_most() -> None:
    api = Api()
    api.greedy = False
    s = service(api)
    got = await s.fill("Say yes", "Is it?", FORM)
    assert got.usage == {"input_tokens": 0, "output_tokens": 1000, "usd": 0.015}  # 2,000 written to the cache, 1,000 out
    assert money(s) | {"month": "", "again": ""} == {"month": "", "spent": 0.015, "limit": 9.0, "left": 8.985, "reached": False,
                                                    "again": ""}  # fmt: skip


def test_each_kind_of_token_has_its_price() -> None:
    s = Spending(Database("memory"))
    assert s._cost(Tokens("claude-sonnet-5-6", 1_000_000, 0)) == 2_000_000
    assert s._cost(Tokens("claude-sonnet-5-6", 0, 1_000_000)) == 10_000_000
    assert s._cost(Tokens("claude-sonnet-5-6", 0, 0, 1_000_000)) == 100_000
    assert s._cost(Tokens("claude-sonnet-5-6", 0, 0, 0, 1_000_000)) == 2_500_000
    assert s._cost(Tokens("who-knows", 1, 1)) is None


async def test_an_answer_from_a_model_with_no_price_counts_as_the_most() -> None:
    api = Api()
    api.greedy = False
    s = service(api)
    del s.provider.spending.prices["claude-sonnet-5-6"]  # type: ignore[attr-defined]
    s.provider.spending.prices["claude-sonnet-5-6x"] = spending.PRICES["claude-sonnet-5-6"]  # type: ignore[attr-defined]
    s.provider.model = "claude-sonnet-5-6x"  # type: ignore[attr-defined]
    got = await s.fill("Say yes", "Is it?", FORM)
    assert got.usage["usd"] is None and money(s)["spent"] > 0.3


# -- when no answer comes ----------------------------------------------------------------------------------------


def down(kind: type[Exception]) -> Callable[[httpx2.Request], httpx2.Response]:
    def fail(req: httpx2.Request) -> httpx2.Response:
        raise kind("gone")

    return fail


def says(status: int, message: str = "no") -> Callable[[httpx2.Request], httpx2.Response]:
    return lambda req: httpx2.Response(status, json={"type": "error", "error": {"type": "x", "message": message}},
                                       headers={"retry-after": "0"})  # fmt: skip


async def test_one_that_never_left_costs_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(providers, "_wait", lambda e, tried: 0.0)
    api = Api()
    s = service(api)
    for fail in (down(httpx2.ConnectError), down(httpx2.ConnectTimeout), says(400), says(401)):
        api.answers = [fail] * 3
        with pytest.raises(CannotFill, match="can't be reached"):
            await s.fill("Say yes", "Is it?", FORM)
        assert money(s)["spent"] == 0


async def test_one_without_an_answer_counts_as_the_most_and_three_stop_seer_for_a_while() -> None:
    api = Api()
    s = service(api)
    for n, fail in enumerate((down(httpx2.ReadTimeout), down(httpx2.ReadError), says(500)), 1):
        api.answers = [fail]
        with pytest.raises(CannotFill, match="can't be reached"):
            await s.fill("Say yes", "Is it?", FORM)
        assert money(s)["spent"] > n * 0.32
    assert len(api.asked) == 3, "the SDK sent one again by itself"
    assert not s.may_ask()
    with pytest.raises(SpendingLimit, match="left 3 questions without an answer"):
        await s.fill("Say yes", "Is it?", FORM)
    for hours, may in ((2, True), (30, True)):
        s.db.execute("UPDATE seer_spending SET at = ?", (spending.iso(spending.now() - timedelta(hours=hours)),))
        assert s.may_ask() is may
        api.answers = [says(500)] * 2
        for _ in range(2):
            with pytest.raises(CannotFill, match="can't be reached"):
                await s.fill("Say yes", "Is it?", FORM)
        # Two now with three two hours ago make five in a day; with three yesterday they don't.
        assert s.may_ask() is (hours == 30)
        s.db.execute("DELETE FROM seer_spending WHERE id IN (SELECT id FROM seer_spending ORDER BY at DESC LIMIT 2)")


async def test_a_blip_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(providers, "_wait", lambda e, tried: 0.0)
    api = Api()
    s = service(api)
    api.answers = [down(httpx2.ConnectError)] * 2
    assert (await s.fill("Say yes", "Is it?", FORM)).data == {"ok": "yes"}
    assert money(s)["spent"] == pytest.approx(api.bill / 1e6, abs=0.001)


async def test_stopping_seer_is_not_the_models_silence() -> None:
    s = service(Api())
    for _ in range(3):
        i = s.provider.spending.ask("claude-sonnet-5-6", 100_000)  # type: ignore[attr-defined]
        s.provider.spending.stopping = True  # type: ignore[attr-defined]
        s.provider.spending.unanswered(i)  # type: ignore[attr-defined]
    assert s.may_ask() and money(s)["spent"] == 0.3


async def test_one_under_way_as_the_month_turns_counts_in_both(monkeypatch: pytest.MonkeyPatch) -> None:
    s = Spending(Database("memory"), SpendingConfig(monthly=1))
    end, start = datetime(2027, 1, 31, 23, 59, 50, tzinfo=UTC), datetime(2027, 2, 1, 0, 0, 5, tzinfo=UTC)
    monkeypatch.setattr(spending, "now", lambda: end)
    i = s.ask("claude-sonnet-5-6", 600_000)
    monkeypatch.setattr(spending, "now", lambda: start)
    with pytest.raises(SpendingLimit):
        s.ask("claude-sonnet-5-6", 600_000)
    s.answered(i, [Tokens("claude-sonnet-5-6", 0, 50_000)])
    assert s.spent(end) == s.spent(start) == 500_000
    monkeypatch.setattr(spending, "now", lambda: end)
    s.unanswered(s.ask("claude-sonnet-5-6", 300_000))
    assert s.spent(end) == s.spent(start + timedelta(days=9)) == 800_000
    assert s.spent(start + timedelta(days=40)) == 0


async def test_what_had_no_price_is_counted_once_it_has() -> None:
    db = Database("memory")
    s = Spending(db)
    s.answered(s.ask("claude-nova-9", None), [Tokens("claude-nova-9", 1_000_000, 0)])
    assert s.spent() == 0
    price = Price(input=3, output=15, cache_read=0.3)
    assert Spending(db, SpendingConfig(monthly=9, prices={"claude-nova-9": price})).spent() == 3_000_000


async def test_one_that_was_given_up_on_counts_as_the_most() -> None:
    async def forever(req: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(60)
        raise AssertionError

    s = service(forever)  # type: ignore[arg-type]
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.05):
            await s.fill("Say yes", "Is it?", FORM)
    assert money(s)["spent"] > 0.32


async def test_a_busy_model_is_asked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    api = Api()
    s = service(api)
    api.answers = [says(529), says(429)]
    assert (await s.fill("Say yes", "Is it?", FORM)).data == {"ok": "yes"}
    assert len(api.asked) == 3 and money(s)["spent"] == pytest.approx(api.bill / 1e6, abs=0.001)
    api.answers = [says(529)] * 3
    with pytest.raises(CannotFill):
        await s.fill("Say yes", "Is it?", FORM)
    assert providers._wait(None, 2) == 4.0


async def test_anthropics_own_limit_leaves_the_lessons() -> None:
    api = Api()
    s = service(api)
    s.add_lesson("The pump cycles", "Clean the float switch of the pump.")
    api.answers = [says(400, "You have reached your specified workspace API usage limits.")]
    ans = await s.ask("Why does the pump cycle?")
    assert "You have reached your specified workspace API usage limits" in ans.text and "The pump cycles" in ans.text
    assert ans.model == "echo"


# -- what Seer does by itself, and says --------------------------------------------------------------------------


async def test_what_seer_drafts_by_itself_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    from seer.lesson_drafts import LessonDrafter
    from seer.pages import PageKeeper

    api = Api()
    s = service(api, 2, dispatch={"url": "http://dispatch"}, draft_lessons={}, draft_knowledge={})
    drafter, keeper = LessonDrafter(s), PageKeeper(s)
    assert s.may_ask() and drafter.left() == 6 and keeper.left() == 4
    await until_refused(s)
    assert not s.may_ask() and drafter.left() == 0 and keeper.left() == 0


async def test_a_draft_that_no_longer_fits_is_not_the_cases_fault(monkeypatch: pytest.MonkeyPatch) -> None:
    from seer.lesson_drafts import LessonDrafter
    from seer.pages import PageKeeper

    s = service(Api(), 2, dispatch={"url": "http://dispatch"}, draft_lessons={}, draft_knowledge={})
    for n in range(3):
        s.add_lesson(f"Lesson {n}", "Look at it.", entities=[f"ent_{n}"])
    asked: list[str] = []

    async def full(what: str, *, asked_by: str) -> Any:
        asked.append(what)
        raise SpendingLimit("no room")

    monkeypatch.setattr(s.lesson_drafts, "draft", full)
    monkeypatch.setattr(s.pages, "draft", full)
    at = spending.iso(spending.now())
    closed = [{"id": f"case_{n}", "state": "closed", "priority": "high", "closed": at} for n in range(3)]
    answers = httpx.MockTransport(lambda r: httpx.Response(200, json=closed))
    dispatch = httpx.AsyncClient(base_url="http://dispatch", transport=answers)
    monkeypatch.setattr(s.links, "client", lambda *a: dispatch)
    drafter, keeper = LessonDrafter(s), PageKeeper(s)
    assert await drafter.once() == [] and asked == ["case_0"] and not drafter.failed and drafter.left() == 0
    drafter.after = spending.now()
    assert drafter.left() == 6
    asked.clear()
    assert await keeper.once() == [] and len(asked) == 1 and not keeper.failed


async def test_it_shows() -> None:
    api = Api()
    s = service(api, 1)
    await until_refused(s)
    with TestClient(create_app(s.cfg, s)) as http:
        info = http.get("/api/info").json()
    assert info["model"] == "claude-sonnet-5-6" and info["spending"]["limit"] == 1 and info["spending"]["reached"]
    assert any("this month's $1.00 for the model is used up" in t.plain for _, t in attention(info))


def test_without_a_limit_it_is_only_counted(caplog: pytest.LogCaptureFixture) -> None:
    s = service(Api(), None)
    assert "nothing limits what the model may cost" in caplog.text
    assert money(s)["limit"] is None and s.may_ask()
    assert SeerService(config(), Database("memory"), MemoryBus("seer", "lake")).spending() is None


def test_a_limit_that_cannot_hold_does_not_start() -> None:
    def start(**kw: Any) -> SeerService:
        return SeerService(config(spending={"monthly": 9}, **kw), Database("memory"), MemoryBus("seer", "lake"))

    with pytest.raises(ValueError, match="needs the price of claude-nova-9"):
        start(provider={"type": "anthropic", "model": "claude-nova-9"})
    assert start(provider={"type": "echo"}).may_ask()
    with pytest.raises(ValueError, match="21000 at most"):
        start(provider=SONNET | {"max_tokens": 32000})
    with pytest.raises(ValueError, match="less than one question may cost"):
        SeerService(config(provider=SONNET, spending={"monthly": 0.3}), Database("memory"), MemoryBus("seer", "lake"))

    class Other:
        name = "other"

    with pytest.raises(ValueError, match="doesn't count what it spends"):
        SeerService(config(spending={"monthly": 9}), Database("memory"), MemoryBus("seer", "lake"), Other())  # type: ignore[arg-type]
    price = {"input": 3, "output": 15, "cache_read": 0.3}
    s = SeerService(config(provider={"type": "anthropic", "model": "claude-nova-9"},
                           spending={"monthly": 9, "prices": {"claude-nova-9": price}}),
                    Database("memory"), MemoryBus("seer", "lake"))  # fmt: skip
    assert s.may_ask() and isinstance(s.provider, AnthropicProvider)


async def test_without_a_key_it_says_so_and_costs_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    s = service(Api())
    s.provider._client = None  # type: ignore[attr-defined]
    with pytest.raises(CannotFill, match="no key"):
        await s.fill("Say yes", "Is it?", FORM)
    monkeypatch.setenv("ANTHROPIC_PROFILE", "nobody")
    s.provider._client = None  # type: ignore[attr-defined]
    with pytest.raises(CannotFill, match="can't be asked"):
        await s.fill("Say yes", "Is it?", FORM)
    assert money(s)["spent"] == 0
