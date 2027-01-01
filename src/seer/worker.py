"""Work Dispatch tasks sent to an agent queue: the "agent step" of a Dispatch process.

When Dispatch says there is a task (:mod:`seer.news`), Seer asks it for ``agent:<name>``'s work, claims each, reads its
case, answers the task's question (the task title, with the case's title and data as context), and completes the task with
the answer. Seer never writes anywhere else in Dispatch, and nothing here acts on equipment.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import httpx

from .news import TASKS
from .settings import KEPT

if TYPE_CHECKING:
    from .service import SeerService

log = logging.getLogger("seer.worker")


class DispatchWorker:
    def __init__(self, svc: SeerService, transport: httpx.AsyncBaseTransport | None = None) -> None:
        link = svc.cfg.dispatch
        if not link.url:
            raise ValueError("dispatch.url is not set")
        self.svc = svc
        self.me = f"agent:{link.agent}"
        headers = {"Authorization": f"Bearer {link.token}"} if link.token else {}
        self.http = httpx.AsyncClient(base_url=link.url, headers=headers, timeout=30, transport=transport, limits=KEPT)
        self.bell = svc.news.bell(TASKS)
        self.more = False  # whether the last look left something undone

    async def once(self) -> list[str]:
        """Work every task waiting now. Returns the ids of the tasks completed."""
        r = await self.http.get("/work", params={"for": self.me, "roles": ""})
        r.raise_for_status()
        done: list[str] = []
        tasks = r.json()
        for task in tasks:
            claim = await self.http.post(f"/tasks/{task['id']}/claim", json={"person": self.me})
            if claim.status_code == 409:
                continue
            claim.raise_for_status()
            case: dict[str, Any] = (await self.http.get(f"/cases/{task['case_id']}")).json()
            self.svc.people.read([task, case])
            ans = await self.svc.ask(task["title"], entities=case.get("entities", []), case_id=case["id"],
                                     context={"case": case["title"], "step": task["step"], "opened": case.get("opened"),
                                              **case.get("data", {})},
                                     asked_by=self.me, correlation=case.get("correlation"))
            result = {"answer": ans.text, "answer_id": ans.id, "lessons": ans.lessons,
                      "tools": [x["tool"] for x in ans.steps]}
            c = await self.http.post(f"/tasks/{task['id']}/complete", json={"by": self.me, "result": result})
            if c.status_code >= 400:
                log.warning("Dispatch refused the answer to %s: %s", task["id"], c.text[:300])
                await self.http.post(f"/tasks/{task['id']}/release", json={"person": self.me})
                continue
            done.append(task["id"])
        self.more = len(done) < len(tasks)
        return done

    async def run(self) -> None:
        while True:
            self.more = True  # unless it gets to the end
            try:
                await self.once()
            except Exception:
                log.exception("working Dispatch tasks failed; trying again")
            await self.bell.wait(self.more)
