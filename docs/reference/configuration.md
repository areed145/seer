# Configuration

One YAML file per node (`-c` or `$SEER_CONFIG`), then `SEER_*` environment variables.
`examples/seer.local.yaml` is a complete example.

```yaml
site: lake
store: "postgresql://seer@db/seer"       # or sqlite:///path
relay: {enabled: true, kinds: [kinds/]}
http: {port: 8104, token: "..."}

provider: {type: anthropic, model: claude-opus-5-5, effort: high, max_tokens: 16000, fallbacks: true, max_steps: 12}
lessons_per_answer: 5
dispatch: {url: "http://dispatch.local:8100", token: "${DISPATCH_TOKEN}", agent: seer, poll: 15s}
lattice: {url: "http://lattice.local:8095", namespace: home, token: "${LATTICE_TOKEN}", timeout: 5}   # optional: pick lessons by what connects to what
neighbors:                               # MCP servers Seer reads while it answers; see Tools over the other pieces
  - {name: dispatch, url: "http://dispatch.local:8101/mcp", tools: [list_processes, get_case, open_cases, my_work]}
  - {name: helm, url: "http://helm.local:8103/mcp", token: "${SEER_HELM_TOKEN}", tools: [policies, preview, request_command, get_command, pending_commands]}
```

`${NAME}` in the `token` of `dispatch`, `lattice` or a neighbor reads the environment, so secrets stay out of the file.

| Variable | Sets |
|---|---|
| `SEER_CONFIG` | The config file |
| `SEER_SITE`, `SEER_STORE`, `SEER_PORT` | `site`, `store`, `http.port` |
| `SEER_TOKEN` | `http.token`, the bearer token for the API |
| `SEER_NATS_URL` | `nats.servers`, and turns `relay.enabled` on |
| `ANTHROPIC_API_KEY` | The Anthropic provider's key, if not signed in with `ant auth login` |
