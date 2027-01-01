# Work Dispatch tasks

A Dispatch step with `agent: seer` opens a task in the `agent:seer` queue. Seer claims it, answers the task's title
as a question with the case as context, and completes it.

## 1. Give the process an agent step

In Dispatch's config:

```yaml
processes:
  diagnose:
    steps:
      - {name: think, title: "What is the most likely cause, and what should be checked first?", agent: seer, sla: 10m}
      - {name: decide, title: Decide what to do, role: ops, sla: 4h}
```

## 2. Point Seer at Dispatch

In Seer's config:

```yaml
dispatch: {url: "http://dispatch.local:8100", token: "${DISPATCH_TOKEN}", agent: seer, poll: 15s}
```

## 3. Run the worker

```bash
seer -c seer.yaml serve     # the API and consoles, and the worker
seer -c seer.yaml worker    # or only the worker
```

When Dispatch says on Relay that there is a task, and every `recheck` (5 minutes) in case it missed that, Seer reads `GET /work?for=agent:seer`, claims each task, answers and completes it with
`{"answer": ..., "answer_id": ..., "lessons": [...]}`. If Dispatch refuses the result because it doesn't fit the
step's form, Seer releases the task for a person. See [Agent steps in Dispatch](../explanation/dispatch.md).
