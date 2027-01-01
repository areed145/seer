"""A request to another piece never goes out on a connection that the piece is about to close."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from seer.bus import MemoryBus
from seer.config import Config
from seer.neighbors import Neighbor, Toolbox
from seer.news import News
from seer.recall import Connections
from seer.settings import KEPT
from seer.worker import DispatchWorker


@asynccontextmanager
async def piece() -> AsyncIterator[tuple[str, list[None]]]:
    """A piece on a real socket: its address, and one entry for each connection it was asked on."""
    opened: list[None] = []

    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        opened.append(None)
        try:
            while await reader.readuntil(b"\r\n\r\n"):
                writer.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 2\r\n\r\n{}")
                await writer.drain()
        except asyncio.IncompleteReadError:
            writer.close()

    async with await asyncio.start_server(answer, "127.0.0.1", 0) as server:
        yield f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}", opened


@pytest.mark.parametrize("name", ["recall", "worker"])
async def test_an_idle_connection_goes_before_the_piece_hangs_up(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A piece keeps its end for 5 seconds, and what is sent as it hangs up is lost."""
    assert KEPT.keepalive_expiry and KEPT.keepalive_expiry < 5
    monkeypatch.setattr(f"seer.{name}.KEPT", httpx.Limits(keepalive_expiry=0.1))
    async with piece() as (url, opened):
        cfg = Config.model_validate({"dispatch": {"url": url}})
        svc: Any = SimpleNamespace(cfg=cfg, news=News(MemoryBus("seer", "lake"), cfg.dispatch))
        http = Connections(cfg).client(url, None, 2.0) if name == "recall" else DispatchWorker(svc).http
        try:
            await http.get("/x")
            await http.get("/x")
            assert len(opened) == 1
            await asyncio.sleep(0.2)
            await http.get("/x")
            assert len(opened) == 2
        finally:
            await http.aclose()


async def test_a_neighbors_mcp_server_is_asked_on_a_new_connection_after_a_while(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same for the tools: a real MCP server, which notes the connection and the token of each call."""
    import socket

    import uvicorn
    from fastmcp import FastMCP
    from fastmcp.server.dependencies import get_http_request

    monkeypatch.setattr("seer.neighbors.KEPT", httpx.Limits(keepalive_expiry=0.1))
    mcp, calls = FastMCP("dispatch"), []

    @mcp.tool
    def look() -> str:
        """Look."""
        asked = get_http_request()
        assert asked.client
        calls.append((asked.client.port, asked.headers["authorization"]))
        return "seen"

    with socket.create_server(("127.0.0.1", 0)) as sock:
        server = uvicorn.Server(uvicorn.Config(mcp.http_app(), log_level="error"))
        running = asyncio.create_task(server.serve([sock]))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        box = Toolbox([Neighbor(name="dispatch", url=url, token="t0k", tools=["look"])])
        try:
            while not server.started:
                await asyncio.sleep(0.01)
            await box.open()
            assert not box.unreachable
            for wait in (0.0, 0.3):
                await asyncio.sleep(wait)
                text, call = await box.call("dispatch__look", {})
                assert call.ok and "seen" in text
        finally:
            await box.close()
            server.should_exit = True
            await running
    (first, token), (second, _) = calls
    assert first != second and token == "Bearer t0k"
