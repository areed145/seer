"""The terminal console: Seer's main interface for a person, opened by ``seer`` with no command and served in the browser
at ``/`` by ``seer serve`` (:mod:`seer.terminal`).

It reads a running Seer over its HTTP API. ``1`` to ``3`` switch between Home, Answers and Lessons; the highlighted row
is shown in full below its table. ``a`` asks a question, and the other keys act on the row: follow up on an answer or
keep it as a lesson, and add, edit or forget lessons. Built on `Textual <https://textual.textualize.io>`_, and laid out
for a phone as well as a wide terminal.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar
from urllib.parse import quote

from rich.console import RenderableType
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen
from textual.theme import Theme
from textual.widget import Widget
from textual.widgets import Button, DataTable, Footer, Header, Input, Label, Static, TabbedContent, TabPane, TextArea

from . import console as C
from .console import (
    ACCENT,
    ACCENT_SOFT,
    BAD,
    CANVAS,
    DIM,
    GOOD,
    INK,
    LINE,
    NARROW,
    PANEL,
    WARN,
    Refused,
    Row,
    Server,
    Unreachable,
)
from .projects import Picking

THEME = Theme(
    name="areed145-dark",
    dark=True,
    primary=ACCENT,
    secondary=ACCENT,
    accent=ACCENT,
    foreground=INK,
    background=CANVAS,
    surface=PANEL,
    panel=PANEL,
    success=GOOD,
    warning=WARN,
    error=BAD,
    variables={
        "block-cursor-background": ACCENT_SOFT,
        "block-cursor-foreground": INK,
        "block-cursor-text-style": "none",
        "footer-key-foreground": ACCENT,
        "border": LINE,
        "border-blurred": LINE,
    },
)
W = TypeVar("W", bound=Widget)
HOME = "home"


@dataclass(frozen=True)
class Field:
    """Something a person types for an action: one line, or with ``long`` as many as they want."""

    name: str
    hint: str
    needed: bool = False
    value: str = ""
    long: bool = False


@dataclass(frozen=True)
class List:
    """One tab: what it reads, its columns (a narrow screen shows only ``narrow``), its row's detail and its keys."""

    label: str
    path: str
    columns: tuple[str, ...]
    narrow: tuple[str, ...]
    empty: str
    limit: int
    detail: Callable[[Row], RenderableType]
    keys: tuple[tuple[str, str, str], ...]  # each a key, its action and what the footer says
    rows: Callable[[list[Row]], list[Row]] = list  # the API's rows as the table wants them


LISTS: dict[str, List] = {
    "answers": List(
        "Answers",
        "/answers",
        ("at", "asked_by", "cited", "tool_calls", "question"),
        ("at", "question"),
        "nothing has been asked yet: press a",
        100,
        C.answer_view,
        (("f", "follow_up", "follow up"), ("l", "keep", "keep as lesson")),
        C.with_counts,
    ),
    "lessons": List(
        "Lessons",
        "/lessons",
        ("updated", "title", "tags", "entities", "origin"),
        ("updated", "title"),
        "no lessons yet: press n",
        500,
        C.lesson_view,
        (("n", "new_lesson", "new"), ("e", "edit_lesson", "edit"), ("x", "forget", "forget")),
    ),
    "drafts": List(
        "Drafts",
        "/drafts/lessons",
        ("at", "title", "next_time", "case_id"),
        ("at", "title"),
        "no draft of a lesson waits for you",
        100,
        C.draft_view,
        (("y", "accept", "accept"), ("d", "decline", "decline")),
    ),
    "known": List(
        "Known",
        "/knowledge",
        ("updated", "name", "known", "in_doubt", "by"),
        ("updated", "name", "in_doubt"),
        "nothing is known about a thing yet: a person accepts what Seer drafts",
        500,
        C.page_view,
        (("h", "confirm", "still holds"),),
        C.with_doubts,
    ),
    "changes": List(
        "Changes",
        "/drafts/knowledge",
        ("at", "name", "change"),
        ("at", "name"),
        "no change to what is known waits for you",
        100,
        C.change_view,
        (("y", "accept_change", "accept"), ("d", "decline_change", "decline")),
        C.with_what,
    ),
}
TABS = [HOME, *LISTS]
CHANGES = {"ask", *(name for spec in LISTS.values() for _, name, _ in spec.keys)}  # what a read-only console leaves out
ON_A_ROW = CHANGES - {"ask", "new_lesson"}
ANSWER_S = 900.0  # a model that looks things up on the other pieces can take minutes

HELP = f"""[b {ACCENT}]Keys[/]

[b]1-6[/]    a tab, by its number
[b]\\[ ][/]    the tab before, the tab after
[b]↑ ↓[/]    move; the row is in full below
[b]tab[/]    to the detail below, and back
[b]/[/]      filter this tab
[b]esc[/]    clear the filter
[b]r[/]      refresh now
[b]N[/]      another project, or all of them,
       when there is more than one
[b]0[/]      go to another piece, when it is set up
[b]q[/]      quit
"""
ACTS = f"""
[b]a[/]      ask Seer a question

[b {ACCENT}]On the highlighted row[/]
[b]Answers[/]
       [b]f[/] follow up on it,
       [b]l[/] keep it as a lesson
[b]Lessons[/]
       [b]n[/] a new one, [b]e[/] edit, [b]x[/] forget
[b]Drafts[/]
       [b]y[/] accept it as a lesson, [b]d[/] decline it
[b]Known[/]
       [b]h[/] say that a statement in doubt holds
[b]Changes[/]
       [b]y[/] accept, all or some, [b]d[/] decline
"""
PHONE = """
On a phone, tap a tab, a row or a key,
and swipe to scroll.

[dim]any key closes this[/]"""


class Splash(ModalScreen[None]):
    DEFAULT_CSS = f"""
    Splash {{ align: center middle; background: {CANVAS}; }}
    Splash > Static {{ width: auto; height: auto; }}
    """

    def compose(self) -> ComposeResult:
        yield Static(C.banner(self.app.size.width))

    def on_mount(self) -> None:
        self.set_timer(1.5, self.close)

    def close(self) -> None:
        if self.is_current:
            self.dismiss()

    def on_key(self, event: Any) -> None:
        event.stop()
        self.close()

    def on_click(self) -> None:
        self.close()


class Help(ModalScreen[None]):
    DEFAULT_CSS = f"""
    Help {{ align: center middle; background: {CANVAS} 60%; }}
    Help > VerticalScroll {{ width: 60; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: {PANEL};
                             border: round {ACCENT}; }}
    """

    def __init__(self, read_only: bool = False) -> None:
        super().__init__()
        self.says = HELP + ("" if read_only else ACTS) + PHONE

    def compose(self) -> ComposeResult:
        yield VerticalScroll(Static(self.says))

    def close(self) -> None:
        if self.is_current:  # a second key can be waiting behind the one that closed it
            self.dismiss()

    def on_key(self, event: Any) -> None:
        event.stop()
        self.close()

    def on_click(self) -> None:
        self.close()


class Ask(ModalScreen["dict[str, str] | None"]):
    """A question before anything is sent: what will happen to what, and what the owner needs to know. Gives the typed
    fields, or None when the person thinks better of it."""

    DEFAULT_CSS = f"""
    Ask {{ align: center middle; background: {CANVAS} 60%; }}
    Ask > VerticalScroll {{ width: 64; max-width: 96%; height: auto; max-height: 96%; padding: 1 2; background: {PANEL};
                            border: round {ACCENT}; }}
    Ask Input, Ask TextArea {{ border: round {LINE}; background: {CANVAS}; }}
    Ask TextArea {{ height: 10; }}
    Ask Input:focus, Ask TextArea:focus {{ border: round {ACCENT}; }}
    Ask #what {{ color: {DIM}; margin-bottom: 1; }}
    Ask #missing {{ color: {BAD}; height: auto; }}
    Ask Horizontal {{ height: auto; margin-top: 1; }}
    Ask Button {{ margin-right: 2; min-width: 12; }}
    """
    BINDINGS = [Binding("escape", "cancel", "cancel"), Binding("ctrl+s", "send", "send")]

    def __init__(self, question: str, about: str, send: str, fields: list[Field]) -> None:
        super().__init__()
        self.question, self.about, self.send = question, about, send
        self.fields = fields

    def compose(self) -> ComposeResult:
        with VerticalScroll(can_focus=False):
            yield Static(Text(self.question, style=f"bold {INK}"))
            yield Static(Text(self.about), id="what")
            for i, f in enumerate(self.fields):
                yield Label(Text(f.name.replace("_", " "), style=DIM))
                if f.long:
                    yield TextArea(f.value, id=f"field-{i}", placeholder=f.hint, highlight_cursor_line=False)
                else:
                    yield Input(" ".join(f.value.split()), f.hint, id=f"field-{i}", select_on_focus=False)
            yield Static(id="missing")
            with Horizontal():
                yield Button(Text(self.send.capitalize()), variant="primary", id="send")
                yield Button("Cancel", id="cancel")

    def on_mount(self) -> None:
        self.query("#field-0, #send").first().focus()

    @on(Input.Submitted)
    @on(Button.Pressed, "#send")
    def action_send(self) -> None:
        if not self.is_current:  # a second Enter, waiting behind the one that sent it
            return
        got = {f.name: self._typed(i, f) for i, f in enumerate(self.fields)}
        missing = [f.name for f in self.fields if f.needed and not got[f.name]]
        if missing:
            self.query_one("#missing", Static).update(Text(f"fill in: {', '.join(missing)}"))
            return
        self.dismiss(got)

    def _typed(self, i: int, field: Field) -> str:
        at = f"#field-{i}"
        return (self.query_one(at, TextArea).text if field.long else self.query_one(at, Input).value).strip()

    @on(Button.Pressed, "#cancel")
    def action_cancel(self) -> None:
        if self.is_current:
            self.dismiss(None)


class Rows(DataTable[Any]):
    """A panel's table."""

    @property
    def key(self) -> str | None:
        """The highlighted row's key. The message that says it moved can still be on its way."""
        rows = self.ordered_rows
        return rows[self.cursor_row].key.value if 0 <= self.cursor_row < len(rows) else None


def pane_for(title: str, tid: str) -> TabPane:
    """A list's tab: its table over the highlighted row in full. Its actions are keys in both, and come first in the
    footer, because a phone's footer shows only a few."""
    keys = [Binding(key, f"app.{name}", says) for key, name, says in LISTS[tid].keys]
    keys += [Binding("slash", "app.filter", "filter"), Binding("escape", "app.unfilter", "clear", show=False)]
    kind: type[TabPane] = type("ListPane", (TabPane,), {"BINDINGS": keys})
    table = Rows(id=f"{tid}-rows", cursor_type="row", cursor_foreground_priority="renderable")
    detail = VerticalScroll(Static(id=f"{tid}-detail"), classes="page")
    return kind(title, Static(classes="choices"), Vertical(table, detail), id=tid)


class SeerConsole(Picking[None]):
    TITLE = "seer"
    ENABLE_COMMAND_PALETTE = False
    CSS = f"""
    Screen {{ background: {CANVAS}; }}
    * {{ scrollbar-background: {CANVAS}; scrollbar-background-hover: {CANVAS}; scrollbar-corner-color: {CANVAS};
         scrollbar-color: {LINE}; }}
    Header {{ background: {PANEL}; color: {ACCENT}; }}
    Footer {{ background: {PANEL}; }}
    TabbedContent {{ height: 1fr; }}
    Tabs {{ background: {PANEL}; }}
    TabPane {{ padding: 0; }}
    DataTable {{ height: 1fr; background: {CANVAS}; border: round {LINE}; scrollbar-size: 1 1; }}
    DataTable:focus {{ border: round {ACCENT}; }}
    DataTable > .datatable--header {{ background: {PANEL}; color: {INK}; text-style: bold; }}
    DataTable > .datatable--cursor {{ background: {ACCENT_SOFT}; }}
    .page {{ height: 1fr; border: round {LINE}; padding: 0 1; scrollbar-size: 1 1; }}
    .page:focus {{ border: round {ACCENT}; }}
    #filter {{ display: none; height: 3; border: round {ACCENT}; background: {CANVAS}; }}
    #filter.open {{ display: block; }}
    #status {{ height: 1; padding: 0 1; background: {PANEL}; color: {DIM}; }}
    """
    BINDINGS = [
        Binding("a", "ask", "ask"),
        Binding("q", "quit", "quit"),
        Binding("question_mark", "help", "keys"),
        *(Binding(str(i), f"tab_at({i})", f"tab {i}", show=False) for i in range(1, 10)),
        Binding("left_square_bracket", "step(-1)", "tab before", show=False),
        Binding("right_square_bracket", "step(1)", "tab after", show=False),
        Binding("r", "refresh", "refresh"),
    ]

    def __init__(
        self,
        server: Server,
        *,
        person: str | None = None,
        tab: str = HOME,
        splash: bool = True,
        read_only: bool = False,
        refresh: float = 5.0,
    ) -> None:
        super().__init__()
        self.register_theme(THEME)
        self.theme = THEME.name
        self.server = server
        self.person = person
        self.first_tab = tab
        self.splash = splash
        self.read_only = read_only
        self.every = refresh
        self.where = self.switch_base = server.url
        self.info: Row = {}
        self.asking = 0  # questions that wait for their answer
        self.heading_for: str | None = None  # an answer that just came, to show once it is in the list
        self.rows: dict[str, list[Row]] = {t: [] for t in LISTS}
        self.filters: dict[str, str] = {}
        self.shown: dict[str, str] = {}  # the row each detail shows, by its key

    # -- layout --
    def compose(self) -> ComposeResult:
        yield Header(icon="")
        with TabbedContent(initial=self.first_tab, id="tabs"):
            with TabPane("1 Home", id=HOME):
                yield Static(classes="choices")
                with VerticalScroll(classes="page", id="home-page"):
                    yield Static(C.dim("asking Seer"), id="home-view")
            for i, (tid, spec) in enumerate(LISTS.items(), 2):
                yield pane_for(f"{i} {spec.label}", tid)
        yield Input(id="filter", placeholder="words to look for")
        yield Static(id="status")
        yield Footer(show_command_palette=False)

    def on_mount(self) -> None:
        self.say("connecting")
        self._focus()
        if self.splash:
            self.push_screen(Splash(), lambda _: self.refresh_bindings())
        if self.is_web:  # a page starts without the focus, and the footer would hide the row's keys until a tap
            self.call_after_refresh(setattr, self, "app_focus", True)
        self.poll()

    async def on_unmount(self) -> None:
        await self.server.close()

    @property
    def tab(self) -> str:
        return self._base("#tabs", TabbedContent).active or self.first_tab

    def _table(self, tid: str) -> Rows:
        return self._base(f"#{tid}-rows", Rows)

    def _base(self, selector: str, kind: type[W]) -> W:
        """A widget of the main screen, also while the splash, the keys or a question cover it."""
        return self.screen_stack[0].query_one(selector, kind)

    def say(self, what: str, style: str = "") -> None:
        line = Text.assemble(
            (self.where, f"bold {ACCENT}"), ("  ·  ", DIM), (what, style or DIM), no_wrap=True, overflow="ellipsis"
        )
        self._base("#status", Static).update(line)

    def on_resize(self) -> None:
        self.call_after_refresh(self._redraw)

    def project_changed(self) -> None:
        self.rows = {t: [] for t in LISTS}  # the other project's
        self._redraw()
        self.say("asking Seer")
        self.poll()

    def _redraw(self) -> None:
        self.draw_choices()
        if self.tab == HOME:
            self._draw_home()
        else:
            self._draw(self.tab)

    # -- reading --
    @work(exclusive=True, group="poll")
    async def poll(self) -> None:
        """Read the current tab now and then every few seconds."""
        while True:
            await self._read(self.tab)
            await asyncio.sleep(self.every)

    async def _read(self, tid: str) -> None:
        try:
            await self._read_projects()
            info, *lists = await asyncio.gather(self.server.get("/api/info"), *(self._list(t) for t in LISTS if tid in (HOME, t)))
            who = "".join(f" · {x}" for x in (self.person, "read only" if self.read_only else None) if x)
            self.where = self.sub_title = f"{info['site']}{who}"
            self.info = info
            if tid == HOME:
                self.rows.update(zip(LISTS, lists, strict=True))
                self._draw_home()
            else:
                [self.rows[tid]] = lists
                self._draw(tid)
            self._summary(tid)
        except Unreachable as e:
            self.say(str(e), BAD)
        except (KeyError, TypeError, AttributeError):
            self.say(f"{self.server.url} answers, but not as Seer does", BAD)

    async def _read_projects(self) -> None:
        """Which projects there are. An older Seer has none, and shows everything."""
        with contextlib.suppress(Unreachable):
            self.projects_read(await self.server.get("/api/projects"))

    async def _list(self, tid: str) -> list[Row]:
        return LISTS[tid].rows(await self.server.get(LISTS[tid].path, limit=LISTS[tid].limit, **self.of_project))

    # -- drawing --
    def _draw_home(self) -> None:
        if self.info:
            narrow = self.size.width < NARROW
            lists = [(t, LISTS[t].label, LISTS[t].narrow if narrow else LISTS[t].columns) for t in LISTS]
            view = C.home_view(self.size.width - 4, self.info, self.rows, lists)
            self._base("#home-view", Static).update(view)

    def _visible(self, tid: str) -> dict[str, Row]:
        want = self.filters.get(tid, "").lower().split()
        return {str(r["id"]): r for r in self.rows[tid] if all(w in C.compact(r).lower() for w in want)}

    def _draw(self, tid: str) -> None:
        """Fill the list's table, staying on the selected row, and show that row in full."""
        spec, rows = LISTS[tid], self._visible(tid)
        t = self._table(tid)
        columns = C.with_something(spec.narrow if self.size.width < NARROW else spec.columns, rows.values())
        keys = list(rows)
        held = t.key or self.shown.get(tid)
        came = tid == "answers" and self.heading_for in rows
        if came:
            held, self.heading_for = self.heading_for, None
        at = keys.index(held) if held in rows else min(t.cursor_row, len(keys) - 1) if held else 0
        top = t.scroll_y
        with self.batch_update(), t.prevent(DataTable.RowHighlighted):
            t.clear(columns=True)
            t.add_columns(*(C.label(c) for c in columns))
            for k, r in rows.items():
                t.add_row(*(C.cell(c, r.get(c)) for c in columns), key=k)
            if rows:
                t.move_cursor(row=at, animate=False, scroll=False)
                t.scroll_to(y=top if at and not came else 0, animate=False)
        self._detail(tid, keys[at] if rows else None)

    def _detail(self, tid: str, key: str | None) -> None:
        """Show a row in full."""
        spec, view = LISTS[tid], self._base(f"#{tid}-detail", Static)
        self.refresh_bindings()  # which keys show depends on there being a row
        if key is None:
            self.shown.pop(tid, None)
            view.update(C.dim("nothing matches the filter" if self.filters.get(tid) else spec.empty))
            return
        view.update(spec.detail(self._visible(tid)[key]))
        if self.shown.get(tid) != key:
            self.shown[tid] = key
            if isinstance(view.parent, VerticalScroll):
                view.parent.scroll_home(animate=False)

    @on(DataTable.RowHighlighted)
    def _moved(self, ev: DataTable.RowHighlighted) -> None:
        tid = (ev.data_table.id or "").removesuffix("-rows")
        key = self._table(tid).key  # where it is now, not where it was when this was sent
        if key and key != self.shown.get(tid) and key in self._visible(tid):
            self._detail(tid, key)

    def _summary(self, tid: str) -> None:
        wait = f"waiting for {C.many(self.asking, 'answer', 'answers')}  ·  " if self.asking else ""
        if tid == HOME:
            if not self.info:
                return self.say(wait + "asking Seer")
            n = len(C.attention(self.info))
            return self.say(wait + (f"{n} thing{'s' if n > 1 else ''} to look at" if n else "nothing needs you"))
        total, words = len(self.rows[tid]), self.filters.get(tid)
        what = f"{len(self._visible(tid)):,} of {total:,} match {words!r}" if words else f"{total:,}"
        self.say(f"{wait}{LISTS[tid].label.lower()}: {what}")

    # -- acting --
    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        if action in CHANGES and self.read_only:  # its keys neither show nor work
            return False
        if action in ON_A_ROW and self.tab in LISTS:
            return self._table(self.tab).key in self._visible(self.tab)
        return super().check_action(action, parameters)

    def _row(self, tid: str) -> Row | None:
        """The highlighted row of ``tid``, when that is the tab they are on."""
        return self._visible(tid).get(self._table(tid).key or "") if self.tab == tid else None

    def action_ask(self) -> None:
        fields = [Field("question", "what do you want to know?", True), Field("entities", "Lattice ids it is about, with commas")]

        def answered(got: dict[str, str] | None) -> None:
            if got is not None:
                self._ask_seer({"question": got["question"], "entities": _names(got["entities"])})

        self.push_screen(
            Ask("Ask Seer", "It answers from its lessons, and from the pieces it can read.", "ask", fields), answered
        )

    def action_follow_up(self) -> None:
        if (row := self._row("answers")) is None:
            return
        before = {"earlier_question": row["question"], "earlier_answer": row["text"]}
        same = {"entities": row["entities"], "case_id": row["case_id"]}

        def answered(got: dict[str, str] | None) -> None:
            if got is not None:
                self._ask_seer({"question": got["question"], "context": before} | same)

        ask = Ask("Follow up on this answer", str(row["question"]), "ask", [Field("question", "what else?", True)])
        self.push_screen(ask, answered)

    @work(group="ask")
    async def _ask_seer(self, body: Row) -> None:
        """Ask, and go to the answer when it comes, unless they are busy with something else by then."""
        about = self.of_project  # the one they were looking at when they asked
        self.asking += 1
        self._summary(self.tab)
        try:
            got = await self.server.send("POST", "/ask", body | {"asked_by": self.person or "console"} | about, timeout=ANSWER_S)
        except Refused as e:
            return self.notify(str(e), title="not asked", severity="error", timeout=12, markup=False)
        except Unreachable as e:
            text = f"{e}. If Seer was only slow, the answer still turns up under Answers."
            return self.notify(text, title="no answer", severity="warning", timeout=20, markup=False)
        finally:
            self.asking -= 1
            self._summary(self.tab)
        self.notify(str(body["question"]), title="answered", timeout=8, markup=False)
        if len(self.screen_stack) == 1 and self.tab in (HOME, "answers"):
            self.heading_for, self.filters["answers"] = str(got["id"]), ""
            self.action_tab("answers")
        self.poll()

    def action_keep(self) -> None:
        if row := self._row("answers"):
            said = {
                "title": row["question"],
                "body": row["text"],
                "entities": row["entities"],
                "origin": row["case_id"] or row["id"],
            }
            self._ask_lesson("Keep this answer as a lesson?", "Say what was learned, so that it helps next time.", said)

    def action_new_lesson(self) -> None:
        self._ask_lesson("A new lesson", "A cause, a fix, or what to check first. Seer finds it when it bears on a question.", {})

    def action_edit_lesson(self) -> None:
        if row := self._row("lessons"):
            self._ask_lesson("Edit this lesson", str(row["title"]), row, str(row["id"]))

    def _ask_lesson(self, question: str, about: str, row: Row, lesson_id: str | None = None) -> None:
        """Ask for a lesson's fields, starting from what ``row`` has, and send those that are new or changed."""
        was = {"title": str(row.get("title") or ""), "body": str(row.get("body") or ""), "tags": ", ".join(row.get("tags") or []),
               "entities": ", ".join(row.get("entities") or []), "origin": str(row.get("origin") or "")}  # fmt: skip
        fields = [
            Field("title", "in a few words", True, was["title"]),
            Field("body", "", True, was["body"], long=True),
            Field("tags", "with commas between them", value=was["tags"]),
            Field("entities", "Lattice ids it is about, with commas", value=was["entities"]),
            Field("origin", "where it comes from, such as a case's id", value=was["origin"]),
        ]

        def answered(got: dict[str, str] | None) -> None:
            if got is None:
                return
            new = {k: v for k, v in got.items() if v != was[k].strip() or not lesson_id}
            body = {k: _names(v) if k in ("tags", "entities") else v for k, v in new.items()}
            if lesson_id is None:
                self._send("POST", "/lessons", body | self.of_project, "lesson kept")
            elif body:
                self._send("PATCH", f"/lessons/{lesson_id}", body, "lesson changed")

        self.push_screen(Ask(question, about, "save", fields), answered)

    def action_forget(self) -> None:
        if (row := self._row("lessons")) is None:
            return

        def answered(got: dict[str, str] | None) -> None:
            if got is not None:
                self._send("DELETE", f"/lessons/{row['id']}", None, "lesson forgotten")

        self.push_screen(Ask("Forget this lesson? It can't be brought back.", str(row["title"]), "forget", []), answered)

    def action_accept(self) -> None:
        if (row := self._row("drafts")) is None:
            return
        fields = [Field("title", "in a few words", True, str(row["title"])),
                  Field("body", "", True, str(row["body"]), long=True),
                  Field("by", "your name", True, self.person or "")]  # fmt: skip

        def answered(got: dict[str, str] | None) -> None:
            if got is not None:
                self._send("POST", f"/drafts/lessons/{row['id']}/accept", dict(got), "it is a lesson now")

        self.push_screen(Ask("Accept this lesson?", "Change the words first if they aren't right.", "accept", fields), answered)

    def action_decline(self) -> None:
        if (row := self._row("drafts")) is None:
            return
        fields = [Field("why", "what is wrong with it"), Field("by", "your name", True, self.person or "")]

        def answered(got: dict[str, str] | None) -> None:
            if got is not None:
                self._send("POST", f"/drafts/lessons/{row['id']}/decline", dict(got), "declined, and never drafted again")

        self.push_screen(Ask("Decline this lesson?", str(row["title"]), "decline", fields), answered)

    def action_accept_change(self) -> None:
        if (row := self._row("changes")) is None:
            return
        was = {c["key"]: str(c["text"] or "remove") for c in row["changes"]}
        fields = [Field(f"{c['key']} {c['do']}", "left out", value=was[c["key"]], long=bool(c["text"])) for c in row["changes"]]
        fields.append(Field("by", "your name", True, self.person or ""))

        def answered(got: dict[str, str] | None) -> None:
            if got is None:
                return
            said = {c["key"]: got[f"{c['key']} {c['do']}"].strip() for c in row["changes"]}
            words = {c["key"]: said[c["key"]] for c in row["changes"] if c["text"] and said[c["key"]] not in ("", c["text"])}
            body = {"by": got["by"], "words": words, "without": [k for k, v in said.items() if not v]}
            self._send("POST", f"/drafts/knowledge/{row['id']}/accept", body, "it is known now")

        about = f"{row['name']}. Change the words if they aren't right, or empty a box to leave that change out."
        self.push_screen(Ask("Accept these changes?", about, "accept", fields), answered)

    def action_decline_change(self) -> None:
        if (row := self._row("changes")) is None:
            return
        fields = [Field("why", "what is wrong with it"), Field("by", "your name", True, self.person or "")]

        def answered(got: dict[str, str] | None) -> None:
            if got is not None:
                self._send("POST", f"/drafts/knowledge/{row['id']}/decline", dict(got), "declined: nothing is changed")

        self.push_screen(Ask("Decline these changes?", str(row["name"]), "decline", fields), answered)

    def action_confirm(self) -> None:
        if (row := self._row("known")) is None:
            return
        doubted = [n for n, s in enumerate(row["statements"], 1) if s["doubts"]]
        if not doubted:
            self.notify("nothing about it is in doubt", timeout=5)
            return
        fields = [Field("statement", "its number", True, str(doubted[0])), Field("by", "your name", True, self.person or "")]

        def answered(got: dict[str, str] | None) -> None:
            if got is None:
                return
            if got["statement"] not in map(str, doubted):
                self.notify(f"no statement {got['statement']} is in doubt", severity="error", timeout=12, markup=False)
                return
            its = row["statements"][int(got["statement"]) - 1]["id"]
            path = f"/knowledge/{quote(row['entity'], safe='')}/statements/{its}/confirm"
            self._send("POST", path, {"by": got["by"]}, "it holds, on your word")

        says = "\n".join(f"{n}  {row['statements'][n - 1]['text']}" for n in doubted)
        self.push_screen(Ask("Which statement still holds?", says, "it holds", fields), answered)

    @work(group="act")
    async def _send(self, method: str, path: str, body: Row | None, says: str) -> None:
        try:
            await self.server.send(method, path, body)
        except Refused as e:  # in Seer's own words
            self.notify(str(e), title="not done", severity="error", timeout=12, markup=False)
        except Unreachable as e:
            text = f"{e}. It may have been done all the same: look before you try again."
            self.notify(text, title="no answer", severity="warning", timeout=20, markup=False)
        else:
            self.notify(says, timeout=5)
        self.poll()

    # -- keys --
    def _focus(self) -> None:
        self._base("#home-page" if self.tab == HOME else f"#{self.tab}-rows", Widget).focus()

    def action_tab(self, name: str) -> None:
        self._base("#tabs", TabbedContent).active = name
        self._focus()

    def action_tab_at(self, i: int) -> None:
        if i <= len(TABS):
            self.action_tab(TABS[i - 1])

    def action_step(self, by: int) -> None:
        self.action_tab(TABS[(TABS.index(self.tab) + by) % len(TABS)])

    @on(TabbedContent.TabActivated)
    def _tab_changed(self) -> None:
        self._close_filter()
        self._focus()  # also after a tap on the tab, so that the row's keys work and show
        if self.is_web:
            self.open_url(f"#{self.tab}", new_tab=False)  # the page puts it in its address (static/terminal.html)
        self._redraw()
        self._summary(self.tab)
        self.poll()

    def action_refresh(self) -> None:
        self.say("refreshing")
        self.poll()

    def action_help(self) -> None:
        self.push_screen(Help(self.read_only))

    def action_filter(self) -> None:
        box = self._base("#filter", Input)
        box.value = self.filters.get(self.tab, "")
        box.add_class("open")
        box.focus()

    def _close_filter(self) -> None:
        box = self._base("#filter", Input)
        if box.has_class("open"):
            box.remove_class("open")
            self._focus()

    @on(Input.Submitted, "#filter")
    def _filtered(self, ev: Input.Submitted) -> None:
        self._apply(ev.value.strip())
        self._close_filter()

    def action_unfilter(self) -> None:
        self._apply("")

    def _apply(self, words: str) -> None:
        if self.tab in LISTS:
            self.filters[self.tab] = words
            self._draw(self.tab)
            self._summary(self.tab)

    def on_key(self, event: Any) -> None:
        if event.key == "escape" and self._base("#filter", Input).has_class("open"):
            event.stop()
            self._close_filter()


def _names(typed: str) -> list[str]:
    """What was typed with commas between, one by one."""
    return [x for part in typed.split(",") if (x := part.strip())]
