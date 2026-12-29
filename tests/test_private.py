"""A model isn't told who somebody is or where a home stands, and a person still reads it (#88)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import pytest
from fastmcp import FastMCP

from seer.bus import MemoryBus
from seer.config import PrivateConfig
from seer.db import Database, dumps
from seer.neighbors import Neighbor, Toolbox
from seer.private import OUT, People, Veil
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
    assert said == "person 1, person 1 and person 1 asked person 2. person 1's phone, sensor.person 1_phone and person 1."
    assert v.show("Person 1 asked person 2, not person 3 or person 12") == "Ann Reed asked blee, not person 3 or person 12"
    assert v.show("sensor.person 1_phone") == "sensor.Ann Reed_phone"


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
    "3 Hot Water Loop", "57 °F, below the limit of 60 °F", "2 Pump Dr", "from 12.5, 13.25 to 14.0", "2026-12-29T05:00:00+00:00",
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
    assert asked == ["Ann"], "the tool gets the name"
    assert ans.text == "Ann has it from gus." and ans.question == "What of the boiler does Ann have?"
    assert ans.steps[0]["args"] == {"person": "Ann"}


async def test_a_name_is_known_after_a_restart() -> None:
    db = Database("memory")
    People(PrivateConfig(), db=db).read({"decided_by": "ida"})
    assert People(PrivateConfig(), db=db).veil().hide("Ida's pump") == "person 1's pump"
