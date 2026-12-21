"""``seer``: run the service, its MCP server or the Dispatch worker; ask a question; add a lesson; try a demo."""

from __future__ import annotations

import argparse
import asyncio
import sys

from . import __version__
from .config import Config, load_config


def _serve(cfg: Config, a: argparse.Namespace) -> None:
    import uvicorn

    from .app import create_app

    uvicorn.run(create_app(cfg), host=a.host or cfg.http.host, port=a.port or cfg.http.port, log_level="info")


def _mcp(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .mcp_server import build_server

    mcp = build_server(build_service(cfg))
    if a.transport == "http":
        mcp.run(transport="http", host="127.0.0.1", port=a.port or cfg.http.port + 1)
    else:
        mcp.run()


def _ask(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service

    ans = asyncio.run(build_service(cfg).ask(a.question, entities=a.entity or [], asked_by="cli"))
    print(ans.text)
    if ans.lessons:
        print(f"\nlessons: {', '.join(ans.lessons)}   model: {ans.model}")


def _lesson(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service

    lesson = build_service(cfg).add_lesson(a.title, a.body, tags=a.tag or [], entities=a.entity or [], actor="cli")
    print(lesson.id)


def _worker(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .worker import DispatchWorker

    asyncio.run(DispatchWorker(build_service(cfg)).run())


def _demo(cfg: Config, a: argparse.Namespace) -> None:
    """Three lessons and a question, in memory, with the offline echo provider."""
    from .bus import MemoryBus
    from .db import Database
    from .service import SeerService

    demo = Config.model_validate({"site": "local", "provider": {"type": "echo"}})

    async def go() -> None:
        svc = SeerService(demo, Database("memory"), MemoryBus("seer", "local"))
        svc.add_lesson("Boiler pressure drops at 6 am", "The make-up valve sticks when the night setback ends. "
                       "Check the valve before the gauge.", tags=["boiler", "valve"], entities=["ent_BOILER"])
        svc.add_lesson("Freezer warms after defrost", "A 20 minute rise after defrost is normal; alert only after 45.",
                       tags=["freezer"], entities=["ent_FREEZER"])
        svc.add_lesson("Porch light timer drifts", "The smart plug's clock drifts after power cuts.", tags=["lights"])
        ans = await svc.ask("Why does boiler pressure drop in the morning?", entities=["ent_BOILER"])
        print(f"Q: {ans.question}\n{ans.text}")

    asyncio.run(go())


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="seer", description="Seer: reasoning over every piece, and a memory of lessons.")
    p.add_argument("--version", action="version", version=f"seer {__version__}")
    p.add_argument("-c", "--config", help="YAML config (default $SEER_CONFIG)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the API, the console and (if configured) the Dispatch worker")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    m = sub.add_parser("mcp", help="run the MCP server")
    m.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    m.add_argument("--port", type=int)
    q = sub.add_parser("ask", help="ask a question")
    q.add_argument("question")
    q.add_argument("-e", "--entity", action="append", help="a Lattice id the question is about")
    lp = sub.add_parser("lesson", help="remember a lesson")
    lp.add_argument("title")
    lp.add_argument("body")
    lp.add_argument("-t", "--tag", action="append")
    lp.add_argument("-e", "--entity", action="append")
    sub.add_parser("worker", help="work Dispatch tasks sent to agent:<name>")
    sub.add_parser("demo", help="lessons and a question, in memory, with no model")
    a = p.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except Exception as e:
        sys.exit(f"seer: {e}")
    {"serve": _serve, "mcp": _mcp, "ask": _ask, "lesson": _lesson, "worker": _worker, "demo": _demo}[a.cmd](cfg, a)
