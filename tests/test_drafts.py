"""A sentence turned into a draft alarm (relay#226), with a scripted model, Lattice and Sigint."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.drafts import DraftError, alarm_of, conditions_of, form, lasts
from seer.providers import AnthropicProvider, CannotFill, Filled
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config

GARAGE = {"entity": "lt-1", "namespace": "home", "tag_scheme": "tag", "name": "lake/Garage Door", "readings": [
    {"role": "door", "tag": "t1", "unit": None, "now": 0.0, "low": 0.0, "high": 1.0, "steps": True},
    {"role": "door", "tag": "t1b", "unit": None, "now": 0.0, "low": 0.0, "high": 1.0, "steps": True}]}
OUTSIDE = {"entity": "lt-2", "name": "lake/Outdoor", "readings": [
    {"role": "temperature", "tag": "t2", "unit": "°F", "now": 41.0, "low": 30.0, "high": 45.0, "steps": False}]}
BLANK = {"conditions": [], "join": "all", "modes": [], "summary": "", "consequence": None, "response": None, "severity": None,
         "respond_minutes": None, "guessed": [], "left_out": ""}


def cond(reading: str | None, kind: str, limit: float | None = None, minutes: float | None = None,
         no: bool = False) -> dict[str, Any]:
    return {"reading": reading, "kind": kind, "limit": limit, "minutes": minutes, "not": no,
            "about": f"{kind} {limit}", "guessed": []}


class Pieces:
    """Lattice and Sigint. ``kept`` is what Sigint was given to keep."""

    def __init__(self) -> None:
        self.kept: dict[str, Any] = {}
        self.by: list[str] = []
        self.taken: set[str] = set()
        self.refuses: int | None = None
        self.sensors: list[dict[str, Any]] = []  # readings that are things of their own, and what else names them

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path, q = req.url.path, req.url.params
        if req.url.host == "lattice":
            rows = [e for e in (GARAGE, OUTSIDE) if q["q"].lower() in e["name"].lower()]
            return httpx.Response(200, json={"entities": [{"id": e["entity"], "name": e["name"]} for e in rows]})
        if path == "/ops/readings":
            found = next((e for e in (GARAGE, OUTSIDE, *self.sensors) if q["entity"] in (e["entity"], e.get("is"))), None)
            return httpx.Response(200, json=found) if found else httpx.Response(404)
        if path == "/ops/modes":
            return httpx.Response(200, json=[{"site": "lake", "mode": "home", "modes": ["home", "away"]}])
        alarm_id = path.rsplit("/", 1)[1]
        if req.method == "GET":
            return httpx.Response(200 if alarm_id in self.taken else 404, json={})
        if self.refuses:
            return httpx.Response(self.refuses, json={"detail": "no"})
        self.kept[alarm_id] = json.loads(req.content)
        self.by.append(q["by"])
        return httpx.Response(200, json={"id": alarm_id, "note": "needs a response"})


class Model:
    """Says the things it was scripted to, and keeps what it was asked."""

    name = "scripted"

    def __init__(self, *says: dict[str, Any]) -> None:
        self.says, self.asked = list(says), []  # type: ignore[var-annotated]

    async def answer(self, *_: Any, **__: Any) -> Any:
        raise AssertionError("not a question")

    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        self.asked.append((task, text, schema))
        return Filled(self.says.pop(0), "scripted-1", {"input_tokens": 10, "output_tokens": 2})


def seer(pieces: Pieces, *says: dict[str, Any]) -> tuple[SeerService, Model]:
    cfg, model = config(lattice={"url": "http://lattice"}, sigint={"url": "http://sigint"}), Model(*says)
    return SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), provider=model,
                       links=Connections(cfg, httpx.MockTransport(pieces))), model


async def test_a_sentence_becomes_a_draft_in_sigint() -> None:
    p = Pieces()
    p.taken = {"garage-door-open-while-away"}
    svc, model = seer(p, {"things": ["garage door"]}, BLANK | {
        "conditions": [cond("r1", "on", minutes=60) | {"guessed": ["kind"]}], "modes": ["away"],
        "summary": "Garage door open while away",
        "response": "Close it", "guessed": ["response"]})
    d = await svc.draft_alarm(" Tell me if the garage door is open for an hour while we're away ")
    assert d.id == "garage-door-open-while-away-2" and d.note == "needs a response"  # an alarm that is there is left alone
    assert p.kept[d.id] == d.alarm == {
        "stage": "draft", "namespace": "home", "tag_scheme": "tag", "entity": "lt-1", "role": "door",
        "limit": {"high": 0.5, "holds": True, "on_delay": "1h"},
        "summary": "Garage door open while away", "response": "Close it", "modes": ["away"]}
    assert p.by == ["agent:seer"]
    assert d.missing == ["consequence", "severity", "respond_minutes", "who"] and d.guessed == ["kind", "response"]
    assert d.usage == {"input_tokens": 20, "output_tokens": 4} and d.model == "scripted-1"
    _, text, schema = model.asked[1]
    assert '"steps": true' in text and "home, away" in text and "open for an hour" in text
    assert schema["properties"]["conditions"]["items"]["properties"]["reading"]["anyOf"][0]["enum"] == ["r1"]


async def test_two_things_and_an_unless() -> None:
    p = Pieces()
    svc, _ = seer(p, {"things": ["garage door", "outdoor air"]}, BLANK | {
        "conditions": [cond("r1", "on", no=True), cond("r2", "below", 32, 90)], "summary": "Freezing outside"})
    d = await svc.draft_alarm("freezing outside for 90 minutes unless the garage is open")  # "outdoor air" is found by one word
    assert d.alarm["entity"] == "lt-2" and "role" not in d.alarm
    assert d.alarm["conditions"] == {"all": [
        {"entity": "lt-2", "role": "temperature", "low": 32, "on_delay": "90min"},
        {"not": {"entity": "lt-1", "role": "door", "high": 0.5, "holds": True}}]}


async def test_what_is_not_there_is_missing_and_nothing_is_saved() -> None:
    p = Pieces()
    svc, model = seer(p, {"things": ["sauna"]}, BLANK | {"conditions": [cond("r9", "above", 200)], "summary": "Sauna too hot"})
    d = await svc.draft_alarm("the sauna is over 200")
    [c] = d.conditions  # the form can still start from it
    assert (c["reading"], c["kind"], c["limit"], c["missing"]) == (None, "above", 200, ["reading", "minutes"])
    assert d.id is None and p.kept == {} and "reading" in d.missing and "entity" not in d.alarm
    assert "none were found" in model.asked[1][1]


THING = {"r1": {"entity": "e", "role": "x"}, "r2": {"entity": "f", "role": "y"}}


def made(*rows: dict[str, Any], **more: Any) -> tuple[dict[str, Any], list[str], list[dict[str, Any]], list[str]]:
    got = BLANK | {"conditions": list(rows)} | more
    kept, out = conditions_of(got, THING)
    return *alarm_of(got, kept, ["home"]), kept, out


@pytest.mark.parametrize(("got", "part", "missing"), [
    (cond("r1", "below"), {}, ["limit", "minutes"]),
    (cond("r1", "silent"), {}, ["minutes"]),
    (cond("r1", "silent", minutes=1440), {"silent_after": "1D"}, []),
    (cond("r1", "falling", 40, 120), {"forecast": {"low": 40, "horizon": "2h"}}, []),
    (cond("r1", "rising", 40), {}, ["minutes"]),  # Sigint takes no trend without its time, even in a draft
    (cond("r1", "above", 80, 10), {"limit": {"high": 80, "on_delay": "10min"}}, []),
    (cond("r1", "above", 80), {"limit": {"high": 80}}, ["minutes"]),
    (cond("r1", "off"), {"limit": {"low": 0.5, "holds": True}}, ["minutes"]),
    (cond("r1", "on", minutes=5, no=True), {"limit": {"low": 0.5, "holds": True, "on_delay": "5min"}}, []),  # not on is off
    (cond("r1", "above", 80, 5, no=True), {"limit": {"low": 80, "on_delay": "5min"}}, []),
])
def test_what_a_condition_becomes(got: dict[str, Any], part: dict[str, Any], missing: list[str]) -> None:
    alarm, _, [row], out = made(got, modes=["gone"])
    assert {k: v for k, v in alarm.items() if k not in ("stage", "entity", "role")} == part
    assert row["missing"] == missing and not out and not row["not"]


def test_each_condition_says_what_it_lacks() -> None:
    alarm, _, rows, out = made(cond("r1", "above", minutes=30), cond("r2", "on", minutes=10))
    assert alarm["conditions"] == {"all": [{"entity": "e", "role": "x"},
                                           {"entity": "f", "role": "y", "high": 0.5, "holds": True, "on_delay": "10min"}]}
    assert [(r["kind"], r["lasting"], r["missing"]) for r in rows] == [("above", "30min", ["limit"]), ("on", "10min", [])]
    assert not out


def test_what_cant_be_in_the_alarm_is_left_out() -> None:
    _, _, rows, out = made(cond("r1", "falling", 40, 60), cond("r2", "above", 1, 5))  # Sigint joins limits only
    assert [r["kind"] for r in rows] == ["falling"] and out == ["above 1"]
    _, _, rows, out = made(cond("r1", "falling", 40, 60), cond("r2", "above", 1, 5), join="any")
    assert [r["kind"] for r in rows] == ["above"] and out == ["falling 40"]
    _, _, rows, out = made(cond("r1", "above", 1, 5), cond("r2", "silent", minutes=5))
    assert [r["kind"] for r in rows] == ["above"] and out == ["silent None"]
    _, _, rows, out = made(cond("r1", "falling", 40, 60), cond("r2", "silent", minutes=5))
    assert [r["kind"] for r in rows] == ["falling"] and out == ["silent None"]
    _, _, rows, out = made(cond(None, "above", 200, 5), cond("r2", "on", minutes=5))  # nothing was found for what it is about
    assert [(r["kind"], r["reading"]) for r in rows] == [("above", None)] and out == ["on None"]
    alarm, lacks, [row], out = made(cond("r1", "above", 80, 40 * 1440))
    assert "on_delay" not in alarm["limit"] and "minutes" in lacks and out == ["a time longer than 31 days (above 80)"]


def test_an_unless_never_becomes_the_alarm() -> None:
    _, _, rows, out = made(cond("r1", "falling", 5, 60), cond("r2", "on", minutes=5, no=True))
    assert [r["kind"] for r in rows] == ["falling"] and out == ["on None"]
    _, _, rows, out = made(cond(None, "above", 200, 0), cond("r2", "on", no=True))
    assert [(r["kind"], r["reading"], r["missing"]) for r in rows] == [("above", None, ["reading"])] and out == ["on None"]


async def test_one_thing_that_cant_be_read_hides_no_other() -> None:
    p = Pieces()

    def ask(req: httpx.Request) -> httpx.Response:
        bad = req.url.path == "/ops/readings" and req.url.params["entity"] in broken
        return httpx.Response(503) if bad else p(req)

    broken = {"lt-1"}
    says = {"things": ["garage", "outdoor"]}, BLANK | {"conditions": [cond("r1", "below", 32, 5)], "summary": "Cold"}
    svc, _ = seer(p, *says)
    svc.links = Connections(svc.cfg, httpx.MockTransport(ask))
    d = await svc.draft_alarm("cold")
    assert d.alarm["entity"] == "lt-2" and d.left_out.endswith("anything about 1 thing that Sigint couldn't read")
    broken.add("lt-2")
    svc, _ = seer(p, *says)
    svc.links = Connections(svc.cfg, httpx.MockTransport(ask))
    with pytest.raises(DraftError, match="Sigint can't be read"):
        await svc.draft_alarm("cold")


FREEZER = {"entity": "lt-3", "namespace": "home", "tag_scheme": "tag", "name": "lake/Garage Freezer", "readings": [
    {"role": "temperature", "tag": "lid", "unit": "°F", "now": 20.0, "low": 5.0, "high": 40.0, "steps": False},
    {"role": "temperature_2", "tag": "coil", "unit": "°F", "now": -4.0, "low": -6.0, "high": 1.0, "steps": False}]}
COIL = {"entity": "lt-32", "namespace": "home", "tag_scheme": "tag", "name": "lake/Garage Freezer Coil", "is": "tag=coil",
        "readings": [{"role": "temperature", "tag": "coil", "unit": "°F", "now": -4.0, "low": -6.0, "high": 1.0, "steps": False}]}


async def test_a_draft_stays_with_its_sensor_when_the_thing_has_two_of_a_kind(monkeypatch: Any) -> None:
    """seer#24: which of the two is temperature_2 can change at any sync, so the draft names the sensor itself."""
    monkeypatch.setitem(globals(), "GARAGE", FREEZER)
    p = Pieces()
    p.sensors = [COIL]
    svc, model = seer(p, {"things": ["freezer", "outdoor"]}, BLANK | {
        "conditions": [cond("r2", "above", 10, 30), cond("r3", "above", 80)], "summary": "Freezer warm"})
    d = await svc.draft_alarm("the freezer's coil is over 10 for half an hour and it is over 80 outside")
    assert '"temperature_2"' in model.asked[1][1]
    one, two = d.alarm["conditions"]["all"]
    assert d.alarm["entity"] == "lt-32" and (one["entity"], one["role"]) == ("lt-32", "temperature")
    has = d.conditions[0]["reading"]
    assert (has["entity"], has["name"], has["tag"], has["now"]) == ("lt-32", "lake/Garage Freezer Coil", "coil", -4.0)
    assert (two["entity"], two["role"]) == ("lt-2", "temperature")  # Sigint can't watch that one by itself
    assert d.left_out == ("which sensor of Outdoor it watches for good, so look at it again when one is added or taken "
                          "away")


def test_durations() -> None:
    assert [lasts(m) for m in (None, 0, -5, True, 1e9)] == [None] * 5
    assert [lasts(m) for m in (0.2, 90, 120, 2880)] == ["1min", "90min", "2h", "2D"]
    assert form([], [])["properties"]["conditions"]["items"]["properties"]["reading"] == {"type": "null"}


async def test_what_stops_a_draft() -> None:
    p = Pieces()
    svc, _ = seer(p, {"things": ["garage"]}, BLANK | {"conditions": [cond("r1", "on")], "summary": "Garage open"})
    p.refuses = 403
    with pytest.raises(DraftError, match="Sigint didn't keep the draft"):
        await svc.draft_alarm("garage open")
    for wrong in ("  ", "x" * 2001):
        with pytest.raises(ValueError, match="descri|say what"):
            await svc.draft_alarm(wrong)


def test_the_route_says_why_not() -> None:
    cfg = config()
    with TestClient(create_app(cfg, SeerService(cfg, Database("memory"), MemoryBus()))) as c:
        assert c.post("/drafts/alarm", json={"text": "x"}).status_code == 502  # it isn't told where Lattice and Sigint are
        assert c.post("/drafts/alarm", json={"text": ""}).status_code == 422
    p = Pieces()
    svc, _ = seer(p)
    svc.provider = SeerService(cfg, Database("memory"), MemoryBus()).provider
    with TestClient(create_app(svc.cfg, svc, start=False)) as c:
        r = c.post("/drafts/alarm", json={"text": "garage open"})
        assert r.status_code == 503 and "its provider is echo" in r.json()["detail"]


async def test_the_anthropic_provider_fills_a_form() -> None:
    calls: list[dict[str, Any]] = []
    says = {"text": '{"things": ["garage"]}', "stop": "end_turn"}

    async def create(**kw: Any) -> Any:
        calls.append(kw)
        text = SimpleNamespace(type="text", text=says["text"])
        return SimpleNamespace(stop_reason=says["stop"], model=kw["model"], content=[text],
                               usage=SimpleNamespace(input_tokens=1, output_tokens=2))

    async def no_key(**_: Any) -> Any:
        raise TypeError('"Could not resolve authentication method.')

    m = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=no_key))))
    with pytest.raises(CannotFill, match="no key"):
        await m.fill("", "", {})
    m = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
    got = await m.fill("task", "text", {"type": "object"})
    assert got.data == {"things": ["garage"]} and calls[0]["fallbacks"] == "default"
    assert calls[0]["output_config"] == {"effort": "high", "format": {"type": "json_schema", "schema": {"type": "object"}}}
    for says["text"], says["stop"] in (("{}", "refusal"), ("{}", "schema_enforcement_failed"), ("{", "end_turn"),
                                       ("[]", "end_turn")):
        with pytest.raises(CannotFill):
            await m.fill("task", "text", {})


@pytest.mark.parametrize("tag, says", [
    ("lake/lock.front_door", '"on_is": "locked", "off_is": "unlocked"'),
    ("lake/binary_sensor.front_door_lock", '"on_is": "unlocked", "off_is": "locked"'),
    ("lake/sensor.odd", None),  # nobody can say which way round it is
])  # fmt: skip
async def test_the_model_is_told_which_way_round_a_lock_reads(tag: str, says: str | None, monkeypatch: Any) -> None:
    monkeypatch.setitem(GARAGE, "readings", [{"role": "lock", "tag": tag, "unit": None, "now": 1.0, "steps": True}])
    svc, model = seer(Pieces(), {"things": ["garage door"]}, BLANK | {"conditions": [cond("r1", "off")], "summary": "Unlocked"})
    await svc.draft_alarm("Tell me if the garage door is left unlocked")
    _, text, _ = model.asked[1]
    assert says in text if says else "on_is" not in text
