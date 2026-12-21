from __future__ import annotations

import json
from typing import Any

import httpx

from seer.bus import MemoryBus
from seer.db import Database
from seer.service import SeerService
from seer.worker import DispatchWorker

from .conftest import config


class FakeDispatch:
    def __init__(self) -> None:
        self.tasks = [{"id": "task_1", "case_id": "case_1", "step": "diagnose", "title": "Why is the boiler pressure low?"}]
        self.completed: dict[str, Any] = {}

    def __call__(self, req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/work":
            assert req.url.params["for"] == "agent:seer"
            return httpx.Response(200, json=[t for t in self.tasks if t["id"] not in self.completed])
        if p.endswith("/claim"):
            return httpx.Response(200, json={})
        if p == "/cases/case_1":
            return httpx.Response(200, json={"id": "case_1", "title": "Boiler", "entities": ["ent_BOILER"],
                                             "data": {"monitor": "pressure"}, "correlation": "evt_1"})
        if p.endswith("/complete"):
            self.completed[p.split("/")[2]] = json.loads(req.content)
            return httpx.Response(200, json={})
        return httpx.Response(404)


async def test_worker_answers_agent_tasks() -> None:
    cfg = config(dispatch={"url": "http://dispatch:8100", "agent": "seer"})
    svc = SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"))
    svc.add_lesson("Boiler pressure drops at 6 am", "The make-up valve sticks.", entities=["ent_BOILER"])
    fake = FakeDispatch()
    worker = DispatchWorker(svc, transport=httpx.MockTransport(fake))
    assert await worker.once() == ["task_1"]
    result = fake.completed["task_1"]
    assert result["by"] == "agent:seer" and result["result"]["lessons"]
    assert svc.answers(case_id="case_1")[0].id == result["result"]["answer_id"]
    assert await worker.once() == []
