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
| Tools over the other pieces: a tool loop over their MCP servers (`neighbors:`), Helm requests gated on approval | Built, tested against in-process MCP servers and a scripted model |
| Running at the houses | Not started |

## Decisions already made

- **Guiding sentence:** Seer owns reasoning over the other pieces and memory of lessons; nothing about any state the
  other pieces own.
- **Drawn from Fuzer's assistant**, not imported: Fuzer's agents, skills and evals are the reference.
- **Never acts on equipment.** A suggested change is a Helm request a person approves.
- **Agent steps are Dispatch tasks** in an `agent:<name>` queue; Seer works them like a person would.
- **Default model** is Claude Opus 5.5 through the official SDK, with adaptive thinking and server-side fallbacks.

## Next steps

1. **Try the tool loop against the real pieces:** Lattice has no MCP server yet, so it can't be a neighbor until it
   gets one. Fuzer's specialists (one sub-agent per area, reporting to an orchestrator) are the next step if one
   loop's context gets too full.
2. **Lessons from cases:** when a Dispatch case closes, propose a lesson from its history for a person to accept.
3. **Better retrieval:** an embeddings plug-in beside keyword search; Fuzer's readers for documents.
4. **Evals:** port Fuzer's assistant evals so a provider or prompt change is measured before it ships.
5. **Run at home:** Seer beside Dispatch on the lake NUC, working a `diagnose` step on Sigint alert cases.

## Open questions

- Should Helm itself hold every command an agent requests for a person, whatever the policy says? Seer checks
  this before it asks (by previewing), but a check in Helm would also cover other agents and a policy changing
  between the preview and the request.
- Should answers be kept forever, or for a retention period like Relay's streams?
- One Seer per site, or one at the hub reading every site through Relay?
