# Roadmap

Seer's work is tracked in Relay's [phase 6 milestone](https://github.com/areed145/relay/milestone/6), with the issues
labeled `seer`. The [Ops OS roadmap](https://areed145.github.io/relay/ops-os/roadmap/) has the order of every phase.

## Where things stand

| Piece | State |
|---|---|
| Lessons: add, update, delete, keyword and entity search | Built, tested |
| [Lessons from Dispatch's retrospectives](../explanation/lessons.md#learning-from-cases), shown on the next case like it | Built, tested |
| [Lessons drafted from closed cases](../explanation/lessons.md#drafted-from-a-closed-case), for a person to accept | Built, tested with a scripted model; not tried with a real one |
| Answers with cited lessons, kept and published | Built, tested |
| Providers: `echo`, `anthropic` (Claude Opus 5.5, adaptive thinking, refusal fallbacks) | Built; Anthropic tested against a fake client only |
| [Methods](../explanation/methods.md): decline, a machine against its curve, remaining life, failure history, and plug-ins for more | Built, tested; not used by a real model yet |
| Dispatch worker for `agent:seer` tasks | Built, tested against a fake Dispatch |
| [Looking into each case](../explanation/investigations.md) as it opens | Built, tested against fakes and, without a model, in the outage drill |
| Drafts of an alarm or of a case's steps, from a sentence, for a person to check | Built, tested |
| Outbox to Relay as `agents.<site>.*` | Built, tested over a real NATS |
| HTTP API, MCP server, CLI | Built, tested |
| [Terminal console](../reference/console.md), in a shell and in the browser | Built, tested |
| Tools over the other pieces: a tool loop over their MCP servers (`neighbors:`), Helm requests gated on approval | Built, tested against in-process MCP servers and a scripted model |
| Running at the houses | Runs at the lake house, set to Claude Sonnet with a monthly limit and without its key yet. It gathers the facts of the homes' cases and lists lessons, and can't answer. Drafting lessons is off there. [Where each piece stands](https://areed145.github.io/relay/ops-os/roadmap/#where-each-piece-stands) has what is on there |

## Next steps

1. **The rest of Fuzer's methods** ([relay#514](https://github.com/areed145/relay/issues/514)): those that any project can use here, and the
   oil and gas ones in a package ([relay#512](https://github.com/areed145/relay/issues/512)).
2. **The tool loop against the real pieces** ([relay#27](https://github.com/areed145/relay/issues/27)). Lattice has
   no MCP server yet ([relay#26](https://github.com/areed145/relay/issues/26)), so it can't be a neighbor until it
   gets one. Fuzer's specialists (one sub-agent per area, reporting to an orchestrator) are the next step if one
   loop's context gets too full.
3. **Knowledge about a kind of thing** ([relay#599](https://github.com/areed145/relay/issues/599)): there is a page for each thing. What is
   true of all of a kind, and moving a page when its thing is merged into another, are left.
4. **Better retrieval** ([relay#29](https://github.com/areed145/relay/issues/29)): an embeddings plug-in beside
   keyword search; Fuzer's readers for documents.
5. **Evals** ([relay#30](https://github.com/areed145/relay/issues/30)): port Fuzer's assistant evals so a provider or
   prompt change is measured before it ships.
6. **Run at home** ([relay#31](https://github.com/areed145/relay/issues/31)): Seer runs on the lake NUC beside
   Dispatch. What is left is the model's key, and then working a
   `diagnose` step on Sigint alert cases.
