from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from relay import Envelope, Registry, Source

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.service import SeerService

from .conftest import config

H = {"Authorization": "Bearer t"}


def test_api_round_trip() -> None:
    cfg = config(http={"token": "t"})
    with TestClient(create_app(cfg, SeerService(cfg, Database("memory"), MemoryBus()))) as c:
        assert c.get("/healthz").json()["provider"] == "echo"
        assert c.get("/lessons").status_code == 401
        assert "<title>Seer</title>" in c.get("/web").text
        assert "terminal" in c.get("/").text and c.get("/terminal/session").status_code == 401
        lid = c.post("/lessons", headers=H, json={"title": "Sump pump cycles", "body": "Float switch sticks.",
                                                  "tags": ["pump"]}).json()["id"]
        assert c.get("/lessons", headers=H, params={"q": "sump pump"}).json()[0]["id"] == lid
        assert c.patch(f"/lessons/{lid}", headers=H, json={"title": "Sump pump short-cycles"}).json()["title"].endswith("cycles")
        ans = c.post("/ask", headers=H, json={"question": "why does the sump pump cycle?"}).json()
        assert ans["lessons"] == [lid]
        assert c.get(f"/answers/{ans['id']}", headers=H).json()["question"].startswith("why")
        assert c.delete(f"/lessons/{lid}", headers=H).status_code == 204
        assert c.get(f"/lessons/{lid}", headers=H).status_code == 404


async def test_an_agent_may_still_send_a_lessons_origin_as_source() -> None:
    from fastmcp import Client

    from seer.mcp_server import build_server

    svc = SeerService(config(), Database("memory"), MemoryBus())
    async with Client(build_server(svc)) as c:
        for name in ("origin", "source"):
            got = (await c.call_tool("add_lesson", {"title": "Sump pump", "body": "Sticks.", name: "case_1"})).structured_content
            assert got and got["origin"] == "case_1"
    assert len(svc.lesson_drafts.all()) == 1, "the same said twice is one draft"


async def test_a_lesson_from_an_agent_is_in_no_answer_until_a_person_accepts_it() -> None:
    from fastmcp import Client

    from seer.mcp_server import build_server

    svc = SeerService(config(), Database("memory"), MemoryBus("seer", "lake"))
    async with Client(build_server(svc)) as c:
        said = {"title": "Sump pump sticks", "body": "Free the float.", "entities": ["ent_SUMP"], "tags": ["sump"]}
        await c.call_tool("add_lesson", said)
        ask = {"question": "Why does the sump pump stick?", "entities": ["ent_SUMP"]}
        assert svc.knowledge.all() == [] and (await svc.ask(**ask)).lessons == []
        [d] = svc.lesson_drafts.all()
        assert (d.case_id, d.body, d.asked_by) == (None, "Free the float.", "agent:mcp")
        await c.call_tool("add_lesson", said | {"title": "Another"})
        assert svc.lesson_drafts.waiting() == 2, "each is a draft of its own"
        for by in ("agent:mcp", "service:x"):
            with pytest.raises(PermissionError):
                svc.lesson_drafts.accept(d.id, by)
        lesson = svc.lesson_drafts.accept(d.id, "adam")
        assert (await svc.ask(**ask)).lessons == [lesson.id] and lesson.tags == ["sump"]
        await c.call_tool("add_lesson", said)
        assert svc.lesson_drafts.waiting() == 1, "what a person has decided isn't asked again"
        await svc.projects_listed()
    await svc.outbox.flush()
    assert isinstance(svc.bus, MemoryBus)
    kinds = Registry.from_paths(["examples/kinds"])
    drafted = [e for e in svc.bus.published if str(e.kind) == "agents.lesson.drafted"]
    assert len(drafted) == 2
    for e in drafted:
        kinds.check(Envelope(source=Source(service="seer", site="lake"), kind=e.kind, data=e.data))
