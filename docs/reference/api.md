# HTTP API

`seer serve` serves the API and the console on port 8104. With `http.token` set, every route except `/healthz` and
`/` needs `Authorization: Bearer <token>`.

| Route | Does |
|---|---|
| `POST /ask` | `question`, `entities`, `context`, `case_id`, `asked_by`; returns the answer, with the `lessons` it cites and every lesson `recalled` (why it was picked, and whether it applies) |
| `GET /answers?case_id=&limit=` | Answers, newest first |
| `GET /answers/{id}` | One answer |
| `GET /lessons?q=&entity=&limit=` | All lessons, or the ones that match |
| `POST /lessons` | `title`, `body`, `tags`, `entities`, `source` |
| `GET /lessons/{id}` | One lesson |
| `PATCH /lessons/{id}` | Change any field |
| `DELETE /lessons/{id}` | Forget it |
| `GET /api/info` | Site, provider, lesson count, Dispatch link |
