"""Seer's configuration: the node, its model provider, the Dispatch queue it works, and the neighbors it reads."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field

from .neighbors import Neighbor
from .settings import Model, NodeConfig, Secret, load


class DispatchLink(Model):
    """Work Dispatch tasks sent to ``agent:<name>``. Off unless ``url`` is set."""

    url: str | None = None
    token: Secret = None
    agent: str = "seer"
    poll: str = "15s"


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


class Config(NodeConfig):
    provider: dict[str, Any] = Field(default_factory=lambda: {"type": "echo"})
    lessons_per_answer: int = Field(5, ge=0, le=50)
    dispatch: DispatchLink = Field(default_factory=DispatchLink)
    lattice: LatticeLink = Field(default_factory=LatticeLink)
    sigint: SigintLink = Field(default_factory=SigintLink)
    neighbors: list[Neighbor] = Field(default_factory=list, description="MCP servers of the other pieces, as tools")


def load_config(path: str | Path | None = None, **overrides: Any) -> Config:
    return load(Config, path, **overrides)
