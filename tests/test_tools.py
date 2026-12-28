"""The tool loop over the neighbors' MCP servers, against in-process MCP servers and a scripted model."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from fastmcp import FastMCP

from seer.bus import MemoryBus
from seer.db import Database
from seer.methods import Register
from seer.neighbors import Neighbor, Toolbox
from seer.providers import AnthropicProvider
from seer.service import SeerService

from .conftest import config


def fake_helm(approvals: int, sent: list[dict[str, Any]]) -> FastMCP:
    helm = FastMCP("helm")

    @helm.tool
    def policies() -> list[dict[str, Any]]:
        """Every policy."""
        return [{"name": "valves", "approvals": approvals}]

    @helm.tool
    def preview(target: str, action: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Dry run."""
        return {"allowed": True, "reasons": [], "policy": "valves", "approvals_needed": approvals}

    @helm.tool
    def request_command(target: str, action: str, reason: str, params: dict[str, Any] | None = None,
                        case_id: str | None = None, requested_by: str = "agent") -> dict[str, Any]:
        """Ask for a command."""
        sent.append({"target": target, "action": action, "reason": reason, "case_id": case_id,
                     "requested_by": requested_by})
        return {"id": "cmd_1", "state": "pending" if approvals else "succeeded"}

    return helm


def fake_dispatch() -> FastMCP:
    dispatch = FastMCP("dispatch")

    @dispatch.tool
    def get_case(case_id: str) -> dict[str, Any]:
        """One case."""
        if case_id == "missing":
            raise LookupError("no such case")
        return {"id": case_id, "title": "Boiler pressure low", "entities": ["ent_BOILER"]}

    @dispatch.tool
    def complete_task(task_id: str, by: str) -> dict[str, Any]:
        """Finish a task."""
        raise AssertionError("Seer must not be offered this tool")

    @dispatch.tool(annotations={"readOnlyHint": True})
    def list_processes() -> list[str]:
        """Processes."""
        return ["alert"]

    return dispatch


def use(name: str, args: dict[str, Any], i: int) -> Any:
    return SimpleNamespace(type="tool_use", id=f"toolu_{i}", name=name, input=args)


def text(t: str) -> Any:
    return SimpleNamespace(type="text", text=t)


class Scripted:
    """A fake ``beta.messages`` that plays back one response per call."""

    def __init__(self, *turns: list[Any]) -> None:
        self.turns, self.calls = list(turns), []  # type: ignore[var-annotated]

    async def create(self, **kw: Any) -> Any:
        self.calls.append(kw)
        content = self.turns.pop(0) if self.turns else [text("done")]
        stop = "tool_use" if any(b.type == "tool_use" for b in content) else "end_turn"
        return SimpleNamespace(stop_reason=stop, model=kw["model"], content=[SimpleNamespace(type="thinking", thinking="")]
                               + content, usage=SimpleNamespace(input_tokens=100, output_tokens=10))


def build(script: Scripted, approvals: int = 1, sent: list[dict[str, Any]] | None = None,
          neighbors: list[Neighbor] | None = None, **provider: Any) -> SeerService:
    sent = [] if sent is None else sent
    neighbors = neighbors if neighbors is not None else [
        Neighbor(name="dispatch", url="http://dispatch/mcp", tools=["get_case"]),
        Neighbor(name="helm", url="http://helm/mcp", tools=["policies", "preview", "request_command"]),
    ]
    tools = Toolbox(neighbors, transports={"dispatch": fake_dispatch(), "helm": fake_helm(approvals, sent)})
    svc = SeerService(config(), Database("memory"), MemoryBus("seer", "lake"), tools=tools)
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=script)), **provider)
    svc.add_lesson("Boiler pressure drops at 6 am", "The make-up valve sticks.", entities=["ent_BOILER"])
    return svc


async def test_tool_loop_reads_neighbors_and_keeps_steps() -> None:
    script = Scripted([use("dispatch__get_case", {"case_id": "case_1"}, 1), use("helm__policies", {}, 2)],
                      [use("dispatch__get_case", {"case_id": "missing"}, 3)],
                      [text("The make-up valve is sticking, per case_1.")])
    svc = build(script)
    ans = await svc.ask("Why is boiler pressure low?", case_id="case_1")
    await svc.tools.close()

    first = script.calls[0]
    names = [t["name"] for t in first["tools"]]
    assert names == ["dispatch__get_case", "helm__policies", "helm__preview", "helm__request_command"]
    assert first["cache_control"] == {"type": "ephemeral"} and "<piece>__<tool>" in first["system"]
    assert "case_id: case_1" in first["messages"][0]["content"]

    # both calls of one turn answered in one user message, after the assistant turn kept whole (thinking included)
    second = script.calls[1]["messages"]
    assert second[1]["role"] == "assistant" and second[1]["content"][0].type == "thinking"
    results = second[2]["content"]
    assert [r["tool_use_id"] for r in results] == ["toolu_1", "toolu_2"]
    assert "Boiler pressure low" in results[0]["content"] and "valves" in results[1]["content"]

    failed = script.calls[2]["messages"][4]["content"][0]
    assert failed["is_error"] is True and "no such case" in failed["content"]

    assert ans.text.startswith("The make-up valve") and ans.usage["turns"] == 3
    assert [(s["tool"], s["ok"]) for s in ans.steps] == [("dispatch__get_case", True), ("helm__policies", True),
                                                          ("dispatch__get_case", False)]
    event = svc.outbox.history(ans.id)[0]
    assert event["data"]["tools"] == ["dispatch__get_case", "helm__policies", "dispatch__get_case"]


@pytest.mark.parametrize("approvals", [0, 1])
async def test_command_requests_wait_for_a_person(approvals: int) -> None:
    sent: list[dict[str, Any]] = []
    args = {"target": "ent_VALVE", "action": "close", "reason": "Stops the leak"}
    script = Scripted([use("helm__request_command", args, 1)], [text("Asked Helm; a person must approve.")])
    svc = build(script, approvals, sent)
    ans = await svc.ask("Should we close the valve?", case_id="case_9")
    await svc.tools.close()
    result = script.calls[1]["messages"][2]["content"][0]
    if approvals:
        assert sent == [{"target": "ent_VALVE", "action": "close", "reason": "Stops the leak", "case_id": "case_9",
                         "requested_by": "agent:seer"}]
        assert ans.steps[0]["ok"] and "pending" in result["content"]
    else:
        assert sent == []
        assert result["is_error"] is True and "needs no person's approval" in result["content"]
        assert ans.steps[0]["note"].startswith("refused")


async def test_tools_not_listed_are_never_offered_or_run() -> None:
    script = Scripted([use("dispatch__complete_task", {"task_id": "t", "by": "x"}, 1)], [text("ok")])
    svc = build(script)
    await svc.ask("finish it")
    await svc.tools.close()
    assert "dispatch__complete_task" not in [t["name"] for t in script.calls[0]["tools"]]
    result = script.calls[1]["messages"][2]["content"][0]
    assert result["is_error"] is True and "no tool named" in result["content"]


async def test_without_a_list_only_read_only_tools() -> None:
    script = Scripted([text("ok")])
    svc = build(script, neighbors=[Neighbor(name="dispatch", url="http://dispatch/mcp")])
    await svc.ask("what processes are there?")
    await svc.tools.close()
    assert [t["name"] for t in script.calls[0]["tools"]] == ["dispatch__list_processes"]


async def test_step_limit_forces_an_answer() -> None:
    loop = [[use("helm__policies", {}, i)] for i in range(10)]
    script = Scripted(*loop)
    svc = build(script, max_steps=2)
    ans = await svc.ask("loop forever")
    await svc.tools.close()
    assert len(script.calls) == 3 and "tool_choice" not in script.calls[1]
    assert script.calls[2]["tool_choice"] == {"type": "none"}
    assert script.calls[2]["messages"][-1]["content"][-1]["type"] == "text"
    assert len(ans.steps) == 2


async def test_unreachable_neighbor_is_skipped() -> None:
    script = Scripted([text("Answered from lessons.")])
    tools = Toolbox([Neighbor(name="lattice", url="http://127.0.0.1:9/mcp", timeout=2)])
    svc = SeerService(config(), Database("memory"), MemoryBus("seer", "lake"), tools=tools)
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=script)))
    ans = await svc.ask("anything")
    assert ans.text == "Answered from lessons." and "tools" not in script.calls[0]
    assert "lattice" in svc.info()["unreachable"]
    await svc.tools.close()


async def test_a_narrower_toolbox_shares_the_connections() -> None:
    whole = Toolbox([Neighbor(name="dispatch", url="http://dispatch/mcp", tools=["get_case"])],
                    transports={"dispatch": fake_dispatch()}, methods=Register(more=[]))  # fmt: skip
    less = whole.offering(whole.methods.only(lambda m: m.name == "spares"))  # type: ignore[union-attr]
    assert [t["name"] for t in await less.specs()] == ["method__spares", "dispatch__get_case"]
    assert whole._stack is not None and less._servers is whole._servers and len(await whole.specs()) > 5
    await whole.close()
    assert [t["name"] for t in await less.specs()][-1] == "dispatch__get_case", "it opens again"
    await whole.close()
