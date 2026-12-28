"""Lessons Seer remembers, and the answers it gives."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field


class Evidence(BaseModel):
    """One fact about a case, from the piece that owns it."""

    key: str = Field(description="What a hypothesis cites it by, such as e3")
    kind: str = Field(
        description="alarm, joined, upstream, command, mode, setting, value, other case, past case, past decision, known or "
        "lesson, and once a case is over also step, decision or outcome. On a page also document or person"
    )
    source: str = Field(description="The piece it was read from")
    ref: str | None = Field(None, description="The record's id there. Null when the fact is that nothing was found")
    at: datetime | None = None
    text: str


class Lesson(BaseModel):
    """Something learned that should change what happens next time: a cause, a fix, a thing to check first."""

    id: str
    title: str
    body: str
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list, description="Lattice ids the lesson is about")
    origin: str | None = Field(None, description="Where it came from, such as a Dispatch case id")
    project: str | None = Field(None, description="The namespace in Lattice of what it is about. Null while that isn't known yet")
    evidence: list[Evidence] = Field(default_factory=list, description="What it rests on, when Seer drafted it from a case")
    created: datetime
    updated: datetime

    @computed_field(description="What origin was called, until nothing reads it")  # type: ignore[prop-decorator]
    @property
    def source(self) -> str | None:
        return self.origin


class RecalledLesson(Lesson):
    """A lesson picked for one question: why, and whether it applies or only shares words with it."""

    why: str
    applies: bool = True


class LessonDraft(BaseModel):
    """What Seer thinks a closed case taught, or what an agent says that it learned. It is no lesson, and nothing uses it, until a
    person accepts it."""

    id: str
    case_id: str | None = Field(None, description="The case Seer drafted it from. Null for an agent's own")
    origin: str | None = Field(None, description="Where an agent says that its own comes from")
    state: Literal["waiting", "accepted", "declined", "nothing"] = Field(description="nothing: there is no lesson in the case, "
        "or whoever worked it wrote their own")  # fmt: skip
    title: str
    happened: str = ""
    why: str = Field("", description="Why it happened. Empty when the evidence doesn't show it")
    next_time: str = Field("", description="What to do or check first the next time. All of an agent's own")
    rests_on: dict[str, list[str]] = Field(default_factory=dict, description="For `happened`, `why` and `next_time`, the keys of "
        "the evidence each rests on")  # fmt: skip
    evidence: list[Evidence] = Field(default_factory=list)
    unread: dict[str, str] = Field(default_factory=dict, description="What couldn't be looked at, and why")
    tags: list[str] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    project: str | None = Field(None, description="The namespace in Lattice of what it is about. Null while that isn't known yet")
    note: str = Field("", description="Why there is nothing, or why a person declined it")
    lesson_id: str | None = Field(None, description="The lesson it became")
    decided_by: str | None = None
    decided: datetime | None = None
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)
    asked_by: str
    at: datetime

    @computed_field(description="The lesson's text if it is accepted as it is")  # type: ignore[prop-decorator]
    @property
    def body(self) -> str:
        parts = (("", self.next_time), ("What happened: ", self.happened), ("Why it happened: ", self.why))
        return "\n\n".join(f"{says}{text}" for says, text in parts if text)


class Statement(BaseModel):
    """One thing that is known about a thing as it stands now, with what it rests on."""

    id: str
    text: str
    evidence: list[Evidence]
    doubts: dict[str, str] = Field(default_factory=dict, description="By the key of a line of evidence, why it no longer holds. "
        "A statement with any is for another look")  # fmt: skip
    since: datetime


class KnowledgePage(BaseModel):
    """What is known about one thing in Lattice. A person accepted every statement."""

    entity: str = Field(description="The thing's id in Lattice")
    name: str
    project: str | None = Field(None, description="Its namespace in Lattice. Null while that isn't known yet")
    version: int = 0
    statements: list[Statement] = Field(default_factory=list)
    by: str = Field(description="Who changed it last")
    updated: datetime


class Change(BaseModel):
    """One change to a page that Seer suggests."""

    key: str = Field(description="What a person names it by when they decide, such as c1")
    do: Literal["add", "change", "remove"]
    statement: str | None = Field(None, description="The statement it changes or removes")
    was: str = ""
    text: str = ""
    evidence: list[str] = Field(description="Keys of the draft's evidence")
    why: str = ""


class KnowledgeDraft(BaseModel):
    """How Seer would change a thing's page. Nothing uses it until a person accepts it."""

    id: str
    entity: str
    name: str
    state: Literal["waiting", "accepted", "declined", "nothing"]
    base: int = Field(description="The version of the page it was drafted from. 0 when there was none")
    changes: list[Change]
    evidence: list[Evidence]
    unread: dict[str, str] = Field(default_factory=dict, description="What couldn't be looked at, and why")
    note: str = Field("", description="Why there is nothing to change, or why a person declined it")
    project: str | None = Field(None, description="The thing's namespace in Lattice. Null while that isn't known yet")
    decided_by: str | None = None
    decided: datetime | None = None
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)
    asked_by: str
    at: datetime


class AlarmDraft(BaseModel):
    """An alarm Seer made of a sentence, for a person to check. Sigint keeps it as a draft, which watches nothing."""

    text: str
    id: str | None = Field(None, description="The draft in Sigint, or null when it wasn't saved: no reading was found")
    alarm: dict[str, Any] = Field(description="The alarm as Sigint takes it, as far as it goes")
    missing: list[str] = Field(description="The form's fields a person still has to fill in")
    conditions: list[dict[str, Any]] = Field(default_factory=list, description="Each condition as a form has it, which can say "
        "what an unfinished alarm can't: `reading` (null when none was found), `kind`, `limit`, `lasting`, `not`, `about` (the "
        "person's words), and what is `missing` or `guessed` in it")  # fmt: skip
    guessed: list[str] = Field(default_factory=list, description="Fields Seer chose or worded without the sentence saying so")
    left_out: str = Field("", description="What the sentence asks for that an alarm can't say, and what a person has to look "
        "after")  # fmt: skip
    note: str | None = Field(None, description="What Sigint says the draft still needs")
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)


class ProcessDraft(BaseModel):
    """A change to a process that Seer made of a sentence. Dispatch keeps it as a draft, which no case follows."""

    text: str
    process: str
    saved: bool = Field(description="Whether Dispatch has the draft. Not when the sentence came to no change")
    version: int = Field(description="The version of the process to send back when changing it")
    steps: list[dict[str, Any]] = Field(description="All of its steps with the changes made")
    changes: list[dict[str, Any]] = Field(description="What was done: `do` (add, change, move, remove), `step` (its name), "
        "`about` (the person's words), and which of `who`, `minutes`, `late` and `place` are `missing` or `guessed`")  # fmt: skip
    left_out: str = Field("", description="What the sentence asks for that the steps can't say")
    problems: list[str] = Field(default_factory=list, description="What keeps it from being turned on, by Dispatch")
    warnings: list[str] = Field(default_factory=list)
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)


class Answer(BaseModel):
    id: str
    question: str
    text: str
    lessons: list[str] = Field(default_factory=list, description="Ids of the lessons the answer drew on")
    recalled: list[dict[str, Any]] = Field(
        default_factory=list, description="Every lesson that was considered: its id, title, why, and whether it applies")
    known: list[dict[str, Any]] = Field(default_factory=list, description="Every statement that was on hand about what it asks "
        "of: its id, entity, text, why it is in doubt if it is, and whether the answer cites it")  # fmt: skip
    entities: list[str] = Field(default_factory=list)
    case_id: str | None = None
    project: str | None = Field(None, description="The namespace in Lattice of what it is about. Null while that isn't known yet")
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)
    steps: list[dict[str, Any]] = Field(default_factory=list, description="Tool calls made on the other pieces")
    asked_by: str
    at: datetime


class Hypothesis(BaseModel):
    """A possible cause of a case, and what the evidence says about it."""

    cause: str
    verdict: Literal["validated", "invalidated", "inconclusive"]
    evidence: list[str] = Field(default_factory=list, description="Keys of the evidence it rests on, for or against")
    why: str = ""
    check: str = Field("", description="What a person could look at that would settle it")


class Investigation(BaseModel):
    """What Seer found about a case when it opened, and what could have caused it. Advice: the person on the case decides."""

    id: str
    case_id: str
    title: str
    entities: list[str] = Field(default_factory=list)
    project: str | None = Field(None, description="The namespace in Lattice of what it is about. Null while that isn't known yet")
    hypotheses: list[Hypothesis] = Field(default_factory=list, description="Likeliest first")
    evidence: list[Evidence]
    unread: dict[str, str] = Field(default_factory=dict, description="What couldn't be looked at, and why")
    weighing: bool = Field(False, description="Whether the model is still at it, so that hypotheses may follow")
    note: str = Field("", description="Why there are no hypotheses, when no model has weighed the evidence")
    model: str
    usage: dict[str, Any] = Field(default_factory=dict)
    asked_by: str = ""
    at: datetime
