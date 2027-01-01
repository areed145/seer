# Agent steps in Dispatch

A Dispatch process step with `agent: seer` opens a task in the `agent:seer` queue. With `dispatch.url` set, Seer
works that queue when Dispatch says on Relay that there is a task, and every `dispatch.recheck` in case it missed that. Until it has heard an event from Dispatch,
and while it has no connection to Relay, it looks every `dispatch.poll`:

1. `GET /work?for=agent:seer`
2. Claim the task (skip it if someone else has).
3. Read the case for its title, entities and data.
4. Ask: the task's title is the question; the case is the context.
5. Complete the task with `{"answer": ..., "answer_id": ..., "lessons": [...]}`. If Dispatch refuses the result
   (it doesn't fit the step's form), release the task for a person.

Seer writes nothing else in Dispatch.

```yaml
# In Dispatch's config
processes:
  diagnose:
    steps:
      - {name: think, title: "What is the most likely cause, and what should be checked first?", agent: seer, sla: 10m}
      - {name: decide, title: Decide what to do, role: ops, sla: 4h}
```
