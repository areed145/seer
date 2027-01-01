# Lessons

A lesson is something learned that should change what happens next time: a cause, a fix, what to check first. It
has a `title`, a `body`, `tags`, the Lattice `entities` it is about, and an `origin` (such as the Dispatch case it
came from).

```bash
seer lesson "Boiler pressure drops at 6 am" "The make-up valve sticks when the night setback ends." -t boiler -e ent_01JBOILER
```

## Learning from cases

When a big case is over, Dispatch asks whoever worked it what they learned, and keeps it as a
[retrospective](https://areed145.github.io/dispatch/explanation/cases/#retrospectives). With `dispatch.url` set, Seer reads those
[when Dispatch says there is one](dispatch.md) and keeps the lesson of each: the case's title, the person's own words and why it happened, about the case's entities,
tagged with the alarm that opened it. No model has a part in it.

A retrospective that is written again changes the title and body of its lesson, not its tags or entities. A lesson you delete here stays deleted. `dispatch.learn: false` turns this off.

## Drafted from a closed case

A retrospective is asked for only after a big case. With [`draft_lessons`](../reference/configuration.md) set, Seer drafts a lesson from the others too, as
they close in Dispatch, for a person to accept or decline. It needs a provider with a model.

Seer gathers the case's evidence itself: what [a look into a case](investigations.md) finds, then what was done, what was decided and how it
ended. The model is asked once, and says what happened, why, and what to do next time, each with the lines it rests on. Seer holds it to
those lines:

- A part that rests on no line is dropped, and so is a cause that rests on nothing but the alarm.
- When what to do next time rests on nothing but the alarm or a lesson there already is, there is no draft.
- The model can say that a case taught nothing. Seer keeps that, so it isn't asked again by itself.

**A draft is no lesson.** It is kept apart from them, and no answer, case, search or investigation uses it. Only a person can accept it, as it is or
in their own words; Seer refuses an agent or a service. Then it is a lesson that keeps its `evidence`, and shows on the next case like it.
A declined one stays declined, and its case is never drafted from again.

A person's own words come first: a case that has a retrospective, or whose owner still owes one, is left alone, and a retrospective written
later takes the place of a draft that waits.

**An agent's lesson is a draft too.** What an agent adds with the MCP tool `add_lesson` waits for a person in the same place, whether or not it is about a
case. Saying the same again makes no second draft, and doesn't bring back a declined one.

Drafts wait under **Drafts** in the [console](../reference/console.md) and at `GET /drafts/lessons`. `POST /drafts/lessons` drafts from one case now.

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

Planned: embeddings as a retrieval plug-in.
