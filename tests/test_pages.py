"""What is known about a thing: what a draft may claim, that a person decides, and what happens when evidence changes."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from relay import Envelope, Registry, Source

from seer.app import create_app
from seer.bus import MemoryBus
from seer.db import Database, now
from seer.investigate import look
from seer.lesson_drafts import DecidedError
from seer.models import Evidence, KnowledgePage, Statement
from seer.pages import PageKeeper, judged
from seer.providers import CannotFill, EchoProvider, Filled
from seer.recall import Connections
from seer.service import SeerService

from .conftest import config

PUMP = "ent_PUMP"
Find = Callable[[str], str]


def fact(text: str, version: int = 1, kind: str = "row", id: str = "fct_1") -> dict[str, Any]:
    return {"id": id, "document_id": "doc_1", "kind": kind, "text": text, "cite": f"Pump list, version {version}, row 3"}


class Site:
    """Dispatch and Dossier."""

    def __init__(self) -> None:
        self.facts = [fact("P-101: flush the seal each spring"), fact("P-101", kind="tag", id="fct_2")]
        self.total: int | None = None
        self.down: set[str] = set()
        self.cases = [
            {"id": "case_1", "title": "Pump is loud", "state": "closed", "outcome": "fixed", "triage": "accepted",
             "entities": [PUMP], "opened": "2026-12-01T08:00:00Z", "priority": "high", "site": "lake", "data": {}},
            {"id": "case_2", "title": "Pump is off", "state": "open", "entities": [PUMP], "opened": "2026-12-20T08:00:00Z",
             "priority": "high", "site": "lake", "data": {}}]  # fmt: skip

    def __call__(self, req: httpx.Request) -> httpx.Response:
        assert req.method == "GET", "drafting changes nothing in another piece"
        if req.url.host in self.down:
            return httpx.Response(500)
        if req.url.path == "/api/facts":
            its = self.facts if req.url.params["entity"] == PUMP else []
            return httpx.Response(200, json={"items": its, "total": self.total or len(its)})
        if req.url.path == "/cases":
            return httpx.Response(200, json=self.cases if req.url.params.get("entity") == PUMP else [])
        if req.url.path.startswith("/cases/"):
            return httpx.Response(200, json=next(c for c in self.cases if req.url.path.endswith(str(c["id"]))))
        return httpx.Response(200, json=[])


def two(key: Find) -> list[dict[str, Any]]:
    return [new("Its seal needs a flush each spring.", key("flush the seal")), loud(key)]


def new(text: str, *evidence: str) -> dict[str, Any]:
    return {"do": "add", "statement": "", "text": text, "evidence": list(evidence), "why": "w"}


def loud(key: Find) -> dict[str, Any]:
    return new("It got loud once.", key("Loud pump"), key("A case: Pump is loud"))


class Model(EchoProvider):
    def __init__(self) -> None:
        self.asked: list[str] = []
        self.answers: Callable[[Find], list[dict[str, Any]]] = two
        self.fails = False

    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        self.asked.append(text)
        if self.fails:
            raise CannotFill("no key")
        lines = text.splitlines()
        return Filled({"changes": self.answers(lambda w: next(x.split()[0].rstrip(":") for x in lines if w in x))}, "test-model")


@pytest.fixture
def site() -> Site:
    return Site()


@pytest.fixture
def model() -> Model:
    return Model()


@pytest.fixture
def svc(site: Site, model: Model) -> SeerService:
    cfg = config(dispatch={"url": "http://dispatch"}, dossier={"url": "http://dossier"}, draft_knowledge={"hourly": 3})
    links = Connections(cfg, httpx.MockTransport(site))
    s = SeerService(cfg, Database("memory"), MemoryBus("seer", "lake"), provider=model, links=links)
    s.add_lesson("Loud pump", "Tighten the coupling.", entities=[PUMP], origin="case_1")
    return s


async def test_a_page_comes_from_a_lesson_a_case_and_a_document(svc: SeerService, model: Model) -> None:
    [d] = await PageKeeper(svc).once()
    assert (d.state, d.base, [c.key for c in d.changes]) == ("waiting", 0, ["c1", "c2"])
    assert [(e.kind, e.source) for e in d.evidence] == [("lesson", "seer"), ("document", "dossier"), ("past case", "dispatch")]
    assert "Pump is off" not in model.asked[0], "a case that is open has shown nothing yet"
    assert "P-101\n" not in model.asked[0], "a tag on a drawing says nothing"
    assert svc.pages.find(PUMP) is None and svc.pages.known([PUMP]) == []
    assert (await svc.ask("Why is it loud?", entities=[PUMP])).known == []
    assert await PageKeeper(svc).once() == [] and len(model.asked) == 1, "nothing is new"


async def test_once_accepted_the_next_answer_cites_it(svc: SeerService) -> None:
    [d] = await PageKeeper(svc).once()
    page = svc.pages.accept(d.id, "adam", words={"c1": "Flush its seal each spring."}, without=["c2"])
    [s] = page.statements
    assert (page.version, page.by, s.text) == (1, "adam", "Flush its seal each spring.")
    assert [(e.key, e.kind) for e in s.evidence] == [("1", "document")]
    ans = await svc.ask("What does it need?", entities=[PUMP])
    assert s.id in ans.text and ans.known == [{"id": s.id, "entity": PUMP, "text": s.text, "doubt": "", "cited": True}]
    assert (await svc.ask("What does it need?", entities=["ent_OTHER"])).known == []
    inv, _ = await look(svc, await svc.case("case_2"))
    assert [e.ref for e in inv.evidence if e.kind == "known"] == [s.id]


async def accepted(svc: SeerService) -> KnowledgePage:
    [d] = await PageKeeper(svc).once()
    return svc.pages.accept(d.id, "adam")


async def test_a_changed_lesson_puts_its_statement_in_doubt(svc: SeerService) -> None:
    await accepted(svc)
    [x] = svc.knowledge.all()
    svc.update_lesson(x.id, body="Replace the coupling.")
    seal, loud = svc.pages.get(PUMP).statements
    assert not seal.doubts and loud.doubts == {"1": "the lesson it rests on was changed"}
    [_, known] = (await svc.ask("Why is it loud?", entities=[PUMP])).known
    assert known["doubt"] == "the lesson it rests on was changed"
    svc.update_lesson(x.id, body="Tighten the coupling.")
    assert not svc.pages.get(PUMP).statements[1].doubts, "it says the same again"
    svc.delete_lesson(x.id)
    assert "removed" in svc.pages.get(PUMP).statements[1].doubts["1"]


async def test_a_document_that_says_something_else(svc: SeerService, site: Site, model: Model) -> None:
    page = await accepted(svc)
    model.answers = lambda _: []
    keeper = PageKeeper(svc)
    site.facts = [fact("P-101: flush the seal each spring", 2, id="fct_9")]
    assert await keeper.once() == [] and not svc.pages.get(PUMP).statements[0].doubts, "a new version that says the same"
    site.facts = [fact("P-101: flush the seal each month", 3, id="fct_10")]
    site.down = {"dossier"}
    with pytest.raises(httpx.HTTPError):
        await keeper.once()
    assert not svc.pages.get(PUMP).statements[0].doubts, "one that can't be read has said nothing"
    site.down = set()
    model.answers = lambda key: [{"do": "change", "statement": page.statements[0].id, "text": "Flush it each month.", "why": "",
                                  "evidence": [key("each month")]}]  # fmt: skip
    [d] = await keeper.once()
    assert "for another look: the document doesn't say this any more" in model.asked[-1]
    assert svc.pages.get(PUMP).statements[0].doubts == {"1": "the document doesn't say this any more"}
    page = svc.pages.accept(d.id, "adam")
    assert page.version == 2 and page.statements[0].text == "Flush it each month." and not page.statements[0].doubts
    assert [p.version for p in svc.pages.versions(PUMP)] == [2, 1]
    assert svc.pages.versions(PUMP)[1].statements[0].text == "Its seal needs a flush each spring."


async def test_a_person_can_say_that_it_still_holds(svc: SeerService) -> None:
    await accepted(svc)
    svc.delete_lesson(svc.knowledge.all()[0].id)
    s = svc.pages.get(PUMP).statements[1]
    with pytest.raises(PermissionError):
        svc.pages.confirm(PUMP, s.id, "agent:seer")
    s = svc.pages.confirm(PUMP, s.id, "adam").statements[1]
    assert not s.doubts and [e.kind for e in s.evidence] == ["past case", "person"]
    page = svc.pages.check(PUMP, [fact("P-101: flush the seal each spring")])
    assert page and not page.statements[1].doubts


async def test_a_declined_draft_waits_for_something_new(svc: SeerService, model: Model) -> None:
    [d] = await PageKeeper(svc).once()
    svc.pages.decline(d.id, "adam", "Everybody knows that")
    assert await PageKeeper(svc).once() == [] and svc.pages.find(PUMP) is None
    svc.add_lesson("Pump trips", "Reset it once.", entities=[PUMP])
    assert len(await PageKeeper(svc).once()) == 1
    assert "It got loud once." in model.asked[-1] and "because: Everybody knows that" in model.asked[-1]


@pytest.mark.parametrize("who", ["agent:seer", "service:conn", " "])
async def test_only_a_person_decides(svc: SeerService, who: str) -> None:
    [d] = await PageKeeper(svc).once()
    for does in (svc.pages.accept, svc.pages.decline):
        with pytest.raises(PermissionError):
            does(d.id, who)
    assert svc.pages.draft_of(d.id).state == "waiting" and svc.pages.find(PUMP) is None


async def test_what_cant_be_accepted_changes_nothing(svc: SeerService, model: Model) -> None:
    page = await accepted(svc)
    svc.add_lesson("Pump trips", "Reset it once.", entities=[PUMP])
    model.answers = lambda key: [new("", key("Pump trips")) | {"do": "remove", "statement": page.statements[0].id}]
    [d] = await PageKeeper(svc).once()
    with pytest.raises(ValueError, match="every change is left out"):
        svc.pages.accept(d.id, "adam", without=["c1"])
    with pytest.raises(ValueError, match="no change c9"):
        svc.pages.accept(d.id, "adam", without=["c9"])
    svc.pages._keep(page.model_copy(update={"statements": page.statements[1:]}))
    with pytest.raises(DecidedError, match="the page changed"):
        svc.pages.accept(d.id, "adam")
    assert svc.pages.draft_of(d.id).state == "waiting" and svc.pages.get(PUMP).version == 1


def test_a_change_is_held_to_the_evidence_and_the_page() -> None:
    e = [Evidence(key="e1", kind="lesson", source="seer", text="x")]
    ok = Statement(id="stm_1", text="A", evidence=e, since=now())
    doubted = Statement(id="stm_2", text="B", evidence=e, since=now(), doubts={"1": "gone"})
    page = KnowledgePage(entity=PUMP, name="Pump", statements=[ok, doubted], by="adam", updated=now())

    def one(do: str, statement: str = "", text: str = "C", evidence: Any = ("e1", "e9")) -> list[str]:
        row = {"do": do, "statement": statement, "text": text, "evidence": list(evidence), "why": ""}
        return [f"{c.do} {c.statement} {c.evidence}" for c in judged({"changes": [row]}, e, page)]

    assert one("add") == ["add None ['e1']"] and one("change", "stm_1") == ["change stm_1 ['e1']"]
    assert one("add", evidence=["e9"]) == one("add", text=" ") == one("add", text="A") == one("burn") == []
    assert one("change", "stm_9") == one("change", "stm_1", "A") == one("change", "stm_1", evidence=[]) == []
    assert one("remove", "stm_1", evidence=[]) == [] and one("remove", "stm_2", evidence=[]) == ["remove stm_2 []"]
    row = {"do": "change", "statement": "stm_1", "text": "D", "evidence": ["e1"]}
    assert len(judged({"changes": [row, row | {"text": "E"}, "x", None]}, e, page)) == 1
    assert judged({}, e, page) == judged({"changes": "x"}, e, page) == []


async def test_a_model_that_is_away_and_a_flood(svc: SeerService, model: Model) -> None:
    model.fails = True
    keeper = PageKeeper(svc)
    for _ in range(4):
        assert await keeper.once() == []
    assert len(model.asked) == 2
    model.fails = False
    model.answers = lambda _: []
    for n in range(5):
        svc.add_lesson("Loud", "Look", entities=[f"ent_{n}"])
    assert len(await PageKeeper(svc).once()) == 3 and await PageKeeper(svc).once() == []


async def test_more_facts_than_seer_reads_isnt_asked_again_and_again(svc: SeerService, site: Site, model: Model) -> None:
    site.total = 900
    model.answers = lambda key: [loud(key)]
    [d] = await PageKeeper(svc).once()
    assert d.unread["documents"] == "there are more than Seer reads"
    assert await PageKeeper(svc).once() == [] and len(model.asked) == 1


def test_the_routes(svc: SeerService, site: Site, model: Model) -> None:
    with TestClient(create_app(svc.cfg, svc, start=False)) as http:

        def post(path: str, code: int, **body: Any) -> Any:
            r = http.post(path, json=body)
            assert r.status_code == code, r.text
            return r.json()

        post("/drafts/knowledge", 409, entity="ent_NOBODY")
        d = post("/drafts/knowledge", 201, entity=PUMP)
        assert [x["id"] for x in http.get("/drafts/knowledge").json()] == [d["id"]]
        assert http.get(f"/knowledge/{PUMP}").status_code == 404
        assert http.get("/api/projects").json()[0]["open"] == 1 and http.get("/api/info").json()["knowledge_drafts"] == 1
        post(f"/drafts/knowledge/{d['id']}/accept", 403, by="agent:x")
        post(f"/drafts/knowledge/{d['id']}/accept", 422, by="adam", without=["c1", "c2"])
        page = post(f"/drafts/knowledge/{d['id']}/accept", 200, by="adam")
        post(f"/drafts/knowledge/{d['id']}/decline", 409, by="adam")
        assert http.get(f"/knowledge/{PUMP}").json() == http.get("/knowledge").json()[0] == page
        assert len(http.get(f"/knowledge/{PUMP}/versions").json()) == 1
        said = f"/knowledge/{PUMP}/statements/{page['statements'][0]['id']}/confirm"
        post(said, 403, by="agent:x")
        assert post(said, 200, by="adam")["version"] == 2
        post(f"/knowledge/{PUMP}/statements/stm_x/confirm", 404, by="adam")
        assert http.get("/drafts/knowledge").json() == [] and len(http.get("/drafts/knowledge?state=any").json()) == 1
        model.fails = True
        post("/drafts/knowledge", 503, entity=PUMP)


async def test_what_it_publishes_fits_the_schemas(svc: SeerService, model: Model) -> None:
    await accepted(svc)
    model.answers = lambda key: [new("Loud in December.", key("A case: Pump is loud"))]
    svc.delete_lesson(svc.knowledge.all()[0].id)
    [d] = await PageKeeper(svc).once()
    svc.pages.decline(d.id, "adam")
    await svc.outbox.flush()
    assert isinstance(svc.bus, MemoryBus)
    kinds = Registry.from_paths(["examples/kinds"])
    said = [e for e in svc.bus.published if str(e.kind).startswith("agents.knowledge.")]
    assert [str(e.kind).rsplit(".", 1)[1] for e in said] == ["drafted", "changed", "doubted", "drafted", "declined"]
    for e in said:
        kinds.check(Envelope(source=Source(service="seer", site="lake"), kind=e.kind, data=e.data))
