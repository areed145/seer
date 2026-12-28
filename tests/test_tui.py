"""The terminal console, on a real Seer in memory with the offline provider."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from rich.console import Console
from textual.pilot import Pilot
from textual.widgets import DataTable, Input, Static, TextArea

from seer import cli
from seer import console as C
from seer.app import create_app
from seer.config import load_config
from seer.console import Server
from seer.db import now
from seer.models import Change, Evidence, KnowledgeDraft, LessonDraft
from seer.providers import Reply
from seer.service import SeerService
from seer.tui import LISTS, TABS, Ask, Help, SeerConsole

from .conftest import config

Make = Callable[..., SeerConsole]


@pytest.fixture
async def asked(svc: SeerService) -> SeerService:
    await svc.ask("Why does boiler pressure drop in the morning?", entities=["ent_BOILER"], case_id="case_7", asked_by="kate")
    return svc


@pytest.fixture
def make(asked: SeerService) -> Make:
    def make(person: str | None = "adam", **kw: Any) -> SeerConsole:
        app = create_app(asked.cfg, asked, start=False)
        return SeerConsole(Server("http://seer", None, httpx.ASGITransport(app=app)), person=person, splash=False, **kw)

    return make


def drafted(svc: SeerService) -> None:
    step = Evidence(key="e1", kind="step", source="dispatch", ref="case_9", text="jean reset it")
    svc.lesson_drafts._keep(
        LessonDraft(id="lsd_1", case_id="case_9", state="waiting", title="Kitchen cold after a tripped breaker",
                    happened="It tripped", next_time="Check the garage breaker first",
                    rests_on={"next_time": ["e1"]}, evidence=[step], model="test",
                    asked_by="agent:seer", at=now()))  # fmt: skip


def learned(svc: SeerService) -> None:
    """A page about the boiler with one statement, in doubt, and a draft of two changes to it."""
    pages, step = svc.pages, Evidence(key="e1", kind="lesson", source="seer", ref="les_gone", text="It trips in the cold")
    made: dict[str, Any] = {"entity": "ent_BOILER", "name": "Boiler", "state": "waiting", "base": 0, "evidence": [step],
                            "model": "t", "asked_by": "agent:seer", "at": now()}  # fmt: skip
    first = Change(key="c1", do="add", text="It trips in the cold.", evidence=["e1"])
    pages._keep_draft(KnowledgeDraft(id="knd_1", changes=[first], **made), "")
    [s] = pages.accept("knd_1", "kate").statements
    more = [Change(key="c1", do="add", text="Its valve sticks.", evidence=["e1"], why="It did"),
            Change(key="c2", do="remove", statement=s.id, was=s.text, evidence=[])]  # fmt: skip
    pages._keep_draft(KnowledgeDraft(id="knd_2", changes=more, **made), "")


def shown(app: SeerConsole, selector: str) -> str:
    """The text a Static holds, as drawn 100 columns wide."""
    con = Console(width=100)
    with con.capture() as got:
        con.print(app.screen_stack[0].query_one(selector, Static).content)
    return got.get()


async def settle(app: SeerConsole, p: Pilot[Any]) -> None:
    """Let what a key or the start set off finish, on a slow machine too."""
    await p.pause(0.2)
    for _ in range(200):
        if app.info and not any(w.group in ("act", "ask") and not w.is_finished for w in app.workers):
            break
        await p.pause(0.05)
    await p.pause(0.2)


@pytest.mark.parametrize("size", [(120, 60), (48, 40)])
async def test_home_shows_the_newest_and_what_this_seer_is(make: Make, size: tuple[int, int]) -> None:
    app = make()
    async with app.run_test(size=size) as p:
        await settle(app, p)
        home = shown(app, "#home-view")
        for words in ("nothing", "Why does boiler", "Valve packing leaks", "with no model", "its lessons only"):
            assert words in home, words


@pytest.mark.parametrize("size", [(140, 45), (48, 34)])
async def test_every_tab_draws_its_rows_and_the_first_in_full(make: Make, asked: SeerService, size: tuple[int, int]) -> None:
    drafted(asked)
    learned(asked)
    app = make()
    async with app.run_test(size=size) as p:
        for i, tab in enumerate(LISTS, 2):
            await p.press(str(i))
            await settle(app, p)
            table = app.query_one(f"#{tab}-rows", DataTable)
            assert app.tab == tab and table.row_count == len(app.rows[tab]) > 0, tab
            columns = LISTS[tab].narrow if size[0] < 70 else LISTS[tab].columns
            assert [str(c.label) for c in table.ordered_columns] == [C.label(c) for c in C.with_something(columns, app.rows[tab])]
        await p.press("2")
        await settle(app, p)
        full = shown(app, "#answers-detail")
        for words in ("Boiler pressure drops at 6 am", "cited", "kate", "ent_BOILER", "case_7", "echo"):
            assert words in full, words


async def test_a_question_is_asked_and_its_answer_shown(make: Make, asked: SeerService) -> None:
    app = make()
    async with app.run_test(size=(48, 34)) as p:
        await settle(app, p)
        await p.press("a", "enter")
        assert isinstance(app.screen, Ask) and "question" in str(app.screen.query_one("#missing", Static).render())
        await p.press(*"freezer warm?", "tab", *"ent_FREEZER, ent_2", "enter")
        await settle(app, p)
        new = asked.answers()[0]
        assert (new.question, new.asked_by, new.entities) == ("freezer warm?", "adam", ["ent_FREEZER", "ent_2"])
        assert app.tab == "answers" and app.shown["answers"] == new.id
        assert "Freezer warms after defrost" in shown(app, "#answers-detail")


async def test_a_follow_up_carries_the_answer_it_follows(make: Make, asked: SeerService,
                                                         monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    seen: list[dict[str, Any]] = []

    async def answer(question: str, lessons: Any, context: dict[str, Any], *, tools: Any = None) -> Reply:
        seen.append(context)
        return Reply("Check the valve.", "fake")

    monkeypatch.setattr(asked.provider, "answer", answer)
    before = asked.answers()[0]
    app = make(tab="answers")
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        await p.press("f", *"and then?", "enter")
        await settle(app, p)
    new = asked.answers()[0]
    assert (new.question, new.entities, new.case_id) == ("and then?", before.entities, "case_7")
    assert seen[0]["earlier_question"] == before.question and seen[0]["earlier_answer"] == before.text


async def test_a_slow_answer_doesnt_pull_them_away_from_something_else(make: Make, asked: SeerService,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:  # fmt: skip
    go = asyncio.Event()

    async def answer(*a: Any, **kw: Any) -> Reply:
        await go.wait()
        return Reply("Late, but here.", "fake")

    monkeypatch.setattr(asked.provider, "answer", answer)
    app = make(tab="answers")
    async with app.run_test(size=(120, 40), notifications=True) as p:
        await settle(app, p)
        await p.press("a", *"slow?", "enter")
        await p.pause(0.2)
        assert "waiting for 1 answer" in shown(app, "#status")
        await p.press("3", "n", *"Half a tit")
        go.set()
        await settle(app, p)
        assert app.tab == "lessons" and isinstance(app.screen, Ask) and app.asking == 0
        assert app.screen.query_one("#field-0", Input).value == "Half a tit"
        assert list(app._notifications)[-1].title == "answered"


async def test_an_answer_is_kept_as_a_lesson(make: Make, asked: SeerService) -> None:
    app = make(tab="answers")
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        await p.press("l")
        app.screen.query_one("#field-1", TextArea).text = "The make-up valve.\n\nCheck it first."
        await p.press("ctrl+s")
        await settle(app, p)
    new = asked.knowledge.all()[0]
    assert new.title.startswith("Why does boiler") and new.body == "The make-up valve.\n\nCheck it first."
    assert (new.entities, new.origin) == (["ent_BOILER"], "case_7")


async def test_a_lesson_is_added_edited_and_forgotten(make: Make, asked: SeerService) -> None:
    app = make(tab="lessons")
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        await p.press("n", *"Sump pump", "tab", *"Clean it", "enter", *"first", "tab", *"pump, float", "enter")
        await settle(app, p)
        new = asked.knowledge.all()[0]
        assert (new.title, new.body, new.tags) == ("Sump pump", "Clean it\nfirst", ["pump", "float"])
        app.query_one("#lessons-rows", DataTable).move_cursor(row=0)
        await p.press("e")
        assert app.screen.query_one("#field-1", TextArea).text == "Clean it\nfirst"
        app.screen.query_one("#field-2", Input).value = ""
        await p.press(*" sticks", "enter")
        await settle(app, p)
        now = asked.knowledge.get(new.id)
        assert (now.title, now.body, now.tags) == ("Sump pump sticks", "Clean it\nfirst", [])
        await p.press("x", "escape")
        assert asked.knowledge.get(new.id)
        await p.press("x", "enter")
        await settle(app, p)
        assert new.id not in [x.id for x in asked.knowledge.all()] and len(asked.knowledge.all()) == 3


async def test_a_read_only_console_asks_and_changes_nothing(make: Make, asked: SeerService) -> None:
    app = make(read_only=True)
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        assert "read only" in shown(app, "#status")
        for tab in "123":
            await p.press(tab, *"aflnex")
            assert len(app.screen_stack) == 1, tab
        assert not {"ask", "edit", "forget"} & {b.binding.description for b in app.screen.active_bindings.values() if b.enabled}
        await p.press("question_mark")
        assert "ask Seer" not in str(app.screen.query_one(Static).render())


async def test_a_line_on_home_opens_the_tab_that_has_it(make: Make, asked: SeerService) -> None:
    for lesson in asked.knowledge.all():
        asked.delete_lesson(lesson.id)
    app = make()
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        lines = ["".join(s.text for s in strip) for strip in app.screen._compositor.render_strips()]
        row = next(i for i, line in enumerate(lines) if "no lessons yet: answers" in line)
        assert row < 6  # the news is at the top, with no banner over it
        await p.click(offset=(lines[row].index("lessons yet"), row))
        await settle(app, p)
        assert app.tab == "lessons"
        keys = {b.binding.description for b in app.screen.active_bindings.values()}
        assert "new" in keys and not {"edit", "forget"} & keys  # there is no lesson to change


async def test_text_is_shown_as_it_was_written(make: Make, asked: SeerService) -> None:
    """Not as markup, not as a command to the terminal, and with nothing left out."""
    asked.add_lesson("[/x] odd [red]", "Use <site> not <b>this</b>, see [here](http://a.example/b)\x1b[2J\n\n<div>\nkept\n</div>")
    app = make(tab="lessons")
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        full = shown(app, "#lessons-detail")
        for words in ("[/x] odd [red]", "<site>", "<b>this</b>", "http://a.example/b", "<div>", "kept"):
            assert words in full, words
        assert "\x1b[2J" not in full


async def test_the_row_stays_when_rows_come_in_and_the_screen_turns(make: Make, asked: SeerService) -> None:
    app = make(tab="lessons")
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        await p.press("question_mark")
        assert isinstance(app.screen, Help)
        await p.press("x", "down")
        held = app.shown["lessons"]
        asked.add_lesson("New", "Newest")
        await p.press("r")
        await p.resize_terminal(48, 34)
        await settle(app, p)
        assert app.shown["lessons"] == held == app.rows["lessons"][2]["id"]
        await p.press("slash", *"defrost", "enter")
        assert app.query_one("#lessons-rows", DataTable).row_count == 1
        await p.press("escape")
        assert app.query_one("#lessons-rows", DataTable).row_count == 4


@pytest.mark.parametrize("answer", [
    httpx.ConnectError("refused"), httpx.Response(401), httpx.Response(302, headers={"location": "https://x"}),
    httpx.Response(200, text="<html>"), httpx.Response(200, json={}),
])  # fmt: skip
async def test_a_seer_that_is_not_there_is_said_not_a_crash(answer: Any) -> None:
    def reply(r: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        return answer  # type: ignore[no-any-return]

    app = SeerConsole(Server("http://seer", transport=httpx.MockTransport(reply)), splash=False)
    async with app.run_test(size=(120, 40), notifications=True) as p:
        await p.pause(0.3)
        status = shown(app, "#status")
        assert any(w in status for w in ("no answer from", "SEER_TOKEN", "open that", "isn't", "not as Seer does")), status
        if isinstance(answer, Exception):
            await p.press("a", *"why?", "enter")
            await p.pause(0.3)
            assert list(app._notifications)[-1].title == "no answer" and app.asking == 0


def test_seer_with_no_command_opens_the_console(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[SeerConsole] = []
    monkeypatch.setattr(SeerConsole, "run", lambda self: seen.append(self))
    monkeypatch.setenv("SEER_URL", "http://lake:8104")
    monkeypatch.setenv("SEER_TOKEN", "t")
    with pytest.raises(SystemExit) as ended:
        cli.main(["--tab", "lessons", "--person", "adam", "--no-splash"])
    assert ended.value.code == 0
    app = seen[0]
    assert (app.server.url, app.person, app.first_tab) == ("http://lake:8104", "adam", "lessons")
    assert app.server.http.headers["authorization"] == "Bearer t"
    with pytest.raises(SystemExit, match="no tab 'x'"):
        cli.main(["--tab", "x"])
    assert TABS[0] == "home"


def test_the_terminal_console_can_be_off_open_or_signed_in(monkeypatch: pytest.MonkeyPatch) -> None:
    mounted: list[dict[str, Any]] = []
    monkeypatch.setattr("seer.terminal.mount", lambda app, **kw: mounted.append(kw))

    def served(**http: Any) -> bool:
        with TestClient(create_app(config(http=http, store="memory"), start=False)) as c:
            return c.get("/", follow_redirects=False).headers.get("location") != "web"

    assert served(token="t", console_person="adam") and mounted[-1]["sign_in"]
    assert mounted[-1]["command"][-2:] == ["--person", "adam"] and mounted[-1]["env"] == {"SEER_TOKEN": "t"}
    assert "t" not in mounted[-1]["command"]
    assert served(token="t", console_sign_in=False) and mounted[-1]["command"][-1] == "--read-only"
    assert served() and mounted[-1]["command"][-1] == "--read-only"  # with no token nobody has said who they are either
    assert served(console_act=True) and "--read-only" not in mounted[-1]["command"]
    assert not served(console=False)
    monkeypatch.setenv("SEER_CONSOLE_SIGN_IN", "")
    assert load_config().http.console_sign_in


async def test_a_key_goes_to_another_piece(make: Make, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPS_OS_LINKS", "conn=:8110,seer=:1")
    opened: list[str] = []
    monkeypatch.setattr(SeerConsole, "open_url", lambda self, url, new_tab=True: opened.append(url))
    app = make()
    async with app.run_test(size=(48, 34)) as p:
        await settle(app, p)
        await p.press("0", "2", "1")  # 2 is this one
        await p.pause()
        assert [url.rpartition(":")[2] for url in opened] == ["8110"]


async def test_home_says_nothing_before_it_was_read(make: Make) -> None:
    app = make()
    async with app.run_test(size=(120, 40)) as p:
        await settle(app, p)
        app.info = {}
        app._summary("home")
        assert "asking Seer" in shown(app, "#status")


async def test_a_person_accepts_or_declines_a_draft(make: Make, asked: SeerService) -> None:
    drafted(asked)
    app = make()
    async with app.run_test(size=(120, 60)) as p:
        await settle(app, p)
        assert "1 draft of a lesson waits for you" in shown(app, "#home-view")
        await p.press("4")
        await settle(app, p)
        assert "jean reset it" in shown(app, "#drafts-detail")
        await p.press("y")
        await p.pause()
        assert isinstance(app.screen, Ask)
        await p.press("ctrl+s")
        await settle(app, p)
    assert asked.lesson_drafts.get("lsd_1").decided_by == "adam"
    assert [x.origin for x in asked.knowledge.all()][0] == "case_9"


async def test_a_person_changes_what_is_known(make: Make, asked: SeerService) -> None:
    learned(asked)
    app = make()
    async with app.run_test(size=(120, 70)) as p:
        await settle(app, p)
        home = shown(app, "#home-view")
        assert "1 change to what is known waits for you" in home and "what is known about 1 thing is in doubt" in home
        await p.press("5")
        await settle(app, p)
        assert "the lesson it rests on was removed" in shown(app, "#known-detail")
        await p.press("h")
        await p.pause()
        await p.press("ctrl+s")
        await settle(app, p)
        assert not asked.pages.get("ent_BOILER").statements[0].doubts
        await p.press("6")
        await settle(app, p)
        assert "now: " in shown(app, "#changes-detail")
        await p.press("y")
        await p.pause()
        app.screen.query_one("#field-1", Input).value = ""  # leaves the second change out
        await p.press("ctrl+s")
        await settle(app, p)
    assert [s.text for s in asked.pages.get("ent_BOILER").statements] == ["It trips in the cold.", "Its valve sticks."]
