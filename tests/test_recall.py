"""Lessons picked by the entities they name and how those connect (relay#104)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from seer.bus import MemoryBus
from seer.db import Database
from seer.models import RecalledLesson
from seer.providers import prompt
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config

QUESTION = "What do we know about this alarm and the equipment it names?"
# unit -> station -> well: a unit's trip drops the station's header, and every well on it
UP = {"well": ["station", "unit"], "station": ["unit"], "unit": [], "other": []}
DOWN = {"unit": ["station", "well"], "station": ["well"], "well": [], "other": []}


class Fake:
    """Lattice and Dispatch, as recall reads them."""

    def __init__(self) -> None:
        self.in_alarm: set[str] = set()
        self.began: dict[str, Any] = {}  # of the case about what is in alarm
        self.more: list[dict[str, Any]] = []  # other open cases about it
        self.dispatch_down = False
        self.case: dict[str, Any] = {}
        self.lattice_down = False
        self.asked: list[str] = []
        self.wells = 0  # more of them on the station than Lattice lists
        self.lists = 3
        self.merged: dict[str, str] = {}
        self.space = "field"  # the namespace that has all of this

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.asked.append(str(req.url))
        if req.url.host == "dispatch":
            if self.dispatch_down:
                raise httpx.ConnectError("down")
            if req.url.path == "/cases/case_2":
                return httpx.Response(200, json=self.case)
            assert req.url.params["state"] == "open"
            alarms = [*self.more, {"id": "case_1", **self.began}]
            return httpx.Response(200, json=alarms if req.url.params["entity"] in self.in_alarm else [])
        if self.lattice_down:
            raise httpx.ConnectError("down")
        if req.url.path == "/api/":
            return httpx.Response(200, json={"namespaces": [{"name": n} for n in dict.fromkeys(["field", self.space])]})
        space, eid = req.url.path.split("/")[3], req.url.path.split("/")[5]
        if space != self.space:
            return httpx.Response(404)
        if eid not in UP and eid not in self.merged:
            return httpx.Response(404)
        if not req.url.path.endswith("/impact"):
            return httpx.Response(200, json={"id": eid, "name": f"field/{eid}"})
        down = req.url.params["direction"] == "downstream"
        eid = self.merged.get(eid, eid)
        rows = (DOWN if down else UP)[eid]
        if self.wells and eid == "station" and down:
            rows = [f"well-{i}" for i in range(self.wells)]
        return httpx.Response(200, json={"root": eid, "truncated": len(rows) > self.lists,
                                         "entities": [{"id": e, "name": f"field/{e}"} for e in rows[: self.lists]]})


def seer(fake: Fake, **kw: Any) -> SeerService:
    cfg = config(lattice={"url": "http://lattice", "namespace": "field"}, dispatch={"url": "http://dispatch"}, **kw)
    s = SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), links=Connections(cfg, httpx.MockTransport(fake)))
    s.add_lesson("When the station trips, every well alarms", "Know the equipment: an alarm on a well is a symptom.",
                 entities=["station"])
    return s


async def test_a_thing_in_another_namespace_is_found_there() -> None:
    """One Lattice can hold several projects, and a case can be about any of them (areed145/relay#452)."""
    fake = Fake()
    fake.space = "airfield"
    near = await seer(fake).links.around(["well"])
    assert near and near.upstream == {e: f"field/{e}" for e in UP["well"][:3]}


async def test_the_other_namespaces_are_asked_only_for_what_the_configured_one_lacks() -> None:
    fake = Fake()
    await seer(fake).links.around(["well"])
    assert fake.asked and all("/api/ns/field/" in u for u in fake.asked)


async def test_an_upstream_lesson_applies_only_while_upstream_is_in_alarm() -> None:
    fake = Fake()
    s = seer(fake)
    ans = await s.ask(QUESTION, entities=["well"])
    assert ans.lessons == [] and ans.recalled[0]["applies"] is False
    assert "Not used: When the station trips" in ans.text
    assert "field/station, which is upstream of this but has no open alarm" in ans.text
    fake.in_alarm = {"station"}
    ans = await s.ask(QUESTION, entities=["well"])
    assert len(ans.lessons) == 1 and "upstream of this and in alarm" in ans.recalled[0]["why"]


async def test_a_root_the_source_named_counts_as_in_alarm() -> None:
    fake = Fake()
    ans = await seer(fake).ask(QUESTION, entities=["well"], context={"root_entity": "station"})
    assert len(ans.lessons) == 1 and not any("dispatch/cases" in a for a in fake.asked)


@pytest.mark.parametrize(
    ("well", "station", "applies"),
    [
        ("2026-12-26 17:49:00+00:00", "2026-12-26T21:05:00+00:00", False),  # its own fault, three hours before the trip
        ("2026-12-26 21:20:00+00:00", "2026-12-26T21:05:00+00:00", True),
        ("2026-12-26 21:00:00+00:00", "2026-12-26T21:05:00+00:00", True),  # the station's alarm waits longer before it goes off
    ],
)
async def test_a_trip_is_not_the_cause_of_what_was_wrong_before_it(well: str, station: str, applies: bool) -> None:
    fake = Fake()
    fake.in_alarm = {"station"}
    fake.began = {"opened": "2026-12-26T21:06:00+00:00", "data": {"started": station}}
    fake.case = {"id": "case_2", "title": "Casing pressure is low", "entities": ["well"], "opened": "2026-12-26T21:30:00+00:00",
                 "data": {"started": well}}
    s = seer(fake)
    assert [x.applies for x in await s.lessons_for("case_2")] == ([True] if applies else [])
    ans = await s.ask(QUESTION, entities=["well"], context={"started": well})
    assert ans.recalled[0]["applies"] is applies and (applies or "went into alarm after it" in ans.recalled[0]["why"])
    ans = await s.ask(QUESTION, entities=["well"], case_id="case_2")  # as Conn and an agent ask: only the case's id
    assert ans.recalled[0]["applies"] is applies
    ans = await s.ask(QUESTION, entities=["well"], context={"started": well, "root_entity": "station"})
    assert ans.recalled[0]["applies"] is True  # Sigint says that it is


async def test_a_job_on_the_station_is_not_its_alarm() -> None:
    fake = Fake()
    fake.in_alarm = {"station"}
    fake.more = [{"id": "case_0", "opened": "2026-12-20T08:00:00+00:00", "data": {}}]  # "Repaint the skid"
    fake.began = {"data": {"started": "2026-12-26T21:05:00+00:00", "alert_id": "a-1"}}
    ans = await seer(fake).ask(QUESTION, entities=["well"], context={"started": "2026-12-26T17:49:00+00:00"})
    assert ans.recalled[0]["applies"] is False
    trip = {"started": "2026-12-26T17:40:00+00:00", "_source": {"kind": "field.unit.tripped"}}  # an event that is no alert
    fake.more.append({"id": "case_00", "data": trip})
    ans = await seer(fake).ask(QUESTION, entities=["well"], context={"started": "2026-12-26T17:49:00+00:00"})
    assert ans.recalled[0]["applies"] is True


async def test_a_question_about_a_case_is_answered_while_dispatch_is_away() -> None:
    fake = Fake()
    fake.case = {}
    fake.dispatch_down = True
    ans = await seer(fake).ask(QUESTION, entities=["well"], case_id="case_2")
    assert ans.recalled[0]["applies"] is False


async def test_order_is_same_entity_then_connected_then_words() -> None:
    s = seer(Fake(), lessons_per_answer=4)
    s.add_lesson("Alarm equipment equipment equipment alarm", "alarm equipment names", tags=["alarm", "equipment"])
    s.add_lesson("Unit trips on hot days", "Check the fans.", entities=["unit"])
    s.add_lesson("Another equipment alarm", "Elsewhere.", entities=["other"])
    ans = await s.ask(QUESTION, entities=["unit"])
    assert [r["title"].split()[0] for r in ans.recalled] == ["Unit", "When", "Alarm", "Another"]
    assert [r["why"] for r in ans.recalled][:2] == ["it is about the same entity",
                                                    "it is about field/station, which this affects"]
    assert ans.recalled[3]["applies"] is False and len(ans.lessons) == 3
    s.cfg.lessons_per_answer = 0
    assert (await s.ask(QUESTION, entities=["unit"])).recalled == []


async def test_a_well_past_the_ones_lattice_lists_still_counts_as_affected(monkeypatch: pytest.MonkeyPatch) -> None:
    """seer#56: the station feeds more wells than Lattice lists, so Seer asks the other way round."""
    fake = Fake()
    fake.wells = 5
    for i in range(5):
        monkeypatch.setitem(UP, f"well-{i}", ["station"])
    fake.case = {"id": "case_2", "title": "Discharge pressure is low", "entities": ["station"], "data": {}}
    s = seer(fake)
    s.delete_lesson(s.knowledge.all()[0].id)
    s.add_lesson("It freezes first", "Close its choke before the rest.", entities=["well-4"])
    s.add_lesson("Paint the shed", "Blue.", entities=["other"])
    [x] = await s.lessons_for("case_2")
    assert (x.title, x.why) == ("It freezes first", "it is about field/well-4, which this affects")
    fake.asked.clear()
    fake.wells = 3  # it lists them all, so there is nothing more to ask
    assert await s.lessons_for("case_2") == [] and not any("other" in a or "well-4" in a for a in fake.asked)


async def test_a_well_whose_name_cannot_be_read_is_still_connected(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Fake()
    fake.wells = 5
    monkeypatch.setitem(UP, "well-4", ["station"])
    s = seer(fake)
    s.links = Connections(s.cfg, httpx.MockTransport(
        lambda r: fake(r) if r.url.path.endswith("/impact") else httpx.Response(200, text="{")))
    s.add_lesson("It freezes first", "Close its choke.", entities=["well-4"])
    [x] = [r for r in (await s.ask(QUESTION, entities=["station"])).recalled if "freezes" in r["title"]]
    assert (x["why"], x["applies"]) == ("it is about well-4, which this affects", True)


async def test_a_lesson_names_what_the_thing_was_merged_into() -> None:
    fake = Fake()
    fake.merged = {"old-station": "station"}
    [x] = (await seer(fake).ask(QUESTION, entities=["old-station"])).recalled
    assert x["why"] == "it is about the same entity"


async def test_what_lattice_left_out_is_unknown_when_it_cannot_be_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = Fake()
    fake.wells = 5
    ask = fake.__call__

    def away(req: httpx.Request) -> httpx.Response:
        if "/well-4" in req.url.path:
            raise httpx.ConnectError("down")
        return ask(req)

    s = seer(fake)
    s.links = Connections(s.cfg, httpx.MockTransport(away))
    s.add_lesson("Alarm equipment freezes first", "Close its choke.", entities=["well-4"])
    [x] = [r for r in (await s.ask(QUESTION, entities=["station"])).recalled if "freezes" in r["title"]]
    assert (x["why"], x["applies"]) == ("its words match", True)  # as when Lattice says nothing at all


async def test_without_lattice_lessons_go_by_entity_and_words() -> None:
    fake = Fake()
    fake.lattice_down = True
    ans = await seer(fake).ask(QUESTION, entities=["well"])
    assert len(ans.lessons) == 1 and ans.recalled[0]["why"] == "its words match"


def test_the_model_is_told_why() -> None:
    x = RecalledLesson.model_validate({"id": "lsn_1", "title": "T", "body": "B", "created": "2026-12-20T00:00:00Z",
                                       "updated": "2026-12-20T00:00:00Z", "why": "it is about X", "applies": False})
    assert "May not apply: it is about X" in prompt("q", [x], {})
    assert "Picked because it is about X" in prompt("q", [x.model_copy(update={"applies": True})], {})
    assert json.loads(x.model_dump_json())["why"]
