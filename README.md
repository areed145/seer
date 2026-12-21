<p align="center">
  <img src="docs/assets/logo.svg" alt="Seer" width="96">
</p>

<h1 align="center">Seer</h1>

<p align="center">Reasoning over every piece, and a memory of what was learned.</p>

Seer is the agents and knowledge layer for a stack of small services (Lattice, Relay, Sigint, Dispatch, Helm, Seer,
Conn), at two houses and in an oil and gas operations center alike. It grows out of Fuzer's assistant:

- **Lessons:** what was learned (a cause, a fix, what to check first), tagged and tied to Lattice entities, kept
  and searched by Seer.
- **Answers** from a model given the lessons that bear on a question, citing them. Providers are plug-ins: Claude
  through the Anthropic SDK, or an offline `echo` that needs no model.
- **Agent steps in Dispatch:** Seer works the `agent:seer` queue, answers each task, and completes it with the answer.
- **Events out:** lessons and answers are published on Relay as `agents.<site>.*`.
- **An HTTP API, an MCP server, a command line and a console.**

Seer keeps only its own lessons and answers. It reads everything else from the piece that owns it, and it never
acts on equipment: a suggested change goes to Helm, which asks a person.

## The guiding principle

> **Seer owns reasoning over the other pieces, and memory of lessons.** **It owns nothing about any state the other
> pieces own.**

See [Principle and scope](docs/how-it-works/scope.md).

## Quick start

```bash
pip install "seer-agents[all] @ git+https://github.com/areed145/seer"
seer demo                                                      # three lessons and a question, no model needed
seer -c examples/seer.local.yaml lesson "Sump pump short-cycles" "The float switch sticks; clean it first." -t pump
seer -c examples/seer.local.yaml ask "Why does the sump pump keep cycling?"
seer -c examples/seer.local.yaml serve                         # API and console on http://localhost:8104
```

To answer with Claude, set `provider: {type: anthropic}` and sign in with `ant auth login` (or set
`ANTHROPIC_API_KEY`).

## Docs

- [Overview](docs/index.md) · [Getting started](docs/getting-started/index.md) · [Configuration](docs/getting-started/configuration.md)
- [Principle and scope](docs/how-it-works/scope.md) · [Lessons](docs/how-it-works/lessons.md) · [Answers and providers](docs/how-it-works/answers.md) · [Agent steps in Dispatch](docs/how-it-works/dispatch.md)
- [HTTP API](docs/reference/api.md) · [MCP server](docs/reference/mcp.md) · [Events on Relay](docs/reference/events.md)
- [Project status and next steps](docs/project/index.md)

The styled site is at [areed145.github.io/seer](https://areed145.github.io/seer/). Run `mkdocs serve` to preview it.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q && ruff check . && mypy
```

Tests never call a real model.
