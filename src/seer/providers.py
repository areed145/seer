"""Providers: the model behind Seer's answers. A provider type is a plug-in in the ``seer.providers`` group.

Seer ships ``echo``, which answers from the lessons alone with no model (for tests, demos and running offline), and
``anthropic``, which asks Claude through the official SDK (``pip install "seer-agents[anthropic]"``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from .models import Lesson
from .plugins import load

SYSTEM = """You are Seer, the reasoning layer of an operations center that runs equipment at homes and industrial
sites. You answer questions from the people and services that run it. You are given lessons that were learned
before; cite each lesson you rely on by its id in square brackets, like [lsn_01ABC]. Say plainly when the lessons
don't cover the question. You never act on equipment: if something should change, say what and why, and say that the
change must go through Helm with a person's approval. Keep answers short and specific."""


@dataclass
class Reply:
    text: str
    model: str
    cited: list[str] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)


class Provider(Protocol):
    name: str

    async def answer(self, question: str, lessons: list[Lesson], context: dict[str, Any]) -> Reply: ...


def cited_ids(text: str, lessons: list[Lesson]) -> list[str]:
    known = {lesson.id for lesson in lessons}
    return [i for i in dict.fromkeys(re.findall(r"lsn_[0-9A-Z]+", text)) if i in known]


def prompt(question: str, lessons: list[Lesson], context: dict[str, Any]) -> str:
    parts = [f"Question: {question}"]
    if context:
        parts.append("Context:\n" + "\n".join(f"- {k}: {v}" for k, v in context.items()))
    if lessons:
        parts.append("Lessons:\n" + "\n\n".join(
            f"[{x.id}] {x.title}\n{x.body}" + (f"\nAbout: {', '.join(x.entities)}" if x.entities else "") for x in lessons))
    else:
        parts.append("Lessons: none matched.")
    return "\n\n".join(parts)


class EchoProvider:
    """No model: lists the lessons that matched. Deterministic, free and offline."""

    name = "echo"

    def __init__(self, **_: Any) -> None:
        pass

    async def answer(self, question: str, lessons: list[Lesson], context: dict[str, Any]) -> Reply:
        if not lessons:
            return Reply("No lessons match this question yet.", "echo")
        lines = [f"{len(lessons)} lesson(s) may help:"] + [f"- [{x.id}] {x.title}" for x in lessons]
        return Reply("\n".join(lines), "echo", [x.id for x in lessons])


class AnthropicProvider:
    """Claude through the Anthropic SDK. Credentials come from ``ANTHROPIC_API_KEY`` or ``ant auth login``.

    Adaptive thinking, an explicit effort, and server-side refusal fallbacks are on by default.
    """

    name = "anthropic"

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "high", max_tokens: int = 16000,
                 fallbacks: bool = True, client: Any = None) -> None:
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.fallbacks = fallbacks
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from anthropic import AsyncAnthropic

            self._client = AsyncAnthropic()
        return self._client

    async def answer(self, question: str, lessons: list[Lesson], context: dict[str, Any]) -> Reply:
        kw: dict[str, Any] = {
            "model": self.model, "max_tokens": self.max_tokens, "system": SYSTEM,
            "thinking": {"type": "adaptive"}, "output_config": {"effort": self.effort},
            "messages": [{"role": "user", "content": prompt(question, lessons, context)}],
        }
        if self.fallbacks:
            kw |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        msg = await self._get_client().beta.messages.create(**kw)
        if msg.stop_reason == "refusal":
            return Reply("Seer could not answer this question.", msg.model, [], {"stop_reason": "refusal"})
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
        usage = {"input_tokens": msg.usage.input_tokens, "output_tokens": msg.usage.output_tokens}
        return Reply(text, msg.model, cited_ids(text, lessons), usage)


def build_provider(raw: dict[str, Any]) -> Provider:
    opts = {k: v for k, v in raw.items() if k != "type"}
    kind = raw.get("type", "echo")
    if kind == "echo":
        return EchoProvider(**opts)
    if kind == "anthropic":
        return AnthropicProvider(**opts)
    cls = load("seer.providers", kind)
    p: Provider = cls(**opts)
    return p
