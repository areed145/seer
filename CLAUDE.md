# Seer

## Guiding principle

Seer owns reasoning over the other pieces, and memory of lessons. It owns nothing about any state the other pieces
own.

Before adding a capability, place it with the test in `docs/how-it-works/scope.md`. Lessons, answers, model
providers, retrieval, and working agent tasks are in scope. Cases and tasks (Dispatch), commands (Helm), entities
(Lattice), judgments about behavior (Sigint) and moving messages (Relay) are not: Seer reads them from their owners
and writes to them only through their APIs. Seer stays domain-free: no plant, house or equipment knowledge in code;
that lives in lessons and configuration.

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
