# Options

When something breaks there is often more than one way to respond: start it again from here, send someone, or wait. Seer works out what
each one is expected to cost, so that a person can compare them before choosing. The numbers come from
[a method](methods.md), not from a model.

```mermaid
flowchart LR
  S[Sigint] -- "what the alarm loses" --> D[Dispatch<br/><small>the case's loss,<br/>the step's estimates</small>]
  D --> M[compare_options] --> C[Conn<br/><small>side by side</small>]
  C -- "a person chooses" --> D
  D -- "the step it opens" --> W[Whoever does it,<br/>or a request to Helm]
```

## What is counted

An option costs what doing it costs, plus what is lost until it works. If it may fail, what follows counts too, by the chance that it does.

> A plant loses $1,000 an hour. Starting it from here is free, takes about an hour and works six times in ten. Otherwise a mechanic comes, for
> $900 and four hours. Starting it is expected to cost 1,000 + 0.4 × 4,900 = $2,960, and sending the mechanic at once $4,900.

| It says | Which is |
|---|---|
| `expected` | `spent` and `lost` together, on average |
| `low` | It works at once, in the shortest time |
| `high` | All fails that can, and each takes longest |
| `holds_from`, `holds_to` | Between which losses the cheapest option stays the cheapest |

The estimates are the site's own, written on the step [in Dispatch](https://areed145.github.io/dispatch/explanation/processes/#what-each-option-costs),
and shown beside the result.

## What it doesn't do

- **It doesn't choose.** It says which costs least. Money isn't everything, so the `risk` of that one is said in the same breath.
- **It never prices what isn't safe now.** The step in Dispatch says
  [which alarms make an option unsafe](https://areed145.github.io/dispatch/explanation/processes/#what-isnt-safe-now). While one of them is on, the option has
  `unsafe` and no total, and so does one that falls back on it (`falls_back_on`). The answer begins with why.
- **It doesn't guess.** The loss is what the case's alerts say now, or what the site expects (`loses` on the step) until they say as much, and
  `losing_said_by` tells which. When neither says, there is no total, only which option is cheapest below and above some loss. An option without an
  estimate is listed and not compared. A loss in another unit than the step's is refused.
- **It calls no winner when it is close.** Two options within 10% of each other are too close to call on cost.
- **It takes the loss to stay as it is,** and every option to end all of it. An option that brings half of it back isn't something it can say yet.
- **It keeps nothing.** The loss changes, so it is worked out each time. Dispatch keeps what was decided, with the numbers it went by.
