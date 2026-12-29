# Add a provider

A provider is the model behind Seer's answers. Seer ships `echo` and `anthropic`; this guide adds another as a
plug-in.

## 1. Write the class

A provider takes its options from `provider:` in the config (everything but `type`), has a `name`, and one async
method, `answer(question, lessons, context, *, tools=None)`, that returns a `Reply`:

```python
from typing import Any

from seer.models import Lesson
from seer.providers import Reply


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str = "llama3", url: str = "http://localhost:11434", **_: Any) -> None:
        self.model, self.url = model, url

    async def answer(self, question: str, lessons: list[Lesson], context: dict[str, Any], *,
                     tools: Any = None) -> Reply:
        prompt = "\n".join(f"[{x.id}] {x.title}: {x.body}" for x in lessons) + "\n\n" + question
        text = ...  # call the model with the prompt
        cited = [x.id for x in lessons if x.id in text]
        return Reply(text, self.model, cited)
```

- `cited` lists the lesson ids the answer used. Keep only ids that were really given.
- `tools` is the neighbors' toolbox; a provider without tool use can ignore it.
- People are `person 1`, `person 2` in all that a provider is given ([why](../explanation/answers.md#what-a-model-isnt-told)). Leave them so: Seer writes the names
  again.
- `Reply` also takes `usage` (token counts) and `steps` (tool calls), which are kept on the answer.

### Draft too

A provider that can make a model answer in JSON can also have `fill(task, text, schema)`. It lets Seer
[draft alarms](../explanation/drafts.md); without it Seer only answers.

```python
    async def fill(self, task: str, text: str, schema: dict[str, Any]) -> Filled:
        data = ...  # task is the system prompt, text the person's; data must fit the JSON Schema
        return Filled(data, self.model)
```

Raise `seer.providers.CannotFill` when the model is away, refuses, or gives something that doesn't fit.

### Count what it costs

A provider that costs money has a `spending` attribute, None to begin with, which Seer sets, and `most(request)`, the most that a request of so many bytes can cost in
millionths of a dollar. It calls `spending.ask(model, most)` before each request and `spending.answered(id, tokens)` after it, or `not_sent(id)` or
`unanswered(id)` when there is no answer. `AnthropicProvider._send` shows how. Without them Seer won't start with
[`spending.monthly`](../explanation/answers.md#what-the-model-may-cost).

## 2. Register it

```toml
[project.entry-points."seer.providers"]
ollama = "seer_ollama:OllamaProvider"
```

## 3. Use it

```yaml
provider: {type: ollama, model: llama3}
```

Tests never call a real model: test a provider with a fake client, the way Seer's own tests do.
