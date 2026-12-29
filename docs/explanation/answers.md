# Answers and providers

`ask` finds up to `lessons_per_answer` lessons for the question (and its entities), gives them to the provider with
any context, and keeps the answer: its text, the lessons it cited, the model, token usage, the tool calls it made,
who asked and the case it was for. Every answer is published on Relay as `agents.<site>.answer.given`.

## Which lessons, and why

Seer picks lessons by the entities they name before their words, in this order:

1. Lessons about one of the question's entities.
2. Lessons about something connected to them: upstream and in alarm now, or downstream (what they affect).
3. Lessons about no entity in particular, by how well their words match.
4. Lessons whose words match but that are about something else. They come last, marked as ones that may not apply.

A lesson about a compressor station is right for a well the station feeds while the station is in alarm, and wrong on
a day when only the well is. Lattice says what connects to what, along the relations its ontology marks with
[`impact`](https://areed145.github.io/lattice/explanation/ontology/#impact), and Dispatch says whether something
upstream has an open case. When one of its cases came from an event, such as an alert, only those count, not a job
someone wrote down about it. One that went into alarm more than 15 minutes after the well did isn't the well's cause,
so its lesson doesn't apply, unless Sigint says that it is. Set [`lattice.url`](../reference/configuration.md) to turn
this on. Without it, or while Lattice doesn't answer, only the first and third steps apply.

The answer keeps every lesson that was considered in `recalled`: its id, title, `why` it was picked, and whether it
`applies`. `lessons` lists the ones the answer cites.

## Providers

| Type | Does |
|---|---|
| `echo` | No model: lists the lessons that apply, each with why, and names the ones it didn't use. Free, offline and deterministic; the tests use it. |
| `anthropic` | Claude through the official Anthropic SDK |

The `anthropic` provider defaults to `claude-opus-5-5` with adaptive thinking, `effort: high` and server-side refusal
fallbacks (`fallbacks: "default"`), so a declined request is retried on a fallback model inside the same call. It asks
the model to cite lessons by id, and keeps only ids that were really given. A refusal is recorded as "Seer could not
answer this question." With `neighbors:` configured it also works a tool loop over the other pieces' MCP servers;
see [Tools over the other pieces](tools.md). `max_steps` (default 12) caps the tool turns.

A provider type is a plug-in under `seer.providers`; see [Add a provider](../how-to/add-a-provider.md).

When the model can't be asked, the answer says why and lists the lessons that apply, as `echo` does.

## What a model isn't told

No model needs to know who somebody is or where a home stands. So everything that goes to one is changed first: questions with their context, lessons and
pages, investigations, drafts, and what tools and methods answer.

- **People** become `person 1`, `person 2` and so on, the same one for the same name throughout a request. Somebody whose sign-in name isn't their name has a number
  for each. Seer writes the names again in what comes back, and in what a tool is
  asked, so Conn, the console and the record show them as before. It knows a name from the fields that say who did something, such as `by`, `assignee` or
  `requested_by`, in what it has read from another piece, and keeps the names it met. `http.console_person` and
  [`private.people`](../reference/configuration.md) add to them. First names are found on their own too, and so are last names with their capital.
- **Places** are left out: street addresses, coordinates, and fields that hold them. So are email addresses and phone numbers, and whatever
  `private.words` lists. These don't come back in an answer. An id with a name in it, such as `sensor.ann_phone`, is changed too, and comes back as it was. A model that needs a latitude for a method can't have it: run the method yourself.

The names of sites, rooms and equipment do go along, and so does the id of each thing. A name in free text that no field has given and `private.people` doesn't list goes along
too, because nothing tells it from any other word, so list everybody. Places are found by how they are written, so an address, a position or a phone number in an
unusual form can slip through as well: list the street under `private.words`. If Seer takes a word for a name, list it under `private.not_people`. The `echo` provider is no model, and nothing is changed for it.

## What the model may cost

Every request to a paid model is counted, and [`spending.monthly`](../reference/configuration.md) is the most a calendar month may cost, in dollars. The limit
is for everything Seer asks: questions with each of their tool turns, investigations, and drafts of alarms, processes, lessons and knowledge.

Before a request goes out, Seer sets aside the most it could cost: every byte of it as a token at the dearest price for input, an answer of the full
`max_tokens`, and all of that twice when a declined request may be tried on a fallback model. If that could take the month past the limit, the request isn't sent.
When the answer comes, what it did cost takes the place of the most, by the model that ran and the kind of token.

- **No answer came.** A request that timed out, was given up on or met a server error keeps the most, because nobody can say whether it was charged for. After three
  of those in an hour, or five in a day, Seer waits until the first is that long ago, so that a bad day at the provider doesn't use up the month. One that never
  reached the provider costs nothing.
- **Several at once, or a restart.** The sum is in Seer's database, and each request is written there before it is sent.
- **A price that isn't known.** Seer has the prices of the current Claude Sonnet, Opus and Haiku models. With a limit, it doesn't start on a model whose price it doesn't know until
  `spending.prices` gives it.

Because Seer sets aside the most, it stops a little early: with Sonnet and the default `max_tokens`, when about 40 cents are left.

When the limit is reached, until the first of the next month in UTC:

| What | Does |
|---|---|
| A question, and a Dispatch step sent to Seer | Says why, and lists the lessons that apply |
| An investigation | Keeps its facts, with a note that nobody weighed them and why |
| Drafts of lessons and knowledge that Seer makes by itself | Wait. A case that closed longer ago than `draft_lessons.within` is then left alone |
| A draft that a person asks for | Is refused, and says why |

`GET /api/info` and the console say what the month has cost and what is left, and each answer's `usage.usd` what it cost. Seer's prices are Anthropic's
list prices, without tax. Haiku counts at its price for long prompts, and a declined request always counts, though not every one is charged for. A request under way as
the month turns counts in both months.

## One project at a time

One Seer can answer for several projects: a project is a namespace in Lattice and the sites whose things are in it. Each answer, lesson
and investigation is part of one, found in this order:

1. the namespace that has the things it is about, or this node's own when one of them is there;
2. the site its case is at, as Dispatch says;
3. the project that whoever asked was looking at;
4. this node's own, `lattice.namespace`.

It is found once and kept, so the lists work while Lattice and Dispatch are away. What can't be placed because one of them is away shows with the
node's own until it can. The projects there are come from Dispatch, or from Lattice when `dispatch.url` isn't set.

Lattice doesn't know a project's sites or whether it is an [exercise](https://areed145.github.io/relay/ops-os/projects/). Without `dispatch.url`, Seer asks Relay
for that (`relay_api.url`), or else Sigint (`sigint.url`). With none of the three, no project is marked as an exercise.

An answer, an investigation and the lessons shown on a case get only their own project's lessons, neither cited nor listed as ones that may not apply. The one exception is a
lesson about a thing that the question itself names. While a piece is away and nobody can say which project a question is part of, only those that name
its things are picked. An investigation's other open cases and earlier commands are its own project's too. With one project, nothing is left out.
