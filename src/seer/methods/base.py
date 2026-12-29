"""What a method is: its inputs, the practice it follows, when it holds, a worked example, and the function that does the math.

A method is a pure function of its inputs: it reads nothing, keeps nothing and gives the same answer every time. One that can't
answer raises :class:`Refusal` and says what is missing. It never estimates instead.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator


def _utc(t: datetime) -> datetime:
    return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)


Time = Annotated[datetime, AfterValidator(_utc)]
Number = Annotated[float, Field(allow_inf_nan=False)]


class Refusal(Exception):
    """A method can't answer. ``name`` says why in one word, the message in a sentence that says what is missing."""

    def __init__(self, name: str, why: str) -> None:
        super().__init__(why)
        self.name = name


class NotEnough(Refusal):
    def __init__(self, why: str) -> None:
        super().__init__("too_little_data", why)


class Inputs(BaseModel):
    """The inputs of a method. Each field's description is what a person or a model reads to fill it in."""

    model_config = ConfigDict(extra="forbid")


class Reading(Inputs):
    at: Time
    value: Number


class Series(Inputs):
    """Readings over time: either ``readings``, or a ``tag`` that Seer reads from Sigint."""

    readings: list[Reading] | None = Field(None, max_length=20_000, description="The readings themselves, in any order")
    tag: str | None = Field(None, min_length=1, description="Instead of readings: a tag of the historian, as Sigint names it, "
                            "with its site in front (plant/P-101.flow)")
    since: str = Field("30D", description="With tag: how far back to read, up to 31D")

    @model_validator(mode="after")
    def _one(self) -> Series:
        if (self.readings is None) == (self.tag is None):
            raise ValueError("give either readings or a tag")
        return self

    def points(self) -> list[tuple[datetime, float]]:
        """In time order. The last one said for a time counts."""
        return sorted({r.at: r.value for r in self.readings or []}.items())


class Result(BaseModel):
    """What a method found, or why it couldn't."""

    method: str
    version: int = Field(description="Goes up when the method would answer the same inputs differently")
    refused: str | None = Field(None, description="Why there is no result, in one word. Null when there is one")
    says: str = Field(description="The result in a sentence, or what is missing")
    value: float | None = None
    unit: str = ""
    expected: float | None = Field(None, description="What the value should be, when the method compares it with something")
    low: float | None = Field(
        None, description="The low end of the range that goes with the value or, if given, with what was expected"
    )
    high: float | None = None
    level: float | None = Field(None, description="How often a range made this way holds the truth, such as 0.9")
    flag: str | None = Field(None, description="A short code when it is worth a look")
    basis: str = Field("", description="How it was worked out, and what that assumes")
    standard: str = Field("", description="The standard or publication the method follows")
    detail: dict[str, Any] = Field(default_factory=dict)
    used: dict[str, dict[str, Any]] = Field(
        default_factory=dict,
        description="The readings behind it, by input: where they are from, how many, the first and the last",
    )


@dataclass(frozen=True)
class Example:
    """A worked example whose answer is known without this code. The tests check each one."""

    says: str
    inputs: dict[str, Any]
    gives: dict[str, Any]


@dataclass(frozen=True)
class Method:
    """One calculation. A package adds its own by naming one under the ``seer.methods`` entry-point group."""

    name: str
    title: str
    takes: type[Inputs]
    run: Callable[[Any], dict[str, Any]]
    standard: str
    holds: str
    needs: str
    examples: tuple[Example, ...]
    version: int = 1
    package: str = ""  # which installed package brings it. Seer sets this; its own have none

    def about(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "version": self.version,
            "package": self.package or None,
            "standard": self.standard,
            "holds": self.holds,
            "needs": self.needs,
            "inputs": self.takes.model_json_schema(),
            "examples": [{"says": x.says, "inputs": x.inputs, "gives": x.gives} for x in self.examples],
        }

    def answer(self, inputs: Inputs) -> Result:
        said: dict[str, Any]
        try:
            said = self.run(inputs)
        except Refusal as e:
            said = {"refused": e.name, "says": str(e)}
        return Result(method=self.name, version=self.version, standard=self.standard, **tidy(said))


def tidy(x: Any) -> Any:
    """Numbers to six figures, and times as text."""
    if isinstance(x, dict):
        return {k: tidy(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [tidy(v) for v in x]
    if isinstance(x, datetime):
        return x.isoformat()
    if isinstance(x, float):
        return float(f"{x:.6g}") if math.isfinite(x) else None
    return x
