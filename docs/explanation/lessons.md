# Lessons

A lesson is something learned that should change what happens next time: a cause, a fix, what to check first. It
has a `title`, a `body`, `tags`, the Lattice `entities` it is about, and an `origin` (such as the Dispatch case it
came from).

```bash
seer lesson "Boiler pressure drops at 6 am" "The make-up valve sticks when the night setback ends." -t boiler -e ent_01JBOILER
```

## Learning from cases

When a big case is over, Dispatch asks whoever worked it what they learned, and keeps it as a
[retrospective](https://areed145.github.io/dispatch/explanation/cases/#retrospectives). With `dispatch.url` set, Seer reads those every
`dispatch.poll` and keeps the lesson of each: the case's title, the person's own words and why it happened, about the case's entities,
tagged with the alarm that opened it. No model has a part in it.

A retrospective that is written again changes the title and body of its lesson, not its tags or entities. A lesson you delete here stays deleted. `dispatch.learn: false` turns this off.

## Finding them

Search scores each lesson by how often the question's words appear in its title (three times as much), tags (twice)
and body, and puts lessons about the question's entities first. It runs the same on SQLite and Postgres.

```bash
curl 'localhost:8104/lessons?q=boiler+pressure&entity=ent_01JBOILER'
```

## Shown on the next case like it

`GET /cases/<id>/lessons` gives what earlier cases taught that bears on a case in Dispatch, each with why it was picked. Conn shows them
on the case, so nobody has to ask, and a [look into the case](investigations.md) lists them as evidence. It doesn't ask the model. In
order:

1. Lessons about the same entity, first those from the same alarm.
2. Lessons from the same alarm about something else, about something upstream that was in alarm by the time this began, or about
   something this affects.
3. Lessons about nothing in particular that share at least half of their title's words with the case, and at least two.

What the case itself taught is left out. When Lattice is away or takes more than 1.5 seconds, how things connect isn't known, and only
lessons from the same alarm, about the same entity or about nothing in particular are shown.

Lattice lists at most 500 things that something affects. When there are more, Seer asks it about each other thing that a recent lesson
names, up to 40 of them, whether it hangs on this. What it can't find out in time counts as not known, not as unconnected.

Planned: embeddings as a retrieval plug-in, and lessons proposed from every closed case for a person to accept.
