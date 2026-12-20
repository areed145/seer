# Lessons

A lesson is something learned that should change what happens next time: a cause, a fix, what to check first. It
has a `title`, a `body`, `tags`, the Lattice `entities` it is about, and a `source` (such as the Dispatch case it
came from).

```bash
seer lesson "Boiler pressure drops at 6 am" "The make-up valve sticks when the night setback ends." -t boiler -e ent_01JBOILER
```

## Finding them

Search scores each lesson by how often the question's words appear in its title (three times as much), tags (twice)
and body, and puts lessons about the question's entities first. It runs the same on SQLite and Postgres.

```bash
curl 'localhost:8104/lessons?q=boiler+pressure&entity=ent_01JBOILER'
```

Planned: embeddings as a retrieval plug-in, and lessons proposed from closed Dispatch cases for a person to accept.
