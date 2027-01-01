"""What people learned from their cases, remembered and found for the next one like it (areed145/relay#59)."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

import httpx
import pytest

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.learn import Learner
from seer.news import Bell
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config

COLD: dict[str, Any] = {
    "id": "ret_1", "case_id": "case_1", "title": "Kitchen is 51 °F", "process": "cold", "alarm": "kitchen-cold",
    "entities": ["ent_KITCHEN"], "lesson": "Check the garage breaker first", "why": "It tripped", "by": "adam",
}  # fmt: skip


def case(n: int, title: str, alarm: str | None = None, entity: str | None = None) -> dict[str, Any]:
    data = {"record": alarm} if alarm else {}
    return {"id": f"case_{n}", "title": title, "entities": [entity] if entity else [], "data": data}


class Dispatch:
    def __init__(self) -> None:
        self.said: list[dict[str, Any]] = [COLD]  # newest first
        self.status = 200
        self.asked: list[int] = []
        rows = [
            case(1, "Kitchen is 51 °F", "kitchen-cold", "ent_KITCHEN"),
            case(2, "Kitchen is 48 °F", "kitchen-cold", "ent_KITCHEN"),
            case(3, "Loft is 47 °F", "kitchen-cold", "ent_LOFT"),
            case(4, "Kitchen door is open", "door-left-open", "ent_DOOR"),
            case(5, "Replace the garage filter"),
        ]
        self.cases = {c["id"]: c for c in rows}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        if self.status != 200:
            return httpx.Response(self.status)
        if req.url.path == "/retrospectives":
            self.asked.append(int(req.url.params["limit"]))
            return httpx.Response(200, json=self.said[: self.asked[-1]])
        found = self.cases.get(req.url.path.removeprefix("/cases/"))
        return httpx.Response(200, json=found) if found else httpx.Response(404)


@pytest.fixture
def dispatch() -> Dispatch:
    return Dispatch()


@pytest.fixture
def svc(dispatch: Dispatch) -> SeerService:
    cfg = config(dispatch={"url": "http://dispatch"})
    links = Connections(cfg, httpx.MockTransport(dispatch))
    return SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), links=links)


async def test_a_retrospective_becomes_a_lesson_once(svc: SeerService, dispatch: Dispatch) -> None:
    learner = Learner(svc)
    [first] = await learner.once()
    x = svc.knowledge.get(first)
    assert x.title == "Kitchen is 51 °F" and x.body == "Check the garage breaker first\n\nWhy it happened: It tripped"
    assert (x.tags, x.entities, x.origin) == (["kitchen-cold"], ["ent_KITCHEN"], "case_1")
    assert await learner.once() == [] and await Learner(svc).once() == []
    await svc.outbox.flush()
    assert isinstance(svc.bus, MemoryBus)
    [e] = svc.bus.published
    assert e.kind == "agents.lesson.added" and e.data["source"] == "case_1" and e.entities == ["ent_KITCHEN"]


async def test_one_written_again_changes_its_lesson(svc: SeerService, dispatch: Dispatch) -> None:
    learner = Learner(svc)
    [first] = await learner.once()
    svc.update_lesson(first, tags=["kitchen-cold", "breaker"])
    dispatch.said = [COLD | {"id": "ret_2", "lesson": "Check both breakers", "why": ""}]
    assert await learner.once() == [first]
    assert svc.knowledge.get(first).tags == ["kitchen-cold", "breaker"], "what a person added stays"
    assert svc.knowledge.get(first).body == "Check both breakers" and len(svc.knowledge.all()) == 1


async def test_a_lesson_a_person_deleted_stays_deleted_until_they_write_another(svc: SeerService, dispatch: Dispatch) -> None:
    learner = Learner(svc)
    [first] = await learner.once()
    svc.delete_lesson(first)
    assert await learner.once() == [] and svc.knowledge.all() == []
    dispatch.said = [COLD | {"id": "ret_2"}]
    [second] = await learner.once()
    assert second != first and [x.id for x in svc.knowledge.all()] == [second]


async def test_it_catches_up_on_all_of_them(svc: SeerService, dispatch: Dispatch) -> None:
    dispatch.said = [COLD | {"id": f"ret_{n}", "case_id": f"case_{n}"} for n in range(50, 0, -1)]
    learner = Learner(svc)
    assert len(await learner.once()) == 50 and dispatch.asked == [1000]
    dispatch.said.insert(0, COLD | {"id": "ret_51", "case_id": "case_51"})
    assert len(await learner.once()) == 1 and dispatch.asked[1:] == [20]
    dispatch.said[:0] = [COLD | {"id": f"ret_{n}", "case_id": f"case_{n}"} for n in range(90, 60, -1)]
    assert len(await learner.once()) == 30 and dispatch.asked[2:] == [20, 1000]
    dispatch.said.insert(40, COLD | {"id": "ret_late", "case_id": "case_late"})  # its site was cut off
    assert await learner.once() == []
    learner.next_all = 0
    assert len(await learner.once()) == 1


async def test_a_dispatch_without_them_is_said_once(
    svc: SeerService, dispatch: Dispatch, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    dispatch.status, naps = 404, 0

    async def wait(_: Bell, more: bool) -> None:
        nonlocal naps
        assert more  # it is tried again soon
        naps += 1
        if naps == 3:
            raise KeyboardInterrupt

    monkeypatch.setattr(Bell, "wait", wait)
    with caplog.at_level(logging.WARNING), pytest.raises(KeyboardInterrupt):
        await Learner(svc).run()
    assert [r.getMessage() for r in caplog.records if r.name == "seer.learn"] == [
        "Seer can't learn from Dispatch's retrospectives, and keeps trying: this Dispatch keeps no retrospectives"
    ]


async def test_the_next_case_like_it_shows_the_lesson(svc: SeerService) -> None:
    [first] = await Learner(svc).once()

    async def shown(case_id: str) -> list[tuple[str, str]]:
        return [(x.id, x.why) for x in await svc.lessons_for(case_id)]

    assert await shown("case_2") == [(first, "it is from the same alarm")]
    assert await shown("case_3") == [(first, "it is from the same alarm, about something else")]
    assert await shown("case_1") == [], "a case doesn't show what it taught itself"
    assert await shown("case_4") == [], "one word in common isn't enough"
    general = svc.add_lesson("Garage filter sizes", "It takes a 16x25.")
    svc.add_lesson("Garage breaker labels", "They are on the lid. Replace the filter.")
    assert await shown("case_5") == [(general.id, "its words match")]


@pytest.mark.parametrize("away", ["not set up", "refuses", "hangs"])
async def test_without_lattice_a_lesson_about_something_else_is_not_shown(
    dispatch: Dispatch, monkeypatch: pytest.MonkeyPatch, away: str
) -> None:
    async def answer(req: httpx.Request) -> httpx.Response:
        if req.url.host == "dispatch":
            return dispatch(req)
        if away == "hangs":
            await asyncio.sleep(60)
        return httpx.Response(503)

    monkeypatch.setattr("seer.recall.SOON", 0.05)
    lattice = {} if away == "not set up" else {"lattice": {"url": "http://lattice", "namespace": "home"}}
    cfg = config(dispatch={"url": "http://dispatch"}, **lattice)
    svc = SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), links=Connections(cfg, httpx.MockTransport(answer)))
    svc.add_lesson("Front door is open", "The latch sticks", entities=["ent_FRONT"])
    same = svc.add_lesson("It sticks", "Push it", entities=["ent_DOOR"])
    assert [x.id for x in await svc.lessons_for("case_4")] == [same.id]


async def test_the_same_alarm_comes_before_the_same_entity(svc: SeerService) -> None:
    other = svc.add_lesson("Kitchen is painted, kitchen is new", "The kitchen", entities=["ent_KITCHEN"])
    [first] = await Learner(svc).once()
    assert [x.id for x in await svc.lessons_for("case_2")] == [first, other.id]
    ans = await svc.ask("What about it?", entities=["ent_LOFT"], context={"record": "kitchen-cold"})
    assert ans.lessons == [first], "an answer finds it too"


async def test_a_look_into_a_case_lists_it_but_not_on_its_own_case(svc: SeerService, dispatch: Dispatch) -> None:
    await Learner(svc).once()
    for case_id, n in (("case_2", 1), ("case_1", 0)):
        dispatch.cases[case_id]["opened"] = "2026-12-26T10:00:00+00:00"
        inv = await svc.investigate(case_id)
        assert len([e for e in inv.evidence if e.kind == "lesson"]) == n


async def test_over_http(svc: SeerService, dispatch: Dispatch) -> None:
    await Learner(svc).once()
    app = create_app(svc.cfg, svc, start=False)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://s") as http:
        [x] = (await http.get("/cases/case_2/lessons")).json()
        assert x["why"] == "it is from the same alarm" and x["source"] == "case_1"
        assert (await http.get("/cases/nope/lessons")).status_code == 404
        assert (await http.get("/api/info")).json()["learns"] is True
        dispatch.status = 500
        assert (await http.get("/cases/case_2/lessons")).status_code == 502
        svc.cfg.dispatch.url = None
        assert (await http.get("/cases/case_2/lessons")).status_code == 422
