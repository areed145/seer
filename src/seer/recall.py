"""Which lessons bear on a question, and why: by the entities they name and how those connect, then by words.

A lesson about a compressor station fits a well it feeds while the station has an open alarm, and not on a day when
the station is fine, however well the words match, nor when the well went wrong before the station did. Lattice says
what is upstream and downstream of an entity (along the relations its ontology marks with ``impact``), and Dispatch says
whether something upstream has an open case. Seer keeps neither. Without Lattice, or when it doesn't answer, lessons rank
by the entity they name and by their words.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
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
MOST = 40  # things that lessons name, asked about one by one when Lattice doesn't list all that a question's connect to
AT_ONCE = 8  # questions to Lattice
LONG_AGO = datetime.min.replace(tzinfo=UTC)
LATE = timedelta(minutes=15)  # how much later than what it causes an alarm can start, because each has a delay of its own


@dataclass
class Around:
    """What a question's entities connect to: ``{id: name}`` each way, nearest first. Lattice lists so many and no more: ``cut``
    has the ways in which there are others, and ``told`` what is known to be among them or not."""

    upstream: dict[str, str] = field(default_factory=dict)
    downstream: dict[str, str] = field(default_factory=dict)
    own: set[str] = field(default_factory=set)
    cut: set[str] = field(default_factory=set)
    told: set[str] = field(default_factory=set)


class Connections:
    """The two reads recall needs: an entity's surroundings from Lattice, and open cases from Dispatch."""

    def __init__(self, cfg: Config, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.cfg = cfg
        self._transport = transport
        self._clients: dict[str, httpx.AsyncClient] = {}
        self.heard: Callable[[Any], None] | None = None  # told what each piece answered, to learn who is in it
        self._spaces: dict[str, str] = {}  # an entity that isn't in the configured namespace, and the one it is in

    def client(self, url: str, token: str | None, timeout: float) -> httpx.AsyncClient:
        if url not in self._clients:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            self._clients[url] = httpx.AsyncClient(base_url=url.rstrip("/"), headers=headers, timeout=timeout,
                                                   transport=self._transport, limits=KEPT,
                                                   event_hooks={"response": [self._hear]})
        return self._clients[url]

    async def _hear(self, r: httpx.Response) -> None:
        if self.heard and r.is_success:
            await r.aread()
            with contextlib.suppress(ValueError):
                self.heard(r.json())

    async def of_entity(self, entity: str, path: str = "", **params: str) -> httpx.Response:
        """What Lattice says of an entity, in whichever namespace has it: the configured one, or another that this token can
        read, since one Lattice can hold several projects (areed145/relay#452). 404 when none has."""
        link = self.cfg.lattice
        assert link.url is not None
        http = self.client(link.url, link.token, link.timeout)

        async def ask(space: str) -> httpx.Response:
            return await http.get(f"/api/ns/{quote(space, safe='')}/entities/{quote(entity, safe='')}{path}", params=params)

        r = await ask(self._spaces.get(entity, link.namespace))
        if r.status_code != 404:
            return r
        there = await http.get("/api/")
        if there.status_code != 200:
            return r
        for n in there.json().get("namespaces") or []:
            if n["name"] != link.namespace and (other := await ask(n["name"])).status_code != 404:
                self._spaces[entity] = n["name"]
                return other
        return r

    async def space_of(self, entity: str) -> str | None:
        """The namespace that has an entity, or None when none does."""
        r = await self.of_entity(entity)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return self._spaces.get(entity, self.cfg.lattice.namespace)

    async def around(self, entities: list[str]) -> Around | None:
        """None when Lattice isn't configured or doesn't answer: then nothing is known about how things connect."""
        link = self.cfg.lattice
        if not link.url or not entities:
            return None
        out = Around(own=set(entities))
        try:
            for e in entities:
                for direction, into in (("upstream", out.upstream), ("downstream", out.downstream)):
                    r = await self.of_entity(e, "/impact", direction=direction)
                    if r.status_code == 404:  # Lattice doesn't know it, so it connects to nothing it knows of
                        continue
                    r.raise_for_status()
                    got = r.json()
                    out.own.add(got.get("root") or e)  # what it is now, when it was merged into another
                    if got.get("truncated"):
                        out.cut.add(direction)
                    into.update({x["id"]: x.get("name") or x["id"] for x in got["entities"]
                                 if x["id"] not in entities and x["id"] not in into})
        except (httpx.HTTPError, KeyError, ValueError) as err:
            log.warning("Lattice didn't say what %s connects to: %s", ", ".join(entities), err)
            return None
        return out

    async def look_back(self, near: Around, others: list[str]) -> None:
        """Whether ``others`` are among what Lattice left out of ``near``, asked from their side: a station feeds more wells than
        it lists, and a well hangs on few things. What it can say is ``told``."""
        few = asyncio.Semaphore(AT_ONCE)

        async def one(e: str) -> None:
            try:
                for way, back, into in (("downstream", "upstream", near.downstream), ("upstream", "downstream", near.upstream)):
                    if way not in near.cut:
                        continue
                    async with few:
                        r = await self.of_entity(e, "/impact", direction=back)
                        if r.status_code == 404:
                            break
                        r.raise_for_status()
                        got = r.json()
                        if near.own & {x["id"] for x in got["entities"]}:
                            into[e] = e  # known now, whether or not its name can be read
                            near.told.add(e)
                            named = await self.of_entity(e)
                            into[e] = (named.json().get("name") if named.status_code == 200 else None) or e
                            break
                    if got.get("truncated"):
                        return
                near.told.add(e)
            except (httpx.HTTPError, KeyError, ValueError) as err:
                log.warning("Lattice didn't say what %s connects to: %s", e, err)

        await asyncio.gather(*map(one, others[:MOST]))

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
            # What an event opened, rather than a job someone wrote down last week.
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
                 strict: bool = False, since: datetime | None = None,
                 ours: Callable[[Lesson], bool] | None = None) -> list[RecalledLesson]:
    """Up to ``limit`` lessons, best first, each with why it was picked and whether it applies.

    In order: lessons that name one of ``entities``, first those from the same ``alarm`` (Sigint's record); those from that
    alarm about something else, that name something upstream that is in alarm, or something these affect; lessons about nothing
    in particular whose words match. A lesson whose words match but that is about something else comes last, marked as one that
    may not apply. ``root`` is the entity an alert's cause is about, when the source already said so. ``not_from`` leaves out
    what a case itself taught. ``strict`` is for lessons shown to a person who didn't ask: only those that apply, and not for a
    word or two that happen to match. ``since`` is when this went wrong: something upstream that went into alarm later isn't
    its cause, unless the source says so. ``ours`` says which lessons are of the question's project: another's is left out, unless
    it names one of ``entities``."""
    if limit < 1:
        return []
    own = set(entities)
    loop = asyncio.get_running_loop()
    by = loop.time() + SOON
    try:
        near = await asyncio.wait_for(links.around(entities), SOON if strict else None)
    except TimeoutError:
        log.warning("Lattice took more than %s s to say what %s connects to", SOON, ", ".join(entities))
        near = None
    if near:
        own |= near.own
    if near and near.cut:  # there is more than Lattice lists, so ask about what lessons name
        listed = {*own, *near.upstream, *near.downstream}
        try:
            others = dict.fromkeys(e for x in knowledge.all() if not ours or ours(x) for e in x.entities if e not in listed)
            await asyncio.wait_for(links.look_back(near, list(others)), by - loop.time() if strict else None)
        except TimeoutError:
            log.warning("Lattice took more than %s s to say what else %s connects to", SOON, ", ".join(entities))
    related = {**near.downstream, **near.upstream} if near else {}
    alarms: dict[str, datetime | None] = {root: LONG_AGO} if root else {}
    asked = set(words(question))

    def unknown(about: set[str]) -> bool:
        return near is None or bool(near.cut and about - near.told) and not about & related.keys()

    async def judge(x: Lesson) -> tuple[int, bool, str]:
        about = set(x.entities)
        same = alarm is not None and alarm in x.tags
        if about & own:
            return (4, True, "it is from the same alarm") if same else (3, True, "it is about the same entity")
        if same:
            return 2, True, "it is from the same alarm, about something else"
        if about and strict and unknown(about):
            return 0, False, "it is about something else, and Lattice didn't say whether that is connected"
        if not about or near is None or unknown(about):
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
        if ours and not ours(x) and not own & set(x.entities):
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
