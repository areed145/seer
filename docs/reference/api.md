# HTTP API

`seer serve` serves the API and the [consoles](console.md) on port 8104. With `http.token` set, every route except `/healthz`, `/`, `/web` and `/terminal/*` needs `Authorization: Bearer <token>`.

| Route | Does |
|---|---|
| `GET /` | The [terminal console](console.md), or a redirect to `/web` when it is off or not installed |
| `GET /web` | The [web page](console.md#the-web-page) |
| `GET`, `POST /terminal/session`, `/terminal/ws` | How the console's page signs in and runs; not for other callers |
| `POST /ask` | `question`, `entities`, `context`, `case_id`, `asked_by`, and the `project` of whoever asks, for a question about no thing or case; returns the answer, with the `lessons` it cites and every lesson `recalled` (why it was picked, and whether it applies) |
| `POST /drafts/alarm` | `text`, a sentence; returns the [draft alarm](../explanation/drafts.md): its `id` in Sigint (null when nothing to watch was found, so it wasn't saved), the `alarm`, each of its `conditions` as a form has it (`reading`, `kind`, `limit`, `lasting`, `not`, `about`, and what is `missing` or `guessed` in it), the form's fields that are `missing` or `guessed`, what was `left_out`, and Sigint's `note`. 422 without a text, 503 when the provider can't draft or its model is away, 502 when Lattice or Sigint is |
| `POST /drafts/process` | `process`, its name in Dispatch, and `text`, a sentence; returns the [draft change](../explanation/drafts.md#how-cases-are-worked): whether it was `saved`, the process's `version`, all of its `steps`, the `changes` made (`do`, `step`, `about`, and which of `who`, `minutes`, `late` and `place` are `missing` or `guessed`), what was `left_out`, and Dispatch's `problems` and `warnings`. 404 for a process Dispatch doesn't have, 409 when a person has a draft of it or changed it meanwhile, 422 without a text for a process whose steps can't be changed, or when Dispatch can't keep the steps, 503 when the provider can't draft or its model is away, 502 when Dispatch is |
| `GET /api/projects` | The [projects](../explanation/answers.md#one-project-at-a-time), this node's own first: `name` (a namespace in Lattice), `sites`, whether it is an `exercise`, and `open`, how many drafts of a lesson wait for a person |
| `POST /drafts/lessons` | `case_id`, `asked_by`; drafts [what a closed case taught](../explanation/lessons.md#drafted-from-a-closed-case) and returns the draft: `title`, `next_time`, `happened`, `why`, which `evidence` each `rests_on`, the `body` it has as a lesson, and its `state`, which is `nothing` when there was no lesson in it. 409 when the case is open, has a retrospective, or had its draft accepted or declined; 404, 422, 502 as for an investigation, 503 when the provider can't draft |
| `GET /drafts/lessons?state=&case_id=&project=&limit=` | Drafts, newest first: those `waiting`, or `accepted`, `declined`, `nothing` or `any` |
| `GET /drafts/lessons/{id}` | One draft |
| `POST /drafts/lessons/{id}/accept` | `by`, a person, and `title`, `body` or `tags` to change them; returns the lesson. 403 for an agent or a service, 409 when it isn't waiting |
| `POST /drafts/lessons/{id}/decline` | `by`, a person, and `why`; returns the draft |
| `GET /knowledge?project=&limit=` | [What is known](../explanation/knowledge.md): a page for each thing, those changed last first |
| `GET /knowledge/{entity}` | One thing's page: `statements`, each with its `evidence` and `doubts`. 404 when there is none |
| `GET /knowledge/{entity}/versions` | The page after each change a person made, newest first |
| `GET /api/cards?entity=` | What to show about one thing, as the [cards](https://areed145.github.io/relay/reference/cards/) that every piece offers in one shape: what is known about it, and the lessons about it |
| `POST /knowledge/{entity}/statements/{id}/confirm` | `by`, a person who says that a statement in doubt holds; returns the page. 403 for an agent or a service |
| `POST /drafts/knowledge` | `entity`, `asked_by`; drafts how the thing's page should change, and returns the draft: `changes`, each `add`, `change` or `remove` with a `key`. 409 when there is nothing to go by, 503 without a model |
| `GET /drafts/knowledge?state=&entity=&project=&limit=` | Drafts, newest first: those `waiting`, or `accepted`, `declined`, `nothing` or `any` |
| `GET /drafts/knowledge/{id}` | One draft |
| `POST /drafts/knowledge/{id}/accept` | `by`, a person; `words`, their own text for a change by its key; `without`, the keys to leave out. Returns the page. 403 for an agent or a service, 409 when it isn't waiting or the page changed under it |
| `POST /drafts/knowledge/{id}/decline` | `by`, a person, and `why`; returns the draft |
| `GET /answers?case_id=&project=&limit=` | Answers, newest first, all or of one project |
| `GET /answers/{id}` | One answer |
| `POST /investigations` | `case_id`, `asked_by`; looks into a case now, also one that was looked into before, and returns the [investigation](../explanation/investigations.md): its `hypotheses` (`cause`, `verdict`, `evidence`, `why`, `check`), all the `evidence` (`key`, `kind`, `source`, `ref`, `at`, `text`), what was `unread` and why, `weighing` while the model is still at it, and a `note` when no model weighed it. 404 for a case Dispatch doesn't have, 422 without `dispatch.url`, 502 when Dispatch is away |
| `GET /investigations?case_id=&project=&limit=` | Investigations, newest first |
| `GET /investigations/{id}` | One investigation |
| `GET /methods` | The [calculations](../explanation/methods.md) Seer can run: `name`, `title`, `version`, `standard`, when it `holds`, what it `needs`, the `package` it came in and the `projects` that are offered it. `project` keeps to one |
| `GET /methods/{name}` | One of them, with its `inputs` as a JSON Schema and worked `examples` |
| `POST /methods/{name}` | `inputs`; runs it, with `?project=` only if that project is offered it (`404` if not), and returns the result: `value`, `unit`, `expected`, the range `low` to `high` at `level`, `flag`, `says`, `basis`, `detail`, and the readings `used`. One that can't answer is a 200 with `refused` and, in `says`, what is missing. No model is asked and nothing is kept. 404 for a method there isn't, 422 when the inputs don't fit it, 502 when Sigint is away |
| `GET /cases/{id}/lessons?limit=` | What earlier cases taught that bears on [a case in Dispatch](../explanation/lessons.md#shown-on-the-next-case-like-it), best first, each with `why` it was picked. 404 when Dispatch has no such case, 422 without `dispatch.url`, 502 when Dispatch doesn't answer |
| `GET /cases/{id}/options` | What each option at the open step of a case in Dispatch [is expected to cost](../explanation/options.md): `losing` and who says so (`losing_said_by`), `worth`, the `options`, each with its `estimate`, `spent`, `lost`, `expected`, `low`, `high`, `hours` and whether it is the `cheapest`, and the method's `result`. No model is asked. 404 when no open step has estimates |
| `GET /lessons?q=&entity=&project=&limit=` | All lessons, or the ones that match |
| `POST /lessons` | `title`, `body`, `tags`, `entities`, `project` as for a question, `origin` (called `source` before, which is still taken, and still sent beside it) |
| `GET /lessons/{id}` | One lesson, with the `evidence` it rests on when Seer drafted it |
| `PATCH /lessons/{id}` | Change any field |
| `DELETE /lessons/{id}` | Forget it |
| `GET /api/info` | Site, provider and model, `spending` (what the model cost this `month`: `spent`, `limit`, what is `left`, whether the limit is `reached`, and when it is asked `again`; null when the provider costs nothing), how many lessons and methods, Dispatch link |
