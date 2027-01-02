"""What Seer says about one thing, as the cards that every piece offers in one shape (Relay's docs/reference/cards.md): what is
known about it and the lessons about it. A person accepted each. Whoever shows them, such as Conn, needs to know nothing about
Seer."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .service import SeerService

MOST = 50  # rows in one card
LONG = 300  # letters of a lesson
Row = dict[str, Any]


def _card(card: str, title: str, rows: list[Row]) -> list[Row]:
    """The card, or none when it has nothing to say."""
    full = [{k: v for k, v in r.items() if v} for r in rows]
    return [{"id": card, "title": title, "rank": "know", "rows": full[:MOST], "total": len(full)}] if full else []


def _short(text: str) -> str:
    return text if len(text) <= LONG else text[:LONG].rsplit(" ", 1)[0] + " …"


def about(svc: SeerService, entity: str) -> list[Row]:
    """The cards about a thing."""
    page = svc.pages.find(entity)
    known: list[Row] = []
    for s in page.statements if page else []:
        row: Row = {"text": s.text, "at": s.since.isoformat()}
        if s.doubts:
            row |= {"note": "in doubt: " + "; ".join(dict.fromkeys(s.doubts.values())), "tone": "warning"}
        known.append(row)
    lessons = [x for _, x in svc.knowledge.candidates("", [entity]) if entity in x.entities]
    lessons.sort(key=lambda x: x.updated, reverse=True)
    return [
        *_card("known", "What is known", known),
        *_card("lessons", "Lessons", [{"text": x.title, "note": _short(x.body), "at": x.updated.isoformat()} for x in lessons]),
    ]
