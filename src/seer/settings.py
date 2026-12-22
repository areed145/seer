"""Configuration: one YAML file per node, then ``SEER_*`` environment variables, then keyword overrides.

Every deployment defines its own sites and everything domain-specific here, never in code.
"""

from __future__ import annotations

import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Any, TypeVar

import yaml
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

_DURATION = re.compile(r"^(\d+)([smhdw])$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_TOKEN = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def parse_duration(text: str | int | float) -> timedelta:
    """``30s``, ``15m``, ``12h``, ``7d``, ``2w``, or a number of seconds."""
    if isinstance(text, int | float):
        return timedelta(seconds=text)
    m = _DURATION.match(text.strip())
    if not m:
        raise ValueError(f"duration {text!r} must look like 30s, 15m, 12h, 7d or 2w")
    return timedelta(**{_UNITS[m.group(2)]: int(m.group(1))})


def env(value: str | None) -> str | None:
    """``${NAME}`` reads the environment, so secrets stay out of the file. Unset is the same as no secret."""
    if value and value.startswith("${") and value.endswith("}"):
        return os.environ.get(value[2:-1]) or None
    return value


Secret = Annotated[str | None, AfterValidator(env)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NatsConfig(Model):
    servers: list[str] = Field(default_factory=lambda: ["nats://127.0.0.1:4222"])
    creds: str | None = None
    user: str | None = None
    password: str | None = None
    token: str | None = None

    def options(self) -> dict[str, Any]:
        return {k: v for k, v in {"user_credentials": self.creds, "user": self.user, "password": self.password,
                                  "token": self.token}.items() if v}


class RelayConfig(Model):
    """How this node reaches Relay. ``enabled: false`` runs alone with an in-process bus."""

    enabled: bool = False
    kinds: list[str] = Field(default_factory=list)


class HttpConfig(Model):
    host: str = "0.0.0.0"
    port: int = 8104
    token: str | None = None


class NodeConfig(Model):
    """What every piece's node has. Each piece's ``Config`` adds its own sections."""

    site: str = "local"
    service: str = "seer"
    store: str = "sqlite:///seer.db"
    nats: NatsConfig = Field(default_factory=NatsConfig)
    relay: RelayConfig = Field(default_factory=RelayConfig)
    http: HttpConfig = Field(default_factory=HttpConfig)

    @field_validator("site", "service")
    @classmethod
    def _token(cls, v: str) -> str:
        if not _TOKEN.match(v):
            raise ValueError(f"{v!r} must be lowercase letters, digits, '-' or '_'")
        return v


C = TypeVar("C", bound=NodeConfig)

ENV = {
    "SEER_SITE": ("site",),
    "SEER_STORE": ("store",),
    "SEER_TOKEN": ("http", "token"),
    "SEER_PORT": ("http", "port"),
    "SEER_NATS_USER": ("nats", "user"),
    "SEER_NATS_PASSWORD": ("nats", "password"),
    "SEER_NATS_CREDS": ("nats", "creds"),
}


def load(cls: type[C], path: str | Path | None = None, **overrides: Any) -> C:
    """Read ``path`` (or ``$SEER_CONFIG``), then ``SEER_*`` variables, then ``overrides``."""
    path = path or os.environ.get("SEER_CONFIG")
    raw: dict[str, Any] = {}
    if path and Path(path).exists():
        raw = yaml.safe_load(Path(path).read_text()) or {}
    for var, keys in ENV.items():
        if var in os.environ:
            node = raw
            for k in keys[:-1]:
                node = node.setdefault(k, {})
            node[keys[-1]] = os.environ[var]
    if "SEER_NATS_URL" in os.environ:
        raw.setdefault("nats", {})["servers"] = os.environ["SEER_NATS_URL"].split(",")
        raw.setdefault("relay", {})["enabled"] = True
    raw.update({k: v for k, v in overrides.items() if v is not None})
    return cls.model_validate(raw)
