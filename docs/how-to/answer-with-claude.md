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

Claude Sonnet costs half as much as Claude Opus. It starts well at `effort: medium`:

```yaml
provider: {type: anthropic, model: claude-sonnet-5-6, effort: medium}
```

## 4. Set the most it may cost

```yaml
spending: {monthly: 9}
```

Seer then never sends a request that could take the calendar month past $9. What it does when the limit is reached is under
[What the model may cost](../explanation/answers.md#what-the-model-may-cost).

Set a limit at Anthropic too, a little above Seer's, in case the key is ever used by something else. Give Seer a
[workspace](https://platform.claude.com/docs/en/manage-claude/workspaces#setting-workspace-limits) of its own in the Claude Console, make its key there, and set that
workspace's **Monthly spend limit** under **Spend limits**. Both count a month in UTC.

## 5. List who it must not name

```yaml
private: {people: ["Ann Lee", blee]}
```

Claude is told "person 1" instead of a name, and street addresses, coordinates, email addresses and phone numbers are left out. Seer finds most names by itself. List
everybody's anyway, with their sign-in names, for those that only stand in free text. More is under
[What a model isn't told](../explanation/answers.md#what-a-model-isnt-told).

## 6. Ask

```bash
seer -c seer.yaml ask "Why does the sump pump keep cycling?"
```

The answer cites the lessons it used by id. To let Claude look things up in the other pieces too, see
[Give Seer tools](give-seer-tools.md).
