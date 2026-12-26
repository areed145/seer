# Looking into each case

With [`investigate`](../reference/configuration.md) set, Seer looks into every case as it opens in Dispatch, without waiting to be
asked, so that whoever picks it up starts with the facts and a few causes to check. It asks Dispatch for new cases every
`dispatch.poll`, takes the most urgent first, and looks into each one once. A person or an agent can ask for another look with `POST
/investigations`.

It is advice. Seer changes nothing in any piece, requests no command, and leaves the case's steps alone.

## First the facts

Seer gathers the evidence itself, with the same checks for every case. The model has no part in this.

| Kind | From | What |
|---|---|---|
| `alarm`, `joined` | Dispatch | What the alarm said, its record's usual cause, and the alarms that joined the case |
| `upstream` | Lattice, Dispatch | What this depends on, and whether that has a case too |
| `command` | Helm | Commands in the `look_back` before, those to connected things first |
| `mode` | Relay | Changes of the site's operating mode |
| `setting` | Relay | Changes to a setup, a page rule or a process |
| `value` | Relay | The last values of what the case is about, with their quality |
| `other case`, `past case` | Dispatch | What else was open when it opened, or had closed in the hour before, at the same site first, and earlier cases about the same thing, false alarms marked |
| `lesson` | Seer | The [lessons that apply](answers.md#which-lessons-and-why) |

Each line has the id of its record, so a person can open it. That nothing was found is a line too, because it can rule a cause out. A
piece that couldn't be read is listed in `unread` instead, and never counts as nothing found.

## Then the causes

The provider gets those lines and nothing else, and names up to four possible causes, the likeliest first. Each has a verdict:

| Verdict | Means |
|---|---|
| `validated` | The evidence shows that it happened and explains the case |
| `invalidated` | The evidence rules it out |
| `inconclusive` | Everything else, with what a person could `check` to settle it |

Seer holds the model to the evidence. Lines that don't exist are dropped, and a verdict that rests on no line, or only on the alarm
itself, becomes `inconclusive`: an alarm says what is wrong and not why. Whether the lines really support the cause is still the
model's judgment, which is why they are always shown.

When no model can answer (the `echo` provider, no key, or a model that is away twice), the case gets the facts, with a `note` that
nobody weighed them.

## Where it goes

Seer keeps the investigation, and publishes each cause as `agents.<site>.hypothesis.posted` on the case's `correlation`, so it is part of
the case's history. Conn shows it on the case's page.
