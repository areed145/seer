"""Remember what people learned from their cases: each retrospective in Dispatch becomes a lesson (areed145/relay#59).

When a big case is over, Dispatch asks whoever worked it what they learned, and keeps what they wrote. Seer reads those every
``dispatch.poll`` and keeps the lesson of each, about the same entities and tagged with the alarm that opened the case, so that
:mod:`seer.recall` finds it for the next case like it. No model has a part in it: the words are the person's.

One that is written again changes its lesson's words, and leaves the tags and entities a person may have
added to it. A lesson that a person deleted here stays deleted, unless they write another.
"""

from __future__ import annotations

import asyncio
import logging
from time import monotonic
from typing import TYPE_CHECKING, Any

import httpx

from .settings import parse_duration

if TYPE_CHECKING:
    from .service import SeerService

log = logging.getLogger("seer.learn")

DDL = """
CREATE TABLE IF NOT EXISTS seer_learned (
  case_id          TEXT PRIMARY KEY,
  retrospective_id TEXT NOT NULL,
  lesson_id        TEXT NOT NULL
)
"""

NEWEST, ALL = 20, 1000  # asked for each time, and when none of the newest is known yet or it is time to look at all
LOOK_AT_ALL = 3600.0  # seconds: one from a site that was cut off arrives behind newer ones


def lesson_of(r: dict[str, Any]) -> dict[str, Any]:
    """A retrospective as a lesson's fields."""
    body = str(r["lesson"])
    if r.get("why"):
        body += f"\n\nWhy it happened: {r['why']}"
    return {"title": str(r["title"]), "body": body, "tags": [r["alarm"]] if r.get("alarm") else [],
            "entities": list(r.get("entities") or []), "origin": str(r["case_id"])}  # fmt: skip


class Learner:
    def __init__(self, svc: SeerService) -> None:
        if not svc.cfg.dispatch.url:
            raise ValueError("dispatch.url is not set")
        self.svc = svc
        self.every = parse_duration(svc.cfg.dispatch.poll).total_seconds()
        self.next_all = 0.0
        self.trouble = ""  # the last one said, so that it is logged once

    async def read(self, limit: int) -> list[dict[str, Any]]:
        link = self.svc.cfg.dispatch
        assert link.url
        r = await self.svc.links.client(link.url, link.token, 10).get("/retrospectives", params={"limit": limit})
        r.raise_for_status()
        return list(r.json())

    def known(self, r: dict[str, Any]) -> bool:
        row = self.svc.db.one("SELECT retrospective_id FROM seer_learned WHERE case_id = ?", (r["case_id"],))
        return row is not None and row["retrospective_id"] == r["id"]

    async def once(self) -> list[str]:
        """Remember what was written since the last time. Returns the ids of the lessons added or changed."""
        due = monotonic() >= self.next_all
        rows = await self.read(ALL if due else NEWEST)
        if not due and len(rows) == NEWEST and not any(map(self.known, rows)):
            rows = await self.read(ALL)
        if due:
            self.next_all = monotonic() + LOOK_AT_ALL
        # Oldest first: if this stops halfway, the newest aren't known, and the next time reads them all again.
        return [self.remember(r) for r in reversed(rows) if not self.known(r)]

    def remember(self, r: dict[str, Any]) -> str:
        db, fields, who = self.svc.db, lesson_of(r), str(r["by"])
        with db.transaction():
            row = db.one("SELECT lesson_id FROM seer_learned WHERE case_id = ?", (r["case_id"],))
            try:
                words = {"title": fields["title"], "body": fields["body"]}
                lesson = self.svc.update_lesson(row["lesson_id"], actor=who, **words) if row else None
            except LookupError:  # it was deleted here
                lesson = None
            lesson = lesson or self.svc.add_lesson(**fields, actor=who)
            db.execute("DELETE FROM seer_learned WHERE case_id = ?", (r["case_id"],))
            db.execute("INSERT INTO seer_learned (case_id, retrospective_id, lesson_id) VALUES (?, ?, ?)",
                       (r["case_id"], r["id"], lesson.id))  # fmt: skip
            self.svc.lesson_drafts.written(r["case_id"])
        return lesson.id

    async def run(self) -> None:
        while True:
            try:
                await self.once()
                self.trouble = ""
            except Exception as e:
                old = isinstance(e, httpx.HTTPStatusError) and e.response.status_code == 404
                said = "this Dispatch keeps no retrospectives" if old else f"{type(e).__name__}: {e}"
                if said != self.trouble:
                    log.warning("Seer can't learn from Dispatch's retrospectives, and keeps trying: %s", said)
                self.trouble = said
            await asyncio.sleep(self.every)
