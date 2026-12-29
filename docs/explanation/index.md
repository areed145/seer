# How it works

```mermaid
flowchart LR
  Q[Question<br/><small>person, agent, Dispatch task</small>] --> S[Search lessons<br/><small>words + entities</small>]
  S --> P[Provider<br/><small>Claude or echo</small>]
  P <-- MCP tools --> N[Lattice, Sigint, Dispatch,<br/>Relay, Helm]
  P --> A[Answer<br/><small>cites lessons</small>]
  A --> R[(Relay<br/>agents.site.answer.given)]
  D[(Dispatch<br/>agent:seer queue)] -- claim --> W[Worker] --> Q
  A -- complete task --> D
  C[A closed case] -. a person accepts .-> L[(Lessons)]
  L --> S
```

- [Principle and scope](scope.md)
- [Lessons](lessons.md): what Seer remembers and how it finds it.
- [What is known](knowledge.md): a page for each thing, as it stands now.
- [Answers and providers](answers.md): how an answer is made, and the model behind it.
- [Methods](methods.md): the calculations Seer can run, and why no model does the math.
- [Options](options.md): what each way to respond to a case is expected to cost.
- [Looking into each case](investigations.md): the facts and the possible causes Seer puts on a case as it opens.
- [Tools over the other pieces](tools.md): how Seer reads the other pieces while it answers, and why a command
  always waits for a person.
- [Agent steps in Dispatch](dispatch.md): Seer as a worker in a process.
