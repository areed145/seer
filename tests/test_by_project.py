"""One project at a time (areed145/relay#555): which project each answer, lesson and investigation is part of."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from seer.app import create_app
from seer.bus import MemoryBus
from seer.by_project import Sorter
from seer.console import Server
from seer.db import Database
from seer.methods import Example, Inputs, Method
from seer.providers import AnthropicProvider
from seer.recall import Connections
from seer.service import SeerService
from seer.tui import Ask, SeerConsole

from .conftest import config
from .test_tools import Scripted, text, use


class ChokeIn(Inputs):
    cv: float


CHOKE = Method("choke", "A choke", ChokeIn, lambda x: {"value": x.cv, "says": "."}, "-", "-", "-", (Example("", {}, {}),))

THINGS = {"home": ["ent_BOILER"], "field": ["ent_WELL"], "attic": ["ent_BOX"]}
PROJECTS = [
    {"name": "home", "sites": ["lake", "hewie"], "exercise": False, "own": True, "open": 2, "urgent": 1},
    {"name": "field", "sites": ["northfield"], "exercise": True, "own": False, "open": 9, "urgent": 0},
]
CASES: dict[str, dict[str, Any]] = {
    "case_house": {"id": "case_house", "title": "Cold", "data": {"site": "hewie"}, "entities": []},
    "case_well": {"id": "case_well", "title": "Trip", "data": {"site": "northfield"}, "entities": []},
    "case_far": {"id": "case_far", "title": "Far", "data": {"_source": {"site": "northfield"}}, "site": "lake", "entities": []},
    "case_thing": {"id": "case_thing", "title": "No site", "data": {}, "entities": ["ent_WELL"]},
}


AT = "2026-12-28T00:00:00Z"
COMMANDS = [{"id": f"cmd_{p}", "action": "fan.start", "target": f"ent_{p}", "requested_by": "jo", "reason": p, "params": {},
             "state": "succeeded", "created": AT} for p in ("home", "field")]  # fmt: skip


class Pieces:
    """Lattice and Dispatch."""

    def __init__(self) -> None:
        self.away: set[str] = set()
        self.asked: list[str] = []
        self.open: dict[str, list[dict[str, Any]]] = {}  # each project's cases

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.asked.append(req.url.path)
        if req.url.host in self.away:
            raise httpx.ConnectError("refused")
        path = req.url.path.strip("/").split("/")
        if req.url.host in ("relay", "sigint"):
            return httpx.Response(200, json=PROJECTS)
        if req.url.host == "dispatch":
            if path == ["api", "projects"]:
                return httpx.Response(200, json=PROJECTS)
            if path[0] == "cases" and len(path) == 2:
                return httpx.Response(200, json=CASES[path[1]]) if path[1] in CASES else httpx.Response(404)
            if path == ["cases"] and "entity" not in req.url.params:
                its = req.url.params.get("project")
                return httpx.Response(200, json=[c for p, cs in self.open.items() if its in (None, p) for c in cs])
            return httpx.Response(200, json=[])
        if req.url.host == "helm":
            its = req.url.params.get("project")
            return httpx.Response(200, json=[c for c in COMMANDS if its in (None, c["reason"])])
        if path == ["api"]:
            return httpx.Response(200, json={"namespaces": [{"name": n} for n in THINGS]})
        if path[4] not in THINGS[path[2]]:
            return httpx.Response(404)
        return httpx.Response(200, json={"id": path[4], "name": path[4], "root": path[4], "entities": [], "truncated": False})


def seer(pieces: Pieces, db: Database | None = None, **kw: Any) -> SeerService:
    links = {"lattice": {"url": "http://lattice"}, "dispatch": {"url": "http://dispatch"}}
    cfg = config(**links | kw)
    reads = Connections(cfg, httpx.MockTransport(pieces))
    return SeerService(cfg, db or Database("memory"), MemoryBus("seer", "lake"), links=reads)


async def names(svc: SeerService, project: str) -> set[str]:
    return {a.question for a in svc.answers(where=await svc.projects.where(project))}


async def test_an_answer_is_of_the_project_it_is_about() -> None:
    svc = seer(Pieces())
    await svc.ask("boiler", entities=["ent_BOILER"], project="field")  # what it is about, not where they were looking
    await svc.ask("well", entities=["ent_WELL"])
    await svc.ask("both", entities=["ent_WELL", "ent_BOILER"])
    await svc.ask("house case", case_id="case_house")
    await svc.ask("well case", case_id="case_well")
    await svc.ask("case with no site", case_id="case_thing")
    await svc.ask("case from a site's own event", case_id="case_far")
    await svc.ask("nothing named, at the field", project="field")
    await svc.ask("nothing named")
    await svc.ask("unknown", entities=["ent_GONE"])
    await svc.ask("in Lattice, and no project here", entities=["ent_BOX"])
    assert await names(svc, "field") == {"well", "well case", "case with no site", "case from a site's own event",
                                         "nothing named, at the field"}
    house = {"boiler", "both", "house case", "nothing named", "unknown", "in Lattice, and no project here"}
    assert await names(svc, "home") == house and await names(svc, "nobody") == set()
    assert svc.answers(where=await svc.projects.where("field"), limit=1)[0].project == "field"
    said = {a.question: e["data"].get("namespace") for a in svc.answers() for e in svc.outbox.history(a.id)}
    assert said["well"] == "field" and said["boiler"] == "home"  # so that Relay can sort the message too


async def test_a_lesson_is_sorted_a_moment_later_and_again_when_it_changes() -> None:
    svc = seer(Pieces())
    well = svc.add_lesson("A well", "b", entities=["ent_WELL"])
    learned = svc.add_lesson("Learned from a case", "b", origin="case_well")
    house = svc.add_lesson("A boiler", "b", origin="the plumber")
    assert {x.id for x in svc.knowledge.all(where=await svc.projects.where("home"))} == {well.id, learned.id, house.id}  # not yet
    assert await Sorter(svc).once() == 3 and await Sorter(svc).once() == 0
    field = await svc.projects.where("field")
    assert {x.id for x in svc.knowledge.all(where=field)} == {well.id, learned.id}
    assert [x.id for x in svc.knowledge.search("boiler well", where=field)] == [well.id]
    svc.update_lesson(well.id, title="Still a well")
    assert svc.knowledge.get(well.id).project == "field"
    svc.update_lesson(well.id, entities=["ent_BOILER"])
    assert svc.knowledge.get(well.id).project is None and await Sorter(svc).once() == 1
    assert svc.knowledge.get(well.id).project == "home"


async def test_what_cannot_be_placed_while_a_piece_is_away_is_placed_later() -> None:
    pieces = Pieces()
    svc = seer(pieces)
    assert [p["name"] for p in await svc.projects.listed()] == ["home", "field"]
    pieces.away = {"lattice", "dispatch"}
    await svc.ask("well", entities=["ent_WELL"])
    assert await names(svc, "home") == {"well"} and svc.answers()[0].project is None  # shown, not lost
    svc.projects.read_at = None
    assert [p["name"] for p in await svc.projects.listed()] == ["home", "field"]  # as it had them
    assert await Sorter(svc).once() == 0
    pieces.away = set()
    assert await Sorter(svc).once() == 1 and await names(svc, "field") == {"well"}


async def test_the_projects_come_from_dispatch_or_else_from_lattice() -> None:
    svc = seer(Pieces())
    home, field = await svc.projects.listed()
    assert home == {"name": "home", "sites": ["lake", "hewie"], "exercise": False, "own": True, "open": 0, "urgent": 0}
    assert field["exercise"] and not field["own"] and field["open"] == 0  # its cases are Dispatch's to count
    alone = seer(Pieces(), dispatch={})
    assert [p["name"] for p in await alone.projects.listed()] == ["home", "field", "attic"]
    neither = seer(Pieces(), dispatch={}, lattice={})
    assert [(p["name"], p["sites"]) for p in await neither.projects.listed()] == [("home", ["lake"])]


async def test_without_dispatch_relay_or_sigint_says_what_is_an_exercise() -> None:
    for knows in ({"relay_api": {"url": "http://relay"}}, {"sigint": {"url": "http://sigint"}}):
        alone = seer(Pieces(), dispatch={}, **knows)
        got = {p["name"]: (p["exercise"], p["sites"]) for p in await alone.projects.listed()}
        assert got == {"home": (False, ["lake", "hewie"]), "field": (True, ["northfield"]), "attic": (False, [])}
    pieces = Pieces()
    pieces.away = {"relay"}
    both = seer(pieces, dispatch={}, relay_api={"url": "http://relay"}, sigint={"url": "http://sigint"})
    assert [p["exercise"] for p in await both.projects.listed()] == [False, True, False]  # the next one says
    pieces.away = {"relay", "sigint"}
    both.projects.read_at = None
    assert [p["exercise"] for p in await both.projects.listed()] == [False, True, False]  # as they last said


# -- whose lessons an answer gets --------------------------------------------------------------------------------
def taught(svc: SeerService) -> dict[str, str]:
    """A lesson at each project that the word \"wanders\" finds."""
    return {
        "boiler": svc.add_lesson("A boiler that wanders", "b", entities=["ent_BOILER"]).id,
        "well": svc.add_lesson("A well that wanders", "b", entities=["ent_WELL"]).id,
        "house": svc.add_lesson("Whatever wanders at the house", "b", project="home").id,
        "field": svc.add_lesson("Whatever wanders at the field", "b", project="field").id,
    }


async def test_an_answer_gets_only_its_own_projects_lessons() -> None:
    svc = seer(Pieces())
    ids = taught(svc)

    async def got(**asked: Any) -> set[str]:
        ans = await svc.ask("It wanders", **asked)
        return {name for name, i in ids.items() if i in {x["id"] for x in ans.recalled}}

    house, field = {"boiler", "house"}, {"well", "field"}
    assert await got(project="home") == house and await got(project="field") == field
    assert await got() == house  # about nothing in particular, so this node's own
    assert await got(entities=["ent_BOILER"], project="field") == house and await got(entities=["ent_WELL"]) == field
    assert await got(case_id="case_well") == field
    assert await got(entities=["ent_WELL", "ent_BOILER"]) == house | {"well"}  # they named the well themselves


async def test_a_case_gets_only_its_own_projects_lessons(monkeypatch: pytest.MonkeyPatch) -> None:
    svc = seer(Pieces())
    ids = taught(svc)
    monkeypatch.setitem(CASES, "case_well", CASES["case_well"] | {"title": "Whatever wanders", "opened": "2026-12-28T00:00:00Z"})
    assert {x.id for x in await svc.lessons_for("case_well")} <= {ids["well"], ids["field"]}
    inv, text, _ = await svc.look_into("case_well", asked_by="test")
    found = {e.ref for e in inv.evidence if e.kind == "lesson"}
    assert ids["field"] in found and not found & {ids["boiler"], ids["house"]} and "at the house" not in text


async def test_an_investigation_names_only_its_own_projects_cases_and_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(CASES, "case_well", CASES["case_well"] | {"state": "open", "opened": AT})
    pieces = Pieces()
    for p in ("home", "field"):
        pieces.open[p] = [{"id": f"case_{p}", "title": f"At {p}", "state": "open", "opened": AT, "entities": []}]
    svc = seer(pieces, helm={"url": "http://helm"})
    inv, _, _ = await svc.look_into("case_well", asked_by="test")
    assert {e.ref for e in inv.evidence if e.kind in ("other case", "command")} == {"case_field", "cmd_field"}
    monkeypatch.setitem(CASES, "case_well", CASES["case_well"] | {"entities": ["ent_NEW"]})
    pieces.away = {"lattice"}  # so nobody can say what this is part of
    inv, _, _ = await svc.look_into("case_well", asked_by="test")
    assert not [e for e in inv.evidence if e.kind in ("other case", "command")]
    assert inv.unread["other cases"] == inv.unread["commands"] == "Seer can't tell yet which project this case is part of"


async def test_seer_looks_into_and_learns_from_only_the_projects_it_is_told(caplog: pytest.LogCaptureFixture) -> None:
    from seer.db import iso, now
    from seer.investigate import Investigator
    from seer.lesson_drafts import LessonDrafter

    pieces, at = Pieces(), iso(now())
    more = {"priority": "high", "opened": at, "closed": at, "state": "open"}
    field = [CASES[c] | more for c in ("case_well", "case_far", "case_thing")]
    pieces.open = {"home": [CASES["case_house"] | more], "field": field}
    svc = seer(pieces, investigate={"projects": ["home"]}, draft_lessons={"projects": ["home"]})
    worker = Investigator(svc)
    assert [c["id"] for c in await worker.waiting()] == ["case_house"]
    pieces.asked.clear()
    assert [c["id"] for c in await worker.waiting()] == ["case_house"] and pieces.asked == ["/cases"]
    assert len(await Investigator(seer(pieces, investigate={})).waiting()) == 4
    assert len(await Investigator(seer(pieces, investigate={"projects": ["home", "field"]})).waiting()) == 4

    drafted: list[str] = []

    async def draft(case_id: str, *, asked_by: str) -> None:
        drafted.append(case_id)

    svc.lesson_drafts.draft = draft  # type: ignore[assignment,method-assign]
    for c in (c for its in pieces.open.values() for c in its):
        c["state"] = "closed"
    await LessonDrafter(svc).once()
    assert drafted == ["case_house"]

    worker = Investigator(seer(pieces, investigate={"projects": ["hme"]}))
    assert await worker.waiting() == [] == await worker.waiting()
    assert caplog.text.count("Dispatch has no project hme") == 1
    with pytest.raises(ValueError, match="at least 1"):
        config(dispatch={"url": "http://dispatch"}, investigate={"projects": []})


async def test_a_dispatch_without_projects_gives_none_rather_than_all() -> None:
    from seer.db import iso, now
    from seer.investigate import Investigator

    pieces = Pieces()
    case = CASES["case_well"] | {"priority": "high", "opened": iso(now()), "state": "open"}

    def older(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/api/projects":
            return httpx.Response(404)
        return httpx.Response(200, json=[case]) if req.url.path == "/cases" else pieces(req)

    svc = seer(older, investigate={"projects": ["home"]})  # type: ignore[arg-type]
    assert await Investigator(svc).waiting() == []


async def test_lessons_while_the_pieces_that_know_the_projects_are_away() -> None:
    pieces = Pieces()
    svc = seer(pieces)
    ids = taught(svc)
    assert await Sorter(svc).once() == 2
    late = svc.add_lesson("A pump that wanders", "b", entities=["ent_WELL"]).id
    pieces.away = {"lattice", "dispatch"}
    svc.projects._things.clear()

    async def got(**asked: Any) -> set[str]:
        return {x["id"] for x in (await svc.ask("It wanders", **asked)).recalled}

    assert await got(project="home") == {ids["boiler"], ids["house"]}  # it doesn't know the list yet, but what it kept says
    assert await got(entities=["ent_WELL"]) == {ids["well"], late}  # nobody can say whose it is: only what names the thing


async def test_a_seer_with_one_project_picks_by_words_while_lattice_is_away() -> None:
    pieces = Pieces()
    pieces.away = {"lattice", "dispatch"}
    svc = seer(pieces)
    said = svc.add_lesson("A boiler that wanders", "b", entities=["ent_BOILER"])
    ans = await svc.ask("It wanders", entities=["ent_PUMP"])
    assert [x["id"] for x in ans.recalled] == [said.id]


async def test_a_store_from_before_there_were_projects(tmp_path: Path) -> None:
    file = tmp_path / "seer.db"
    old = seer(Pieces(), Database(f"sqlite:///{file}"))
    await old.ask("well", entities=["ent_WELL"])
    old.add_lesson("A well", "b", entities=["ent_WELL"])
    old.db.close()
    with sqlite3.connect(file) as db:
        for table in ("seer_answers", "seer_lessons", "seer_investigations"):
            db.execute(f"ALTER TABLE {table} DROP COLUMN project")
    new = seer(Pieces(), Database(f"sqlite:///{file}"))
    assert await Sorter(new).once() == 2 and await names(new, "field") == {"well"}


def test_the_lists_take_a_project() -> None:
    svc = seer(Pieces())
    http = TestClient(create_app(svc.cfg, svc, start=False))
    assert [p["name"] for p in http.get("/api/projects").json()] == ["home", "field"]
    for n in range(3):
        http.post("/ask", json={"question": f"house {n}", "entities": ["ent_BOILER"]})
    http.post("/ask", json={"question": "well", "case_id": "case_well"})
    http.post("/ask", json={"question": "house 3"})
    assert [a["question"] for a in http.get("/answers?project=field&limit=1").json()] == ["well"]  # before the limit
    assert len(http.get("/answers?project=home").json()) == 4 and len(http.get("/answers").json()) == 5
    assert http.get("/answers?project=field&case_id=case_well").json()
    assert not http.get("/answers?project=home&case_id=case_well").json()
    made = http.post("/lessons", json={"title": "A well", "body": "b", "project": "field"}).json()
    assert made["project"] == "field" and [x["id"] for x in http.get("/lessons?project=field&q=well").json()] == [made["id"]]
    assert http.get("/lessons?project=home").json() == [] == http.get("/investigations?project=field").json()
    assert http.get("/answers?project=").status_code == 422


async def test_the_console_shows_one_project_at_a_time() -> None:
    svc = seer(Pieces())
    await svc.ask("Why is the boiler cold?", entities=["ent_BOILER"])
    await svc.ask("Why did the well trip?", entities=["ent_WELL"])
    app = SeerConsole(Server("http://seer", None, httpx.ASGITransport(app=create_app(svc.cfg, svc, start=False))), splash=False)
    async with app.run_test(size=(48, 34)) as p:
        await p.press("2")
        await p.pause(0.5)
        assert [r["question"] for r in app.rows["answers"]] == ["Why is the boiler cold?"]
        await p.press("N", "down", "enter")
        await p.pause(0.5)
        assert app.project == "field" and [r["question"] for r in app.rows["answers"]] == ["Why did the well trip?"]
        await p.press("a")
        assert isinstance(app.screen, Ask)
        await p.press(*"what now", "enter")  # about nothing in particular, so about where they are
        await p.pause(0.7)
        assert {r["question"] for r in app.rows["answers"]} == {"what now", "Why did the well trip?"}


async def test_a_seer_with_one_project_has_no_picker(svc: SeerService) -> None:
    app = SeerConsole(Server("http://seer", None, httpx.ASGITransport(app=create_app(svc.cfg, svc, start=False))), splash=False)
    async with app.run_test(size=(48, 34)) as p:
        await p.pause(0.4)
        await p.press("N")
        assert len(app.projects) == 1 and len(app.screen_stack) == 1


# -- methods: each project has its own (#73)
def scoped(monkeypatch: pytest.MonkeyPatch, *turns: list[Any]) -> tuple[SeerService, Scripted]:
    """Homes without a decline, a field with a package of its own."""
    from importlib.metadata import EntryPoint

    here = EntryPoint("choke", "tests.test_by_project:CHOKE", "seer.methods")
    object.__setattr__(here, "dist", SimpleNamespace(name="oil-gas"))
    monkeypatch.setattr("seer.methods.register.entry_points", lambda group: [here])
    cfg = config(dispatch={"url": "http://dispatch"}, lattice={"url": "http://lattice", "namespace": "home"},
                 methods={"home": {"without": ["decline"]}, "field": {"packages": ["oil-gas"]}})  # fmt: skip
    svc = SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), links=Connections(cfg, httpx.MockTransport(Pieces())))
    script = Scripted(*turns)
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=script)))
    return svc, script


async def test_a_model_is_offered_only_its_projects_methods(monkeypatch: pytest.MonkeyPatch) -> None:
    decline = {"rate": {"readings": [{"at": f"2026-0{i}-01", "value": 100 - i} for i in range(1, 9)]}}
    svc, script = scoped(monkeypatch, [use("method__decline", decline, 1)], [text("no")], [text("ok")], [text("ok")])
    ans = await svc.ask("Is it worn?", entities=["ent_BOILER"])
    assert not ans.steps[0]["ok"] and "no method 'decline'" in script.calls[1]["messages"][2]["content"][0]["content"]
    await svc.ask("Is it worn?", entities=["ent_WELL"])
    await svc.ask("Is it worn?", case_id="case_gone", entities=["ent_BOX"])  # of a project that the setup doesn't name
    house, field, attic = ({t["name"][8:] for t in script.calls[i]["tools"]} for i in (0, 2, 3))
    assert "spares" in house & field & attic
    assert ("decline" in house, "choke" in house) == (False, False)
    assert ("decline" in field, "choke" in field) == (True, True)
    assert ("decline" in attic, "choke" in attic) == (True, False)


async def test_a_project_can_do_without_one_method_of_a_package_it_has(monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _ = scoped(monkeypatch)
    svc.cfg.methods["field"].without = ["choke", "spares"]
    names = {m.name for m in svc.methods_of("field").all()}
    assert "decline" in names and not {"choke", "spares"} & names


async def test_whose_it_is_unknown_gets_what_all_have(monkeypatch: pytest.MonkeyPatch) -> None:
    svc, _ = scoped(monkeypatch)
    names = {m.name for m in svc.methods_of(None).all()}
    assert "spares" in names and not {"decline", "choke"} & names


async def test_a_person_sees_and_runs_a_projects_methods(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    svc, _ = scoped(monkeypatch)
    with TestClient(create_app(svc.cfg, svc)) as c:
        every = {m["name"]: m for m in c.get("/methods").json()}
        assert every["choke"]["projects"] == ["field"] and every["choke"]["package"] == "oil-gas"
        assert every["decline"]["projects"] == ["field"] and every["spares"]["projects"] == ["home", "field"]
        assert "choke" not in {m["name"] for m in c.get("/methods", params={"project": "home"}).json()}
        body = {"inputs": {"cv": 3}}
        assert c.post("/methods/choke", json=body, params={"project": "field"}).json()["value"] == 3
        r = c.post("/methods/choke", json=body, params={"project": "home"})
        assert r.status_code == 404 and "home isn't offered" in r.json()["detail"]
        assert c.post("/methods/choke", json=body).status_code == 200
    assert "names packages" not in caplog.text
    cfg = config(methods={"field": {"packages": ["gone"], "without": ["nothing"]}})
    SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"))
    assert "aren't installed or bring none: gone" in caplog.text and "there aren't: nothing" in caplog.text
