# HTTP API

`seer serve` serves the API and the [consoles](console.md) on port 8104. With `http.token` set, every route except `/healthz`, `/`, `/web` and `/terminal/*` needs `Authorization: Bearer <token>`.

| Route | Does |
|---|---|
| `GET /` | The [terminal console](console.md), or a redirect to `/web` when it is off or not installed |
| `GET /web` | The [web page](console.md#the-web-page) |
| `GET`, `POST /terminal/session`, `/terminal/ws` | How the console's page signs in and runs; not for other callers |
| `POST /ask` | `question`, `entities`, `context`, `case_id`, `asked_by`; returns the answer, with the `lessons` it cites and every lesson `recalled` (why it was picked, and whether it applies) |
| `GET /answers?case_id=&limit=` | Answers, newest first |
| `GET /answers/{id}` | One answer |
| `GET /lessons?q=&entity=&limit=` | All lessons, or the ones that match |
| `POST /lessons` | `title`, `body`, `tags`, `entities`, `source` |
| `GET /lessons/{id}` | One lesson |
| `PATCH /lessons/{id}` | Change any field |
| `DELETE /lessons/{id}` | Forget it |
| `GET /api/info` | Site, provider, lesson count, Dispatch link |
