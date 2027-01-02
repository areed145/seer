"""The HTTP API and the consoles, served by ``seer serve`` (default port 8104): the terminal console at ``/``
(:mod:`seer.terminal`) and the web page at ``/web``.

Every route except those and ``/healthz`` needs ``Authorization: Bearer <SEER_TOKEN>`` when a token is set.
"""

from __future__ import annotations

import logging
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import AliasChoices, BaseModel, Field

from . import __version__, cards
from .config import Config
from .db import Database
from .drafts import DraftError
from .investigate import PieceAway
from .lesson_drafts import DecidedError
from .node import guard, make_bus, mount_basics
from .process_drafts import TakenError
from .providers import CannotFill
from .service import SeerService

log = logging.getLogger("seer")


Project = Annotated[str | None, Query(min_length=1, description="Only of this project, as GET /api/projects names it")]
LOOKING = Field(None, min_length=1, description="The project of whoever asks, for what names no thing or case")


class AskIn(BaseModel):
    question: str = Field(examples=["Why does the boiler pressure drop every morning?"])
    entities: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    case_id: str | None = None
    project: str | None = LOOKING
    asked_by: str = "api"


class DescriptionIn(BaseModel):
    text: str = Field(examples=["Tell me if the garage door is open for an hour while we're away"])


class ProcessDescriptionIn(BaseModel):
    process: str = Field(description="The process's name in Dispatch", examples=["alarm"])
    text: str = Field(examples=["After triage, have ops check the house within 30 minutes"])


class InvestigateIn(BaseModel):
    case_id: str = Field(description="The case's id in Dispatch")
    asked_by: str = "api"


# A lesson's origin was called source, which callers may still send.
ORIGIN = Field(None, validation_alias=AliasChoices("origin", "source"), description="Where it came from, such as a case's id")


class MethodIn(BaseModel):
    inputs: dict[str, Any] = Field(description="As the method's own inputs say, in GET /methods/{name}")


class LessonIn(BaseModel):
    title: str
    body: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    origin: str | None = ORIGIN
    project: str | None = LOOKING


class DraftLessonIn(BaseModel):
    case_id: str = Field(description="The id in Dispatch of a case that has closed")
    asked_by: str = "api"


class AcceptIn(BaseModel):
    by: str = Field(description="The person who accepts it", examples=["adam"])
    title: str | None = Field(None, description="In the person's own words. Without it, as it was drafted")
    body: str | None = Field(None, description="In the person's own words. Without it, as it was drafted")
    tags: list[str] | None = None


class DeclineIn(BaseModel):
    by: str = Field(description="The person who declines it", examples=["adam"])
    why: str = ""


class DraftKnowledgeIn(BaseModel):
    entity: str = Field(min_length=1, description="The thing's id in Lattice")
    asked_by: str = "api"


class AcceptKnowledgeIn(BaseModel):
    by: str = Field(description="The person who accepts it", examples=["adam"])
    words: dict[str, str] = Field(default_factory=dict, description="The person's own words for a change, by its key")
    without: list[str] = Field(default_factory=list, description="The keys of the changes to leave out")


class ConfirmIn(BaseModel):
    by: str = Field(description="The person who says so", examples=["adam"])


class LessonPatch(BaseModel):
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None
    entities: list[str] | None = None
    origin: str | None = ORIGIN


def build_service(cfg: Config) -> SeerService:
    return SeerService(cfg, Database(cfg.store), make_bus(cfg))


def _serve_terminal(app: FastAPI, cfg: Config) -> bool:
    """Serve the terminal console at ``/``, reading this Seer over its own API. False when it can't be."""
    http = cfg.http
    if not http.console:
        return False
    try:
        from .terminal import mount
        from .tui import TABS
    except ImportError as e:
        log.warning("the terminal console needs the tui extra (%s); serving the web page only", e)
        return False
    host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(http.host, http.host)
    command = [sys.executable, "-m", "seer", "--url", f"http://{f'[{host}]' if ':' in host else host}:{http.port}"]
    if http.console_person:
        command += ["--person", http.console_person]
    if not (http.console_sign_in and http.token) and not http.console_act:
        command.append("--read-only")  # nobody has said who they are
    mount(app, piece="seer", command=command, env={"SEER_TOKEN": http.token} if http.token else {}, token=http.token,
          sign_in=http.console_sign_in, tabs=TABS, limit=http.consoles)  # fmt: skip
    return True


def create_app(cfg: Config, service: SeerService | None = None, *, start: bool = True) -> FastAPI:
    svc = service or build_service(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if start:
            await svc.start()
        try:
            yield
        finally:
            if start:
                await svc.stop()

    app = FastAPI(title="Seer", version=__version__, lifespan=lifespan,
                  description="Agents and knowledge: answers from lessons and a model, over every other piece.")
    app.state.service = svc
    g = guard(cfg.http.token)
    mount_basics(app, lambda: {"ok": True, "site": cfg.site, "provider": svc.provider.name})
    if not _serve_terminal(app, cfg):

        @app.get("/", include_in_schema=False)
        async def console() -> RedirectResponse:
            return RedirectResponse("web")

    def found(fn: Any) -> Any:
        try:
            return fn()
        except LookupError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/api/info", dependencies=g)
    async def info() -> dict[str, Any]:
        return svc.info() | {"version": __version__}

    async def of(project: str | None) -> tuple[str, list[str]]:
        return await svc.projects.where(project) if project else ("1 = 1", [])

    @app.get("/api/projects", dependencies=g)
    async def projects() -> list[dict[str, Any]]:
        """The projects Seer has answers and lessons of, this node's own first. ``open`` is how many drafts wait for a person."""
        return await svc.projects_listed()

    @app.post("/ask", dependencies=g)
    async def ask(body: AskIn) -> dict[str, Any]:
        ans = await svc.ask(body.question, entities=body.entities, context=body.context, case_id=body.case_id,
                            asked_by=body.asked_by, project=body.project)
        return ans.model_dump(mode="json")

    @app.post("/drafts/alarm", dependencies=g)
    async def draft_alarm(body: DescriptionIn) -> dict[str, Any]:
        """A sentence as a draft alarm, kept in Sigint for a person to check. Seer can't turn it on."""
        try:
            return (await svc.draft_alarm(body.text)).model_dump(mode="json")
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except CannotFill as e:
            raise HTTPException(503, str(e)) from e
        except DraftError as e:
            raise HTTPException(502, str(e)) from e

    @app.post("/drafts/process", dependencies=g)
    async def draft_process(body: ProcessDescriptionIn) -> dict[str, Any]:
        """A sentence as a draft change to a process, kept in Dispatch for a person to check. Seer can't turn it on."""
        try:
            return (await svc.draft_process(body.process, body.text)).model_dump(mode="json")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except CannotFill as e:
            raise HTTPException(503, str(e)) from e
        except TakenError as e:
            raise HTTPException(409, str(e)) from e
        except DraftError as e:
            raise HTTPException(502, str(e)) from e

    @app.post("/drafts/lessons", dependencies=g, status_code=201)
    async def draft_lesson(body: DraftLessonIn) -> dict[str, Any]:
        """Draft what a closed case taught, for a person to accept. Its ``state`` is ``nothing`` when there is no lesson in it."""
        try:
            return (await svc.lesson_drafts.draft(body.case_id, asked_by=body.asked_by)).model_dump(mode="json")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except DecidedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except TimeoutError as e:
            raise HTTPException(503, "the model took too long") from e
        except CannotFill as e:
            raise HTTPException(503, str(e)) from e
        except PieceAway as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/drafts/lessons", dependencies=g)
    async def lesson_drafts(state: Literal["waiting", "accepted", "declined", "nothing", "any"] = "waiting",
                            case_id: str | None = None, project: Project = None,
                            limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        """Drafts of lessons, newest first. No answer uses one."""
        rows = svc.lesson_drafts.all(None if state == "any" else state, case_id, limit, await of(project))
        return [d.model_dump(mode="json") for d in rows]

    @app.get("/drafts/lessons/{draft_id}", dependencies=g)
    async def lesson_draft(draft_id: str) -> dict[str, Any]:
        return dict(found(lambda: svc.lesson_drafts.get(draft_id).model_dump(mode="json")))

    def decided(fn: Any) -> Any:
        try:
            return found(fn)
        except PermissionError as e:
            raise HTTPException(403, str(e)) from e
        except DecidedError as e:
            raise HTTPException(409, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/drafts/lessons/{draft_id}/accept", dependencies=g)
    async def accept_lesson(draft_id: str, body: AcceptIn) -> dict[str, Any]:
        """Make a draft a lesson, and return the lesson. 403 for an agent, 409 when the draft isn't waiting."""
        does = svc.lesson_drafts.accept
        return dict(decided(lambda: does(draft_id, **body.model_dump()).model_dump(mode="json")))

    @app.post("/drafts/lessons/{draft_id}/decline", dependencies=g)
    async def decline_lesson(draft_id: str, body: DeclineIn) -> dict[str, Any]:
        """Its case is never drafted from again. 403 for an agent, 409 when the draft isn't waiting."""
        return dict(decided(lambda: svc.lesson_drafts.decline(draft_id, body.by, body.why).model_dump(mode="json")))

    @app.post("/drafts/knowledge", dependencies=g, status_code=201)
    async def draft_knowledge(body: DraftKnowledgeIn) -> dict[str, Any]:
        """Draft what is known about a thing, or how its page should change. ``state`` is ``nothing`` when nothing should."""
        try:
            return (await svc.pages.draft(body.entity, asked_by=body.asked_by)).model_dump(mode="json")
        except DecidedError as e:
            raise HTTPException(409, str(e)) from e
        except TimeoutError as e:
            raise HTTPException(503, "the model took too long") from e
        except CannotFill as e:
            raise HTTPException(503, str(e)) from e

    @app.get("/drafts/knowledge", dependencies=g)
    async def knowledge_drafts(state: Literal["waiting", "accepted", "declined", "nothing", "any"] = "waiting",
                               entity: str | None = None, project: Project = None,
                               limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        """Drafts of what is known, newest first. No answer uses one."""
        rows = svc.pages.drafts(None if state == "any" else state, entity, limit, await of(project))
        return [d.model_dump(mode="json") for d in rows]

    @app.get("/drafts/knowledge/{draft_id}", dependencies=g)
    async def knowledge_draft(draft_id: str) -> dict[str, Any]:
        return dict(found(lambda: svc.pages.draft_of(draft_id).model_dump(mode="json")))

    @app.post("/drafts/knowledge/{draft_id}/accept", dependencies=g)
    async def accept_knowledge(draft_id: str, body: AcceptKnowledgeIn) -> dict[str, Any]:
        """Make the changes, and return the page. 403 for an agent, 409 when the draft isn't waiting."""
        does = svc.pages.accept
        return dict(decided(lambda: does(draft_id, **body.model_dump()).model_dump(mode="json")))

    @app.post("/drafts/knowledge/{draft_id}/decline", dependencies=g)
    async def decline_knowledge(draft_id: str, body: DeclineIn) -> dict[str, Any]:
        """The page stays as it is. 403 for an agent, 409 when the draft isn't waiting."""
        return dict(decided(lambda: svc.pages.decline(draft_id, body.by, body.why).model_dump(mode="json")))

    @app.get("/api/cards", dependencies=g)
    async def things_cards(entity: str) -> dict[str, Any]:
        """What to show about one thing, as the cards that every piece offers in one shape: what is known, and the lessons."""
        return {"cards": cards.about(svc, entity)}

    @app.get("/knowledge", dependencies=g)
    async def knowledge(project: Project = None, limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        """What is known, a page for each thing, those changed last first."""
        return [p.model_dump(mode="json") for p in svc.pages.all(limit, await of(project))]

    @app.get("/knowledge/{entity}", dependencies=g)
    async def known(entity: str) -> dict[str, Any]:
        """What is known about one thing, by its Lattice id."""
        return dict(found(lambda: svc.pages.get(entity).model_dump(mode="json")))

    @app.get("/knowledge/{entity}/versions", dependencies=g)
    async def known_before(entity: str) -> list[dict[str, Any]]:
        """The page after each change a person made, newest first."""
        return [p.model_dump(mode="json") for p in svc.pages.versions(entity)]

    @app.post("/knowledge/{entity}/statements/{statement_id}/confirm", dependencies=g)
    async def confirm(entity: str, statement_id: str, body: ConfirmIn) -> dict[str, Any]:
        """A person says that a statement in doubt still holds. 403 for an agent."""
        return dict(decided(lambda: svc.pages.confirm(entity, statement_id, body.by).model_dump(mode="json")))

    @app.get("/answers", dependencies=g)
    async def answers(case_id: str | None = None, project: Project = None,
                      limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        return [a.model_dump(mode="json") for a in svc.answers(case_id, limit, await of(project))]

    @app.get("/answers/{answer_id}", dependencies=g)
    async def answer(answer_id: str) -> dict[str, Any]:
        return dict(found(lambda: svc.answer(answer_id).model_dump(mode="json")))

    @app.post("/investigations", dependencies=g, status_code=201)
    async def investigate(body: InvestigateIn) -> dict[str, Any]:
        """Look into a case now, also one Seer looked into before. It changes nothing in any piece."""
        try:
            return (await svc.investigate(body.case_id, asked_by=body.asked_by)).model_dump(mode="json")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except PieceAway as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/investigations", dependencies=g)
    async def investigations(case_id: str | None = None, project: Project = None,
                             limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        return [i.model_dump(mode="json") for i in svc.investigations(case_id, limit, await of(project))]

    @app.get("/investigations/{investigation_id}", dependencies=g)
    async def investigation(investigation_id: str) -> dict[str, Any]:
        return dict(found(lambda: svc.investigation(investigation_id).model_dump(mode="json")))

    @app.get("/methods", dependencies=g)
    async def methods(project: Project = None) -> list[dict[str, Any]]:
        """The calculations Seer can run, without their inputs. ``projects`` are those that are offered each."""
        return [{k: v for k, v in m.items() if k not in ("inputs", "examples")} for m in await svc.methods_listed(project)]

    @app.get("/methods/{name}", dependencies=g)
    async def method(name: str) -> dict[str, Any]:
        """One method: the practice it follows, when it holds, its inputs as a JSON Schema, and a worked example."""
        return dict(found(lambda: svc.methods.get(name).about()))

    @app.post("/methods/{name}", dependencies=g)
    async def run_method(name: str, body: MethodIn, project: Project = None) -> dict[str, Any]:
        """Run a method, with ``project`` only one that it is offered. One that can't answer says so in ``refused`` and ``says``.
        Nothing is kept, and no model is asked."""
        try:
            return (await svc.run_method(name, body.inputs, project)).model_dump(mode="json")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except PieceAway as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/cases/{case_id}/lessons", dependencies=g)
    async def lessons_for(case_id: str, limit: int = Query(5, ge=1, le=50)) -> list[dict[str, Any]]:
        """What earlier cases taught that bears on a case in Dispatch, best first, each with why it was picked. It doesn't ask the
        model."""
        try:
            return [x.model_dump(mode="json") for x in await svc.lessons_for(case_id, limit)]
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except PieceAway as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/cases/{case_id}/options", dependencies=g)
    async def options_for(case_id: str) -> dict[str, Any]:
        """What each option at the open step of a case in Dispatch is expected to cost, with what is lost until it works. 404 when
        the step has no options with estimates. It doesn't ask the model, and nothing is kept."""
        try:
            return (await svc.options_for(case_id)).model_dump(mode="json")
        except LookupError as e:
            raise HTTPException(404, str(e)) from e
        except ValueError as e:
            raise HTTPException(422, str(e)) from e
        except PieceAway as e:
            raise HTTPException(502, str(e)) from e

    @app.get("/lessons", dependencies=g)
    async def lessons(q: str | None = None, entity: Annotated[list[str] | None, Query()] = None, project: Project = None,
                      limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        """All lessons, or with ``q`` and/or ``entity`` (repeatable) the ones that match, best first."""
        its = await of(project)
        know = svc.knowledge
        hits = know.search(q or "", entities=entity, limit=limit, where=its) if q or entity else know.all(limit, its)
        return [x.model_dump(mode="json") for x in hits]

    @app.post("/lessons", dependencies=g, status_code=201)
    async def add(body: LessonIn) -> dict[str, Any]:
        place = await svc.projects.of(body.entities, body.origin, body.project)
        return svc.add_lesson(body.title, body.body, tags=body.tags, entities=body.entities, origin=body.origin,
                              project=place).model_dump(mode="json")

    @app.get("/lessons/{lesson_id}", dependencies=g)
    async def lesson(lesson_id: str) -> dict[str, Any]:
        return dict(found(lambda: svc.knowledge.get(lesson_id).model_dump(mode="json")))

    @app.patch("/lessons/{lesson_id}", dependencies=g)
    async def update(lesson_id: str, body: LessonPatch) -> dict[str, Any]:
        return dict(found(lambda: svc.update_lesson(lesson_id, **body.model_dump()).model_dump(mode="json")))

    @app.delete("/lessons/{lesson_id}", dependencies=g, status_code=204)
    async def delete(lesson_id: str) -> None:
        found(lambda: svc.delete_lesson(lesson_id))

    return app
