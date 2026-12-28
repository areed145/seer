# Gaps

What Seer doesn't cover yet, and the questions still open. Gaps that span pieces are on the
[Ops OS gaps](https://areed145.github.io/relay/ops-os/gaps/) page.

## Not covered yet

- **Not tested against a real model or the real pieces.** The Anthropic provider is tested against a fake client, and
  the tool loop against in-process MCP servers ([relay#27](https://github.com/areed145/relay/issues/27)).
- **No real case on record.** Seer runs at the lake house with the `echo` provider, which lists
  lessons and can't draft, because it has no model. It doesn't look into cases there by itself, and no `diagnose` step sends it
  one ([relay#31](https://github.com/areed145/relay/issues/31)).
- **An investigation is one question.** Seer gathers the same evidence for every case and asks the model once; it doesn't follow a
  lead, look at readings over time or read a manual. It looks once, as the case opens, and again only when asked.
- **No Lattice tools.** Seer reads Lattice over HTTP to draft an alarm and to see what a case depends on. Lattice has no MCP
  server, so the model can't look up an entity while it answers
  ([relay#26](https://github.com/areed145/relay/issues/26)).
- **Drafts haven't met a real model.** Whether what Seer drafts, of a lesson or of what is known about a thing, is worth a person's time is only known once one runs
  ([relay#28](https://github.com/areed145/relay/issues/28)). An agent can still add a lesson over MCP with nobody's approval.
- **What is known is about one thing at a time.** Nothing holds what is true of every thing of a kind, and a page stays behind when its thing is
  merged into another in Lattice ([relay#599](https://github.com/areed145/relay/issues/599)).
- **Few methods.** There are four, and Fuzer has 69 ([relay#514](https://github.com/areed145/relay/issues/514)). A result can't raise an
  alarm, because Sigint can't watch it yet.
- **Keyword search only.** No embeddings, and no readers for manuals and procedures
  ([relay#29](https://github.com/areed145/relay/issues/29)).
- **No evals.** A change of model or prompt isn't measured before it ships
  ([relay#30](https://github.com/areed145/relay/issues/30)).

## Open questions

- Should Helm itself hold every command an agent requests for a person, whatever the policy says? Seer checks
  this before it asks (by previewing), but a check in Helm would also cover other agents and a policy changing
  between the preview and the request.
- Should answers be kept forever, or for a retention period like Relay's streams?
- One Seer per site, or one at the hub reading every site through Relay?
