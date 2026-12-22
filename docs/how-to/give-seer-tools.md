# Give Seer tools

With `neighbors:` configured, the `anthropic` provider works a tool loop over the other pieces' MCP servers while it
answers. Seer keeps none of what it reads.

## 1. Serve each piece's MCP over HTTP

On each piece, run its MCP server with the streamable HTTP transport, such as `dispatch mcp --transport http`.

## 2. List the neighbors and their tools

```yaml
neighbors:
  - {name: dispatch, url: "http://lake-nuc:8101/mcp", tools: [list_processes, get_case, open_cases, my_work]}
  - name: helm
    url: "http://lake-nuc:8103/mcp"
    token: "${SEER_HELM_TOKEN}"
    tools: [policies, preview, request_command, get_command, pending_commands]
```

List read tools only, plus Helm's `preview` and `request_command`. A tool that is not listed is never offered to the
model, and a call to it is refused. Leave `tools` unset to offer only the tools the server marks read-only.

Give Seer a token of its own in Helm's config, so its requests are recorded as `agent:seer`'s and it can never approve
one ([Know who is calling](https://areed145.github.io/helm/how-to/sign-in/)):

```yaml
http:
  callers: [{name: "agent:seer", token: "${SEER_HELM_TOKEN}"}]
```

## 3. Check

```bash
curl localhost:8104/api/info -H "Authorization: Bearer $SEER_TOKEN"
```

A neighbor that can't be reached shows under `unreachable`; Seer answers without it and tries again after a restart.
Every answer keeps its tool calls in `steps`.

Seer only sends a Helm request when the preview is allowed and the policy needs at least one person's approval. See
[Tools over the other pieces](../explanation/tools.md).
