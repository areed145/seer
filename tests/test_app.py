from __future__ import annotations

from fastapi.testclient import TestClient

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

    async with Client(build_server(SeerService(config(), Database("memory"), MemoryBus()))) as c:
        for name in ("origin", "source"):
            got = (await c.call_tool("add_lesson", {"title": "Sump pump", "body": "Sticks.", name: "case_1"})).structured_content
            assert got and got["origin"] == "case_1"
