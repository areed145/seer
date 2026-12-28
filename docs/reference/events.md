# Events on Relay

Written to the outbox with the change and published as `agents.<site>.<kind>.<event>`.

| Kind | When |
|---|---|
| `agents.lesson.added`, `.updated`, `.removed` | A lesson changed |
| `agents.knowledge.drafted` | Seer drafted [what is known](../explanation/knowledge.md) about a thing, or a change to it, for a person to accept |
| `agents.knowledge.changed` | A person accepted a draft, or said that a statement in doubt holds: the page has a new `version` |
| `agents.knowledge.doubted` | Evidence of what is known no longer holds. `statements` is how many are in doubt |
| `agents.knowledge.declined` | A person declined a draft, with `why` when they said |
| `agents.lesson.drafted` | Seer drafted a lesson from a closed case, for a person to accept. Accepted, it is `agents.lesson.added` |
| `agents.lesson.declined` | A person declined a draft, with `why` if they said |
| `agents.answer.given` | Seer answered, with the lessons it cited, the case it was for and the tools it called |
| `agents.hypothesis.posted` | Seer posted a possible cause on a case: its `verdict` (`validated`, `invalidated` or `inconclusive`), the `evidence` it rests on and what to `check`. One message for each cause, on the case's `correlation` |

Schemas are in `examples/kinds/agents.yaml`; register them at the hub and add `agents` to Relay's `topology.domains`.
