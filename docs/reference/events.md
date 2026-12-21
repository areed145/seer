# Events on Relay

Written to the outbox with the change and published as `agents.<site>.<kind>.<event>`.

| Kind | When |
|---|---|
| `agents.lesson.added`, `.updated`, `.removed` | A lesson changed |
| `agents.answer.given` | Seer answered, with the lessons it cited, the case it was for and the tools it called |

Schemas are in `examples/kinds/agents.yaml`; register them at the hub and add `agents` to Relay's `topology.domains`.
