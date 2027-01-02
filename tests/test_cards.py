"""The cards about a thing (areed145/seer#99), in the shape of Relay's docs/reference/cards.md."""

from __future__ import annotations

from fastapi.testclient import TestClient

from seer.app import create_app
from seer.service import SeerService

from .test_pages import PUMP, accepted, model, site, svc  # noqa: F401


async def test_what_is_known_and_what_was_learned(svc: SeerService) -> None:  # noqa: F811
    with TestClient(create_app(svc.cfg, svc, start=False)) as c:
        [only] = c.get("/api/cards", params={"entity": PUMP}).json()["cards"]
        assert (only["title"], only["rank"], only["total"]) == ("Lessons", "know", 1)
        assert only["rows"][0]["text"] == "Loud pump" and only["rows"][0]["note"] == "Tighten the coupling."
        page = await accepted(svc)
        known, _ = c.get("/api/cards", params={"entity": PUMP}).json()["cards"]
        assert known["id"] == "known" and [r["text"] for r in known["rows"]] == [s.text for s in page.statements]
        assert "tone" not in known["rows"][0]
        svc.update_lesson(svc.knowledge.all()[0].id, body="It was the bearing.")
        known, _ = c.get("/api/cards", params={"entity": PUMP}).json()["cards"]
        doubted = [r for r in known["rows"] if "tone" in r]
        assert doubted and doubted[0]["tone"] == "warning" and doubted[0]["note"].startswith("in doubt: ")
        assert c.get("/api/cards", params={"entity": "ent_OTHER"}).json() == {"cards": []}
