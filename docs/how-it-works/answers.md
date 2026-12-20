# Answers and providers

`ask` finds up to `lessons_per_answer` lessons for the question (and its entities), gives them to the provider with
any context, and keeps the answer: its text, the lessons it cited, the model, token usage, who asked and the case it
was for. Every answer is published on Relay as `agents.<site>.answer.given`.

## Providers

| Type | Does |
|---|---|
| `echo` | No model: lists the lessons that matched. Free, offline and deterministic; the tests use it. |
| `anthropic` | Claude through the official Anthropic SDK |

The `anthropic` provider defaults to `claude-opus-5-5` with adaptive thinking, `effort: high` and server-side refusal
fallbacks (`fallbacks: "default"`), so a declined request is retried on a fallback model inside the same call. It asks
the model to cite lessons by id, and keeps only ids that were really given. A refusal is recorded as "Seer could not
answer this question."

A provider type is a plug-in under `seer.providers`: a class with `async answer(question, lessons, context) -> Reply`.

```toml
[project.entry-points."seer.providers"]
local = "seer_ollama:OllamaProvider"
```
