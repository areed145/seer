# Plan

## Goal

Seer owns reasoning over the other pieces, and memory of lessons. It answers questions from people, agents and
Dispatch steps by reading the other pieces and its own lessons, cites what it used, and suggests changes to equipment
only as Helm requests a person approves.

**Done when** Seer works a `diagnose` step on a real alert case at home, citing lessons
([phase 6](https://github.com/areed145/relay/milestone/6) of the Ops OS roadmap).

## Decisions already made

- **Guiding sentence:** Seer owns reasoning over the other pieces and memory of lessons; nothing about any state the
  other pieces own. See [Principle and scope](../explanation/scope.md).
- **Drawn from Fuzer's assistant**, not imported: Fuzer's agents, skills and evals are the reference.
- **Never acts on equipment.** A suggested change is a Helm request a person approves, enforced in code.
- **Agent steps are Dispatch tasks** in an `agent:<name>` queue; Seer works them like a person would.
- **Default model** is Claude Opus 5.5 through the official SDK, with adaptive thinking, an explicit effort and
  server-side fallbacks. Tests never call a real model.
- **Separate repo, contracts not imports.** Seer imports only `relay`, and reads the other pieces over HTTP and MCP.
