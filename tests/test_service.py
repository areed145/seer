from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from seer.providers import AnthropicProvider
from seer.service import SeerService


def test_search_ranks_and_filters(svc: SeerService) -> None:
    hits = svc.knowledge.search("why does the boiler pressure drop")
    assert hits[0].title == "Boiler pressure drops at 6 am"
    assert [h.title for h in svc.knowledge.search("valve")][:2] == ["Valve packing leaks", "Boiler pressure drops at 6 am"]
    assert svc.knowledge.search("valve", entities=["ent_BOILER"])[0].entities == ["ent_BOILER"]
    assert svc.knowledge.search("the and for") == []


def test_lesson_crud_and_events(svc: SeerService) -> None:
    lesson = svc.add_lesson("x", "y")
    assert svc.update_lesson(lesson.id, title="z").title == "z"
    svc.delete_lesson(lesson.id)
    with pytest.raises(LookupError):
        svc.knowledge.get(lesson.id)
    kinds = [h["kind"] for h in svc.outbox.history(lesson.id)]
    assert kinds == ["agents.lesson.added", "agents.lesson.updated", "agents.lesson.removed"]


async def test_ask_with_echo(svc: SeerService) -> None:
    ans = await svc.ask("boiler pressure", entities=["ent_BOILER"], case_id="case_1")
    assert ans.model == "echo" and len(ans.lessons) >= 1 and "Boiler pressure" in ans.text
    assert svc.answers(case_id="case_1")[0].id == ans.id
    none = await svc.ask("garage door")
    assert none.lessons == [] and "No lessons" in none.text


class FakeMessages:
    def __init__(self, text: str, stop: str = "end_turn") -> None:
        self.text, self.stop, self.calls = text, stop, []  # type: ignore[var-annotated]

    async def create(self, **kw: Any) -> Any:
        self.calls.append(kw)
        return SimpleNamespace(stop_reason=self.stop, model=kw["model"],
                               content=[SimpleNamespace(type="thinking", thinking=""),
                                        SimpleNamespace(type="text", text=self.text)],
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5))


async def test_anthropic_provider_request_and_citations(svc: SeerService) -> None:
    lesson = svc.knowledge.search("boiler")[0]
    fake = FakeMessages(f"The make-up valve sticks [{lesson.id}] and [lsn_NOTREAL].")
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=fake)))
    ans = await svc.ask("boiler pressure")
    kw = fake.calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["thinking"] == {"type": "adaptive"}
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert lesson.id in kw["messages"][0]["content"]
    assert ans.lessons == [lesson.id] and ans.usage == {"input_tokens": 10, "output_tokens": 5, "turns": 1}


async def test_anthropic_refusal(svc: SeerService) -> None:
    svc.provider = AnthropicProvider(client=SimpleNamespace(beta=SimpleNamespace(messages=FakeMessages("", "refusal"))))
    ans = await svc.ask("boiler")
    assert ans.text == "Seer could not answer this question." and ans.lessons == []
