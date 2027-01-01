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
- **Methods:** calculations such as a decline, a pump against its curve or a remaining life. Each is tested code that a model may
  pick and explain, and never does itself.
- **Agent steps in Dispatch:** Seer works the `agent:seer` queue, answers each task, and completes it with the answer.
- **Lessons drafted from closed cases**, each part with its evidence, for a person to accept or decline.
- **Events out:** lessons and answers are published on Relay as `agents.<site>.*`.
- **An HTTP API, an MCP server, a command line and a terminal console, also in the browser and on a phone.**

Seer keeps only its own lessons and answers. It reads everything else from the piece that owns it, and it never
acts on equipment: a suggested change goes to Helm, which asks a person.

## The guiding principle

> **Seer owns reasoning over the other pieces, and memory of lessons.** **It owns nothing about any state the other
> pieces own.**

See [Principle and scope](docs/explanation/scope.md).

## Part of Ops OS

Seer is one of the seven pieces of **Ops OS**, a small operating system of services where each piece owns one
question:

| Piece | Owns |
|---|---|
| [Lattice](https://areed145.github.io/lattice/) | What things exist, which records are the same thing, and how they connect |
| [Relay](https://areed145.github.io/relay/) | How the pieces reach each other: events on NATS, requests over HTTP |
| [Sigint](https://areed145.github.io/sigint/) | What's normal, what changed, why, and what comes next |
| [Dispatch](https://areed145.github.io/dispatch/) | Who does what about it, and by when |
| [Helm](https://areed145.github.io/helm/) | Changing the world safely, with approvals, interlocks, limits and a record of every command |
| **Seer** (this one) | Reasoning over the other pieces, and memory of lessons |
| [Conn](https://areed145.github.io/conn/) | One screen over all of it |

The pieces connect through Relay, with events on NATS and requests over HTTP, never by importing each other's code.
Lattice ids are the only keys they share.

How they work together, with one alert followed end to end: [Ops OS architecture](https://areed145.github.io/relay/ops-os/).

Seer reads each piece from its owner: cases and tasks from Dispatch, alerts from Sigint, entities from Lattice and
messages from Relay. It works `agent:seer` tasks in Dispatch, suggests changes to equipment only as Helm requests a
person approves, and publishes its answers on Relay as `agents.<site>.*`. Conn shows its answers and forwards a
person's question.

## Quick start

```bash
pip install "seer-agents[all] @ git+https://github.com/areed145/seer"
seer demo                                                      # three lessons and a question, no model needed
seer -c examples/seer.local.yaml lesson "Sump pump short-cycles" "The float switch sticks; clean it first." -t pump
seer -c examples/seer.local.yaml ask "Why does the sump pump keep cycling?"
seer -c examples/seer.local.yaml serve                         # terminal console on http://localhost:8104, web page at /web
```

To answer with Claude, set `provider: {type: anthropic}` and sign in with `ant auth login` (or set
`ANTHROPIC_API_KEY`).

## Docs

- **Tutorials:** [Getting started](docs/tutorials/index.md)
- **How-to guides:** [Answer with Claude](docs/how-to/answer-with-claude.md) · [Work Dispatch tasks](docs/how-to/work-dispatch-tasks.md) · [Give Seer tools](docs/how-to/give-seer-tools.md) · [Add a provider](docs/how-to/add-a-provider.md)
- **Reference:** [Console](docs/reference/console.md) · [Command line](docs/reference/cli.md) · [Configuration](docs/reference/configuration.md) · [HTTP API](docs/reference/api.md) · [MCP server](docs/reference/mcp.md) · [Events on Relay](docs/reference/events.md)
- **Explanation:** [Principle and scope](docs/explanation/scope.md) · [Lessons](docs/explanation/lessons.md) · [Answers and providers](docs/explanation/answers.md) · [Tools over the other pieces](docs/explanation/tools.md) · [Agent steps in Dispatch](docs/explanation/dispatch.md)
- **Project:** [Plan](docs/project/plan.md) · [Roadmap](docs/project/roadmap.md) · [Gaps](docs/project/gaps.md)

The styled site is at [areed145.github.io/seer](https://areed145.github.io/seer/). Run `mkdocs serve` to preview it.

## Development

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev,docs]"
pytest -q && ruff check . && mypy
```

Tests never call a real model.
