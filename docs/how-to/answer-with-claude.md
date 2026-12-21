# Answer with Claude

The example config uses the `echo` provider, which lists matching lessons with no model. To answer with Claude:

## 1. Install the SDK

```bash
pip install "seer-agents[anthropic] @ git+https://github.com/areed145/seer"
```

## 2. Sign in

On the machine that runs Seer, sign in with `ant auth login`, or set `ANTHROPIC_API_KEY` in its environment. Keep the
key out of the config file.

## 3. Choose the provider

```yaml
provider: {type: anthropic, model: claude-opus-5-5, effort: high, max_tokens: 16000, fallbacks: true}
```

The defaults are `claude-opus-5-5`, adaptive thinking, `effort: high` and server-side refusal fallbacks, so a declined
request is retried on a fallback model inside the same call.

## 4. Ask

```bash
seer -c seer.yaml ask "Why does the sump pump keep cycling?"
```

The answer cites the lessons it used by id. To let Claude look things up in the other pieces too, see
[Give Seer tools](give-seer-tools.md).
