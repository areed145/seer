# Getting started

## Install

```bash
pip install "seer-agents[all] @ git+https://github.com/areed145/seer"
```

## Try it offline

```bash
seer demo
seer -c examples/seer.local.yaml lesson "Sump pump short-cycles" "The float switch sticks; clean it first." -t pump
seer -c examples/seer.local.yaml ask "Why does the sump pump keep cycling?"
```

The example config uses the `echo` provider: it lists the lessons that match, with no model and no key.

## Answer with Claude

```yaml
provider: {type: anthropic, model: claude-opus-5-5, effort: high}
```

Sign in with `ant auth login` (or set `ANTHROPIC_API_KEY`) on the machine that runs Seer.

## Work Dispatch tasks

```yaml
dispatch: {url: "http://dispatch.local:8100", token: "${DISPATCH_TOKEN}", agent: seer, poll: 15s}
```

`seer serve` then also works tasks that Dispatch sends to `agent:seer`; `seer worker` runs only that.

## Connect another agent

```bash
claude mcp add seer -- seer mcp -c /etc/seer/seer.yaml
```
