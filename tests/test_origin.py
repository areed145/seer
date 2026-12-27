"""Where a lesson came from is its ``origin``. It was called ``source`` until areed145/seer#43, which still reads."""

from __future__ import annotations

from pathlib import Path

import yaml
from fastapi.testclient import TestClient
from jsonschema import validate

from seer.app import create_app
from seer.config import Config
from seer.db import Database
from seer.knowledge import Knowledge

OLD_TABLE = """
CREATE TABLE seer_lessons (id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, tags TEXT NOT NULL,
  entities TEXT NOT NULL, source TEXT, created TEXT NOT NULL, updated TEXT NOT NULL)
"""
ADD = ("INSERT INTO seer_lessons (id, title, body, tags, entities, source, created, updated) "
       "VALUES (?, 't', 'b', '[]', '[]', ?, ?, ?)")
AT = "2026-12-20T00:00:00+00:00"


def test_an_older_store_keeps_where_its_lessons_came_from(tmp_path):
    url = f"sqlite:///{tmp_path}/seer.db"
    db = Database(url)
    db.script(OLD_TABLE)
    db.execute(ADD, ("lsn_1", "case_1", AT, AT))
    db.execute(ADD, ("lsn_2", None, AT, AT))
    known = Knowledge(db)
    assert (known.get("lsn_1").origin, known.get("lsn_2").origin) == ("case_1", None)
    known.update("lsn_1", origin="case_9")
    db.execute(ADD, ("lsn_3", "case_3", AT, AT))  # an older Seer, gone back to for a while
    db.close()
    again = Knowledge(Database(url))
    assert [again.get(f"lsn_{i}").origin for i in (1, 2, 3)] == ["case_9", None, "case_3"]


def test_the_api_takes_and_gives_both_names():
    with TestClient(create_app(Config(), start=False)) as c:
        for name in ("origin", "source"):
            got = c.post("/lessons", json={"title": "t", "body": "b", name: "case_1"}).json()
            assert (got["origin"], got["source"]) == ("case_1", "case_1")
            got = c.patch(f"/lessons/{got['id']}", json={name: "case_2"}).json()
            assert (got["origin"], got["source"]) == ("case_2", "case_2")


def test_the_event_fits_both_versions_of_its_kind():
    app = create_app(Config(), start=False)
    with TestClient(app) as c:
        lesson = c.post("/lessons", json={"title": "t", "body": "b", "origin": "case_1"}).json()
        [event] = app.state.service.outbox.history(lesson["id"])
    assert (event["data"]["origin"], event["data"]["source"]) == ("case_1", "case_1")
    path = Path(__file__).parents[1] / "examples" / "kinds" / "agents.yaml"
    [kind] = [k for k in yaml.safe_load(path.read_text())["kinds"] if k["kind"] == "agents.lesson.added"]
    for schema in kind["versions"].values():
        validate(event["data"], schema)
