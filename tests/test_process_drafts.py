"""A sentence turned into a draft change to a process (dispatch#66), with a scripted model and Dispatch."""

from __future__ import annotations

import json
import random
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.drafts import DraftError
from seer.process_drafts import FIRST, STAYS, WHOEVER, TakenError, apply, spell
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config
from .test_drafts import Model

TRIAGE = {"name": "triage", "title": "Accept it", "role": "on-call", "sla": "15m", "escalate_to": "ops"}
RESPOND = {"name": "respond", "title": "Do what it says", "sla": "2h", "form": {"type": "object", "properties": {"done": {}}}}
WHO: dict[str, dict[str, str]] = {WHOEVER: {}, "role:ops": {"role": "ops"}, "person:adam": {"person": "adam"},
                                  "agent:seer": {"agent": "seer"}}


def ch(do: str, step: str | None = None, **more: Any) -> dict[str, Any]:
    return {"do": do, "step": step, "after": None, "title": None, "who": None, "minutes": None, "late": None,
            "about": f"{do} {step or more.get('title')}", "guessed": []} | more


class Dispatch:
    def __init__(self) -> None:
        self.process: dict[str, Any] = {"name": "alarm", "description": "An alarm", "can_change": True, "version": 3,
                                        "changed": None, "draft": None, "steps": [TRIAGE, RESPOND]}
        self.kept: list[tuple[dict[str, str], dict[str, Any]]] = []
        self.refuses: tuple[int, str] | None = None

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/on-call":
            return httpx.Response(200, json=[{"role": "ops", "people": ["adam"]}, {"role": "on-call", "people": ["adam"]}])
        if req.url.path != "/api/processes/alarm":
            return httpx.Response(404, json={"detail": "no such process"})
        if req.method == "GET":
            return httpx.Response(200, json=self.process)
        if self.refuses:
            return httpx.Response(self.refuses[0], json={"detail": self.refuses[1]})
        self.kept.append((dict(req.url.params), json.loads(req.content)))
        return httpx.Response(200, json={"process": "alarm", "changed": True, "version": 4, "problems": ["no"], "warnings": []})


def seer(d: Dispatch, *changes: dict[str, Any], left_out: str = "") -> tuple[SeerService, Model]:
    cfg, model = config(dispatch={"url": "http://dispatch"}), Model({"changes": list(changes), "left_out": left_out})
    return SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), provider=model,
                       links=Connections(cfg, httpx.MockTransport(d))), model


async def test_a_sentence_becomes_a_draft_in_dispatch() -> None:
    d = Dispatch()
    svc, model = seer(d, ch("add", after="triage", title="Check the house", who="role:ops", minutes=30), left_out="only at night")
    got = await svc.draft_process("alarm", " After triage, have ops check the house within 30 minutes, only at night ")
    new = {"name": "check-the-house", "title": "Check the house", "role": "ops", "sla": "30m"}
    assert d.kept == [({"version": "3", "by": "agent:seer"}, {"steps": [TRIAGE, new, RESPOND], "stage": "draft"})]
    assert got.saved and got.version == 4 and got.problems == ["no"] and got.left_out == "only at night"
    assert got.changes == [{"do": "add", "step": "check-the-house", "about": "add Check the house", "missing": [], "guessed": []}]
    [(_, text, schema)] = model.asked
    assert "role:ops (now: person 1)" in text and "properties" not in text, "a form is only named"
    one = schema["properties"]["changes"]["items"]["properties"]
    assert one["step"]["anyOf"][0]["enum"] == ["triage", "respond"]
    assert one["who"]["anyOf"][0]["enum"] == [WHOEVER, "role:ops", "role:on-call", "person:person 1"]


async def test_it_goes_on_from_its_own_draft_and_leaves_a_persons() -> None:
    d = Dispatch()
    d.process["draft"] = {"by": "agent:seer", "steps": [TRIAGE]}
    svc, _ = seer(d, ch("change", "triage", minutes=60))
    assert (await svc.draft_process("alarm", "give triage an hour")).steps == [TRIAGE | {"sla": "1h"}]
    d.process["draft"]["by"] = "adam"
    svc, model = seer(d)
    with pytest.raises(TakenError, match="adam has a draft"):
        await svc.draft_process("alarm", "give triage an hour")
    assert not model.asked


async def test_no_change_is_not_saved() -> None:
    d = Dispatch()
    got = await seer(d, ch("change", "triage", minutes=15), ch("remove", "nope"))[0].draft_process("alarm", "as it was")
    assert not got.saved and not d.kept and got.version == 3 and got.changes == [] and got.left_out == "remove nope"


def made(*changes: Any, steps: list[dict[str, Any]] | None = None) -> tuple[list[str], list[dict[str, Any]], list[str]]:
    new, done, out = apply(steps or [TRIAGE, RESPOND], {"changes": list(changes)}, WHO, ["ops"], {"triage", "respond", "old"})
    return [s["name"] for s in new], done, out


def test_where_steps_go() -> None:
    a, b = ch("add", after="triage", title="A"), ch("add", after="triage", title="B")
    assert made(a, b)[0] == ["triage", "a", "b", "respond"], "two after the same step keep their order"
    assert made(ch("add", after=FIRST, title="A"), ch("add", after=FIRST, title="B"))[0] == ["a", "b", "triage", "respond"]
    assert made(ch("add", title="Old"), ch("add", title="old"))[0] == ["triage", "respond", "old-2", "old-3"]
    assert made(ch("move", "respond", after=FIRST))[0] == ["respond", "triage"]
    more = [TRIAGE, RESPOND, TRIAGE | {"name": "c"}]
    assert made(ch("move", "c", after="triage"), ch("remove", "c"), a, steps=more)[0] == ["triage", "a", "respond"]
    assert made(ch("move", "c", after="triage"), ch("move", "c", after=FIRST), a, steps=more)[0][:3] == ["c", "triage", "a"]


def test_the_order_changes_are_listed_in_makes_no_difference() -> None:
    more = [TRIAGE, TRIAGE | {"name": "check"}, RESPOND]
    add = ch("add", after="check", title="Call")
    for said in ([ch("remove", "check"), add], [add, ch("remove", "check")]):
        assert made(*said, steps=more)[0] == ["triage", "call", "respond"], "it takes the place of the one it replaces"
    assert made(ch("remove", "triage"), ch("add", after="triage", title="Look"), steps=[TRIAGE])[0] == ["look"]
    assert made(ch("remove", "check"), ch("move", "respond", after=FIRST), steps=more)[0] == ["respond", "triage"]
    for said in ([add, ch("move", "check", after=FIRST)], [ch("move", "check", after=FIRST), add]):
        assert made(*said, steps=more)[0] == ["check", "call", "triage", "respond"], "it goes along"
    names, done, _ = made(ch("remove", "check"), ch("change", "check", minutes=5), steps=more)
    assert names == ["triage", "respond"] and [n["do"] for n in done] == ["remove"]


def test_a_move_and_a_change_in_one_are_both_made() -> None:
    for do in ("move", "change"):
        new, done, out = apply([TRIAGE, RESPOND], {"changes": [
            ch(do, "triage", after="respond", minutes=30, guessed=["minutes"])]},
                               WHO, ["ops"], set())
        assert new == [RESPOND, TRIAGE | {"sla": "30m"}] and out == []
        assert [(n["do"], n["guessed"]) for n in done] == [("change", ["minutes"]), ("move", [])]
    assert made(ch("change", "triage", minutes=30, after="ghost"))[2] == ["place (change triage)"]
    assert made(ch("change", "triage", title="New", minutes=-5))[2] == ["minutes (change triage)"]


def test_steps_follow_the_ones_they_name_however_many_move() -> None:
    four = [{"name": n} for n in "abcd"]
    moves = [ch("move", "a", after="b"), ch("move", "b", after="d")]
    assert made(*moves, steps=four)[0] == made(*moves[::-1], steps=four)[0] == ["c", "d", "b", "a"]
    x, y = ch("add", after="b", title="X"), ch("add", after="c", title="Y")
    assert made(ch("move", "b", after="c"), x, y, steps=four[:3])[0] == made(x, ch("move", "b", after="c"), y, steps=four[:3])[0]
    assert made(ch("move", "a", after="b"), ch("move", "b", after="a"), steps=four)[0::2] == (["b", "a", "c", "d"], ["move b"])
    assert made(ch("move", "a", after="b"), ch("move", "a", after=FIRST), steps=four) == (list("abcd"), [], []), "back again"
    rnd = random.Random(1)
    for _ in range(3000):
        said = [ch(rnd.choice(["add", "move", "remove"]), rnd.choice("abcd"), title="N", after=rnd.choice([FIRST, *"abcd"]))
                for _ in range(rnd.randint(1, 5))]
        names, done, _ = made(*said, steps=four)
        assert len({*names}) == len(names) > 0
        moved = {c["step"] for c in said if c["do"] == "move"}
        assert [n for n in names if n in "abcd" and n not in moved] == [n for n in "abcd" if n in names and n not in moved]
        assert {n["step"] for n in done if n["do"] != "remove"} <= {*names}


def test_what_a_model_says_badly_is_no_error() -> None:
    names, done, out = made(5, {"do": "explode", "about": "boom"}, ch("add", title="Look \ud83d", guessed=5, about="\ud83d"))
    assert names == ["triage", "respond", "look"] and out == ["boom"]
    assert done == [{"do": "add", "step": "look", "about": "", "missing": ["who", "minutes", "place"], "guessed": []}]
    assert apply([TRIAGE], {"changes": 5}, WHO, [], set()) == ([TRIAGE], [], [])
    assert made(ch("move", "respond", after="triage"))[1:] == ([], []), "it is there already"
    assert made(ch("change", "triage", title="New", who="role:ghost", late="ghost"))[2] == ["who and late (change triage)"]


def test_what_a_change_says() -> None:
    def one(**say: Any) -> dict[str, Any]:
        return apply([TRIAGE | {"form": {"type": "object"}}], {"changes": [ch("change", "triage", **say)]}, WHO, ["ops"],
                     set())[0][0]

    was = TRIAGE | {"form": {"type": "object"}}
    assert one(title="Look  at\nit") == was | {"title": "Look at it"}
    assert one(who="person:adam") == {k: v for k, v in was.items() if k != "role"} | {"person": "adam"}
    assert one(who=WHOEVER) == {k: v for k, v in was.items() if k != "role"}
    assert "sla" not in one(minutes=0) and "escalate_to" not in one(late=STAYS)
    assert one(who="role:ghost", late="ghost", minutes=-5) == was


def test_what_is_missing_guessed_or_cant_be_done() -> None:
    _, [note], _ = made(ch("add", title="Check", after="triage", minutes=30, guessed=["minutes", "who"]))
    assert note["missing"] == ["who"] and note["guessed"] == ["minutes"]
    assert made(ch("add", title="Brief", after=FIRST, who="agent:seer"))[1][0]["missing"] == ["minutes", "late"]
    names, done, out = made(ch("add", title="Wait", minutes=10**7), ch("change", "triage", who="role:ghost"),
                            ch("move", "triage", after="ghost"), ch("move", "triage", after="triage"), ch("remove", "triage"),
                            ch("remove", "respond"), ch("remove", "wait"))
    assert names == ["wait"] and [n["do"] for n in done] == ["add", "remove", "remove"]
    assert out == ["a time longer than a year (add Wait)", "change triage", "move triage", "move triage", "remove wait"]


def test_spell() -> None:
    assert [spell(m) for m in (0.2, 30, 90, 120, 1440, 2880, 1500)] == ["1m", "30m", "90m", "2h", "1d", "2d", "25h"]


@pytest.mark.parametrize(("process", "text", "refuses", "status"), [
    ("alarm", " ", None, 422), ("alarm", "x" * 2001, None, 422), ("nope", "x", None, 404),
    ("alarm", "x", (409, "changed since"), 409), ("alarm", "x", (422, "31 steps"), 422), ("alarm", "x", (403, "no setup"), 502)])
def test_over_http(process: str, text: str, refuses: tuple[int, str] | None, status: int) -> None:
    d = Dispatch()
    d.refuses = refuses
    svc, _ = seer(d, ch("remove", "respond"))
    with TestClient(create_app(svc.cfg, svc)) as c:
        r = c.post("/drafts/process", json={"process": process, "text": text})
        assert r.status_code == status and (not refuses or refuses[1] in r.json()["detail"])


async def test_what_cant_be_changed_and_no_dispatch() -> None:
    d = Dispatch()
    d.process["can_change"] = False
    with pytest.raises(ValueError, match="can't be changed"):
        await seer(d)[0].draft_process("alarm", "x")
    with pytest.raises(DraftError, match="dispatch.url"):
        await SeerService(config(), Database("memory"), MemoryBus("seer", "lake")).draft_process("alarm", "x")
