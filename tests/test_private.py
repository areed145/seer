"""A model isn't told who somebody is or where a home stands, and a person still reads it (#88)."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace
from typing import Any

import pytest
from fastmcp import FastMCP

from seer.bus import MemoryBus
from seer.config import PrivateConfig
from seer.db import Database, dumps
from seer.neighbors import Neighbor, Toolbox
from seer.private import OUT, People, Veil, VeiledTools
from seer.providers import AnthropicProvider
from seer.service import SeerService

from .conftest import config
from .test_investigate import House, Model, cause
from .test_investigate import build as investigator
from .test_process_drafts import Dispatch, ch
from .test_process_drafts import seer as drafter
from .test_tools import Scripted, text, use


def veil(*people: str, words: tuple[str, ...] = ()) -> Veil:
    return People(PrivateConfig(people=list(people), words=list(words))).veil()


def test_a_name_becomes_a_number_and_comes_back() -> None:
    v = veil("Ann Reed", "blee")
    said = v.hide("Ann Reed, ANN and ann.reed asked blee. Ann's phone, sensor.ann_phone and Reed.")
    assert said == "person 1, person 1 and person 1 asked person 2. person 1's phone, sensor.person_1_phone and person 1."
    assert v.show("Person 1 asked person 2, not person 3 or person 12") == "Ann Reed asked blee, not person 3 or person 12"
    assert v.show("sensor.person_1_phone, person_1") == "sensor.ann_phone, Ann Reed", "an id comes back as it was"


@pytest.mark.parametrize("same", ["The reed switch in the annex", "It will trip", "[lsn_01ANN] at 05:00", "Planned maintenance"])
def test_other_words_stay(same: str) -> None:
    assert veil("Ann Reed", "Will Stone").hide(same) == same


def test_a_name_that_is_a_word_counts_with_its_capital() -> None:
    assert veil("Will Stone").hide("Will said it will hold") == "person 1 said it will hold"


@pytest.mark.parametrize("place", [
    "1200 Main Street", "88 N Oak Hill Rd.", "4 Elm Ln, Springfield, TX 77005", "1200 Hill Dr", "Springfield, TX 77005",
    "29.7604, -95.3698", "latitude 29.7", "Latitude is now 29.76041", "lat=29.76", "ann@example.com", "(713) 555-0100",
    "+1 713-555-0100",
])  # fmt: skip
def test_places_and_ways_to_reach_somebody_are_left_out(place: str) -> None:
    assert veil().hide(f"It is at {place} now") == f"It is at {OUT} now"


@pytest.mark.parametrize("same", [
    "3 Hot Water Loop", "Compressor 2 Main Drive tripped", "Pump 3 Variable Frequency Drive fault", "Fan 1 VFD Drive at 57 Hz",
    "It read 80 psi. The road is wet", "57 psi near the road", "24 hours on the road", "1200 rpm at the road",
    "1.23456, 2.34567 bbl",
    "Serial 5552345678", "57 °F, below the limit of 60 °F", "2 Pump Dr", "from 12.5, 13.25 to 14.0", "2026-12-29T05:00:00+00:00",
    "It ran for as long as 3.5 hours", "The valve's position is 45.25 %", "It ended after 1,204 minutes",
])  # fmt: skip
def test_readings_stay(same: str) -> None:
    assert veil().hide(same) == same


def test_fields_say_who_and_where() -> None:
    people = People(PrivateConfig())
    row = {"by": "person:cdoe", "tasks": [{"assignee": "Dee Fox"}], "on_call": ["eva"], "actor": "agent:seer",
           "owner": "ent_01ABCDEFGHJKMNPQRSTVWXYZ12", "latitude": 29.7, "gps_accuracy": 12,
           "address": "The Old Mill 4", "position": 45}  # fmt: skip
    people.read(row)
    assert people.met == {"cdoe", "Dee Fox", "eva"}
    said = people.veil().hide_all(row)
    assert said["by"] == "person:person 1" and said["tasks"] == [{"assignee": "person 2"}] and said["on_call"] == ["person 3"]
    assert (said["latitude"], said["gps_accuracy"], said["address"], said["position"]) == (OUT, OUT, OUT, 45)
    assert (said["actor"], said["owner"]) == ("agent:seer", row["owner"])
    assert people.veil().hide_all({"home": {"eva": True}}) == {"home": {"person 1": True}}


def test_what_the_config_lists_is_left_out() -> None:
    assert veil(words=("Old Mill",)).hide("The old mill's pump") == f"The {OUT}'s pump"


async def test_an_investigation_names_nobody_to_the_model_and_everybody_to_a_person() -> None:
    model = Model([cause("inconclusive", "e1", cause="Person 1 turned it down", why="person 1 asked for it")])
    svc = investigator(House(), model)
    inv = await svc.investigate("case_1")
    [(read, schema)] = model.read
    assert "adam" not in (read + dumps(schema)).lower()
    assert "person 1 decided: Drive out" in read and "person 1 asked for climate.set_temperature" in read
    assert any("adam decided: Drive out" in e.text for e in inv.evidence)
    [h] = inv.hypotheses
    assert (h.cause, h.why, h.evidence) == ("adam turned it down", "adam asked for it", ["e1"])


async def test_a_draft_picks_a_person_by_number() -> None:
    d = Dispatch()
    svc, model = drafter(d, ch("add", after="triage", title="Check the house", who="person:person 1", minutes=30))
    got = await svc.draft_process("alarm", "After triage, have Adam check the house")
    [(_, read, schema)] = model.asked
    assert "adam" not in (read + dumps(schema)).lower() and "person:person 1" in read
    assert got.steps[1]["person"] == "adam"


async def test_a_question_and_what_its_tools_say() -> None:
    dispatch = FastMCP("dispatch")
    asked: list[str] = []

    @dispatch.tool(annotations={"readOnlyHint": True})
    def work_of(person: str) -> dict[str, Any]:
        """A person's work."""
        asked.append(person)
        return {"assignee": person, "handed_by": "gus", "note": "Gus is at 1200 Main Street", "latitude": 29.7}

    script = Scripted([use("dispatch__work_of", {"person": "person 1"}, 1)], [text("Person 1 has it from person 3.")])
    tools = Toolbox([Neighbor(name="dispatch", url="http://d/mcp")], transports={"dispatch": dispatch})
    svc = SeerService(config(private={"people": ["Ann Reed"]}), Database("memory"), MemoryBus("seer", "lake"), tools=tools)
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=script)))
    svc.add_lesson("The boiler drips", "Ann tightened the valve.")
    ans = await svc.ask("What of the boiler does Ann have?", context={"requested_by": "hal", "street": "Elm"}, asked_by="ann")
    await svc.tools.close()
    sent = json.dumps([c["messages"] for c in script.calls], default=str).lower()
    assert not [x for x in ("ann ", "ann\\", "gus", "hal\\", "elm", "main street", "29.7") if x in sent], sent
    assert asked == ["ann"], "the tool gets the sign-in name"
    assert ans.text == "Ann has it from gus." and ans.question == "What of the boiler does Ann have?"
    assert ans.steps[0]["args"] == {"person": "ann"}


async def test_a_name_is_known_after_a_restart() -> None:
    db = Database("memory")
    People(PrivateConfig(), db=db).read({"decided_by": "ida"})
    assert People(PrivateConfig(), db=db).veil().hide("Ida's pump") == "person 1's pump"


def met(row: Any) -> set[str]:
    people = People(PrivateConfig())
    people.read(row)
    return people.met


def test_what_is_no_person_is_not_taken_for_one() -> None:
    actors = [
        "trigger:low-space",
        "page:door-opened",
        "paging",
        "visits",
        "agent:seer",
        "work order 4711",
        "2026-12-29T05:00:00Z",
    ]
    assert met({"history": [{"actor": a} for a in actors], "caused_by": "a door", "approve_by": "noon"}) == set()
    people = People(PrivateConfig(not_people=["Front Desk"]))
    people.read([{"by": "front desk"}, {"by": "night shift"}, {"by": "home-assistant"}, {"by": "person.adam"}])
    assert people.met == {"night shift", "home-assistant", "adam"}
    assert people.veil().hide("At night the home is low. A person was at the front desk") == (
        "At night the home is low. A person was at the front desk")  # fmt: skip


def test_every_field_that_says_who() -> None:
    row = {"holder": "gus", "heard_by": "zoe", "settled_by": "pia", "people": [{"name": "Max Fox"}], "more": '{"done_by": "kim"}'}
    assert met(row) == {"gus", "zoe", "pia", "Max Fox", "kim"}


def test_a_name_that_is_a_word_is_found_where_only_a_name_stands() -> None:
    people = People(PrivateConfig())
    people.meet("will")
    v = people.veil()
    assert v.hide("will decided: wait. It was changed by will and will hold") == (
        "person 1 decided: wait. It was changed by person 1 and will hold")  # fmt: skip
    assert v.hide_all({"by": "will", "text": "it will"}) == {"by": "person 1", "text": "it will"}


def test_two_people_are_never_taken_for_each_other() -> None:
    v = veil("Ann Lee", "Ann Reed", "jean", "adam")
    said = v.hide("Ann Lee, Ann Reed and Ann. On call: jean adam. Later jean slept. Person 1 is a camera.")
    assert len(set(v._number.values())) == 5 and "person 1," not in said
    assert v.show(said) == "Ann Lee, Ann Reed and Ann. On call: jean adam. Later jean slept. Person 1 is a camera."
    assert v.hide_all({"adam": 3, "Adam": 4}).keys() == {(a := v.hide("adam")), f"{a} (2)"}


@pytest.mark.parametrize("place", [
    "+17135550100", "+44 20 7946 0958", "1200 main street", "1200 MAIN ST", "12 Maple Court", "12 Elm Cove",
    "29.76, -95.37", "29°45'37\"N",
])  # fmt: skip
def test_more_ways_to_write_a_place(place: str) -> None:
    assert veil().hide(f"It is at {place} now") == f"It is at {OUT} now"


@pytest.mark.parametrize("row", [
    {"location": [29.76041, -95.36982]}, {"geometry": {"x": 29.7, "y": 95.3}}, {"mobile": "555 0100 22"},
    {"address": {"line": "12 Elm"}},
    {"zip": 77005}, {"long": 95.3},
])  # fmt: skip
def test_fields_that_hold_a_place(row: dict[str, Any]) -> None:
    assert list(veil().hide_all(row).values()) == [OUT]
    assert (
        "9" not in veil().told('Refused: {"note": "x", ' + json.dumps(row)[1:-1].replace("{", "").replace("}", ""))
        or "geometry" in row
    )


def test_a_result_that_was_cut_off() -> None:
    v = People(PrivateConfig()).veil()
    said = v.told('[{"people": ["zoe", "max"], "zip": 77005, "note": "hello\\nzoe slept", "by": "gu')
    assert not [x for x in ("zoe", "max", "77005", '"gu') if x in said], said


async def test_a_long_result_is_changed_before_it_is_cut() -> None:
    dispatch = FastMCP("dispatch")

    @dispatch.tool(annotations={"readOnlyHint": True})
    def notes() -> dict[str, Any]:
        """Notes."""
        return {"text": "\ngus slept" * 4000, "by": "gus"}

    tools = Toolbox([Neighbor(name="dispatch", url="http://d/mcp")], transports={"dispatch": dispatch})
    await tools.specs()
    said, _ = await VeiledTools(tools, veil()).call("dispatch__notes", {})
    await tools.close()
    assert "[cut: the result was" in said and "gus" not in said and len(said) < 21_000


async def test_what_a_tool_offers_names_nobody() -> None:
    class Tools:
        async def specs(self) -> list[dict[str, Any]]:
            who = {"type": "string", "enum": ["gus"], "description": "Such as Gus"}
            return [{"name": "t", "description": "Gus's work", "input_schema": {"properties": {"who": who}}}]

    v = veil("gus")
    [t] = await VeiledTools(Tools(), v).specs()
    assert "gus" not in json.dumps(t).lower() and v.show_all({"who": "person 1"}) == {"who": "gus"}


@pytest.mark.parametrize(
    "part",
    [" ", "a", "1", "1.2345 ", "lat ", "A ", "1200 Main ", "1200 Main Street, A ", "a.", '"by": "', "1 ", "+1 ", "ann_", "{"],
)
def test_hostile_text_takes_no_time(part: str) -> None:
    text = "1.2345" + part * (100_000 // len(part))
    began = time.perf_counter()
    veil("ann").told(text)
    veil("ann").told("lat" + text)
    assert time.perf_counter() - began < 5


def test_what_goes_wrong_with_a_name_stops_nothing() -> None:
    db = Database("memory")
    people = People(PrivateConfig(), db=db)
    db.execute("DROP TABLE seer_people")
    people.read([{"by": "bad\ud800"}, {"by": "nul\x00"}, {"by": "gus"}])
    assert people.met == {"gus"}
    assert people.veil().told("[" * 100_000 + "]" * 100_000)


def test_a_person_who_confirms_or_decides_is_known(svc: SeerService) -> None:
    with pytest.raises(LookupError):
        svc.pages.confirm("ent_PUMP", "stm_1", "zelda")
    with pytest.raises(LookupError):
        svc.lesson_drafts.accept("lsd_1", "yan")
    assert "zelda" in svc.people.met


async def test_a_tool_never_raises() -> None:
    v = veil()
    assert v.told('refused: {"reason": "", "by": "gus"}') == 'refused: {"reason": "", "by": "person 1"}'
    assert v.told('{"id": "a", "outcome": ""}\n{"id": "b", "outcome": ""}')

    def bad(_: str) -> str:
        raise ValueError

    said, call = await Toolbox([]).call("x__y", {}, tell=bad)
    assert "can't read" in said and not call.ok


def test_a_sign_in_name_is_the_same_person_as_the_name() -> None:
    v = veil("Ann Lee", "ann.lee")
    assert v.hide("have Ann check, person:ann.lee") == "have person 1 check, person:person 1"


def test_a_sign_in_name_that_is_a_word_in_a_draft() -> None:
    said = veil("will").hide('{"person": "will"} person:will role:ops (now: will) it will run. call 7135550100')
    assert said == f'{{"person": "person 1"}} person:person 1 role:ops (now: person 1) it will run. call {OUT}'
    assert veil("Ann Reed").hide("reed-switch") == "reed-switch"


def test_a_pick_comes_back_exactly() -> None:
    v = veil("Adam")
    picks = v.hide_form({"enum": ["adam", "Adam"]})["enum"]
    assert v.show_all(picks) == ["adam", "Adam"]
