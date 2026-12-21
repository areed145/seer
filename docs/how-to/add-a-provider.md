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
- `Reply` also takes `usage` (token counts) and `steps` (tool calls), which are kept on the answer.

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
