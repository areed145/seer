"""Which project each lesson, answer and investigation is part of (areed145/relay#555). A project is a namespace in Lattice and
the sites whose things are in it.

Lattice says which namespace has a thing, and Dispatch which site a case is at and which projects there are. What they say is
kept with the row, so that a list is one read of Seer's own store, and works while they are away. A row that nobody has placed
yet is shown with the node's own, and :class:`Sorter` asks again. So nothing is ever in none.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from time import monotonic
from typing import TYPE_CHECKING, Any

import httpx

from .db import loads
from .models import Lesson

if TYPE_CHECKING:
    from .service import SeerService

log = logging.getLogger("seer.projects")

FRESH_S = 60.0  # how long what Dispatch or Lattice said of the projects is used again
SOON = 1.5  # seconds to wait for Lattice and Dispatch before lessons are picked with what is known
AGAIN_S = 60.0  # how often what couldn't be placed is tried again
KEPT = 10_000  # things whose project is remembered
TABLES = ("seer_answers", "seer_lessons", "seer_investigations", "seer_lesson_drafts", "seer_pages",
          "seer_page_drafts")


class Away(RuntimeError):
    """A piece that would know didn't answer, so this isn't known yet."""


class Projects:
    def __init__(self, svc: SeerService) -> None:
        self.svc = svc
        self.own = svc.cfg.lattice.namespace
        self.rows: list[dict[str, Any]] = self._with_own([])
        self.read_at: float | None = None
        self.known = False  # whether a piece has said which there are
        self.wake = asyncio.Event()
        self._things: dict[str, str | None] = {}
        self._checked: set[str] = set()  # projects that Dispatch has, of those Seer is told to keep to
        self._missing: set[str] = set()

    # -- which there are -------------------------------------------------------------------------------------
    async def listed(self) -> list[dict[str, Any]]:
        """Each project, this node's own first: those that Dispatch has work of, or without Dispatch those in Lattice. When
        neither answers, those it had."""
        if self.read_at is None or monotonic() - self.read_at > FRESH_S:
            self.read_at = monotonic()
            for read in (self._from_dispatch, self._from_lattice):
                try:
                    rows = await read()
                except (httpx.HTTPError, KeyError, TypeError, ValueError) as e:
                    log.warning("which projects there are is not known from here: %s: %s", type(e).__name__, e)
                    continue
                if rows:
                    self.rows, self.known = self._with_own(rows), True
                    break
        return self.rows

    async def _from_dispatch(self) -> list[dict[str, Any]]:
        link = self.svc.cfg.dispatch
        if not link.url:
            return []
        r = await self.svc.links.client(link.url, link.token, 10).get("/api/projects", timeout=2)
        if r.status_code == 404:  # one from before there were projects
            return []
        return [
            {"name": str(p["name"]), "sites": [str(s) for s in p["sites"]], "exercise": bool(p["exercise"])}
            for p in r.raise_for_status().json()
        ]

    async def _from_lattice(self) -> list[dict[str, Any]]:
        link = self.svc.cfg.lattice
        if not link.url:
            return []
        r = await self.svc.links.client(link.url, link.token, link.timeout).get("/api/")
        names = [str(n["name"]) for n in r.raise_for_status().json()["namespaces"]]
        said = await self._from_the_sites()
        return [{"name": n, "sites": said[n]["sites"], "exercise": said[n]["exercise"]} if n in said
                else {"name": n, "sites": [], "exercise": False} for n in names]  # fmt: skip

    async def _from_the_sites(self) -> dict[str, dict[str, Any]]:
        """The sites of each project and whether it is an exercise, which Lattice doesn't know: from Relay, or else Sigint. When
        neither answers, as they last said."""
        cfg = self.svc.cfg
        for link, path in ((cfg.relay_api, "/api/projects"), (cfg.sigint, "/ops/projects")):
            if not link.url:
                continue
            try:
                r = await self.svc.links.client(link.url, link.token, link.timeout).get(path, timeout=2)
                rows = r.raise_for_status().json()
                return {str(p["name"]): {"sites": [str(s) for s in p["sites"]], "exercise": bool(p["exercise"])} for p in rows}
            except (httpx.HTTPError, KeyError, TypeError, ValueError) as e:
                log.warning("which projects are exercises is not known from %s: %s: %s", link.url, type(e).__name__, e)
        return {r["name"]: r for r in self.rows}

    def _with_own(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """How many drafts wait in each (``open``) is counted when it is asked for: SeerService.projects_listed."""
        own = next((r for r in rows if r["name"] == self.own), {"name": self.own, "sites": [self.svc.cfg.site]})
        rest = [r for r in rows if r["name"] != self.own]
        return [own | {"exercise": False, "own": True, "open": 0, "urgent": 0},
                *(r | {"own": False, "open": 0, "urgent": 0} for r in rest)]  # fmt: skip

    async def where(self, project: str) -> tuple[str, list[str]]:
        """SQL for a project's rows. What is in none of those listed is the node's own."""
        others = [r["name"] for r in await self.listed() if not r["own"]]
        if project != self.own:
            return "project = ?", [project if project in others else ""]
        if not others:
            return "1 = 1", []
        return f"(project IS NULL OR project NOT IN ({', '.join('?' * len(others))}))", others

    async def lessons_of(self, entities: list[str], case_id: str | None,
                         said: str | None = None) -> Callable[[Lesson], bool] | None:
        """Which lessons are of the same project as a question, so that one project's never show in another's answer. None when
        there is only one project. When nobody can say whose the question or a lesson is, it isn't."""
        place: str | None = None

        async def look() -> None:
            nonlocal place
            await self.listed()
            place = await self.of(entities, case_id, said)
            await Sorter(self.svc).once(("seer_lessons",))  # one added just now

        try:
            await asyncio.wait_for(look(), SOON)
        except TimeoutError:
            log.warning("picking lessons without all that Lattice and Dispatch say of the projects: they took over %s s", SOON)
        others = {r["name"] for r in self.rows if not r["own"]}
        if not self.known:  # what was kept says whether there are others
            for table in TABLES:
                others |= {r["project"] for r in self.svc.db.query(f"SELECT DISTINCT project FROM {table}") if r["project"]}
            others.discard(self.own)
        if not others:
            return None

        def of(project: str | None) -> str | None:
            """As the lists have it: one that isn't among the projects is this node's own."""
            return project if project is None or project in others else self.own

        return lambda x: place is not None and of(x.project) == of(place)

    async def cases(self, names: list[str] | None, state: str, limit: int) -> list[dict[str, Any]]:
        """Dispatch's cases, or only these projects'. Dispatch says whose each is, by its site. One that Dispatch doesn't know a
        project of gets none, rather than everybody's."""
        link = self.svc.cfg.dispatch
        assert link.url
        http = self.svc.links.client(link.url, link.token, 10)
        ask: dict[str, Any] = {"state": state, "limit": limit}
        if names is None:
            rows: list[dict[str, Any]] = (await http.get("/cases", params=ask)).raise_for_status().json()
            return rows
        if not self._checked.issuperset(names):  # an older Dispatch has no projects, and would send every case
            self._checked = {r["name"] for r in await self._from_dispatch()}
            missing = set(names) - self._checked
            if missing and missing != self._missing:
                log.warning("Dispatch has no project %s, so Seer looks into none of its cases", ", ".join(sorted(missing)))
            self._missing = missing
        found: list[dict[str, Any]] = []
        for name in dict.fromkeys(names):
            if name in self._checked:
                found += (await http.get("/cases", params=ask | {"project": name})).raise_for_status().json()
        return found

    # -- which one a row is part of ---------------------------------------------------------------------------
    async def of(self, entities: list[str], case_id: str | None, said: str | None = None) -> str | None:
        """By the things it is about, then by its case, then as whoever asked ``said``. None while a piece that would know is
        away. About things in two projects, it is the node's own when that is one of them."""
        try:
            found = [p for e in entities if (p := await self._of_thing(e))]
            if found:
                return self.own if self.own in found else found[0]
            if case_id and (p := await self._of_case(case_id)):
                return p
        except Away as e:
            log.info("a row's project is not known yet: %s", e)
            return None
        return said or self.own

    async def _of_thing(self, entity: str) -> str | None:
        if not self.svc.cfg.lattice.url:
            return None
        if entity not in self._things:
            try:
                there = await self.svc.links.space_of(entity)
            except (httpx.HTTPError, KeyError, ValueError) as e:
                raise Away(f"Lattice: {type(e).__name__}: {e}") from e
            if len(self._things) >= KEPT:
                self._things.clear()
            if there is None:
                return None  # it can still come
            self._things[entity] = there
        return self._things[entity]

    async def _of_case(self, case_id: str) -> str | None:
        """The project of the site a case is at, or of the things it is about."""
        from .investigate import PieceAway

        if not self.svc.cfg.dispatch.url:
            return None
        try:
            case = await self.svc.case(case_id)
        except LookupError:
            return None  # such as a lesson whose origin is something else
        except PieceAway as e:
            raise Away(str(e)) from e
        data = case.get("data") or {}
        site = data.get("site") or (data.get("_source") or {}).get("site")
        for row in await self.listed():
            if site in row["sites"]:
                return str(row["name"])
        its = [p for e in case.get("entities") or [] if (p := await self._of_thing(str(e)))]
        return its[0] if its else None


class Sorter:
    """Places the rows that nobody has yet: a new lesson, one whose things changed, what was kept while Lattice was away, and once
    everything from before there were projects."""

    def __init__(self, svc: SeerService) -> None:
        self.svc = svc

    async def once(self, tables: tuple[str, ...] = TABLES) -> int:
        """How many were placed."""
        db, projects = self.svc.db, self.svc.projects
        done = 0
        for table in tables:
            for r in db.query(f"SELECT * FROM {table} WHERE project IS NULL"):
                if table == "seer_lessons":
                    entities, case_id = loads(r["entities"]), r["origin"]
                else:
                    body = loads(r["body"])
                    entities = body.get("entities") or ([body["entity"]] if body.get("entity") else [])
                    case_id = body.get("case_id") or body.get("origin")
                project = await projects.of(entities, case_id)
                if project is None:
                    return done  # a piece is away: all of them would wait for it
                # unless it changed meanwhile
                same = ("entities", r["entities"]) if table == "seer_lessons" else ("id", r["id"])
                done += db.execute(f"UPDATE {table} SET project = ? WHERE id = ? AND project IS NULL AND {same[0]} = ?",
                                   (project, r["id"], same[1]))  # fmt: skip
        return done

    async def run(self) -> None:
        while True:
            wake = self.svc.projects.wake
            wake.clear()
            try:
                await self.once()
            except Exception as e:  # sorting must never stop Seer
                log.warning("could not sort by project, and will try again: %s: %s", type(e).__name__, e)
            try:
                await asyncio.wait_for(wake.wait(), AGAIN_S)
            except TimeoutError:
                continue
