# Configuration

One YAML file per node (`-c` or `$SEER_CONFIG`), then `SEER_*` environment variables.
`examples/seer.local.yaml` is a complete example.

```yaml
site: lake
store: "postgresql://seer@db/seer"       # or sqlite:///path
relay: {enabled: true, kinds: [kinds/]}
http:
  port: 8104
  token: "${SEER_TOKEN}"
  console: true                          # serve the terminal console at /; when false, / is the web page
  console_sign_in: true                  # a browser gives the token once to open it; SEER_CONSOLE_SIGN_IN
  console_person: adam                   # who it asks as; SEER_CONSOLE_PERSON
  console_act: false                     # whether a console opened without a sign-in or a token may ask and change lessons
  consoles: 8                            # how many can be open at once, about 80 MB each

provider: {type: anthropic, model: claude-opus-5-5, effort: high, max_tokens: 16000, fallbacks: true, max_steps: 12}
spending: {monthly: 9}                   # the most the model may cost in a calendar month, in dollars; no limit without it
private: {people: ["Ann Lee", blee], words: ["Old Mill"]}   # who and what a model is never told, beside what Seer finds by itself
lessons_per_answer: 5
dispatch: {url: "http://dispatch.local:8100", token: "${DISPATCH_TOKEN}", agent: seer, poll: 15s, recheck: 5m, learn: true}   # poll: how often to look while Dispatch's events aren't heard on Relay; recheck: while they are; learn: remember the lesson of each retrospective
lattice: {url: "http://lattice.local:8095", namespace: home, token: "${LATTICE_TOKEN}", timeout: 5}   # optional: pick lessons by what connects to what. A thing this namespace lacks is looked for in the others the token can read
sigint: {url: "http://sigint.local:8000", token: "${SEER_SIGINT_TOKEN}", timeout: 30}   # optional: draft alarms (needs lattice too), and read the tags that methods are given
helm: {url: "http://helm.local:8102", token: "${SEER_HELM_TOKEN}"}               # optional: which commands came before a case
relay_api: {url: "http://relay.local:8096", token: "${RELAY_TOKEN}"}             # optional: mode changes, settings and last values, and without dispatch which projects are exercises
investigate: {priority: normal, look_back: 24h, within: 1h, hourly: 12}          # look into each new case; off without it
draft_lessons: {priority: normal, within: 24h, hourly: 6}                        # draft a lesson from each closed case; off without it
dossier: {url: "http://dossier.lan:8106", token: "${DOSSIER_TOKEN}"}             # what documents say about a thing, for its page
draft_knowledge: {every: 1h, hourly: 4}                                         # draft what is known about a thing; off without it
methods:                                                                         # which calculations each project is offered
  field: {packages: [ops-os-oil-gas]}
  home: {without: [decline]}
neighbors:                               # MCP servers Seer reads while it answers; see Tools over the other pieces
  - {name: dispatch, url: "http://dispatch.local:8101/mcp", tools: [list_processes, get_case, open_cases, my_work]}
  - {name: helm, url: "http://helm.local:8103/mcp", token: "${SEER_HELM_TOKEN}", tools: [policies, preview, request_command, get_command, pending_commands]}
```

`${NAME}` in `http.token` reads the environment, and Seer won't start if it isn't set. `${NAME}` in the `token` of `dispatch`, `lattice`, `sigint`, `helm`, `relay_api` or a neighbor reads the environment, so secrets stay out of the file. So does it in `nats.password` and `nats.token`, where an unset variable is an error too. A variable has to be the whole value: with anything around it, or with a default, Seer won't start.

`investigate` turns on [looking into each case](../explanation/investigations.md), and needs `dispatch.url`:

| Key | Means |
|---|---|
| `priority` | The least a case needs: `low`, `normal`, `high` or `urgent` |
| `projects` | Only [these projects'](../explanation/answers.md#one-project-at-a-time) cases, such as `[home]`. Without it, every project's. Dispatch says whose a case is, by its site, and has to have the project. A look or a draft that someone asks for isn't held back |
| `look_back` | How long before the case commands, mode changes and changed settings count |
| `within` | A case that opened longer ago than this is left alone, such as those already open when you turn this on |
| `hourly` | The most cases in an hour that Seer looks into by itself, because each is a question to the model. A look that someone asks for doesn't count. The rest wait their turn while they are within `within` |

`spending` holds the model to a [monthly limit](../explanation/answers.md#what-the-model-may-cost):

| Key | Means |
|---|---|
| `monthly` | The most dollars in a calendar month, in UTC. A request that could go past it isn't sent. Without the section, what the model costs is counted and not limited |
| `prices` | Prices by model, for one Seer doesn't know or whose price changed, in dollars for a million tokens: `{claude-sonnet-5-6: {input: 2, output: 10, cache_read: 0.1}}` |

With `monthly`, Seer doesn't start on a model whose price it doesn't know, on a provider that doesn't count what it spends, or when one question may cost more.
`provider.max_tokens` can be 21000 at most.

`private` adds to [what a model isn't told](../explanation/answers.md#what-a-model-isnt-told). Seer finds most of it by itself:

| Key | Means |
|---|---|
| `people` | Names and sign-in names. List everybody in the house or on the crew, because a name that only ever stands in free text can't be told from other words |
| `not_people` | What Seer took for somebody's name and isn't one, such as the name of a team |
| `words` | Anything else to leave out, such as the name of a street written on its own |

`methods` says which [calculations](../explanation/methods.md#what-each-project-is-offered) each project is offered. `packages` are installed packages whose methods it
gets, and `without` the methods that make no sense there, of Seer's own or of those packages. A project that isn't named has Seer's own. Leave `methods` out and every project is offered
everything that is installed.

`draft_knowledge` turns on [drafting what is known](../explanation/knowledge.md) about a thing, and needs a provider with a model. `every` is how often
Seer looks for a new lesson or document, and `hourly` the most drafts it makes in an hour by itself. `dossier.url` gives it documents to go by, and is
enough on its own for Seer to notice when a page's document says something else. Dossier's token can be one that only reads.

`draft_lessons` turns on [drafting a lesson](../explanation/lessons.md#drafted-from-a-closed-case) from each case that closes, and needs `dispatch.url` and a
provider with a model:

| Key | Means |
|---|---|
| `priority` | The least a case needs |
| `projects` | Only [these projects'](../explanation/answers.md#one-project-at-a-time) cases, such as `[home]`. Without it, every project's. Dispatch says whose a case is, by its site, and has to have the project. A look or a draft that someone asks for isn't held back |
| `within` | A case that closed longer ago than this is left alone |
| `hourly` | The most cases in an hour that Seer asks the model about by itself. The rest wait their turn while they are within `within` |

| Variable | Sets |
|---|---|
| `SEER_CONFIG` | The config file. Seer doesn't start when it isn't there; leave it empty to run without one |
| `SEER_SITE`, `SEER_STORE`, `SEER_PORT` | `site`, `store`, `http.port` |
| `SEER_TOKEN` | `http.token`, the bearer token for the API |
| `OPS_OS_LINKS` | Where a person opens each piece's console, for the `0` key: `conn=:8110,relay=:8096`. The same value for every piece |
| `SEER_CONSOLE_SIGN_IN` | `http.console_sign_in`: `false` lets anyone who can reach Seer open the [console](console.md#in-the-browser) |
| `SEER_CONSOLE_PERSON` | `http.console_person` |
| `SEER_URL`, `SEER_PERSON` | The Seer that `seer` with no command opens, and who as |
| `SEER_NATS_URL` | `nats.servers`, and turns `relay.enabled` on |
| `ANTHROPIC_API_KEY` | The Anthropic provider's key, if not signed in with `ant auth login` |

An empty `SEER_TOKEN` is the same as an unset one: it never turns off the token the file asks for. To run without a token, leave `http.token` out of the file.
