# Events on Relay

Written to the outbox with the change and published as `agents.<site>.<kind>.<event>`.

| Kind | When |
|---|---|
| `agents.lesson.added`, `.updated`, `.removed` | A lesson changed |
| `agents.answer.given` | Seer answered, with the lessons it cited, the case it was for and the tools it called |
| `agents.hypothesis.posted` | Seer posted a possible cause on a case: its `verdict` (`validated`, `invalidated` or `inconclusive`), the `evidence` it rests on and what to `check`. One message for each cause, on the case's `correlation` |

Schemas are in `examples/kinds/agents.yaml`; register them at the hub and add `agents` to Relay's `topology.domains`.
