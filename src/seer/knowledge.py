"""The lesson store, with a plain keyword search that works the same on SQLite and Postgres.

Search scores each lesson by how often the query's words appear in its title (x3), tags (x2) and body, and can be
narrowed to lessons about given Lattice entities. Embeddings are a planned plug-in (see docs/project/index.md).
"""

from __future__ import annotations

import re
from typing import Any

from relay import new_id

from .db import Database, dumps, iso, loads, now, parse_time
from .models import Evidence, Lesson

DDL = """
CREATE TABLE IF NOT EXISTS seer_lessons (
  id       TEXT PRIMARY KEY,
  title    TEXT NOT NULL,
  body     TEXT NOT NULL,
  tags     TEXT NOT NULL,
  entities TEXT NOT NULL,
  origin   TEXT,
  created  TEXT NOT NULL,
  updated  TEXT NOT NULL
)
"""

_WORD = re.compile(r"[a-z0-9]{3,}")
_STOP = {"the", "and", "for", "with", "that", "this", "what", "why", "how", "was", "are", "from", "when", "has"}


def words(text: str) -> list[str]:
    return [w for w in _WORD.findall(text.lower()) if w not in _STOP]


def _lesson(r: dict[str, Any]) -> Lesson:
    return Lesson(id=r["id"], title=r["title"], body=r["body"], tags=loads(r["tags"]), entities=loads(r["entities"]),
                  origin=r["origin"], project=r["project"], evidence=loads(r["evidence"] or "[]"),
                  created=parse_time(r["created"]) or now(), updated=parse_time(r["updated"]) or now())


class Knowledge:
    def __init__(self, db: Database) -> None:
        self.db = db
        db.script(DDL)
        self._name_origin()
        db.add_column("seer_lessons", "project", "TEXT")
        db.add_column("seer_lessons", "evidence", "TEXT")

    def _name_origin(self) -> None:
        """Bring a store from when ``origin`` was called ``source`` up to date. The old column stays, for an older Seer."""
        have = "SELECT * FROM seer_lessons LIMIT 0"
        with self.db.transaction() as cur:
            cur.execute(have)
            columns = {d[0] for d in cur.description}
            if "origin" not in columns:
                cur.execute("ALTER TABLE seer_lessons ADD COLUMN origin TEXT")
            if "source" in columns:  # also one that an older Seer added since
                cur.execute("UPDATE seer_lessons SET origin = source WHERE origin IS NULL AND source IS NOT NULL")

    def add(self, title: str, body: str, *, tags: list[str] | None = None, entities: list[str] | None = None,
            origin: str | None = None, project: str | None = None, evidence: list[Evidence] | None = None,
            lesson_id: str | None = None) -> Lesson:
        t = now()
        lesson = Lesson(id=lesson_id or f"lsn_{new_id()}", title=title, body=body,
                        evidence=list(evidence or []), tags=list(tags or []),
                        entities=list(entities or []), origin=origin, project=project, created=t, updated=t)
        self.db.execute("INSERT INTO seer_lessons (id, title, body, tags, entities, origin, project, evidence, created, updated) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (lesson.id, title, body, dumps(lesson.tags), dumps(lesson.entities), origin, project,
                         dumps([e.model_dump(mode="json") for e in lesson.evidence]),
                         iso(t), iso(t)))
        return lesson

    def get(self, lesson_id: str) -> Lesson:
        r = self.db.one("SELECT * FROM seer_lessons WHERE id = ?", (lesson_id,))
        if r is None:
            raise LookupError(f"no lesson {lesson_id!r}")
        return _lesson(r)

    def update(self, lesson_id: str, **fields: Any) -> Lesson:
        lesson = self.get(lesson_id)
        data = lesson.model_dump() | {k: v for k, v in fields.items() if v is not None} | {"updated": now()}
        new = Lesson.model_validate(data)
        if (new.entities, new.origin) != (lesson.entities, lesson.origin):
            new.project = None  # it is about something else now: to be found again
        self.db.execute("UPDATE seer_lessons SET title = ?, body = ?, tags = ?, entities = ?, origin = ?, project = ?, "
                        "updated = ? WHERE id = ?", (new.title, new.body, dumps(new.tags), dumps(new.entities), new.origin,
                                         new.project, iso(new.updated), lesson_id))
        return new

    def delete(self, lesson_id: str) -> None:
        if not self.db.execute("DELETE FROM seer_lessons WHERE id = ?", (lesson_id,)):
            raise LookupError(f"no lesson {lesson_id!r}")

    def all(self, limit: int = 200, where: tuple[str, list[str]] = ("1 = 1", [])) -> list[Lesson]:
        """The newest, of those that ``where`` keeps: SQL and its parameters."""
        rows = self.db.query(f"SELECT * FROM seer_lessons WHERE {where[0]} ORDER BY updated DESC LIMIT ?", (*where[1], limit))
        return [_lesson(r) for r in rows]

    def search(self, query: str, *, entities: list[str] | None = None, limit: int = 5,
               where: tuple[str, list[str]] = ("1 = 1", [])) -> list[Lesson]:
        """Lessons that share words with ``query``, best first. Lessons about ``entities`` rank first."""
        ents = set(entities or [])
        scored = [(score + 10 * len(ents & set(x.entities)), x.updated, x)
                  for score, x in self.candidates(query, list(ents), where=where)]
        scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
        return [lesson for score, _, lesson in scored[:limit] if score > 0]

    def candidates(self, query: str, entities: list[str], tag: str | None = None,
                   where: tuple[str, list[str]] = ("1 = 1", [])) -> list[tuple[int, Lesson]]:
        """Every lesson that shares a word with ``query``, is about one of ``entities`` or has ``tag``, with its words' score."""
        terms = words(query)
        if not terms and not entities and not tag:
            return []
        clauses, args = [], []
        for term in terms:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(body) LIKE ? OR LOWER(tags) LIKE ?)")
            args += [f"%{term}%"] * 3
        for e in dict.fromkeys(entities):
            clauses.append("entities LIKE ?")
            args.append(f'%"{e}"%')
        if tag:
            clauses.append("tags LIKE ?")
            args.append(f"%{dumps(tag)}%")
        out = []
        for lesson in map(_lesson, self.db.query(f"SELECT * FROM seer_lessons WHERE {where[0]} AND ({' OR '.join(clauses)})",
                                                 [*where[1], *args])):
            title, body, tags = lesson.title.lower(), lesson.body.lower(), " ".join(lesson.tags).lower()
            out.append((sum(3 * title.count(t) + 2 * tags.count(t) + body.count(t) for t in terms), lesson))
        return out
