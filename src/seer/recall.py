"""Which lessons bear on a question, and why: by the entities they name and how those connect, then by words.

A lesson about a compressor station fits a well it feeds while the station has an open alarm, and not on a day when
the station is fine, however well the words match, nor when the well went wrong before the station did. Lattice says
what is upstream and downstream of an entity (along the relations its ontology marks with ``impact``), and Dispatch says
whether something upstream has an open case. Seer keeps neither. Without Lattice, or when it doesn't answer, lessons rank
by the entity they name and by their words.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import httpx

from .config import Config
from .knowledge import Knowledge, words
from .models import Lesson, RecalledLesson
from .settings import KEPT

log = logging.getLogger("seer.recall")

SOON = 1.5  # seconds to wait for Lattice when a person is waiting for a page
LONG_AGO = datetime.min.replace(tzinfo=UTC)
LATE = timedelta(minutes=15)  # how much later than what it causes an alarm can start, because each has a delay of its own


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

    def client(self, url: str, token: str | None, timeout: float) -> httpx.AsyncClient:
        if url not in self._clients:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            self._clients[url] = httpx.AsyncClient(base_url=url.rstrip("/"), headers=headers, timeout=timeout,
                                                   transport=self._transport, limits=KEPT)
        return self._clients[url]

    async def around(self, entities: list[str]) -> Around | None:
        """None when Lattice isn't configured or doesn't answer: then nothing is known about how things connect."""
        link = self.cfg.lattice
        if not link.url or not entities:
            return None
        http = self.client(link.url, link.token, link.timeout)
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

    async def in_alarm(self, entity: str) -> datetime | None:
        """When the first open case in Dispatch that is about an entity, or holds an alert about it, began. None without one."""
        link = self.cfg.dispatch
        if not link.url:
            return None
        try:
            r = await self.client(link.url, link.token, 10).get(
                "/cases", params={"state": "open", "entity": entity, "limit": 100})
            r.raise_for_status()
            cases = r.json()
            # What an event opened, or an alert joined, rather than a job someone wrote down last week.
            alarms = [c for c in cases if {"alert_id", "_source"} & (c.get("data") or {}).keys()]
            return min((began(c.get("data"), c.get("opened")) or LONG_AGO for c in alarms or cases), default=None)
        except (httpx.HTTPError, ValueError) as err:
            log.warning("Dispatch didn't say whether %s has an open case: %s", entity, err)
            return None

    async def close(self) -> None:
        for c in self._clients.values():
            await c.aclose()
        self._clients = {}


async def recall(knowledge: Knowledge, links: Connections, question: str, entities: list[str], limit: int,
                 root: str | None = None, alarm: str | None = None, not_from: str | None = None,
                 strict: bool = False, since: datetime | None = None) -> list[RecalledLesson]:
    """Up to ``limit`` lessons, best first, each with why it was picked and whether it applies.

    In order: lessons that name one of ``entities``, first those from the same ``alarm`` (Sigint's record); those from that
    alarm about something else, that name something upstream that is in alarm, or something these affect; lessons about nothing
    in particular whose words match. A lesson whose words match but that is about something else comes last, marked as one that
    may not apply. ``root`` is the entity an alert's cause is about, when the source already said so. ``not_from`` leaves out
    what a case itself taught. ``strict`` is for lessons shown to a person who didn't ask: only those that apply, and not for a
    word or two that happen to match. ``since`` is when this went wrong: something upstream that went into alarm later isn't
    its cause, unless the source says so."""
    if limit < 1:
        return []
    own = set(entities)
    try:
        near = await asyncio.wait_for(links.around(entities), SOON if strict else None)
    except TimeoutError:
        log.warning("Lattice took more than %s s to say what %s connects to", SOON, ", ".join(entities))
        near = None
    related = {**near.downstream, **near.upstream} if near else {}
    alarms: dict[str, datetime | None] = {root: LONG_AGO} if root else {}
    asked = set(words(question))

    async def judge(x: Lesson) -> tuple[int, bool, str]:
        about = set(x.entities)
        same = alarm is not None and alarm in x.tags
        if about & own:
            return (4, True, "it is from the same alarm") if same else (3, True, "it is about the same entity")
        if same:
            return 2, True, "it is from the same alarm, about something else"
        if about and near is None and strict:
            return 0, False, "it is about something else, and Lattice didn't say whether that is connected"
        if not about or near is None:
            title = set(words(x.title))
            alike = not strict or len(title & asked) >= max(2, len(title) / 2)
            return 1, alike, "its words match"
        up = [e for e in near.upstream if e in about]
        for e in up:
            if e not in alarms:
                alarms[e] = await links.in_alarm(e)
            at = alarms[e]
            if at and (since is None or at <= since + LATE):
                return 2, True, f"it is about {near.upstream[e]}, which is upstream of this and in alarm"
        if later := next((e for e in up if alarms[e]), None):
            return 0, False, f"it is about {near.upstream[later]}, which is upstream of this but went into alarm after it"
        if up:
            return 0, False, f"it is about {near.upstream[up[0]]}, which is upstream of this but has no open alarm"
        if down := next((e for e in near.downstream if e in about), None):
            return 2, True, f"it is about {near.downstream[down]}, which this affects"
        return 0, False, "it is about something this isn't connected to"

    ranked = []
    for score, x in knowledge.candidates(question, [*own, *related], alarm):
        if not_from and x.origin == not_from:
            continue
        tier, applies, why = await judge(x)
        if applies if strict else tier or score:  # one that may not apply is only worth a mention when its words match
            ranked.append((tier, score, x.updated, RecalledLesson(**x.model_dump(), why=why, applies=applies)))
    ranked.sort(key=lambda r: r[:3], reverse=True)
    return [r[3] for r in ranked[:limit]]


def context_root(context: dict[str, Any]) -> str | None:
    """The entity an alert's cause is about, from a case's data (Sigint's ``root_entity``)."""
    v = context.get("root_entity")
    return v if isinstance(v, str) and v else None


def began(context: dict[str, Any] | None, opened: Any = None) -> datetime | None:
    """When what a case is about went wrong: when its alert says so (Sigint's ``started``), else when the case opened."""
    for v in ((context or {}).get("started"), opened):
        try:
            at = datetime.fromisoformat(str(v))
        except ValueError:
            continue
        return at if at.tzinfo else at.replace(tzinfo=UTC)
    return None


def context_alarm(context: dict[str, Any]) -> str | None:
    """The alarm record that opened a case, from the case's data (Sigint's ``record``)."""
    v = context.get("record")
    return v if isinstance(v, str) and v else None
