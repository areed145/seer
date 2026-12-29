# MCP server

```bash
seer mcp                                  # stdio
seer mcp --transport http --port 8105
claude mcp add seer -- seer mcp -c /etc/seer/seer.yaml
```

| Tool | Does |
|---|---|
| `list_projects` | The [projects](../explanation/answers.md#one-project-at-a-time) there are answers and lessons of |
| `ask` | Answer a question from lessons and the model. `project` is for one about no entity or case |
| `draft_alarm` | Turn a sentence into a [draft alarm](../explanation/drafts.md) in Sigint, for a person to check |
| `draft_process` | Turn a sentence into a [draft change to a process](../explanation/drafts.md#how-cases-are-worked) in Dispatch, for a person to check |
| `investigate_case` | [Look into a case](../explanation/investigations.md): what changed before it, and what could have caused it, with the evidence |
| `case_investigations` | What Seer already found about a case, newest first |
| `list_methods` | The [calculations](../explanation/methods.md) Seer can run, each with its inputs, an example and the `projects` that are offered it. `project` keeps to one |
| `run_method` | Run one, with `project` only if that project is offered it. It gives a result with its range and basis, or says what is missing |
| `search_lessons` | Lessons that bear on a question, best first, all or of one `project` |
| `lessons_for_case` | What earlier cases taught that bears on a Dispatch case, each with why it was picked |
| `options_for_case` | What each option at the open step of a Dispatch case [is expected to cost](../explanation/options.md), from the site's own estimates |
| `draft_lesson` | Draft what a closed case taught, for a person to accept, which no agent can |
| `get_knowledge` | [What is known](../explanation/knowledge.md) about a thing, by its Lattice id, or null |
| `draft_knowledge` | Draft what is known about a thing, for a person to accept, which no agent can |
| `lesson_drafts` | The drafts that wait for a person. They aren't lessons yet |
| `add_lesson` | Say what you learned. It is a draft, in no answer, until a person accepts it |
| `get_lesson` | One lesson |
