"""Which lessons bear on a question, and why: by the entities they name and how those connect, then by words.

A lesson about a compressor station fits a well it feeds while the station has an open alarm, and not on a day when
the station is fine, however well the words match. Lattice says what is upstream and downstream of an entity (along the
relations its ontology marks with ``impact``), and Dispatch says whether something upstream has an open case. Seer
keeps neither. Without Lattice, or when it doesn't answer, lessons rank by the entity they name and by their words.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx

from .config import Config
from .knowledge import Knowledge
from .models import Lesson, RecalledLesson

log = logging.getLogger("seer.recall")


@dataclass
class Around:
    """What a question's entities connect to: ``{id: name}`` each way, nearest first."""

    upstream: dict[str, str] = field(default_factory=dict)
    downstream: dict[str, str] = field(default_factory=dict)


class Connections:
    """The two reads recall needs: an entity's surroundings from Lattice, and open cases from Dispatch."""

    def __init__(self, cfg: Config, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.cfg = cfg
        self._transport = transport
        self._clients: dict[str, httpx.AsyncClient] = {}

    def _client(self, url: str, token: str | None, timeout: float) -> httpx.AsyncClient:
        if url not in self._clients:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            self._clients[url] = httpx.AsyncClient(base_url=url.rstrip("/"), headers=headers, timeout=timeout,
                                                   transport=self._transport)
        return self._clients[url]

    async def around(self, entities: list[str]) -> Around | None:
        """None when Lattice isn't configured or doesn't answer: then nothing is known about how things connect."""
        link = self.cfg.lattice
        if not link.url or not entities:
            return None
        http = self._client(link.url, link.token, link.timeout)
        out = Around()
        try:
            for e in entities:
                for direction, into in (("upstream", out.upstream), ("downstream", out.downstream)):
                    r = await http.get(f"/api/ns/{quote(link.namespace)}/entities/{quote(e)}/impact",
                                       params={"direction": direction})
                    if r.status_code == 404:  # Lattice doesn't know it, so it connects to nothing it knows of
                        continue
                    r.raise_for_status()
                    into.update({x["id"]: x.get("name") or x["id"] for x in r.json()["entities"]
                                 if x["id"] not in entities and x["id"] not in into})
        except (httpx.HTTPError, KeyError, ValueError) as err:
            log.warning("Lattice didn't say what %s connects to: %s", ", ".join(entities), err)
            return None
        return out

    async def in_alarm(self, entity: str) -> bool:
        """Whether Dispatch has an open case about an entity, or one that holds an alert about it."""
        link = self.cfg.dispatch
        if not link.url:
            return False
        try:
            r = await self._client(link.url, link.token, 10).get("/cases", params={"state": "open", "entity": entity, "limit": 1})
            r.raise_for_status()
            return bool(r.json())
        except (httpx.HTTPError, ValueError) as err:
            log.warning("Dispatch didn't say whether %s has an open case: %s", entity, err)
            return False

    async def close(self) -> None:
        for c in self._clients.values():
            await c.aclose()
        self._clients = {}


async def recall(knowledge: Knowledge, links: Connections, question: str, entities: list[str], limit: int,
                 root: str | None = None) -> list[RecalledLesson]:
    """Up to ``limit`` lessons, best first, each with why it was picked and whether it applies.

    In order: lessons that name one of ``entities``; those that name something upstream that is in alarm, or something
    these affect; lessons about nothing in particular whose words match. A lesson whose words match but that is about
    something else comes last, marked as one that may not apply. ``root`` is the entity an alert's cause is about,
    when the source already said so."""
    if limit < 1:
        return []
    own = set(entities)
    near = await links.around(entities)
    related = {**near.downstream, **near.upstream} if near else {}
    alarms: dict[str, bool] = {root: True} if root else {}

    async def judge(x: Lesson) -> tuple[int, bool, str]:
        about = set(x.entities)
        if about & own:
            return 3, True, "it is about the same entity"
        if not about or near is None:
            return 1, True, "its words match"
        up = [e for e in near.upstream if e in about]
        for e in up:
            if e not in alarms:
                alarms[e] = await links.in_alarm(e)
            if alarms[e]:
                return 2, True, f"it is about {near.upstream[e]}, which is upstream of this and in alarm"
        if up:
            return 0, False, f"it is about {near.upstream[up[0]]}, which is upstream of this but has no open alarm"
        if down := next((e for e in near.downstream if e in about), None):
            return 2, True, f"it is about {near.downstream[down]}, which this affects"
        return 0, False, "it is about something this isn't connected to"

    ranked = []
    for words, x in knowledge.candidates(question, [*own, *related]):
        tier, applies, why = await judge(x)
        if tier or words:  # one that may not apply is only worth a mention when its words match
            ranked.append((tier, words, x.updated, RecalledLesson(**x.model_dump(), why=why, applies=applies)))
    ranked.sort(key=lambda r: r[:3], reverse=True)
    return [r[3] for r in ranked[:limit]]


def context_root(context: dict[str, Any]) -> str | None:
    """The entity an alert's cause is about, from a case's data (Sigint's ``root_entity``)."""
    v = context.get("root_entity")
    return v if isinstance(v, str) and v else None
