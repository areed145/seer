"""The HTTP API and the console, served by ``seer serve`` (default port 8104).

Every route except ``/healthz`` and ``/`` needs ``Authorization: Bearer <SEER_TOKEN>`` when a token is set.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from . import __version__
from .config import Config
from .db import Database
from .node import guard, make_bus, mount_basics
from .service import SeerService


class AskIn(BaseModel):
    question: str = Field(examples=["Why does the boiler pressure drop every morning?"])
    entities: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    case_id: str | None = None
    asked_by: str = "api"


class LessonIn(BaseModel):
    title: str
    body: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    source: str | None = None


class LessonPatch(BaseModel):
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None
    entities: list[str] | None = None
    source: str | None = None


def build_service(cfg: Config) -> SeerService:
    return SeerService(cfg, Database(cfg.store), make_bus(cfg))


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

    def found(fn: Any) -> Any:
        try:
            return fn()
        except LookupError as e:
            raise HTTPException(404, str(e)) from e

    @app.get("/api/info", dependencies=g)
    async def info() -> dict[str, Any]:
        return svc.info() | {"version": __version__}

    @app.post("/ask", dependencies=g)
    async def ask(body: AskIn) -> dict[str, Any]:
        ans = await svc.ask(body.question, entities=body.entities, context=body.context, case_id=body.case_id,
                            asked_by=body.asked_by)
        return ans.model_dump(mode="json")

    @app.get("/answers", dependencies=g)
    async def answers(case_id: str | None = None, limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        return [a.model_dump(mode="json") for a in svc.answers(case_id, limit)]

    @app.get("/answers/{answer_id}", dependencies=g)
    async def answer(answer_id: str) -> dict[str, Any]:
        return dict(found(lambda: svc.answer(answer_id).model_dump(mode="json")))

    @app.get("/lessons", dependencies=g)
    async def lessons(q: str | None = None, entity: Annotated[list[str] | None, Query()] = None,
                      limit: int = Query(50, ge=1, le=500)) -> list[dict[str, Any]]:
        """All lessons, or with ``q`` and/or ``entity`` (repeatable) the ones that match, best first."""
        hits = svc.knowledge.search(q or "", entities=entity, limit=limit) if (q or entity) else svc.knowledge.all(limit)
        return [x.model_dump(mode="json") for x in hits]

    @app.post("/lessons", dependencies=g, status_code=201)
    async def add(body: LessonIn) -> dict[str, Any]:
        return svc.add_lesson(body.title, body.body, tags=body.tags, entities=body.entities,
                              source=body.source).model_dump(mode="json")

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
