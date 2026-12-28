# Command line

```
seer [-c CONFIG] [--url URL] [--person NAME] [--tab TAB] [--read-only] [--no-splash]   # the terminal console
seer [-c CONFIG] serve | mcp | ask | draft | draft-process | investigate | lesson | method | worker | demo
```

With no command, `seer` opens the [terminal console](console.md) on the Seer at `--url` (default `$SEER_URL`, else this
machine's port in the config), with `SEER_TOKEN` as its token. It needs the `tui` extra.

| Option | Means |
|---|---|
| `--person kate` | Who you are, kept on what you ask (default `$SEER_PERSON`) |
| `--tab lessons` | Open on that tab: `home`, `answers`, `lessons` or `drafts` |
| `--read-only` | Only show things: don't ask or change lessons |
| `--no-splash` | Skip the banner |

| Command | Does |
|---|---|
| `serve` | Run Seer and, if configured, the Dispatch worker and the look into each new case, and serve the terminal console at `/`, the web page at `/web` and the [HTTP API](api.md). `--host`, `--port` |
| `mcp` | Run the [MCP server](mcp.md). `--transport stdio` or `http`, `--port` |
| `ask QUESTION` | Ask, and print the answer. `-e ENTITY` for each Lattice id it is about |
| `draft TEXT` | Turn a sentence into a [draft alarm](../explanation/drafts.md) in Sigint, and print it with what is missing |
| `draft-process PROCESS TEXT` | Turn a sentence into a [draft change to a process](../explanation/drafts.md#how-cases-are-worked) in Dispatch, and print its steps |
| `investigate CASE` | [Look into a case](../explanation/investigations.md) in Dispatch, by its id, and print the causes and the evidence |
| `lesson TITLE BODY` | Remember a lesson. `-t TAG` and `-e ENTITY`, each as often as needed |
| `options CASE` | [Compare the options](../explanation/options.md) at the open step of a case in Dispatch by what each costs. `--json` prints all of it, with what went in |
| `method [NAME] [FILE] [--project P]` | List the [calculations](../explanation/methods.md), show what one takes, or run it on a JSON file of its inputs (`-` for standard input). `--project` keeps to those that a project is offered. `--json` prints the whole result. It ends with 1 when the method can't answer |
| `worker` | Only work Dispatch tasks sent to `agent:<name>` |
| `demo` | Three lessons and a question, in memory, with no model |
