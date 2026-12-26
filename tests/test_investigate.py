"""Looking into a case: what is gathered, what the model may claim from it, and which cases are looked into."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from relay import Envelope, Registry, Source

from seer import investigate as module
from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.investigate import Investigator, PieceAway
from seer.providers import CannotFill, EchoProvider, Filled
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config

NOW = datetime.now(UTC)


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


def case(id: str = "case_1", minutes: float = 1, **kw: Any) -> dict[str, Any]:
    reading = {"value": 57, "limit": 60, "side": "below", "unit": "°F", "since": ago(20)}
    return {"id": id, "title": "The kitchen is cold", "state": "open", "priority": "high", "site": "hub",
            "entities": ["lt-kitchen"], "opened": ago(minutes), "outcome": None, "triage": "pending", "correlation": "evt_1",
            "alerts": [], "data": {"_source": {"site": "lake"}, "cause": "The heat is off", "reading": reading}} | kw


class House:
    """Dispatch, Helm, Relay and Lattice, each answering what a case at the lake needs. A piece in ``down`` answers 500."""

    def __init__(self) -> None:
        self.cases = [case(), case("case_0", 3000, state="closed", outcome="cleared", triage="declined"),
                      case("case_h", 30, title="The furnace stopped", entities=["lt-furnace"]),
                      case("case_x", 30, title="Hewie is wet", entities=["lt-sump"], data={"_source": {"site": "hewie"}})]
        self.commands = [
            {"id": "cmd_2", "target": "lt-porch", "action": "light.turn_on", "state": "succeeded", "requested_by": "sam",
             "reason": "", "created": ago(5)},
            {"id": "cmd_1", "target": "lt-furnace", "action": "climate.set_temperature", "state": "confirmed",
             "requested_by": "adam", "reason": "away for the week", "created": ago(90)},
            {"id": "cmd_0", "target": "lt-furnace", "action": "climate.turn_on", "state": "confirmed", "requested_by": "adam",
             "reason": "", "created": ago(9000)}]  # fmt: skip
        self.modes: list[dict[str, Any]] = [{"site": "lake", "mode": "away", "since": ago(100)}]
        self.messages = {
            "relay.*.mode.changed": [
                {"id": "m1", "time": ago(100), "subject": "relay.hub.mode.changed", "source": {"service": "relay", "site": "hub"},
                 "data": {"site": "lake", "mode": "away", "was": "home", "since": ago(100)}},
                {"id": "m2", "time": ago(50), "subject": "relay.hub.mode.changed", "source": {"service": "relay", "site": "hub"},
                 "data": {"site": "lake", "mode": "away", "was": "away"}},
                {"id": "m3", "time": ago(40), "subject": "relay.hub.mode.changed", "source": {"service": "relay", "site": "hub"},
                 "data": {"site": "hewie", "mode": "asleep", "was": "home"}}],
            "work.*.rule.*": [
                {"id": "m4", "time": ago(60), "subject": "work.hub.rule.changed",
                 "source": {"service": "dispatch", "site": "hub"}, "data": {"rule": "page:door", "by": "adam"}}]}  # fmt: skip
        self.down: set[str] = set()

    def __call__(self, req: httpx.Request) -> httpx.Response:
        host, path, q = req.url.host, req.url.path, req.url.params
        assert req.method == "GET", "looking into a case changes nothing"
        if host in self.down:
            return httpx.Response(500)
        if host == "lattice":
            if path.endswith("/impact"):
                up = [{"id": "lt-furnace", "name": "Furnace"}]
                return httpx.Response(200, json={"entities": up if q["direction"] == "upstream" else []})
            names = {"lt-kitchen": "Kitchen", "lt-porch": "Porch light"}
            name = names.get(path.rsplit("/", 1)[1])
            return httpx.Response(200, json={"name": name}) if name else httpx.Response(404)
        if host == "helm":
            return httpx.Response(200, json=self.commands)
        if path == "/cases":
            rows = [c for c in self.cases if q.get("state") in (None, c["state"])
                    and q.get("entity") in (None, *c["entities"])]
            return httpx.Response(200, json=rows)
        if path.startswith("/cases/"):
            found = [c for c in self.cases if c["id"] == path.rsplit("/", 1)[1]]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404)
        if path == "/api/messages":
            assert q["since"]
            return httpx.Response(200, json=self.messages.get(q["subject"], []))
        if path == "/api/modes":
            return httpx.Response(200, json=self.modes)
        if path == "/api/state/lt-kitchen":
            value = {"value": 57, "quality": "uncertain", "why": "older than expected", "time": ago(2),
                     "attributes": {"unit_of_measurement": "°F"}}  # fmt: skip
            row = {"entity": "lt-kitchen", "refs": ["sensor.k"], "components": {"temperature": value}}
            return httpx.Response(200, json=[row])
        return httpx.Response(404)


class Model:
    """A provider that fills in the form with what it is given, or raises it."""

    name = "model"

    def __init__(self, *says: Any) -> None:
        self.says, self.read = list(says), []  # type: ignore[var-annotated]

    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        self.read.append((text, schema))
        got = self.says.pop(0) if len(self.says) > 1 else self.says[0]
        if isinstance(got, Exception):
            raise got
        return Filled({"causes": got}, "model-1", {"input_tokens": 1})


def cause(verdict: str, *evidence: str, **kw: Any) -> dict[str, Any]:
    return {"cause": "The furnace stopped", "verdict": verdict, "evidence": list(evidence), "why": "It did.", "check": ""} | kw


def build(house: House, provider: Any, **investigate: Any) -> SeerService:
    links = {p: {"url": f"http://{p}"} for p in ("dispatch", "helm", "lattice")}
    cfg = config(**links, relay_api={"url": "http://relay"}, investigate=investigate)
    svc = SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), provider=provider,
                      links=Connections(cfg, httpx.MockTransport(house)))  # fmt: skip
    svc.add_lesson("The furnace's breaker trips", "Reset it once.", entities=["lt-furnace"])
    return svc


async def test_the_evidence_comes_from_every_piece() -> None:
    svc = build(House(), EchoProvider())
    inv = await svc.investigate("case_1")
    got = {(e.kind, e.source, e.ref): e.text for e in inv.evidence}
    assert got["alarm", "dispatch", "case_1"] == "The alarm's record gives as its usual cause: The heat is off"
    assert inv.evidence[0].text == "The case: The kitchen is cold. The reading was 57 °F, below the limit of 60 °F"
    assert got["upstream", "dispatch", "case_h"] == "This depends on Furnace, which has a case, open: The furnace stopped"
    assert "which a person called a false alarm" in got["past case", "dispatch", "case_0"]
    assert got["command", "helm", "cmd_1"].startswith("adam asked for climate.set_temperature on Furnace: confirmed, because")
    assert "Porch light (Lattice doesn't connect it to this)" in got["command", "helm", "cmd_2"]
    assert ("command", "helm", "cmd_0") not in got  # last week's
    assert [e.ref for e in inv.evidence if e.kind == "command"] == ["cmd_1", "cmd_2"]  # what it depends on first
    assert got["mode", "relay", "m1"] == "lake went from home to away"
    assert not {("mode", "relay", "m2"), ("mode", "relay", "m3")} & got.keys()  # said again, and the other house
    assert got["setting", "relay", "m4"] == "dispatch: rule page:door was changed by adam"
    assert got["value", "relay", "lt-kitchen"].endswith("57 °F, which Relay calls uncertain (older than expected)")
    assert "The furnace's breaker trips" in next(t for (k, _, _), t in got.items() if k == "lesson")
    assert [e.text for e in inv.evidence if e.kind == "other case"] == [
        "Another case, open, at lake: The furnace stopped", "Another case, open, at hewie: Hewie is wet"]  # fmt: skip
    assert inv.unread == {}
    # no model: the facts, and that nobody weighed them
    assert inv.hypotheses == [] and "It didn't weigh them" in inv.note
    assert svc.outbox.history(inv.id) == []


async def test_a_piece_that_is_down_is_named_and_not_taken_for_nothing_found() -> None:
    house = House()
    house.down = {"helm", "lattice"}
    house.modes = []
    model = Model([])
    inv = await build(house, model).investigate("case_1")
    assert inv.unread == {"commands": "Helm didn't answer", "what it depends on": "Lattice didn't answer",
                          "mode changes": "Relay doesn't hear lake's operating mode"}  # fmt: skip
    assert not [e for e in inv.evidence if e.kind in ("command", "mode", "upstream")]
    assert "Couldn't be read:\n" in model.read[0][0] and "- commands: Helm didn't answer" in model.read[0][0]


async def test_nothing_found_is_evidence_too() -> None:
    house = House()
    house.cases, house.commands, house.messages = [case()], [], {}
    inv = await build(house, Model([])).investigate("case_1")
    said = {e.kind: e.text for e in inv.evidence if e.ref is None}
    assert said["command"] == "Nobody asked for a command in the 24h before"
    assert said["mode"] == "lake has been in away since before this, with no change"
    assert said["upstream"] == "This depends on Furnace, which had no case then"
    assert {"setting", "past case", "other case"} <= said.keys()


async def test_a_verdict_needs_evidence_that_is_not_the_alarm() -> None:
    model = Model([])
    svc = build(House(), model)
    await svc.investigate("case_1")
    text, schema = model.read[0]
    keys = schema["properties"]["causes"]["items"]["properties"]["evidence"]["items"]["enum"]
    line = next(x for x in text.splitlines() if "has a case" in x)
    up = line.split(" ")[0]
    assert up in keys and "[upstream]" in line
    model.says = [[cause("validated", up, "e99", up), cause("validated", "e1"), cause("invalidated"), cause("sure", up),
                   cause("invalidated", up), {"cause": " "}, "x"]]  # fmt: skip
    inv = await svc.investigate("case_1", asked_by="agent:seer")
    assert [(h.verdict, h.evidence) for h in inv.hypotheses] == [
        ("validated", [up]), ("inconclusive", ["e1"]), ("inconclusive", []), ("inconclusive", [up])]  # fmt: skip


async def test_each_hypothesis_goes_out_on_the_cases_chain() -> None:
    svc = build(House(), Model([cause("validated", "e3")]))
    inv = await svc.investigate("case_1", asked_by="agent:seer")
    [event] = svc.outbox.history(inv.id)
    assert event["kind"] == "agents.hypothesis.posted" and event["actor"] == "agent:seer"
    assert event["data"]["summary"] == "Supported cause: The furnace stopped" and event["data"]["evidence"][0]["ref"] == "case_h"
    row = svc.db.one("SELECT correlation, entities FROM seer_events WHERE ref = ?", (inv.id,))
    assert row and row["correlation"] == "evt_1" and json.loads(row["entities"]) == ["lt-kitchen"]
    env = Envelope(kind=event["kind"], source=Source(service="seer", site="lake"), data=event["data"])
    Registry.from_paths(["examples/kinds"]).check(env)


async def test_a_site_that_went_quiet_is_what_the_case_is_about() -> None:
    house = House()
    house.cases[0] = case(title="hewie went quiet", entities=[], data={"site": "hewie", "_source": {"site": "hub"}})
    house.modes.append({"site": "hewie", "mode": "asleep", "since": ago(40)})
    inv = await build(house, Model([])).investigate("case_1")
    got = {e.ref: e.text for e in inv.evidence}
    assert got["m3"] == "hewie went from home to asleep"
    assert next(e for e in inv.evidence if e.kind == "other case").text == "Another case, open, at hewie: Hewie is wet"
    assert inv.unread == {}


async def test_other_cases_are_as_they_stood_when_it_opened() -> None:
    house = House()
    ended = {"state": "closed", "outcome": "cleared"}
    house.cases = [case(minutes=300, state="closed", closed=ago(10)),
                   case("during", 310, title="A", entities=["x"], closed=ago(200), **ended),
                   case("just", 400, title="B", entities=["y"], closed=ago(330), **ended),
                   case("after", 5, title="D", entities=["w"]),
                   case("long", 900, title="C", entities=["z"], closed=ago(800), **ended)]  # fmt: skip
    inv = await build(house, Model([])).investigate("case_1")
    assert [e.text for e in inv.evidence if e.kind == "other case"] == [
        "Another case, open, at lake: A", "Another case, closed shortly before, at lake: B"]  # fmt: skip


async def test_only_new_open_cases_that_matter_and_each_once() -> None:
    house = House()
    house.cases = [case("low", priority="low"), case("old", 61), case("done", state="closed"), case("b", 2),
                   case("a", priority="urgent")]
    svc = build(house, Model([]))
    worker = Investigator(svc)
    assert await worker.once() == ["a", "b"]
    assert await worker.once() == []
    assert [i.case_id for i in svc.investigations("a")] == ["a"] and svc.investigations("a")[0].asked_by == "agent:seer"


async def test_a_flood_is_not_a_flood_of_questions() -> None:
    house = House()
    house.cases = [case(f"c{i}") for i in range(9)]
    svc = build(house, Model([]), hourly=4)
    worker = Investigator(svc)
    assert [len(await worker.once()) for _ in range(3)] == [3, 1, 0]
    svc.db.execute("UPDATE seer_investigations SET at = ?", (ago(61),))
    assert len(await worker.once()) == 3


async def test_a_model_that_is_away_is_asked_again_and_then_the_facts_stand_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    house = House()
    house.cases = [case()]
    svc = build(house, Model(CannotFill("the model can't be reached")))
    worker = Investigator(svc)
    assert await worker.once() == [] and svc.investigations() == []
    assert await worker.once() == ["case_1"]
    assert "can't be reached" in svc.investigations()[0].note and worker.tries == {}

    class Slow(Model):
        async def fill(self, *a: Any) -> Filled:
            await asyncio.sleep(5)
            raise AssertionError

    monkeypatch.setattr(module, "PATIENCE", 0.01)
    svc.provider = Slow([])
    assert "took too long" in (await svc.investigate("case_1")).note


async def test_dispatch_being_away_uses_up_no_try() -> None:
    house = House()
    house.cases = [case()]
    svc = build(house, Model([]))
    worker = Investigator(svc)
    house.down = {"dispatch"}
    with pytest.raises(PieceAway):
        await svc.investigate("case_1")
    assert await worker.one("case_1") is None and worker.tries == {}


def test_config_needs_dispatch() -> None:
    assert config().investigate is None
    with pytest.raises(ValueError, match="dispatch.url"):
        config(investigate={})
    with pytest.raises(ValueError, match="must look like"):
        config(dispatch={"url": "http://d"}, investigate={"look_back": "a day"})


def test_over_http() -> None:
    house = House()
    svc = build(house, Model([cause("inconclusive")]))
    c = TestClient(create_app(svc.cfg, svc, start=False))
    made = c.post("/investigations", json={"case_id": "case_1", "asked_by": "adam"})
    assert made.status_code == 201 and made.json()["asked_by"] == "adam"
    assert c.get("/investigations", params={"case_id": "case_1"}).json() == [made.json()]
    assert c.get("/investigations", params={"case_id": "case_9"}).json() == []
    assert c.get(f"/investigations/{made.json()['id']}").json() == made.json()
    assert c.get("/investigations/inv_no").status_code == 404
    assert c.post("/investigations", json={"case_id": "nope"}).status_code == 404
    house.down = {"dispatch"}
    assert c.post("/investigations", json={"case_id": "case_1"}).status_code == 502
