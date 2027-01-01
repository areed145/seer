"""Seer's configuration: the node, its model provider, the Dispatch queue it works, and the neighbors it reads."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from .neighbors import Neighbor
from .settings import Model, NodeConfig, Secret, load, parse_duration

PRIORITIES = ["low", "normal", "high", "urgent"]  # Dispatch's, least first


class DispatchLink(Model):
    """Work Dispatch tasks sent to ``agent:<name>``. Off unless ``url`` is set."""

    url: str | None = None
    token: Secret = None
    agent: str = "seer"
    poll: str = Field("15s", description="How often to look for work while Dispatch's events aren't heard on Relay")
    recheck: str = Field("5m", description="How often to look anyway while they are, for one that was missed")
    learn: bool = Field(True, description="Remember the lesson of each retrospective Dispatch keeps")

    @field_validator("poll", "recheck")
    @classmethod
    def _duration(cls, v: str) -> str:
        parse_duration(v)
        return v


class LatticeLink(Model):
    """Ask Lattice what an entity connects to, to pick lessons by it. Off unless ``url`` is set."""

    url: str | None = None
    namespace: str = "home"
    token: Secret = None
    timeout: float = 5.0


class SigintLink(Model):
    """Look up what there is to watch, and keep draft alarms. Off unless ``url`` is set."""

    url: str | None = None
    token: Secret = None
    timeout: float = 30.0


class HelmLink(Model):
    """Read which commands were asked for before a case. Off unless ``url`` is set."""

    url: str | None = None
    token: Secret = None
    timeout: float = 10.0


class RelayLink(Model):
    """Read Relay's HTTP API: mode changes, changed settings and last values. ``relay`` is the connection Seer publishes on."""

    url: str | None = None
    token: Secret = None
    timeout: float = 15.0


class DossierLink(Model):
    """Read what documents say about a thing, for its page. Off unless ``url`` is set."""

    url: str | None = None
    token: Secret = None
    timeout: float = 15.0


class InvestigateConfig(Model):
    """Look into each case as it opens in Dispatch, without being asked. Off without this section."""

    priority: Literal["low", "normal", "high", "urgent"] = Field("normal", description="The least a case needs")
    projects: list[str] | None = Field(None, min_length=1, description="Only these projects' cases. Without it, every project's")
    look_back: str = Field("24h", description="How long before a case commands, mode changes and settings count")
    within: str = Field("1h", description="A case that opened longer ago than this is left alone")
    hourly: int = Field(12, ge=1, description="The most cases in an hour, because each is a question to the model")

    @field_validator("look_back", "within")
    @classmethod
    def _duration(cls, v: str) -> str:
        parse_duration(v)
        return v


class DraftLessonsConfig(Model):
    """Draft a lesson from each case that closes in Dispatch, for a person to accept. Off without this section."""

    priority: Literal["low", "normal", "high", "urgent"] = Field("normal", description="The least a case needs")
    projects: list[str] | None = Field(None, min_length=1, description="Only these projects' cases. Without it, every project's")
    within: str = Field("24h", description="A case that closed longer ago than this is left alone")
    hourly: int = Field(6, ge=1, description="The most cases in an hour, because each is a question to the model")

    @field_validator("within")
    @classmethod
    def _duration(cls, v: str) -> str:
        parse_duration(v)
        return v


class DraftKnowledgeConfig(Model):
    """Draft what is known about a thing when a lesson or a document about it is new, for a person to accept. Off without it."""

    every: str = Field("1h", description="How often to look for something new")
    hourly: int = Field(4, ge=1, description="The most things in an hour, because each is a question to the model")

    @field_validator("every")
    @classmethod
    def _duration(cls, v: str) -> str:
        parse_duration(v)
        return v


class Price(Model):
    """What a model costs, in dollars for a million tokens."""

    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_read: float = Field(ge=0)


class SpendingConfig(Model):
    """The most that Seer's model may cost. Without this section it is counted and not limited."""

    monthly: float = Field(gt=0, allow_inf_nan=False, description="Dollars in a calendar month, in UTC as Anthropic counts them")
    prices: dict[str, Price] = Field(default_factory=dict, description="By model, for one Seer doesn't know or knows wrong")


class PrivateConfig(Model):
    """What a model is never told, beside the names, places, emails and phone numbers that Seer finds by itself."""

    people: list[str] = Field(default_factory=list, description="Names and sign-in names of people. A model is told person 1")
    not_people: list[str] = Field(default_factory=list, description="What Seer took for somebody's name and isn't one")
    words: list[str] = Field(default_factory=list, description="Anything else to leave out, such as the name of a street")


class MethodsOf(Model):
    """What a project is offered beside Seer's own methods, and which of them all it isn't."""

    packages: list[str] = Field(default_factory=list, description="Installed packages whose methods it is offered")
    without: list[str] = Field(default_factory=list, description="Methods that make no sense there, Seer's own or of a package")


class Config(NodeConfig):
    provider: dict[str, Any] = Field(default_factory=lambda: {"type": "echo"})
    spending: SpendingConfig | None = None
    private: PrivateConfig = Field(default_factory=PrivateConfig)
    lessons_per_answer: int = Field(5, ge=0, le=50)
    dispatch: DispatchLink = Field(default_factory=DispatchLink)
    lattice: LatticeLink = Field(default_factory=LatticeLink)
    sigint: SigintLink = Field(default_factory=SigintLink)
    helm: HelmLink = Field(default_factory=HelmLink)
    relay_api: RelayLink = Field(default_factory=RelayLink)
    investigate: InvestigateConfig | None = None
    draft_lessons: DraftLessonsConfig | None = None
    dossier: DossierLink = Field(default_factory=DossierLink)
    draft_knowledge: DraftKnowledgeConfig | None = None
    methods: dict[str, MethodsOf] = Field(
        default_factory=dict, description="By project. One not named has Seer's own. Without any, all are offered everywhere"
    )
    neighbors: list[Neighbor] = Field(default_factory=list, description="MCP servers of the other pieces, as tools")

    @model_validator(mode="after")
    def _cases(self) -> Self:
        if self.investigate and not self.dispatch.url:
            raise ValueError("investigate needs dispatch.url: the cases are Dispatch's")
        if self.draft_lessons and not self.dispatch.url:
            raise ValueError("draft_lessons needs dispatch.url: the cases are Dispatch's")
        return self


def load_config(path: str | Path | None = None, **overrides: Any) -> Config:
    return load(Config, path, **overrides)
