"""``SeerService``: answer questions from lessons and a model, and keep the lessons. Shared by API, MCP and CLI.

Seer keeps its own lessons and answers. Everything else it learns by asking the piece that owns it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime
from typing import Any, cast
from urllib.parse import quote

import httpx
from relay import new_id

from .bus import Bus, Outbox
from .by_project import TABLES, Projects, Sorter
from .config import Config
from .db import Database, dumps, iso, loads, now
from .drafts import Drafter
from .investigate import SAID, STOPPED, Investigator, PieceAway, look, weigh
from .knowledge import Knowledge
from .learn import DDL as LEARNED
from .learn import Learner
from .lesson_drafts import LessonDrafter, LessonDrafts
from .methods import Reading, Register, Result
from .models import AlarmDraft, Answer, Evidence, Investigation, Lesson, ProcessDraft, RecalledLesson
from .neighbors import Toolbox
from .news import News
from .options import Comparison, compare
from .pages import KNOWN, PageKeeper, Pages
from .private import People, VeiledTools
from .process_drafts import ProcessDrafter
from .providers import CannotFill, EchoProvider, Filled, Provider, Reply, build_provider, fill
from .recall import Connections, began, context_alarm, context_root, recall
from .spending import Spending

log = logging.getLogger("seer")

DDL = """
CREATE TABLE IF NOT EXISTS seer_answers (
  id       TEXT PRIMARY KEY,
  question TEXT NOT NULL,
  body     TEXT NOT NULL,
  case_id  TEXT,
  at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS seer_investigations (
  id       TEXT PRIMARY KEY,
  case_id  TEXT NOT NULL,
  asked_by TEXT NOT NULL,
  body     TEXT NOT NULL,
  at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS seer_investigations_case ON seer_investigations (case_id)
"""


class SeerService:
    def __init__(self, cfg: Config, db: Database, bus: Bus, provider: Provider | None = None,
                 tools: Toolbox | None = None, links: Connections | None = None) -> None:
        self.cfg = cfg
        self.db = db
        self.bus = bus
        db.script(DDL)
        db.script(LEARNED)
        self.knowledge = Knowledge(db)
        self.lesson_drafts = LessonDrafts(self)
        self.pages = Pages(self)
        self.me = f"agent:{cfg.dispatch.agent}"
        for table in TABLES:
            db.add_column(table, "project", "TEXT")
        self.outbox = Outbox(db, bus, domain="agents")
        self.news = News(bus, cfg.dispatch)
        self.provider = provider or build_provider(cfg.provider)
        self._count_spending()
        self.links = links or Connections(cfg)
        self.people = People(cfg.private, cfg.http.console_person, db=db)
        self.links.heard = self.people.read
        self.methods = Register(self.history if cfg.sigint.url else None)
        self._check_methods()
        self.tools = tools if tools is not None else Toolbox(cfg.neighbors, methods=self.methods)
        self.projects = Projects(self)
        self._tasks: list[asyncio.Task[None]] = []

    def _count_spending(self) -> None:
        """Have the provider count what it spends. With a limit, one that can't be held to it doesn't start."""
        model: Any = self.provider
        if hasattr(model, "spending"):
            model.spending = Spending(self.db, self.cfg.spending)
            if self.cfg.spending and model.most(0) is None:
                raise ValueError(f"spending.monthly needs the price of {model.model}: add it to spending.prices")
            if self.cfg.spending and model.most(0) > self.cfg.spending.monthly * 1e6:
                raise ValueError(f"spending.monthly is less than one question may cost, ${model.most(0) / 1e6:.2f}. "
                                 "Raise it, or lower provider.max_tokens")  # fmt: skip
            if not self.cfg.spending:
                log.warning("nothing limits what the model may cost: set spending.monthly")
            if model.most(0) is None:
                log.warning("the price of %s isn't known, so its cost isn't counted: add it to spending.prices", model.model)
        elif self.cfg.spending and not isinstance(model, EchoProvider):
            raise ValueError(f"the provider {model.name} doesn't count what it spends, so spending.monthly can't hold")

    def may_ask(self) -> bool:
        """Whether the model may be asked anything now. What Seer drafts by itself waits until it may."""
        model: Any = self.provider
        spending = getattr(model, "spending", None)
        return spending is None or not spending.closed(now(), model.most(0) or 0)

    def spending(self) -> dict[str, Any] | None:
        """What the model cost this month, or None when it costs nothing or isn't counted."""
        model: Any = self.provider
        spending = getattr(model, "spending", None)
        return spending.info(model.most(0) or 0) if spending is not None else None

    async def start(self) -> None:
        self._tasks.append(asyncio.create_task(self.connect(), name="seer-connect"))
        if self.cfg.dispatch.url:
            from .worker import DispatchWorker

            self._tasks.append(asyncio.create_task(DispatchWorker(self).run(), name="seer-worker"))
            if self.cfg.dispatch.learn:
                self._tasks.append(asyncio.create_task(Learner(self).run(), name="seer-learner"))
        self._tasks.append(asyncio.create_task(Sorter(self).run(), name="seer-projects"))
        self.unfinished()
        if self.cfg.investigate:
            self._tasks.append(asyncio.create_task(Investigator(self).run(), name="seer-investigator"))
        if self.cfg.draft_knowledge or self.cfg.dossier.url:
            self._tasks.append(asyncio.create_task(PageKeeper(self).run(), name="seer-pages"))
        if self.cfg.draft_lessons:
            self._tasks.append(asyncio.create_task(LessonDrafter(self).run(), name="seer-lesson-drafter"))

    async def connect(self) -> None:
        await self.bus.start()
        self.outbox.start()
        if self.cfg.dispatch.url:
            await self.news.listen()

    async def stop(self) -> None:
        if spending := getattr(self.provider, "spending", None):
            spending.stopping = True
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        await self.outbox.stop()
        await self.tools.close()
        await self.links.close()
        await self.bus.close()

    def info(self) -> dict[str, Any]:
        pages = self.pages.all(10_000)
        return {"site": self.cfg.site, "relay": self.cfg.relay.enabled, "connected": self.bus.connected,
                "provider": self.provider.name, "model": getattr(self.provider, "model", None),
                "spending": self.spending(), "lessons": len(self.knowledge.all(10_000)),
                "methods": len(self.methods.all()), "lesson_drafts": self.lesson_drafts.waiting(),
                "pages": len(pages), "pages_in_doubt": sum(1 for p in pages if any(s.doubts for s in p.statements)),
                "knowledge_drafts": self.pages.waiting(),
                "dispatch": self.cfg.dispatch.url is not None, "investigates": self.cfg.investigate is not None,
                "learns": self.cfg.dispatch.url is not None and self.cfg.dispatch.learn,
                "unsent_events": self.outbox.unsent(),
                "neighbors": [n.name for n in self.cfg.neighbors], "unreachable": dict(self.tools.unreachable)}

    # -- lessons ---------------------------------------------------------------------------------------------
    def add_lesson(self, title: str, body: str, *, tags: list[str] | None = None, entities: list[str] | None = None,
                   origin: str | None = None, project: str | None = None, evidence: list[Evidence] | None = None,
                   lesson_id: str | None = None, actor: str = "api") -> Lesson:
        """Without ``project``, it is found out a moment later (:class:`~.by_project.Sorter`)."""
        with self.db.transaction():
            lesson = self.knowledge.add(title, body, tags=tags, entities=entities, origin=origin, project=project,
                                        evidence=evidence, lesson_id=lesson_id)
            said = {"lesson_id": lesson.id, "title": title, "tags": lesson.tags, "origin": origin, "source": origin}
            said |= {"namespace": project} if project else {}
            self.outbox.record("lesson.added", lesson.id, said, entities=lesson.entities, actor=actor)
        self.projects.wake.set()
        return lesson

    def update_lesson(self, lesson_id: str, actor: str = "api", **fields: Any) -> Lesson:
        with self.db.transaction():
            about = self.knowledge.get(lesson_id).entities
            lesson = self.knowledge.update(lesson_id, **fields)
            self.outbox.record("lesson.updated", lesson.id, {"lesson_id": lesson.id, "title": lesson.title},
                               entities=lesson.entities, actor=actor)
            for e in about:  # a page can rest on it
                self.pages.check(e)
        self.projects.wake.set()
        return lesson

    def delete_lesson(self, lesson_id: str, actor: str = "api") -> None:
        with self.db.transaction():
            lesson = self.knowledge.get(lesson_id)
            self.knowledge.delete(lesson_id)
            self.outbox.record("lesson.removed", lesson_id, {"lesson_id": lesson_id}, entities=lesson.entities,
                               actor=actor)
            for e in lesson.entities:
                self.pages.check(e)

    async def lessons_for(self, case_id: str, limit: int = 5) -> list[RecalledLesson]:
        """What earlier cases taught that bears on this one, best first, without asking the model."""
        case = await self.case(case_id)
        data = case.get("data") or {}
        entities = list(case.get("entities") or [])
        return await recall(self.knowledge, self.links, case["title"], entities, limit,
                            root=context_root(data), alarm=context_alarm(data), not_from=case["id"], strict=True,
                            since=began(data, case.get("opened")), ours=await self.projects.lessons_of(entities, case_id))

    async def options_for(self, case_id: str) -> Comparison:
        """What each option at a case's open step is expected to cost (:mod:`seer.options`), without asking the model."""
        return await compare(await self.case(case_id), self.methods)

    async def case(self, case_id: str) -> dict[str, Any]:
        """A case, from Dispatch."""
        link = self.cfg.dispatch
        if not link.url:
            raise ValueError("Seer isn't set up to read Dispatch's cases (dispatch.url)")
        try:
            r = await self.links.client(link.url, link.token, 10).get(f"/cases/{quote(case_id, safe='')}")
            if r.status_code == 404:
                raise LookupError(f"Dispatch has no case {case_id!r}")
            case: dict[str, Any] = r.raise_for_status().json()
        except (httpx.HTTPError, ValueError) as e:
            raise PieceAway(f"Dispatch didn't answer: {str(e) or type(e).__name__}") from e
        return case

    async def names(self, entities: list[str]) -> list[str]:
        """What Lattice calls things. One that has no name, or when Lattice is away, keeps its id."""
        async def one(e: str) -> str:
            try:
                return str((await self.links.of_entity(e)).raise_for_status().json()["name"] or e)
            except (httpx.HTTPError, LookupError, TypeError, ValueError):
                return e

        return list(await asyncio.gather(*map(one, entities))) if self.cfg.lattice.url else entities

    async def projects_listed(self) -> list[dict[str, Any]]:
        """The projects, each with how many drafts wait for a person: of lessons, and of what is known about a thing."""
        out = []
        for r in await self.projects.listed():
            its = await self.projects.where(r["name"])
            out.append(r | {"open": self.lesson_drafts.waiting(its) + self.pages.waiting(its)})
        return out

    # -- methods ---------------------------------------------------------------------------------------------
    async def history(self, tags: list[str], since: str) -> dict[str, list[Reading]]:
        """The readings of some tags, from Sigint: what each last said in every thousandth of the time, so that they line up. One
        that said nothing in it comes with the last it said before, at the time it did."""
        link = self.cfg.sigint
        assert link.url is not None
        try:
            r = await self.links.client(link.url, link.token, link.timeout).get(
                "/ops/history", params={"tag": tags, "since": since, "points": 1000})
            if r.status_code in (400, 422):
                raise ValueError(f"Sigint can't read that: {r.json().get('detail')}")
            got = r.raise_for_status().json()
        except httpx.HTTPError as e:
            raise PieceAway(f"Sigint didn't answer: {str(e) or type(e).__name__}") from e
        if got.get("note"):
            raise PieceAway(f"Sigint has no readings to give: {got['note']}")
        out = {t["tag"]: [Reading(at=d[0], value=d[3]) for d in t["drawn"]] for t in got["tags"]}
        for t in got["tags"]:  # one that reports only changes and said nothing in that time is still what it last was
            if not out[t["tag"]] and (last := t.get("before")):
                out[t["tag"]] = [Reading(at=last["at"], value=last["value"])]
        return out

    def _check_methods(self) -> None:
        there = {m.name for m in self.methods.all()}
        packages = {m.package for m in self.methods.all()} - {""}
        for project, its in self.cfg.methods.items():
            if gone := set(its.packages) - packages:
                log.warning("methods.%s names packages that aren't installed or bring none: %s", project, ", ".join(sorted(gone)))
            if gone := set(its.without) - there:
                log.warning("methods.%s leaves out methods there aren't: %s", project, ", ".join(sorted(gone)))

    def methods_of(self, project: str | None) -> Register:
        """What a project is offered. When it isn't known which one it is, what all of them are."""
        by = self.cfg.methods
        if not by:
            return self.methods
        packages = set(by[project].packages) if project in by else set()
        without = {n for k, its in by.items() for n in its.without if project is None or k == project}
        return self.methods.only(lambda m: m.name not in without and (not m.package or m.package in packages))

    async def methods_listed(self, project: str | None = None) -> list[dict[str, Any]]:
        """Those a project is offered, or all of them. ``projects`` says who is offered each."""
        offered = {r["name"]: {m.name for m in self.methods_of(r["name"]).all()} for r in await self.projects.listed()}
        shown = self.methods_of(project) if project else self.methods
        return [m.about() | {"projects": [p for p, its in offered.items() if m.name in its]} for m in shown.all()]

    async def run_method(self, name: str, inputs: dict[str, Any], project: str | None = None) -> Result:
        """Run a calculation (:mod:`seer.methods`). Nothing is kept: a result counts once an answer rests on it. With ``project``,
        only one that it is offered."""
        self.methods.get(name)
        its = self.methods_of(project) if project else self.methods
        if name not in (names := [m.name for m in its.all()]):
            raise LookupError(f"{project} isn't offered the method {name!r}. It has {', '.join(names)}")
        return await its.run(name, inputs)

    # -- answers ---------------------------------------------------------------------------------------------
    async def ask(self, question: str, *, entities: list[str] | None = None, context: dict[str, Any] | None = None,
                  case_id: str | None = None, asked_by: str = "api", correlation: str | None = None,
                  project: str | None = None) -> Answer:
        """Find the lessons that bear on the question, ask the provider, and keep the answer. ``project`` is the one that whoever
        asks is looking at, for a question that names no thing or case."""
        ctx = dict(context or {})
        self.people.meet(asked_by)
        self.people.read(ctx)
        about = ctx
        # Whoever asks may have said only which case it is about: when that began decides too.
        if case_id and self.cfg.dispatch.url and began(ctx, ctx.get("opened")) is None:
            try:
                case = await self.case(case_id)
                about = {"opened": case.get("opened"), **(case.get("data") or {}), **ctx}
            except (LookupError, PieceAway) as e:
                log.warning("picking lessons without what case %s says: %s", case_id, e)
        lessons = await recall(self.knowledge, self.links, question, list(entities or []), self.cfg.lessons_per_answer,
                               root=context_root(about), alarm=context_alarm(about), since=began(about, about.get("opened")),
                               ours=await self.projects.lessons_of(list(entities or []), case_id, project))
        if case_id:
            ctx.setdefault("case_id", case_id)
        if entities:
            ctx.setdefault("entities", ", ".join(entities))
        ctx.pop(KNOWN, None)
        known = self.pages.known(list(entities or []))
        if known:
            ctx[KNOWN] = "".join(f"\n  [{s.id}] {p.name}: {s.text}"
                                 + (f" (in doubt: {'; '.join(s.doubts.values())})" if s.doubts else "") for p, s in known)
        place = await self.projects.of(list(entities or []), case_id, project)
        tools = self.tools.offering(self.methods_of(place)) if self.cfg.methods and self.tools.methods else self.tools
        try:
            reply = await self._answer(question, lessons, ctx, tools)
        except CannotFill as e:  # what Seer has learned still helps
            reply = await EchoProvider().answer(question, lessons, ctx)
            reply.text = f"Seer couldn't ask its model: {e}.\n\n{reply.text}"
            reply.usage, reply.steps = e.usage, e.steps
        place = place or await self.projects.of(list(entities or []), case_id, project)
        ans = Answer(id=f"ans_{new_id()}", question=question, text=reply.text, lessons=reply.cited,
                     recalled=[{"id": x.id, "title": x.title, "why": x.why, "applies": x.applies} for x in lessons],
                     known=[{"id": s.id, "entity": p.entity, "text": s.text, "doubt": "; ".join(s.doubts.values()),
                             "cited": s.id in reply.text} for p, s in known],
                     entities=list(entities or []), case_id=case_id, project=place, model=reply.model, usage=reply.usage,
                     steps=reply.steps, asked_by=asked_by, at=now())
        with self.db.transaction():
            self.db.execute("INSERT INTO seer_answers (id, question, body, case_id, project, at) VALUES (?, ?, ?, ?, ?, ?)",
                            (ans.id, question, dumps(ans.model_dump(mode="json")), case_id, place, iso(ans.at)))
            self.outbox.record("answer.given", ans.id, {"answer_id": ans.id, "question": question, "lessons": ans.lessons,
                                                        "case_id": case_id, "model": ans.model,
                                                        "tools": [x["tool"] for x in ans.steps],
                                                        **({"namespace": place} if place else {})},
                               entities=ans.entities, correlation=correlation, actor=asked_by)
        return ans

    async def _answer(self, question: str, lessons: list[RecalledLesson], ctx: dict[str, Any], tools: Toolbox) -> Reply:
        """Every question to a model goes through here, so that it isn't told who anybody is (:mod:`seer.private`)."""
        if type(self.provider) is EchoProvider:  # no model
            return await self.provider.answer(question, lessons, ctx, tools=tools or None)
        veil = self.people.veil()
        told = VeiledTools(tools, veil) if tools else None
        reply = await self.provider.answer(veil.hide(question), [veil.lesson(x) for x in lessons], veil.hide_all(ctx),
                                           tools=cast("Toolbox | None", told))  # fmt: skip
        reply.text = veil.show(reply.text)
        return reply

    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        """Every form a model fills in goes through here, so that it isn't told who anybody is (:mod:`seer.private`)."""
        veil = self.people.veil()
        got = await fill(self.provider, task, veil.hide(text), veil.hide_form(schema))
        got.data = veil.show_all(got.data)
        return got

    async def draft_alarm(self, text: str) -> AlarmDraft:
        """Turn a sentence into a draft alarm in Sigint, for a person to check (:mod:`seer.drafts`)."""
        return await Drafter(self).alarm(text)

    async def draft_process(self, process: str, text: str) -> ProcessDraft:
        """Turn a sentence into a draft change to a process in Dispatch (:mod:`seer.process_drafts`)."""
        return await ProcessDrafter(self).draft(process, text)

    # -- investigations --------------------------------------------------------------------------------------
    async def investigate(self, case_id: str, *, asked_by: str = "api") -> Investigation:
        """Look into a case (:mod:`seer.investigate`): keep the facts, have the model weigh them, and keep what came of it."""
        return await self.weigh(*await self.look_into(case_id, asked_by=asked_by))

    async def look_into(self, case_id: str, *, asked_by: str) -> tuple[Investigation, str, str | None]:
        """Gather and keep the facts of a case. Returns them with what :meth:`weigh` needs: the model's text, and the chain."""
        case = await self.case(case_id)
        inv, text = await look(self, case)
        place = await self.projects.of(inv.entities, inv.case_id)
        inv = inv.model_copy(update={"asked_by": asked_by, "project": place})
        self.db.execute("INSERT INTO seer_investigations (id, case_id, asked_by, body, project, at) VALUES (?, ?, ?, ?, ?, ?)",
                        (inv.id, inv.case_id, asked_by, dumps(inv.model_dump(mode="json")), place, iso(inv.at)))
        return inv, text, case.get("correlation")

    async def weigh(self, inv: Investigation, text: str, correlation: str | None) -> Investigation:
        """Have the model weigh the facts, once, and post each possible cause on Relay."""
        inv = await weigh(self, inv, text)
        fact = {e.key: e for e in inv.evidence}
        with self.db.transaction():
            self._keep(inv)
            for h in inv.hypotheses:
                cited = [fact[k].model_dump(mode="json", include={"source", "ref", "text"}) for k in h.evidence]
                data = {"investigation_id": inv.id, "case_id": inv.case_id, "summary": f"{SAID[h.verdict]}: {h.cause}",
                        "cause": h.cause, "verdict": h.verdict, "why": h.why, "check": h.check, "evidence": cited,
                        "model": inv.model, **({"namespace": inv.project} if inv.project else {})}  # fmt: skip
                self.outbox.record("hypothesis.posted", inv.id, data, entities=inv.entities,
                                   correlation=correlation, actor=inv.asked_by)
        return inv

    def _keep(self, inv: Investigation) -> None:
        self.db.execute("UPDATE seer_investigations SET body = ? WHERE id = ?", (dumps(inv.model_dump(mode="json")), inv.id))

    def unfinished(self) -> None:
        """Say so on the investigations that were being weighed when Seer stopped. Their facts stand alone."""
        for r in self.db.query("SELECT body FROM seer_investigations WHERE body LIKE ?", ('%"weighing": true%',)):
            inv = Investigation.model_validate(loads(r["body"]))
            if inv.weighing:
                self._keep(inv.model_copy(update={"weighing": False, "note": STOPPED}))

    def investigations(self, case_id: str | None = None, limit: int = 50,
                       where: tuple[str, list[str]] = ("1 = 1", [])) -> list[Investigation]:
        """Newest first."""
        return [Investigation.model_validate(r) for r in self._newest("seer_investigations", case_id, limit, where)]

    def _newest(self, table: str, case_id: str | None, limit: int, where: tuple[str, list[str]]) -> list[dict[str, Any]]:
        """What a table keeps, of a case and of those that ``where`` keeps: SQL and its parameters."""
        only, args = (f"{where[0]} AND case_id = ?", [*where[1], case_id]) if case_id else where
        rows = self.db.query(f"SELECT body, project FROM {table} WHERE {only} ORDER BY at DESC LIMIT ?", (*args, limit))
        return [loads(r["body"]) | {"project": r["project"]} for r in rows]

    def investigation(self, investigation_id: str) -> Investigation:
        r = self.db.one("SELECT body, project FROM seer_investigations WHERE id = ?", (investigation_id,))
        if r is None:
            raise LookupError(f"no investigation {investigation_id!r}")
        return Investigation.model_validate(loads(r["body"]) | {"project": r["project"]})

    def investigated_since(self, t: datetime, asked_by: str) -> int:
        row = self.db.one("SELECT COUNT(*) AS n FROM seer_investigations WHERE at >= ? AND asked_by = ?", (iso(t), asked_by))
        return int(row["n"]) if row else 0

    def answers(self, case_id: str | None = None, limit: int = 50,
                where: tuple[str, list[str]] = ("1 = 1", [])) -> list[Answer]:
        return [Answer.model_validate(r) for r in self._newest("seer_answers", case_id, limit, where)]

    def answer(self, answer_id: str) -> Answer:
        r = self.db.one("SELECT body, project FROM seer_answers WHERE id = ?", (answer_id,))
        if r is None:
            raise LookupError(f"no answer {answer_id!r}")
        return Answer.model_validate(loads(r["body"]) | {"project": r["project"]})


