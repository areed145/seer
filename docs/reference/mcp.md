# MCP server

```bash
seer mcp                                  # stdio
seer mcp --transport http --port 8105
claude mcp add seer -- seer mcp -c /etc/seer/seer.yaml
```

| Tool | Does |
|---|---|
| `ask` | Answer a question from lessons and the model |
| `search_lessons` | Lessons that bear on a question, best first |
| `add_lesson` | Remember something learned |
| `get_lesson` | One lesson |
