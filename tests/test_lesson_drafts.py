"""Lessons drafted from closed cases: what the model may claim, and that nothing counts before a person says so."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from relay import Envelope, Registry, Source

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database
from seer.learn import Learner
from seer.lesson_drafts import DecidedError, LessonDrafter, judged
from seer.models import Evidence
from seer.providers import CannotFill, EchoProvider, Filled
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config

NOW = datetime.now(UTC)


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


def case(n: int, **kw: Any) -> dict[str, Any]:
    return {"id": f"case_{n}", "title": f"The kitchen is cold ({n})", "state": "closed", "priority": "high", "site": "lake",
            "entities": ["ent_KITCHEN"], "opened": ago(60), "closed": ago(10), "outcome": "fixed", "triage": "accepted",
            "correlation": "evt_1", "data": {"record": "kitchen-cold"}, "alerts": [], "retrospective": None,
            "retrospective_owed_by": None,
            "decisions": [{"by": "jean", "decided": "Send the electrician", "why": "It tripped twice", "at": ago(30)}],
            "tasks": [{"title": "Check the kitchen", "assignee": "jean", "state": "done", "updated": ago(20),
                       "result": {"found": "The garage breaker had tripped", "alarm_code": "1234", "empty": ""}},
                      {"title": "Call someone", "assignee": None, "state": "cancelled", "updated": ago(20)}]} | kw  # fmt: skip


class Dispatch:
    def __init__(self) -> None:
        self.cases = [case(1)]
        self.retrospectives: list[dict[str, Any]] = []
        self.down = False

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "GET", "drafting changes nothing in another piece"
        path, q = req.url.path, req.url.params
        if self.down:
            return httpx.Response(500)
        if path == "/cases":
            rows = [c for c in self.cases if q.get("state") in (None, c["state"]) and q.get("entity") in (None, *c["entities"])]
            return httpx.Response(200, json=rows)
        if path.startswith("/cases/"):
            found = [c for c in self.cases if c["id"] == path.rsplit("/", 1)[1]]
            return httpx.Response(200, json=found[0]) if found else httpx.Response(404)
        return httpx.Response(200, json=self.retrospectives if path == "/retrospectives" else [])


def says(key: Callable[[str], str]) -> dict[str, Any]:
    """What a model answers. ``key`` finds the line that has some words."""
    return {"worth": True, "title": "Kitchen cold after a tripped breaker",
            "happened": {"text": "The heat went off.", "evidence": [key("garage breaker"), "e99"]},
            "why": {"text": "The breaker tripped.", "evidence": [key("garage breaker")]},
            "next_time": {"text": "Check the garage breaker first.", "evidence": [key("garage breaker")]}}  # fmt: skip


class Model(EchoProvider):
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.answers: Callable[[Callable[[str], str]], dict[str, Any]] = says
        self.fails: Exception | None = None

    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        self.asked.append(text)
        if self.fails:
            raise self.fails
        return Filled(self.answers(lambda w: next(x.split()[0] for x in text.splitlines() if w in x)), "test-model", {"n": 1})


@pytest.fixture
def dispatch() -> Dispatch:
    return Dispatch()


@pytest.fixture
def model() -> Model:
    return Model()


@pytest.fixture
def svc(dispatch: Dispatch, model: Model) -> SeerService:
    cfg = config(dispatch={"url": "http://dispatch"}, draft_lessons={"hourly": 3})
    links = Connections(cfg, httpx.MockTransport(dispatch))
    return SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), provider=model, links=links)


async def test_a_closed_case_brings_one_draft_that_nothing_uses(svc: SeerService, dispatch: Dispatch, model: Model) -> None:
    drafter = LessonDrafter(svc)
    [d] = await drafter.once()
    assert (d.state, d.case_id, d.tags, d.entities) == ("waiting", "case_1", ["kitchen-cold"], ["ent_KITCHEN"])
    [e] = d.evidence
    assert e.kind == "step" and e.ref == "case_1" and "The garage breaker had tripped" in e.text
    assert d.rests_on == {"happened": [e.key], "why": [e.key], "next_time": [e.key]}, "a line that isn't there is dropped"
    assert "1234" not in model.asked[0] and "person 1 decided: Send the electrician" in model.asked[0]
    assert "It ended after 50 minutes: fixed" in model.asked[0]
    assert await drafter.once() == [] and await LessonDrafter(svc).once() == [] and len(model.asked) == 1
    # it is in no list, search, case or answer
    dispatch.cases.append(case(2, state="open"))
    assert svc.knowledge.all() == [] and svc.knowledge.search("garage breaker") == [] and await svc.lessons_for("case_2") == []
    assert (await svc.ask("garage breaker", entities=["ent_KITCHEN"])).recalled == []


async def test_an_accepted_one_shows_on_the_next_case(svc: SeerService, dispatch: Dispatch) -> None:
    [d] = await LessonDrafter(svc).once()
    x = svc.lesson_drafts.accept(d.id, "adam")
    assert x.body.startswith("Check the garage breaker first.\n\nWhat happened: ") and x.origin == "case_1"
    assert svc.knowledge.get(x.id).evidence == d.evidence, "a lesson keeps what it rests on"
    got = svc.lesson_drafts.get(d.id)
    assert (got.state, got.decided_by, got.lesson_id) == ("accepted", "adam", x.id)
    dispatch.cases.append(case(2, state="open"))
    assert [y.id for y in await svc.lessons_for("case_2")] == [x.id]
    with pytest.raises(DecidedError, match="accepted by adam"):
        svc.lesson_drafts.decline(d.id, "jean")


async def test_a_person_can_change_the_words(svc: SeerService) -> None:
    [d] = await LessonDrafter(svc).once()
    x = svc.lesson_drafts.accept(d.id, "adam", title="Breakers", body="Look at both.", tags=[])
    assert (x.title, x.body, x.tags) == ("Breakers", "Look at both.", [])


async def test_a_declined_one_never_comes_back(svc: SeerService, dispatch: Dispatch, model: Model) -> None:
    [d] = await LessonDrafter(svc).once()
    assert svc.lesson_drafts.decline(d.id, "adam", "It was the thermostat").note == "It was the thermostat"
    assert await LessonDrafter(svc).once() == []
    with pytest.raises(DecidedError, match="adam already declined"):
        await svc.lesson_drafts.draft("case_1", asked_by="api")
    dispatch.cases.append(case(2, state="open"))
    assert await svc.lessons_for("case_2") == [] and len(model.asked) == 1


@pytest.mark.parametrize("who", ["agent:seer", " Agent: x", "service:conn", "", "  "])
async def test_only_a_person_decides(svc: SeerService, who: str) -> None:
    [d] = await LessonDrafter(svc).once()
    for does in (svc.lesson_drafts.accept, svc.lesson_drafts.decline):
        with pytest.raises(PermissionError):
            does(d.id, who)
    assert svc.lesson_drafts.get(d.id).state == "waiting" and svc.knowledge.all() == []


E = [Evidence(key=f"e{n}", kind=k, source="dispatch", text="x") for n, k in enumerate(("alarm", "step", "lesson"), 1)]


@pytest.mark.parametrize(
    "change",
    [
        {"worth": False},
        {"worth": "yes"},
        {"title": " "},
        {"next_time": {"text": "Look", "evidence": []}},
        {"next_time": {"text": "Look", "evidence": ["e1"]}},
        {"next_time": {"text": "Look", "evidence": ["e1", "e3"]}},
        {"next_time": {"text": "Look", "evidence": ["e9"]}},
        {"next_time": "Look"},
        {"happened": {"text": "", "evidence": ["e2"]}},
    ],
)
def test_what_rests_on_nothing_is_no_lesson(change: dict[str, Any]) -> None:
    good = says(lambda _: "e2")
    assert judged(good, E) and judged(good | change, E) is None


def test_a_cause_that_only_the_alarm_gives_is_left_out() -> None:
    got = judged(says(lambda _: "e2") | {"why": {"text": "Heat off", "evidence": ["e1"]}}, E)
    assert got and got["why"] == "" and "why" not in got["rests_on"]


async def test_nothing_to_learn_is_kept_and_not_asked_again(svc: SeerService, model: Model) -> None:
    model.answers = lambda key: says(key) | {"worth": False}
    [d] = await LessonDrafter(svc).once()
    assert d.state == "nothing" and d.note and svc.lesson_drafts.all() == [] and svc.info()["lesson_drafts"] == 0
    assert await LessonDrafter(svc).once() == [] and len(model.asked) == 1
    assert svc.outbox.unsent() == 0
    model.answers = says  # a person may ask for another look
    assert (await svc.lesson_drafts.draft("case_1", asked_by="adam")).state == "waiting"


@pytest.mark.parametrize(
    "change",
    [
        {"state": "open"},
        {"state": "cancelled"},
        {"closed": ago(3000)},
        {"priority": "low"},
        {"retrospective_owed_by": "jean"},
        {"retrospective": {"lesson": "Check it"}},
    ],
)
async def test_which_cases_are_left_alone(svc: SeerService, dispatch: Dispatch, model: Model, change: dict[str, Any]) -> None:
    dispatch.cases = [case(1, **change)]
    drafter = LessonDrafter(svc)
    assert await drafter.once() == [] and await drafter.once() == [] and model.asked == []


async def test_what_a_person_wrote_takes_the_place_of_a_draft(svc: SeerService, dispatch: Dispatch) -> None:
    [d] = await LessonDrafter(svc).once()
    dispatch.retrospectives = [{"id": "ret_1", "case_id": "case_1", "title": "Cold", "lesson": "Check it", "by": "jean"}]
    [lesson] = await Learner(svc).once()
    assert svc.lesson_drafts.get(d.id).state == "nothing" and [x.id for x in svc.knowledge.all()] == [lesson]
    with pytest.raises(DecidedError, match="wrote down"):
        await svc.lesson_drafts.draft("case_1", asked_by="api")


async def test_a_flood_of_cases_is_no_flood_of_questions(svc: SeerService, dispatch: Dispatch, model: Model) -> None:
    dispatch.cases = [case(n, closed=ago(n)) for n in range(1, 6)]
    drafter = LessonDrafter(svc)
    assert [d.case_id for d in await drafter.once()] == ["case_5", "case_4", "case_3"]
    assert await drafter.once() == [] and len(model.asked) == 3


async def test_a_model_that_gives_nothing_is_asked_twice(svc: SeerService, dispatch: Dispatch, model: Model) -> None:
    model.fails = CannotFill("no key")
    drafter = LessonDrafter(svc)
    for _ in range(4):
        assert await drafter.once() == []
    assert len(model.asked) == 2 and svc.lesson_drafts.all(None) == []


async def test_without_a_model_it_doesnt_run(dispatch: Dispatch, caplog: pytest.LogCaptureFixture) -> None:
    cfg = config(dispatch={"url": "http://dispatch"}, draft_lessons={})
    svc = SeerService(cfg, Database("memory"), MemoryBus(), links=Connections(cfg, httpx.MockTransport(dispatch)))
    await LessonDrafter(svc).run()
    assert "no model that can draft" in caplog.text


def test_it_needs_dispatch() -> None:
    with pytest.raises(ValidationError, match="draft_lessons needs dispatch.url"):
        config(draft_lessons={})


def test_the_routes(svc: SeerService, dispatch: Dispatch, model: Model) -> None:
    dispatch.cases += [case(2, state="open"), case(3)]
    with TestClient(create_app(svc.cfg, svc, start=False)) as http:

        def post(path: str, code: int, **body: Any) -> Any:
            r = http.post(path, json=body)
            assert r.status_code == code, r.text
            return r.json()

        d = post("/drafts/lessons", 201, case_id="case_1")
        post("/drafts/lessons", 404, case_id="case_x")
        post("/drafts/lessons", 409, case_id="case_2")
        assert [x["id"] for x in http.get("/drafts/lessons").json()] == [d["id"]]
        assert http.get("/api/projects").json()[0]["open"] == 1 and http.get("/api/info").json()["lesson_drafts"] == 1
        assert http.get(f"/drafts/lessons/{d['id']}").json()["body"] == d["body"]
        post(f"/drafts/lessons/{d['id']}/accept", 403, by="agent:seer")
        post(f"/drafts/lessons/{d['id']}/accept", 422)
        x = post(f"/drafts/lessons/{d['id']}/accept", 200, by="adam")
        assert http.get(f"/lessons/{x['id']}").json()["evidence"][0]["source"] == "dispatch"
        post(f"/drafts/lessons/{d['id']}/decline", 409, by="adam")
        post("/drafts/lessons/lsd_x/decline", 404, by="adam")
        assert http.get("/drafts/lessons").json() == []
        assert [x["state"] for x in http.get("/drafts/lessons?state=any&case_id=case_1").json()] == ["accepted"]
        model.fails = CannotFill("no key")
        post("/drafts/lessons", 503, case_id="case_3")
        dispatch.down = True
        post("/drafts/lessons", 502, case_id="case_3")


async def test_what_it_publishes_fits_the_schemas(svc: SeerService, dispatch: Dispatch) -> None:
    dispatch.cases.append(case(2))
    one, two = await LessonDrafter(svc).once()
    svc.lesson_drafts.accept(one.id, "adam")
    svc.lesson_drafts.decline(two.id, "adam")
    await svc.outbox.flush()
    assert isinstance(svc.bus, MemoryBus)
    kinds = Registry.from_paths(["examples/kinds"])
    assert [str(e.kind) for e in svc.bus.published] == ["agents.lesson.drafted", "agents.lesson.drafted", "agents.lesson.added",
                                                        "agents.lesson.declined"]  # fmt: skip
    assert svc.bus.published[0].correlation == "evt_1"
    for e in svc.bus.published:
        kinds.check(Envelope(source=Source(service="seer", site="lake"), kind=e.kind, data=e.data))


def test_a_store_from_before_keeps_its_lessons(tmp_path: Any) -> None:
    db = Database(f"sqlite:///{tmp_path}/seer.db")
    db.script("CREATE TABLE seer_lessons (id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, tags TEXT NOT NULL, "
              "entities TEXT NOT NULL, origin TEXT, created TEXT NOT NULL, updated TEXT NOT NULL)")  # fmt: skip
    db.execute("INSERT INTO seer_lessons VALUES ('lsn_1', 'a', 'b', '[]', '[]', NULL, ?, ?)", (ago(1), ago(1)))
    assert SeerService(config(), db, MemoryBus()).knowledge.get("lsn_1").evidence == []
