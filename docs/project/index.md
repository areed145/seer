# Project status and next steps

Seer is phase 6 of the [operating system build plan](https://claude.ai/artifact/LqL3gajSVf3hPoSThjQ4cm): Fuzer's
assistant, readers and lessons as their own service, working through MCP on every piece and through tasks in
Dispatch. This page is the handover.

## Where things stand

| Piece | State |
|---|---|
| Lessons: add, update, delete, keyword and entity search | Built, tested |
| Answers with cited lessons, kept and published | Built, tested |
| Providers: `echo`, `anthropic` (Claude Opus 5.5, adaptive thinking, refusal fallbacks) | Built; Anthropic tested against a fake client only |
| Dispatch worker for `agent:seer` tasks | Built, tested against a fake Dispatch |
| Outbox to Relay as `agents.<site>.*` | Built, tested over a real NATS |
| HTTP API, MCP server, CLI, console | Built; console is a read-only first cut |
| Tools over the other pieces (Lattice, Sigint, Dispatch, Helm MCP) | Not started |
| Running at the houses | Not started |

## Decisions already made

- **Guiding sentence:** Seer owns reasoning over the other pieces and memory of lessons; nothing about any state the
  other pieces own.
- **Drawn from Fuzer's assistant**, not imported: Fuzer's agents, skills and evals are the reference.
- **Never acts on equipment.** A suggested change is a Helm request a person approves.
- **Agent steps are Dispatch tasks** in an `agent:<name>` queue; Seer works them like a person would.
- **Default model** is Claude Opus 5.5 through the official SDK, with adaptive thinking and server-side fallbacks.

## Next steps

1. **Tools over every piece:** give the Anthropic provider a tool loop over the MCP servers of Lattice, Sigint,
   Relay, Dispatch and Helm (read tools, plus Helm's `preview` and `request_command`), configured as `neighbors:`.
   Fuzer's orchestrator and specialists are the model to learn from.
2. **Lessons from cases:** when a Dispatch case closes, propose a lesson from its history for a person to accept.
3. **Better retrieval:** an embeddings plug-in beside keyword search; Fuzer's readers for documents.
4. **Evals:** port Fuzer's assistant evals so a provider or prompt change is measured before it ships.
5. **Run at home:** Seer beside Dispatch on the lake NUC, working a `diagnose` step on Sigint alert cases.

## Open questions

- Should answers be kept forever, or for a retention period like Relay's streams?
- One Seer per site, or one at the hub reading every site through Relay?
