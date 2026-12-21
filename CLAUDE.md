# Seer

## Guiding principle

Seer owns reasoning over the other pieces, and memory of lessons. It owns nothing about any state the other pieces
own.

Before adding a capability, place it with the test in `docs/explanation/scope.md`. Lessons, answers, model
providers, retrieval, and working agent tasks are in scope. Cases and tasks (Dispatch), commands (Helm), entities
(Lattice), judgments about behavior (Sigint) and moving messages (Relay) are not: Seer reads them from their owners
and writes to them only through their APIs. Seer stays domain-free: no plant, house or equipment knowledge in code;
that lives in lessons and configuration.

## Ops OS

Seer is one of the seven pieces of Ops OS: Lattice (identity), Relay (messages), Sigint (behavior), Dispatch (work),
Helm (control), Seer (reasoning and lessons) and Conn (one screen). The pieces talk over HTTP, MCP and Relay, never by
importing each other's code. Lattice ids are the only keys they share.

The architecture, with the subjects each piece publishes and what is built or planned, is
https://areed145.github.io/relay/ops-os/ (source: `docs/ops-os.md` in the relay repo).
Keep it current when a link between pieces changes.

How every piece is built (repo layout, stack, APIs, messages, data, UI, security, observability, testing and
releases) is https://areed145.github.io/relay/conventions/ (source: `docs/conventions.md` in the relay repo). Follow
it in new code, fix a gap when you touch it, and change the page before changing a convention. Relay's
`tools/check_conventions.py` reports what each repo is missing.

Every domain word, with the piece that owns it, its class or schema name, its subjects and the words not to use, is
in the glossary at https://areed145.github.io/relay/ops-os/glossary/ (source: `docs/ops-os/glossary.md` in the
relay repo). Name classes, fields, subjects and screens from it, and add a row in the same pull request when you need
a new word.

Seer reads each piece from its owner: cases and tasks from Dispatch, alerts from Sigint, entities from Lattice and
messages from Relay. It works `agent:seer` tasks in Dispatch, suggests changes to equipment only as Helm requests a
person approves, and publishes its answers on Relay as `agents.<site>.*`. Conn shows its answers and forwards a
person's question.

Keep the "Part of Ops OS" section in `README.md` and `docs/index.md` the same in all seven repos, apart from which row
is this one.

## Conventions

- Seer never acts on equipment. A suggested change is a Helm request that a person approves.
- Talk to other pieces over HTTP, MCP and Relay only; import nothing from them except `relay`. Lattice ids are the
  only shared keys.
- Model providers are plug-ins under the `seer.providers` entry-point group. The Anthropic provider uses the official
  SDK, `claude-opus-5-5` by default, adaptive thinking, an explicit effort, and server-side refusal fallbacks. Tests
  never call a real model.
- Every change writes its event with `Outbox.record` in the same transaction; never publish directly.
- Python 3.11+, fully typed (`mypy` strict), `ruff` clean, American English in code, docs and UI text.
- Docs are MkDocs Material (`mkdocs build --strict` must pass), in the shared areed145 style. The console
  (`src/seer/static/console.html`) follows the same tokens.
- Tests: `pytest -q`. They run without NATS; `tests/test_relay.py` needs `nats-server` on the PATH (or
  `NATS_SERVER=/path/to/nats-server`) and skips without it.

## Working here

This section is the same in all seven repos; `relay/tools/sync_devkit.py` writes it, so change it there.

- **Setup.** Open the repo in its dev container (VS Code: *Reopen in Container*, or a Codespace): Python 3.13,
  `nats-server`, NATS JetStream on `localhost:4222`, Postgres on `localhost:5432` (`ops`/`ops`), Claude Code and the
  shared extensions. Without it, `make install` makes `.venv` with the dev and docs extras. Clone the seven repos side
  by side and open `relay/ops-os.code-workspace` to work across them.
- **Commands.** `make lint`, `make types`, `make test`, `make docs`, `make check` (all four), `make demo`, `make fix`
  (ruff's fixes and format) and `make conventions` (Relay's conventions checker on this repo). VS Code runs the same
  targets as tasks.
- **Definition of done.** `make check` passes (or fails only on gaps the change didn't touch, named in the PR); new
  behavior has tests; reference docs cover any route, MCP tool, command or config key that changed; `CHANGELOG.md`
  has a line under Unreleased; `make conventions` shows nothing new; a changed link between pieces is in Relay's
  `docs/ops-os.md`.
- **Hooks** (`.claude/settings.json`). After each edit to a Python file, ruff applies its safe fixes and reports
  what's left. Before `git commit`, ruff and mypy (where `pyproject.toml` configures them) and pytest must pass, or
  the commit is blocked. Pre-commit runs ruff on staged files for people too.
- **Skills.** `/check`, `/ship` (definition of done and the pull request), `/release`, `/add-route` (one service,
  three doors), `/add-subject` (a new event on Relay) and `/new-plugin` (an entry-point plug-in).
- **MCP.** `.mcp.json` serves this piece's own MCP server from `.venv` over stdio, so Claude can read real state
  while building. It reads the same config as `<piece> serve`.
