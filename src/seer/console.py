"""What the terminal console draws and where it reads from: the banner, the shared colors, a view of each row, and the
client for a running Seer's HTTP API.

The console keeps nothing and works nothing out: every view takes the API's JSON as it comes back. Brand colors appear
only in the banner; everything else uses the shared areed145 dark tokens (Relay's ``docs/conventions.md``), where color
means state.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Iterable
from datetime import UTC, datetime
from typing import Any

import httpx
from markdown_it import MarkdownIt
from rich import box
from rich.console import Group, RenderableType
from rich.markdown import Markdown
from rich.style import Style
from rich.table import Table
from rich.text import Text

from . import __version__

Row = dict[str, Any]

CANVAS, PANEL, LINE = "#111217", "#181b1f", "#2c2f35"
INK, DIM = "#f3f1ee", "#9fa1ab"
ACCENT, ACCENT_SOFT = "#36e8ff", "#163237"
GOOD, WARN, BAD = "#4ade80", "#fbbf24", "#f87171"
STATE = {"cited": GOOD, "not cited": DIM, "may not apply": WARN, "failed": BAD}
NARROW = 70  # columns: below this the tables drop what the detail below them repeats

# -- the banner: a brass-ringed lens in a black case, a glowing eye behind the iris --
TITLE_RAMP = ["#a89670", "#ae945a", "#b59245", "#c67a4d", "#e34b74", "#ff1d9b"]
MARK_COLORS = {
    "k": "#4a4540",
    "b": "#d9ad55",
    "i": "#a8186b",
    "e": "bold #ff1d9b",
    "L": "bold #ff1d9b",
}
MARK = [
    ("▛▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▜", "kkkkkkkkkkkkkkkkkkk"),
    ("▌     ⢀⡴⠚⠉⠉⠓⢦⡀    ▐", "k     bbbbbbbb    k"),
    ("▌    ⢰⠃ ⣠⣤⣤⣄ ⠘⡆   ▐", "k    bb iiii bb   k"),
    ("▌    ⡇ ⣾⣿◉◉⣿⣷ ⢸   ▐", "k    b iieeii b   k"),
    ("▌    ⠸⡄ ⠙⠛⠛⠋ ⢠⠇   ▐", "k    bb iiii bb   k"),
    ("▌     ⠈⠳⢤⣀⣀⡤⠞⠁  ● ▐", "k     bbbbbbbb  L k"),
    ("▙▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▄▟", "kkkkkkkkkkkkkkkkkkk"),
]


def banner(width: int = 100) -> Group:
    """The mark beside the name, or above it where both don't fit."""
    import pyfiglet

    mark = Text("\n").join(
        Text.assemble(*((ch, MARK_COLORS.get(p, "")) for ch, p in zip(line, paint, strict=True))) for line, paint in MARK
    )
    font = "ansi_shadow" if width >= 64 else "calvin_s"  # the full name doesn't fit on a phone
    art = [ln.rstrip() for ln in pyfiglet.figlet_format("SEER", font=font, width=200).splitlines() if ln.strip()]
    title = Text("\n").join(Text(ln, style=f"bold {c}") for ln, c in zip(art, TITLE_RAMP, strict=False))
    says = Text.assemble(("Reasoning over every piece, and lessons", f"bold {INK}"), (f"  ·  v{__version__}", DIM))
    words = Text("questions · answers · lessons · tool calls", style=DIM)
    if width < 96:
        return Group(mark, Text(""), title, Text(""), says, words)
    head = Table.grid(padding=(0, 3))
    head.add_column(vertical="middle")
    head.add_column(vertical="middle")
    head.add_row(mark, title)
    return Group(head, Text(""), says, words)


# Control characters, apart from tab and newline: in a terminal they are commands, and other people's text has none to give.
CONTROL = dict.fromkeys([*range(9), 11, 12, *range(13, 32), *range(127, 160)])


def clean(v: Any) -> Any:
    """What an API answered, with the control characters taken out of its text."""
    if isinstance(v, str):
        return v.translate(CONTROL)
    if isinstance(v, list):
        return [clean(x) for x in v]
    return {clean(k): clean(x) for k, x in v.items()} if isinstance(v, dict) else v


# -- reading a Seer --
class Unreachable(Exception):
    """Seer didn't answer, or not as it should; the message is for the reader."""


class Refused(Unreachable):
    """Seer understood and said no: nothing was done."""


class Server:
    """A running ``seer serve``, over its HTTP API."""

    def __init__(self, url: str, token: str | None = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.url = url.rstrip("/")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.http = httpx.AsyncClient(base_url=self.url, headers=headers, timeout=20, transport=transport)

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        try:
            r = await self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise Unreachable(f"no answer from {self.url}: {type(e).__name__}") from e
        self._check(r, r.text)
        if r.status_code == 204:  # done, with nothing to say
            return None
        try:
            return clean(r.json())
        except ValueError as e:
            raise Unreachable(f"{self.url} answered with something that isn't Seer's") from e

    async def get(self, path: str, **params: Any) -> Any:
        return await self._call("GET", path, params={k: v for k, v in params.items() if v is not None})

    async def send(self, method: str, path: str, body: Row | None = None, timeout: float = 20) -> Any:
        return await self._call(method, path, json=body, timeout=timeout)

    def _check(self, r: httpx.Response, body: str) -> None:
        if r.status_code == 401:
            raise Unreachable("this Seer needs its token: set SEER_TOKEN")
        if r.is_redirect:
            raise Unreachable(f"{self.url} sends us on to {r.headers.get('location')}: open that instead")
        if r.is_error:
            kind = Refused if r.status_code in (400, 403, 404, 409, 422) else Unreachable
            try:
                detail = clean(json.loads(body)["detail"])
                if isinstance(detail, list):  # what a request got wrong, a line each
                    detail = "; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in detail)
            except (ValueError, LookupError, TypeError):
                detail = clean(body[:200])
            raise kind(detail if isinstance(detail, str) and detail else f"{r.status_code}: {detail or r.reason_phrase}")

    async def close(self) -> None:
        await self.http.aclose()


# -- small parts --
def dim(s: object) -> Text:
    return Text(str(s), style=DIM)


def heading(s: str) -> Text:
    return Text(s, style=f"bold {ACCENT}")


def moment(iso: Any) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(iso))
    except ValueError:
        return None
    return t.astimezone() if t.tzinfo else t.replace(tzinfo=UTC).astimezone()


def clock(iso: Any) -> str:
    """The time, with the day when it isn't today."""
    t = moment(iso)
    if t is None:
        return ""
    return t.strftime("%H:%M" if t.date() == datetime.now().astimezone().date() else "%b %d %H:%M")


def compact(data: Any) -> str:
    return json.dumps(data, default=str, ensure_ascii=False, separators=(", ", ": "))


TIMES = {"at", "created", "updated"}


def cell(column: str, v: Any) -> Text:
    """One value of a row, by its column's name: a person's words stay plain text, never Rich markup."""
    if v is None or v == "" or v == []:
        return Text("")
    if column in TIMES:
        return dim(clock(v) or v)
    if isinstance(v, list) and all(isinstance(x, (str, int)) for x in v):
        return Text(", ".join(map(str, v)))
    return Text(" ".join(v.split()) if isinstance(v, str) else compact(v) if isinstance(v, (dict, list)) else str(v))


def many(n: int, one: str, more: str) -> str:
    return f"{n:,} {one if n == 1 else more}"


def label(column: str) -> str:
    return column.replace("_", " ")


def grid(*rows: tuple[str, RenderableType]) -> Table:
    t = Table.grid(padding=(0, 2))
    t.add_column(style=DIM, no_wrap=True)
    t.add_column(overflow="fold")
    for k, v in rows:
        t.add_row(Text(k), Text(v) if isinstance(v, str) else v)
    return t


def table(*columns: str) -> Table:
    t = Table(box=box.SIMPLE_HEAD, header_style=f"bold {INK}", border_style=LINE, pad_edge=False)
    for c in columns:
        t.add_column(label(c), overflow="ellipsis", no_wrap=True)
    return t


# -- rows as the tables want them --
def with_counts(answers: list[Row]) -> list[Row]:
    """Each answer with how many lessons it cites and how many tool calls it took."""
    return [a | {"cited": len(a["lessons"]), "tool_calls": len(a["steps"])} for a in answers]


# -- one view per kind of row --
def prose(text: str) -> Markdown:
    """A model's or a person's Markdown. Anything like an HTML tag is shown as it was written, and a link's address too:
    Rich would leave the one out and hide the other."""
    out = Markdown("", code_theme="github-dark", hyperlinks=False)
    out.parsed = MarkdownIt().enable(["strikethrough", "table"]).disable(["html_inline", "html_block"]).parse(text)
    return out


def answer_view(a: Row) -> RenderableType:
    """One answer: the question, what Seer said, and what it said it from."""
    out: list[RenderableType] = [Text(str(a["question"]), style=f"bold {INK}"), Text(""), prose(str(a["text"]))]
    if a.get("recalled"):
        out += [Text(""), heading("Lessons it had")]
        for x in a["recalled"]:
            word = "cited" if x["id"] in a["lessons"] else "not cited" if x.get("applies", True) else "may not apply"
            out.append(Text.assemble((f"{word}  ", STATE[word]), (str(x.get("title")), INK), (f"  {x.get('why') or ''}", DIM)))
            out.append(dim(f"  {x['id']}"))
    if a.get("known"):
        out += [Text(""), heading("What was known")]
        for x in a["known"]:
            word = "cited" if x["cited"] else "not cited"
            out.append(Text.assemble((f"{word}  ", STATE[word]), (str(x["text"]), INK), (f"  {x['doubt']}", WARN)))
            out.append(dim(f"  {x['id']}"))
    if a.get("steps"):
        out += [Text(""), heading(f"Tool calls ({len(a['steps'])})")]
        for s in a["steps"]:
            said = Text.assemble((str(s.get("tool")), INK), (f"  {compact(s.get('args') or {})}  {s.get('seconds')} s", DIM))
            if s.get("result"):
                said.append(f"\n  {s['result'].get('says')}", style=INK)
            elif not s.get("ok", True):
                said.append(f"  failed: {s.get('note') or 'no reason given'}", style=BAD)
            out.append(said)
    about: list[tuple[str, RenderableType]] = [
        ("asked by", Text.assemble(str(a["asked_by"]), (f"  {clock(a['at'])}", DIM))),
        ("model", str(a["model"])),
    ]
    if a.get("entities"):
        about.append(("about", ", ".join(map(str, a["entities"]))))
    if a.get("case_id"):
        about.append(("case", str(a["case_id"])))
    if tokens := sum(n for k in ("input_tokens", "output_tokens") if isinstance(n := (a.get("usage") or {}).get(k), int)):
        about.append(("tokens", f"{tokens:,}"))
    return Group(*out, Text(""), grid(*about, ("id", str(a["id"]))))


def lesson_view(x: Row) -> RenderableType:
    about = [(k, cell(k, x.get(k))) for k in ("tags", "entities", "origin", "created", "updated", "id") if x.get(k)]
    return Group(Text(str(x["title"]), style=f"bold {INK}"), Text(""), prose(str(x["body"])), Text(""), grid(*about))


def draft_view(d: Row) -> RenderableType:
    """A draft of a lesson: what to do next time, and the evidence that each part rests on."""
    out: list[RenderableType] = [Text(str(d["title"]), style=f"bold {INK}")]
    rests = d.get("rests_on") or {}
    for part, says in (("next_time", "Next time"), ("happened", "What happened"), ("why", "Why")):
        if d.get(part):
            out += [Text(""), heading(says), Text.assemble(str(d[part]), (f"  {', '.join(rests.get(part) or [])}", DIM))]
    out += [Text(""), heading("Evidence")]
    for e in d["evidence"]:
        out.append(Text.assemble((f"{e['key']}  ", DIM), str(e["text"]), (f"  {e['source']} {clock(e.get('at'))}", DIM)))
    out += [dim(f"not looked at: {what} ({why})") for what, why in (d.get("unread") or {}).items()]
    about = [(k, cell(k, d.get(k))) for k in ("case_id", "tags", "entities", "model", "at", "id") if d.get(k)]
    return Group(*out, Text(""), grid(*about))


def with_what(drafts: list[Row]) -> list[Row]:
    """Each draft of a page with what it would change, in a line."""
    return [d | {"change": "; ".join(c["text"] or f"remove: {c['was']}" for c in d["changes"])} for d in drafts]


def with_doubts(pages: list[Row]) -> list[Row]:
    """Each page with how much is on it, and how much of that is in doubt."""
    doubted = [sum(1 for s in p["statements"] if s["doubts"]) for p in pages]
    return [p | {"id": p["entity"], "known": len(p["statements"]), "in_doubt": n or None}
            for p, n in zip(pages, doubted, strict=True)]  # fmt: skip


def _lines(evidence: list[Row], doubts: Row | None = None) -> list[Text]:
    out = []
    for e in evidence:
        out.append(Text.assemble((f"  {e['key']}  ", DIM), str(e["text"]), (f"  {e['source']} {clock(e.get('at'))}", DIM)))
        if why := (doubts or {}).get(e["key"]):
            out.append(Text(f"      {why}", style=WARN))
    return out


def page_view(p: Row) -> RenderableType:
    """What is known about a thing: each statement by its number, with what it rests on."""
    out: list[RenderableType] = [Text(str(p["name"]), style=f"bold {INK}")]
    for n, s in enumerate(p["statements"], 1):
        out += [Text(""), Text.assemble((f"{n}  ", ACCENT), str(s["text"])), *_lines(s["evidence"], s["doubts"])]
    if not p["statements"]:
        out.append(dim("nothing is on it any more"))
    about = [(k, cell(k, p.get(k))) for k in ("entity", "version", "by", "updated") if p.get(k)]
    return Group(*out, Text(""), grid(*about))


def change_view(d: Row) -> RenderableType:
    """How Seer would change a page: each change with what is there now and what it rests on."""
    out: list[RenderableType] = [Text(str(d["name"]), style=f"bold {INK}")]
    lines = {e["key"]: e for e in d["evidence"]}
    for c in d["changes"]:
        out += [Text(""), Text.assemble((f"{c['key']} {c['do']}  ", ACCENT), str(c["text"]))]
        if c["was"]:
            out.append(Text.assemble(("  now: ", DIM), str(c["was"])))
        if c["why"]:
            out.append(dim(f"  {c['why']}"))
        out += _lines([lines[k] for k in c["evidence"]])
    out += [dim(f"not looked at: {what} ({why})") for what, why in (d.get("unread") or {}).items()]
    about = [(k, cell(k, d.get(k))) for k in ("entity", "model", "at", "id") if d.get(k)]
    return Group(*out, Text(""), grid(*about))


# -- the first page --
def attention(info: Row) -> list[tuple[str, Text]]:
    """What needs a person, each with the list to open for it, if one has it. Empty when nothing does."""
    out: list[tuple[str, Text]] = []
    if info.get("relay") and not info.get("connected"):
        out.append(("", Text("not connected to Relay: nobody hears about answers and lessons", style=BAD)))
    out += [("", Text(f"{name} can't be reached: {why}", style=BAD)) for name, why in (info.get("unreachable") or {}).items()]
    if (money := info.get("spending")) and money.get("reached"):
        says = f"this month's ${money['limit']:,.2f} for the model is used up: it isn't asked until {str(money['again'])[:10]}"
        out.append(("", Text(says, style=WARN)))
    if n := info.get("lesson_drafts"):
        out.append(("drafts", Text(f"{many(n, 'draft of a lesson waits', 'drafts of lessons wait')} for you", style=WARN)))
    if n := info.get("knowledge_drafts"):
        says = f"{many(n, 'change to what is known waits', 'changes to what is known wait')} for you"
        out.append(("changes", Text(says, style=WARN)))
    if n := info.get("pages_in_doubt"):
        out.append(("known", Text(f"what is known about {many(n, 'thing', 'things')} is in doubt", style=WARN)))
    if not info["lessons"]:
        out.append(("lessons", Text("no lessons yet: answers have nothing to go on", style=WARN)))
    return out


def with_something(columns: Iterable[str], rows: Collection[Row]) -> tuple[str, ...]:
    """The columns that say something in at least one of the rows. All of them when there are no rows."""
    return tuple(c for c in columns if not rows or any(r.get(c) not in (None, "", []) for r in rows))


def looks(todo: Iterable[tuple[str, Text]]) -> list[RenderableType]:
    """What needs a person, a line each. One that a list has is a link to it, in a link's own color."""
    out: list[RenderableType] = []
    for name, says in todo:
        go = Style(meta={"@click": f"app.tab({name!r})"}) if name else Style.parse(str(says.style))
        out.append(Text.assemble(("● ", str(says.style)), (says.plain, go)))
    return out or [Text("nothing", style=GOOD)]


def home_view(width: int, info: Row, rows: dict[str, list[Row]], lists: list[tuple[str, str, tuple[str, ...]]]) -> RenderableType:
    """What needs a person, then the first rows of ``lists`` (each a name, a title and the columns to show), then this Seer."""
    out: list[RenderableType] = [heading("Needs a look"), *looks(attention(info))]
    for name, title, columns in lists:
        out += [Text(""), heading(title)]
        if not rows[name]:
            out.append(dim("nothing yet"))
            continue
        columns = with_something(columns, rows[name][:5])
        t = table(*columns)
        for r in rows[name][:5]:
            cells = [cell(c, r.get(c)) for c in columns]
            for c, said in zip(columns, cells, strict=True):
                if c in ("question", "title"):  # the long ones give way, so that the others stay whole
                    said.truncate(max(20, width - (16 if width < NARROW else 56)), overflow="ellipsis")
            t.add_row(*cells)
        out.append(t)
    model = str(info.get("model") or info["provider"])
    facts: list[tuple[str, RenderableType]] = [
        ("answers from", f"{model}: lists the lessons that match, with no model" if model == "echo" else model),
        ("lessons", f"{info['lessons']:,}"),
        ("Dispatch tasks", "works the ones sent to it" if info.get("dispatch") else "not connected"),
        ("reads from", ", ".join(info.get("neighbors") or []) or "its lessons only"),
        ("Relay", ("connected" if info.get("connected") else "not connected") if info.get("relay") else "off"),
    ]
    if money := info.get("spending"):
        most = f" of ${money['limit']:,.2f}" if money["limit"] is not None else ", with no limit"
        facts.insert(1, ("this month", f"${money['spent']:,.2f}{most}"))
    if info.get("unsent_events"):
        facts.append(("unsent events", str(info["unsent_events"])))
    return Group(*out, Text(""), heading("This Seer"), grid(*facts))
