"""Lessons Seer remembers, and the answers it gives."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class Lesson(BaseModel):
    """Something learned that should change what happens next time: a cause, a fix, a thing to check first."""

    id: str
    title: str
    body: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list, description="Lattice ids the lesson is about")
    source: str | None = Field(None, description="Where it came from, such as a Dispatch case id")
    created: datetime
    updated: datetime


class Answer(BaseModel):
    id: str
    question: str
    text: str
    lessons: list[str] = Field(default_factory=list, description="Ids of the lessons the answer drew on")
    entities: list[str] = Field(default_factory=list)
    case_id: str | None = None
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(default_factory=list, description="Tool calls made on the other pieces")
    asked_by: str
    at: datetime
