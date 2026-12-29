"""Tools over the other pieces: their MCP servers, as tools Seer's model can call while it answers.

Each neighbor in ``neighbors:`` is one MCP server (Lattice, Sigint, Relay, Dispatch, Helm or any other). Seer offers
the model only the tools a neighbor's ``tools`` list names; without a list, only the tools the server marks read-only.
Tool names reach the model as ``<neighbor>__<tool>``.

Seer never acts on equipment, so Helm's ``request_command`` is guarded here and not left to the prompt: before it is
sent, Seer previews the same command and sends the request only if the preview is allowed and the policy needs at
least one person's approval. A command that would run at once without a person is refused and the model is told why.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from pydantic import Field, field_validator

from .settings import KEPT, Model, Secret

if TYPE_CHECKING:
    from .methods import Register

log = logging.getLogger("seer.neighbors")

SEP = "__"
METHOD = "method"  # what stands for the neighbor in the name of one of Seer's own methods
REQUEST = "request_command"
PREVIEW = "preview"
MAX_RESULT_CHARS = 20_000


class Neighbor(Model):
    """One MCP server Seer may read through. ``url`` is its streamable HTTP endpoint, such as http://nuc:8101/mcp."""

    name: str = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    url: str
    token: Secret = None
    tools: list[str] | None = Field(None, description="Tools Seer may call; unset means the server's read-only tools")
    timeout: float = 30.0

    @field_validator("name")
    @classmethod
    def _taken(cls, v: str) -> str:
        if v == METHOD:
            raise ValueError(f"{METHOD!r} is what Seer's own methods are called by: give the neighbor another name")
        return v


@dataclass
class ToolCall:
    """One tool call, kept on the answer so a person can see what Seer looked at and asked for."""

    tool: str
    args: dict[str, Any]
    ok: bool
    seconds: float
    note: str | None = None
    result: dict[str, Any] | None = None  # of a method, whole: it is what the answer's numbers rest on

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"tool": self.tool, "args": self.args, "ok": self.ok, "seconds": self.seconds}
        if self.note:
            d["note"] = self.note
        if self.result is not None:
            d["result"] = self.result
        return d


@dataclass
class _Server:
    neighbor: Neighbor
    client: Any
    tools: dict[str, Any] = field(default_factory=dict)


def _schema(tool: Any) -> dict[str, Any]:
    s = getattr(tool, "input_schema", None)
    if s is None:
        s = getattr(tool, "inputSchema", None)
    return dict(s or {"type": "object", "properties": {}})


def _read_only(tool: Any) -> bool:
    ann = getattr(tool, "annotations", None)
    if ann is None:
        return False
    flag = getattr(ann, "read_only_hint", None)
    if flag is None:
        flag = getattr(ann, "readOnlyHint", None)
    return bool(flag)


def _text(result: Any) -> str:
    data = getattr(result, "structured_content", None)
    if data is not None:
        text = json.dumps(data, default=str)
    else:
        text = "\n".join(getattr(c, "text", "") for c in getattr(result, "content", []) or [] if hasattr(c, "text"))
    return text


def _cut(text: str, was: int) -> str:
    if len(text) <= MAX_RESULT_CHARS and was <= 5 * MAX_RESULT_CHARS:
        return text
    return text[:MAX_RESULT_CHARS] + f"\n[cut: the result was {was} characters]"


def _data(result: Any) -> Any:
    data = getattr(result, "data", None)
    if data is None:
        data = getattr(result, "structured_content", None)
    if data is None:
        with contextlib.suppress(ValueError, TypeError):
            data = json.loads(_text(result))
    return data


def _kept(headers: dict[str, str] | None = None, timeout: Any = None, auth: Any = None, **kw: Any) -> Any:
    """The HTTP client of a neighbor's MCP server, which lets an idle connection go before the neighbor does (``KEPT``)."""
    import httpx2  # fastmcp's own, with the same limits as httpx

    # Without a read timeout, because the MCP session times its own requests.
    return httpx2.AsyncClient(headers=headers, auth=auth, timeout=timeout or httpx2.Timeout(30.0, read=None), **kw,
                              limits=httpx2.Limits(max_connections=KEPT.max_connections,
                                                   max_keepalive_connections=KEPT.max_keepalive_connections,
                                                   keepalive_expiry=KEPT.keepalive_expiry))


class Toolbox:
    """The neighbors' MCP tools, connected on first use and kept open until :meth:`close`.

    ``transports`` maps a neighbor name to anything ``fastmcp.Client`` accepts in place of its URL (tests pass an
    in-process server). ``methods`` are Seer's own (:mod:`seer.methods`), offered beside them as ``method__<name>``.
    """

    def __init__(self, neighbors: list[Neighbor], *, transports: dict[str, Any] | None = None,
                 methods: Register | None = None) -> None:
        self.neighbors = neighbors
        self.methods = methods
        self.transports = transports or {}
        self._servers: dict[str, _Server] = {}
        self._stack: contextlib.AsyncExitStack | None = None
        self._lock = asyncio.Lock()
        self._whole: Toolbox | None = None
        self.unreachable: dict[str, str] = {}

    def __bool__(self) -> bool:
        return bool(self.neighbors or self.methods)

    def offering(self, methods: Register) -> Toolbox:
        """The same tools over the same connections, with only these methods."""
        box = copy.copy(self)
        box.methods, box._whole = methods, self._whole or self
        return box

    async def open(self) -> None:
        if self._whole:
            return await self._whole.open()
        async with self._lock:
            if self._stack is not None:
                return
            from fastmcp import Client
            from fastmcp.client.transports import StreamableHttpTransport

            self._stack = contextlib.AsyncExitStack()
            for n in self.neighbors:
                try:
                    transport = self.transports.get(n.name) or StreamableHttpTransport(
                        n.url, auth=n.token, httpx_client_factory=_kept)
                    client = await self._stack.enter_async_context(Client(transport, timeout=n.timeout))
                    listed = await client.list_tools()
                except Exception as e:  # one neighbor down must not stop Seer answering
                    log.warning("neighbor %s at %s is unreachable: %s", n.name, n.url, e)
                    self.unreachable[n.name] = str(e)[:300]
                    continue
                allowed = set(n.tools) if n.tools is not None else None
                tools = {t.name: t for t in listed if (t.name in allowed if allowed is not None else _read_only(t))}
                if allowed is not None and (missing := allowed - tools.keys()):
                    log.warning("neighbor %s has no tool(s) %s", n.name, ", ".join(sorted(missing)))
                self._servers[n.name] = _Server(n, client, tools)
                self.unreachable.pop(n.name, None)

    async def close(self) -> None:
        async with self._lock:
            if self._stack is not None:
                with contextlib.suppress(Exception):
                    await self._stack.aclose()
            self._stack = None
            self._servers.clear()

    async def specs(self) -> list[dict[str, Any]]:
        """Tool definitions for the Messages API, in a stable order so the prompt cache holds."""
        await self.open()
        out: list[dict[str, Any]] = []
        for m in self.methods.all() if self.methods else []:
            out.append({"name": f"{METHOD}{SEP}{m.name}", "description": f"[method] {m.title}. {m.holds} Needs: {m.needs}",
                        "input_schema": m.takes.model_json_schema()})
        for name in sorted(self._servers):
            server = self._servers[name]
            for tname in sorted(server.tools):
                t = server.tools[tname]
                desc = (t.description or "").strip() or tname
                if tname == REQUEST:
                    desc += (" Seer previews the command first and only asks when a person must approve it; a command "
                             "that would run without approval is refused.")
                out.append({"name": f"{name}{SEP}{tname}", "description": f"[{name}] {desc}",
                            "input_schema": _schema(t)})
        return out

    async def call(self, name: str, args: dict[str, Any], *, context: dict[str, Any] | None = None,
                   tell: Callable[[str], str] = str) -> tuple[str, ToolCall]:
        """Run one tool. Returns the text the model sees, as ``tell`` puts it, and the record kept on the answer. Never raises."""
        started = time.perf_counter()
        neighbor, _, tool = name.partition(SEP)
        server = self._servers.get(neighbor)

        def done(text: str, ok: bool, note: str | None = None) -> tuple[str, ToolCall]:
            try:
                said = _cut(tell(text[: 5 * MAX_RESULT_CHARS]), len(text))
            except Exception:  # what is told couldn't be made safe to tell, so it isn't
                log.exception("the answer of %s can't be told", name)
                said, ok = f"{name} gave an answer that Seer can't read.", False
            return said, ToolCall(name, args, ok, round(time.perf_counter() - started, 3), note)

        if neighbor == METHOD and self.methods:
            try:
                result = await self.methods.run(tool, args)
            except Exception as e:  # inputs that don't fit, or Sigint away: the model is told, and can put it right
                return done(f"{name} failed: {e}", False, "error")
            text, call = done(result.model_dump_json(), result.refused is None, result.refused and f"refused: {result.says}")
            call.result = result.model_dump(mode="json")
            return text, call
        if server is None or tool not in server.tools:
            return done(f"Seer has no tool named {name!r}.", False, "unknown tool")
        try:
            if tool == REQUEST:
                if refusal := await self._gate(server, args):
                    return done(refusal, False, "refused: would not wait for a person's approval")
                args = {**args, "requested_by": "agent:seer"}
                if context and context.get("case_id") and "case_id" in _schema(server.tools[REQUEST]).get("properties", {}):
                    args.setdefault("case_id", context["case_id"])
            result = await server.client.call_tool(tool, args, raise_on_error=False)
        except Exception as e:
            return done(f"{name} failed: {e}", False, "error")
        if getattr(result, "is_error", False):
            return done(_text(result) or f"{name} failed", False, "error")
        return done(_text(result), True)

    async def _gate(self, server: _Server, args: dict[str, Any]) -> str | None:
        """Why a command request must not be sent, or None when a person will have to approve it."""
        if PREVIEW not in server.tools:
            return (f"Seer only requests a command after previewing it, and {server.neighbor.name} offers Seer no "
                    f"{PREVIEW} tool. Describe the change instead; a person can request it.")
        props = _schema(server.tools[PREVIEW]).get("properties", {})
        p = await server.client.call_tool(PREVIEW, {k: v for k, v in args.items() if k in props}, raise_on_error=False)
        data = _data(p)
        if getattr(p, "is_error", False) or not isinstance(data, dict):
            return f"The preview of this command failed, so Seer did not request it: {_text(p)[:500]}"
        if not data.get("allowed", False):
            return f"The preview says this command is not allowed, so Seer did not request it: {data.get('reasons')}"
        if not isinstance(data.get("approvals_needed"), int) or data["approvals_needed"] < 1:
            return ("This command's policy needs no person's approval, so it would run as soon as it was requested. "
                    "Seer never acts on equipment, so it did not request it. Recommend the change in your answer "
                    "and say a person must request it.")
        return None
