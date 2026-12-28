# Tools over the other pieces

Seer reasons over what the other pieces know by asking them. With `neighbors:` configured, the `anthropic` provider
works a tool loop over their MCP servers while it answers: it reads the case from Dispatch, an entity from Lattice, a
detector's view from Sigint, recent messages from Relay, and Helm's policies, and it can preview a command and ask for
it. Seer keeps none of what it reads; it keeps the answer and the list of calls it made.

```mermaid
flowchart LR
  Q[Question] --> M[Claude]
  M -- tool call --> T[Toolbox]
  T --> L[Lattice MCP]
  T --> G[Sigint MCP]
  T --> D[Dispatch MCP]
  T --> R[Relay MCP]
  T -- preview, then request --> H[Helm MCP]
  H -. waits for .-> P[A person's approval]
  T -- result --> M
  M --> A[Answer<br/><small>cites lessons and records,<br/>keeps its tool calls</small>]
```

## Configuring neighbors

```yaml
neighbors:
  - {name: dispatch, url: "http://lake-nuc:8101/mcp", tools: [list_processes, get_case, open_cases, my_work]}
  - name: helm
    url: "http://lake-nuc:8103/mcp"
    token: "..."                       # sent as a bearer token
    tools: [policies, preview, request_command, get_command, pending_commands]
```

| Field | Means |
|---|---|
| `name` | How the tools are named to the model: `<name>__<tool>`, such as `helm__preview` |
| `url` | The server's streamable HTTP endpoint (`<piece> mcp --transport http`) |
| `token` | Optional bearer token |
| `tools` | The tools Seer may call. Unset means only the tools the server marks read-only. |
| `timeout` | Seconds for each call (default 30) |

List read tools only, plus Helm's `preview` and `request_command`. A tool that is not listed is never offered to
the model, and a call to it is refused. A neighbor that can't be reached is skipped (Seer answers without it) and
shows under `unreachable` in `GET /api/info`; Seer tries it again after a restart.

Seer's own [methods](methods.md) are offered beside them as `method__<name>`, also without any neighbor. So no neighbor can be named
`method`.

## The loop

Claude gets the lessons, the question and its context (the case id and entities when there are any), and the
neighbors' tools. Each turn it may call several tools at once; Seer runs them together and returns every result in
one message, with failures marked as errors so Claude can work around them. After `max_steps` tool turns (default
12) the next turn must answer. Tool results longer than 20,000 characters are cut.

The prompt carries the rules learned from Fuzer's assistant: look things up rather than guess, say where each fact
came from, say what could not be found, lead with the answer and end with checks for the person responsible, and
never offer to do more (nobody can reply to an answer kept on a case).

Every answer keeps `steps`: each tool call with its arguments, whether it worked, and how long it took. A method's has its whole
`result` too. The
`agents.<site>.answer.given` event lists the tools used.

## Commands wait for a person

Seer never acts on equipment, and that is enforced in code, not left to the prompt. Helm runs a requested command at
once when its policy needs no approval, so before `request_command` reaches Helm, Seer calls Helm's `preview` with
the same command and sends the request only if the preview is allowed **and** the policy needs at least one person's
approval. Otherwise Claude is told why, and recommends the change in words instead. Requests go as `agent:seer`
with the case id, so the approver sees who asked and why.
