"""Providers: the model behind Seer's answers. A provider type is a plug-in in the ``seer.providers`` group.

Seer ships ``echo``, which answers from the lessons alone with no model (for tests, demos and running offline), and
``anthropic``, which asks Claude through the official SDK (``pip install "seer-agents[anthropic]"``).
"""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from .db import dumps
from .models import RecalledLesson
from .plugins import load

if TYPE_CHECKING:
    from .neighbors import Toolbox
    from .spending import Spending

RETRIES = 2  # of a request that the model was too busy for, or that never reached it
LONGEST = 21_000  # tokens in an answer: for more, the SDK wants it streamed

SYSTEM = """You are Seer, the reasoning layer of an operations center that runs equipment at homes and industrial
sites. You answer questions from the people and services that run it. You are given lessons that were learned
before; cite each lesson you rely on by its id in square brackets, like [lsn_01ABC]. Each lesson says why it was
picked; don't rely on one marked "may not apply" unless you can say why it does. Say plainly when the lessons don't
cover the question. You never act on equipment: if something should change, say what and why, and say that the
change must go through Helm with a person's approval. What is known about a thing, when it is listed, was accepted by a
person: cite each statement you rely on by its id in the same way, like [stm_01ABC], and say so when it is in doubt.
Keep answers short and specific."""

TOOLS = """You can call tools on the other pieces of the operations center, named <piece>__<tool>. Look things up
rather than guessing: what an entity is and what it connects to (Lattice), what a detector or forecast says (Sigint),
the case and its history (Dispatch), recent messages (Relay), and commands and their policies (Helm). Call tools that
don't depend on each other together. Every fact from a tool names where it came from (the tool, and the id of the
record or entity). Say what you could not find.

If something should change on equipment, preview it with Helm first. Request a command only when the preview is
allowed and needs a person's approval, give the reason in a sentence a person can check, and say in your answer that
it waits for their approval. Never say a change was made.

Your answer is kept on a record that nobody can reply to: lead with the answer, then the evidence, then two to four
checks or decisions for the person responsible. Never offer to do more or ask a question."""


METHODS = """You have methods, named method__<name>. Every number you work out has to come from one: never fit a curve, project a
trend or do other math yourself, and never fill in an input you weren't given or didn't look up. Give a method a historian tag
instead of copying readings. When you quote a result, name the method, what it was worked out from and its range if it has
one. When a method refuses, say what is missing. If no method does what is asked, say so instead of estimating."""


@dataclass
class Reply:
    text: str
    model: str
    cited: list[str] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)
    steps: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class Filled:
    """A form a model filled in."""

    data: dict[str, Any]
    model: str
    usage: dict[str, Any] = field(default_factory=dict)


class CannotFill(Exception):
    """The model can't be asked, or gave nothing of use. ``steps`` and ``usage`` are of an answer's turns before that."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.steps: list[dict[str, Any]] = []
        self.usage: dict[str, Any] = {}


class SpendingLimit(CannotFill):
    """The request wasn't sent, because the month could end up costing more than it may."""


class Provider(Protocol):
    """A model behind Seer's answers. ``tools`` is the neighbors' MCP tools; a provider may ignore it.

    One that drafts too has ``async fill(task, text, schema) -> Filled``: ``text`` turned into JSON that fits ``schema``, as
    ``task`` says. Without it Seer answers and doesn't draft.

    One that costs money has ``spending``, which Seer sets to a :class:`~.spending.Spending` to count each request with, and
    ``most(request)``, the most that a request of so many bytes can cost. Without them Seer won't start with a spending limit."""

    name: str

    async def answer(self, question: str, lessons: list[RecalledLesson], context: dict[str, Any], *,
                     tools: Toolbox | None = None) -> Reply: ...


def _wait(e: Any, tried: int) -> float:
    """Seconds before a request that the model was too busy for is sent again."""
    try:
        return min(20.0, max(0.0, float(e.response.headers["retry-after"])))
    except (AttributeError, KeyError, ValueError):
        return float(2**tried)


def cited_ids(text: str, lessons: list[RecalledLesson]) -> list[str]:
    known = {lesson.id for lesson in lessons}
    return [i for i in dict.fromkeys(re.findall(r"lsn_[0-9A-Z]+", text)) if i in known]


def prompt(question: str, lessons: list[RecalledLesson], context: dict[str, Any]) -> str:
    parts = [f"Question: {question}"]
    if context:
        parts.append("Context:\n" + "\n".join(f"- {k}: {v}" for k, v in context.items()))
    if lessons:
        parts.append("Lessons:\n" + "\n\n".join(
            f"[{x.id}] {x.title}\n{x.body}" + (f"\nAbout: {', '.join(x.entities)}" if x.entities else "")
            + f"\n{'Picked because' if x.applies else 'May not apply:'} {x.why}" for x in lessons))
    else:
        parts.append("Lessons: none matched.")
    return "\n\n".join(parts)


class EchoProvider:
    """No model: lists the lessons that apply, and those that only share words with the question.
    Deterministic, free and offline."""

    name = "echo"

    def __init__(self, **_: Any) -> None:
        pass

    async def answer(self, question: str, lessons: list[RecalledLesson], context: dict[str, Any], *,
                     tools: Toolbox | None = None) -> Reply:
        use = [x for x in lessons if x.applies]
        lines = [f"{len(use)} lesson(s) may help:"] if use else ["No lessons match this question yet."]
        lines += [f"- [{x.id}] {x.title} (picked because {x.why})" for x in use]
        if known := context.get("What is known about it"):
            lines += ["What is known about it:", *(f"- {x.strip()}" for x in str(known).strip().splitlines())]
        lines += [f"- Not used: {x.title} ({x.why})" for x in lessons if not x.applies]
        return Reply("\n".join(lines), "echo", [x.id for x in use])


class AnthropicProvider:
    """Claude through the Anthropic SDK. Credentials come from ``ANTHROPIC_API_KEY`` or ``ant auth login``.

    Adaptive thinking, an explicit effort, and server-side refusal fallbacks are on by default. With neighbors
    configured, Claude works a tool loop over their MCP tools: at most ``max_steps`` model turns that call tools, then
    one last turn that must answer. Each tool call is kept on the answer.
    """

    name = "anthropic"

    def __init__(self, model: str = "claude-opus-5-5", effort: str = "high", max_tokens: int = 16000,
                 fallbacks: bool = True, max_steps: int = 12, client: Any = None) -> None:
        if max_tokens > LONGEST:
            raise ValueError(f"provider.max_tokens can be {LONGEST} at most")
        self.spending: Spending | None = None  # Seer sets it, and then every request is counted
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.fallbacks = fallbacks
        self.max_steps = max_steps
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            from anthropic import AnthropicError, AsyncAnthropic

            try:
                self._client = AsyncAnthropic(max_retries=0)  # one that the SDK sends again by itself wouldn't be counted
            except AnthropicError as e:  # it reads the sign-in here
                raise CannotFill(f"the model can't be asked: {e}") from e
        return self._client

    def most(self, request: int) -> int | None:
        """The most a request of so many bytes can cost. A declined one is tried once more, on another model of the same kind, and
        both are charged for."""
        assert self.spending is not None
        kind = re.match(r"claude-[a-z]+", self.model)
        alike = [m for m in self.spending.prices if kind and m.startswith(kind[0] + "-")]
        dearest = max(alike, key=lambda m: self.spending.most([m], request, self.max_tokens) or 0, default=self.model)  # type: ignore[union-attr]
        return self.spending.most([self.model, *([dearest] if self.fallbacks else [])], request, self.max_tokens)

    async def _send(self, kw: dict[str, Any], usage: dict[str, Any]) -> Any:
        """Every request to the model goes through here, to be counted and held to the limit. Adds what it used to ``usage``."""
        from anthropic import AnthropicError, APIConnectionError, APIError, APIStatusError

        from .spending import used

        client, tried = self._get_client(), 0
        kw = kw | {"inference_geo": "global"}  # a workspace can choose another by itself, at a higher price
        while True:
            # Thinking comes back sealed, and is read again at its full length.
            size = len(dumps(kw).encode()) + usage["output_tokens"]
            i = self.spending.ask(self.model, self.most(size)) if self.spending else ""
            sent = True
            try:
                msg = await client.beta.messages.create(**kw)
            except APIStatusError as e:
                sent = e.status_code >= 500 and e.status_code != 529
                if e.status_code not in (429, 529) or tried >= RETRIES:
                    raise CannotFill(f"the model can't be reached: {e.message}") from e
                tried += 1
                wait = _wait(e, tried)
            except APIConnectionError as e:
                sent = type(e.__cause__).__name__ not in ("ConnectError", "ConnectTimeout", "PoolTimeout", "ProxyError")
                if sent or tried >= RETRIES:
                    raise CannotFill(f"the model can't be reached: {e.message}") from e
                tried += 1
                wait = _wait(e, tried)
            except APIError as e:
                raise CannotFill(f"the model can't be reached: {e.message}") from e
            except AnthropicError as e:  # a sign-in that ran out, for one
                sent = False
                raise CannotFill(f"the model can't be asked: {e}") from e
            except TypeError as e:  # what the SDK raises without a key or a sign-in
                sent = False
                if "authentication" not in str(e):
                    raise
                raise CannotFill("Seer has no key for its model") from e
            else:
                spent = used(msg)
                usage["input_tokens"] += msg.usage.input_tokens
                usage["output_tokens"] += msg.usage.output_tokens
                if self.spending:
                    cost = self.spending.answered(i, spent)
                    usage["usd"] = None if cost is None or usage.get("usd", 0) is None else round(usage.get("usd", 0) + cost, 6)
                i = ""
                return msg
            finally:
                if self.spending and i:
                    (self.spending.unanswered if sent else self.spending.not_sent)(i)
            await asyncio.sleep(wait)

    async def answer(self, question: str, lessons: list[RecalledLesson], context: dict[str, Any], *,
                     tools: Toolbox | None = None) -> Reply:
        specs = await tools.specs() if tools else []
        system = SYSTEM
        if tools and tools.neighbors:
            system += "\n\n" + TOOLS
        if tools and tools.methods:
            system += "\n\n" + METHODS
        kw: dict[str, Any] = {
            "model": self.model, "max_tokens": self.max_tokens, "system": system,
            "thinking": {"type": "adaptive"}, "output_config": {"effort": self.effort},
            "cache_control": {"type": "ephemeral"},
        }
        if specs:
            kw["tools"] = specs
        if self.fallbacks:
            kw |= {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        messages: list[dict[str, Any]] = [{"role": "user", "content": prompt(question, lessons, context)}]
        steps: list[dict[str, Any]] = []
        usage: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0}
        turn = 0
        while True:
            last = turn >= self.max_steps
            extra = {"tool_choice": {"type": "none"}} if last and specs else {}
            try:
                msg = await self._send({**kw, **extra, "messages": list(messages)}, usage)
            except CannotFill as e:
                e.steps, e.usage = steps, usage | {"turns": turn}
                raise
            if msg.stop_reason == "refusal":
                return Reply("Seer could not answer this question.", msg.model, [], usage | {"stop_reason": "refusal"},
                             steps)
            calls = [b for b in msg.content if getattr(b, "type", "") == "tool_use"]
            if msg.stop_reason != "tool_use" or not calls or tools is None or last:
                text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text").strip()
                if msg.stop_reason == "max_tokens":
                    text = (text + "\n\n[This answer was cut off at the length limit.]").strip()
                if not text:
                    text = "Seer could not finish an answer to this question."
                return Reply(text, msg.model, cited_ids(text, lessons), usage | {"turns": turn + 1}, steps)
            messages.append({"role": "assistant", "content": msg.content})
            ran = await asyncio.gather(*(tools.call(b.name, dict(b.input or {}), context=context) for b in calls))
            results: list[dict[str, Any]] = []
            for block, (text, record) in zip(calls, ran, strict=True):
                steps.append(record.as_dict())
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": text or "(empty)",
                                **({} if record.ok else {"is_error": True})})
            if turn + 1 >= self.max_steps:
                results.append({"type": "text", "text": "That was the last tool turn: answer now from what you have."})
            messages.append({"role": "user", "content": results})
            turn += 1

    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        kw: dict[str, Any] = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if self.fallbacks else {}
        kw |= {"model": self.model, "max_tokens": self.max_tokens, "system": task, "thinking": {"type": "adaptive"},
               "output_config": {"effort": self.effort, "format": {"type": "json_schema", "schema": schema}},
               "messages": [{"role": "user", "content": text}]}
        usage: dict[str, Any] = {"input_tokens": 0, "output_tokens": 0}
        msg = await self._send(kw, usage)
        if msg.stop_reason != "end_turn":  # refused, cut off, or it never fit the form
            raise CannotFill(f"the model gave nothing to use ({msg.stop_reason})")
        texts = [b.text for b in msg.content if getattr(b, "type", "") == "text"]
        try:
            data = json.loads(texts[-1])
        except (IndexError, ValueError) as e:
            raise CannotFill("the model gave nothing to use") from e
        if not isinstance(data, dict):
            raise CannotFill("the model gave nothing to use")
        return Filled(data, msg.model, usage)


async def fill(provider: Provider, task: str, text: str, schema: dict[str, Any]) -> Filled:
    """Have the provider fill in a form."""
    does = getattr(provider, "fill", None)
    if does is None:
        raise CannotFill(f"Seer has no model that can do this (its provider is {provider.name})")
    got: Filled = await does(task, text, schema)
    return got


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
