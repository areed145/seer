"""``seer``: open the terminal console, run the service, its MCP server or the Dispatch worker, ask, add a lesson, or demo."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from . import __version__
from .config import Config, load_config


def _console(cfg: Config, a: argparse.Namespace) -> None:
    try:
        from .console import Server
        from .tui import TABS, SeerConsole
    except ImportError as e:
        sys.exit(f"seer: the console needs the tui extra: pip install 'seer-agents[tui]' ({e})")
    if a.tab not in TABS:
        sys.exit(f"seer: no tab {a.tab!r}: one of {', '.join(TABS)}")
    url = a.url or os.environ.get("SEER_URL") or f"http://127.0.0.1:{cfg.http.port}"
    person = a.person or os.environ.get("SEER_PERSON")
    app = SeerConsole(Server(url, cfg.http.token), person=person, tab=a.tab, read_only=a.read_only,
                      splash=not a.no_splash and "NO_COLOR" not in os.environ)
    app.run()
    sys.exit(app.return_code or 0)


def _serve(cfg: Config, a: argparse.Namespace) -> None:
    import uvicorn

    from .app import create_app

    cfg.http.host, cfg.http.port = a.host or cfg.http.host, a.port or cfg.http.port  # the served console reads them
    uvicorn.run(create_app(cfg), host=cfg.http.host, port=cfg.http.port, log_level="info")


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


def _draft(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .drafts import DraftError
    from .providers import CannotFill

    try:
        d = asyncio.run(build_service(cfg).draft_alarm(a.text))
    except (ValueError, CannotFill, DraftError) as e:
        sys.exit(f"seer: {e}")
    print(json.dumps(d.alarm, indent=2, ensure_ascii=False))
    print(f"\n{f'draft in Sigint: {d.id}' if d.id else 'not saved: nothing to watch was found'}")
    for what, names in (("still missing", d.missing), ("guessed", d.guessed), ("left out", [d.left_out] if d.left_out else [])):
        if names:
            print(f"{what}: {', '.join(names)}")


def _draft_process(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .drafts import DraftError
    from .providers import CannotFill

    try:
        d = asyncio.run(build_service(cfg).draft_process(a.process, a.text))
    except (LookupError, ValueError, CannotFill, DraftError) as e:
        sys.exit(f"seer: {e}")
    print(json.dumps(d.steps, indent=2, ensure_ascii=False))
    print(f"\n{f'draft of {d.process} in Dispatch' if d.saved else 'not saved: nothing to change was found'}")
    for c in d.changes:
        more = [f"{what}: {', '.join(c[k])}" for k, what in (("missing", "not said"), ("guessed", "guessed")) if c[k]]
        print(f"{c['do']} {c['step']}" + (f" ({'; '.join(more)})" if more else ""))
    for what, rows in (("left out", [d.left_out] if d.left_out else []), ("can't be turned on yet", d.problems)):
        if rows:
            print(f"{what}: {'; '.join(rows)}")


def _investigate(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .investigate import SAID, PieceAway

    try:
        inv = asyncio.run(build_service(cfg).investigate(a.case, asked_by="cli"))
    except (LookupError, ValueError, PieceAway) as e:
        sys.exit(f"seer: {e}")
    print(inv.title)
    for h in inv.hypotheses:
        print(f"\n{SAID[h.verdict]}: {h.cause}\n  {h.why} [{', '.join(h.evidence)}]")
        if h.check:
            print(f"  to settle it: {h.check}")
    print(f"\n{inv.note or 'What Seer found:'}")
    for x in inv.evidence:
        print(f"  {x.key:4} {x.text}" + (f" [{x.ref}]" if x.ref else ""))
    for what, why in inv.unread.items():
        print(f"  not looked at: {what} ({why})")


def _lesson(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service

    lesson = build_service(cfg).add_lesson(a.title, a.body, tags=a.tag or [], entities=a.entity or [], actor="cli")
    print(lesson.id)


def _method(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .investigate import PieceAway

    svc = build_service(cfg)
    try:
        if not a.name:
            for m in (svc.methods_of(a.project) if a.project else svc.methods).all():
                print(f"{m.name:18} {m.title}")
        elif not a.inputs:
            print(json.dumps(svc.methods.get(a.name).about(), indent=2, ensure_ascii=False))
        else:
            with sys.stdin if a.inputs == "-" else open(a.inputs, encoding="utf-8") as f:
                raw = json.load(f)
            r = asyncio.run(svc.run_method(a.name, raw, a.project))
            print(json.dumps(r.model_dump(mode="json"), indent=2, ensure_ascii=False) if a.json else r.says)
            if r.refused:
                sys.exit(1)
    except (LookupError, ValueError, OSError, PieceAway) as e:
        sys.exit(f"seer: {e}")


def _options(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .investigate import PieceAway

    try:
        c = asyncio.run(build_service(cfg).options_for(a.case))
    except (LookupError, ValueError, PieceAway) as e:
        sys.exit(f"seer: {e}")
    if a.json:
        print(json.dumps(c.model_dump(mode="json"), indent=2, ensure_ascii=False))
        return
    print(c.title)
    for o in c.options:
        why = f"not safe now: {o.unsafe[0]['why']}" if o.unsafe else "not compared"
        total = why if o.expected is None else f"{o.expected:,.0f} (from {o.low:,.0f} to {o.high:,.0f})"
        print(f"  {o.name}: {total}")
    print(c.result.says)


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
    p = argparse.ArgumentParser(prog="seer", description="Seer: reasoning over every piece, and a memory of lessons. "
                                "With no command, opens the terminal console on a running Seer.")
    p.add_argument("--version", action="version", version=f"seer {__version__}")
    p.add_argument("-c", "--config", help="YAML config (default $SEER_CONFIG)")
    c = p.add_argument_group("console (the default)")
    c.add_argument("--url", help="the Seer to open (default $SEER_URL, else this machine's)")
    c.add_argument("--person", help="who you are, kept on what you ask (default $SEER_PERSON)")
    c.add_argument("--tab", default="home", help="the tab to open on, such as answers or lessons")
    c.add_argument("--read-only", action="store_true", help="only show things: don't ask or change lessons")
    c.add_argument("--no-splash", action="store_true", help="skip the banner")
    sub = p.add_subparsers(dest="cmd")
    s = sub.add_parser("serve", help="run the API, the terminal console, the web page and (if configured) the Dispatch worker")
    s.add_argument("--host")
    s.add_argument("--port", type=int)
    m = sub.add_parser("mcp", help="run the MCP server")
    m.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    m.add_argument("--port", type=int)
    q = sub.add_parser("ask", help="ask a question")
    q.add_argument("question")
    q.add_argument("-e", "--entity", action="append", help="a Lattice id the question is about")
    dp = sub.add_parser("draft", help="turn a sentence into a draft alarm in Sigint, for a person to check")
    dp.add_argument("text")
    pp = sub.add_parser("draft-process", help="turn a sentence into a draft change to a process in Dispatch")
    pp.add_argument("process", help="its name in Dispatch, such as alarm")
    pp.add_argument("text")
    ip = sub.add_parser("investigate", help="look into a case in Dispatch: what changed before it, and what could have caused it")
    ip.add_argument("case", help="its id in Dispatch")
    lp = sub.add_parser("lesson", help="remember a lesson")
    lp.add_argument("title")
    lp.add_argument("body")
    lp.add_argument("-t", "--tag", action="append")
    lp.add_argument("-e", "--entity", action="append")
    mp = sub.add_parser("method", help="list the calculations, show one, or run one on a file of inputs")
    mp.add_argument("name", nargs="?")
    mp.add_argument("inputs", nargs="?", help="a JSON file of its inputs, or - to read them from standard input")
    mp.add_argument("--json", action="store_true", help="print the whole result, not only the sentence")
    mp.add_argument("--project", help="only what this project is offered")
    op = sub.add_parser("options", help="compare the options on a case in Dispatch by what each costs")
    op.add_argument("case", help="its id in Dispatch")
    op.add_argument("--json", action="store_true", help="print all of it, with what went in")
    sub.add_parser("worker", help="work Dispatch tasks sent to agent:<name>")
    sub.add_parser("demo", help="lessons and a question, in memory, with no model")
    a = p.parse_args(argv)
    try:
        cfg = load_config(a.config)
    except Exception as e:
        sys.exit(f"seer: {e}")
    {None: _console, "serve": _serve, "mcp": _mcp, "ask": _ask, "draft": _draft, "draft-process": _draft_process,
     "investigate": _investigate,
     "lesson": _lesson, "method": _method, "options": _options, "worker": _worker,
     "demo": _demo}[a.cmd](cfg, a)
