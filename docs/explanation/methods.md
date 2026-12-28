# Methods

A method is a calculation: how fast a rate declines, how far a pump runs below its maker's curve, how long until a wall is too
thin. Each is plain, tested code that gives the same answer every time. A model may pick one and explain what it found. It never
does the math.

```mermaid
flowchart LR
  Q[A question] --> M[Model]
  M -- "picks a method,<br/>names its inputs" --> R[Method]
  G[Sigint] -- readings of a tag --> R
  R -- "result, range, basis<br/>or what is missing" --> M
  M --> A[Answer<br/><small>keeps the whole result</small>]
```

## What there is

| Method | Says | For example |
|---|---|---|
| `decline` | Whether the latest rate is where its own decline puts it, what it will be on a date, and when it falls to a lowest rate | A well's tests |
| `against_curve` | How far a machine runs off its maker's curve, at the same x | A pump's head at its flow |
| `remaining_life` | When a worsening condition reaches its limit, and whether that is before the next planned stop | Vibration, a filter's pressure drop, a wall's thickness |
| `failure_history` | How often things of a kind fail, whether that is changing, and whether they wear out | Gate bridges, a house's sump pumps |

`GET /methods` lists them with the practice each follows, when it holds and what it needs. None knows what it is about: what only
an oilfield or an airport needs is [a package of its own](../how-to/add-a-method.md).

## Rules every method keeps

- **It refuses instead of estimating.** With too few readings, or when it doesn't apply, `refused` is set and `says` tells what is
  missing. There is no value.
- **A range goes with every forecast,** two-sided 90 %. When the readings scatter too much to show a trend, `remaining_life` gives no
  date.
- **It says how it was worked out.** `standard`, `basis`, and `used`: where the readings came from, how many, the first and the last.
- **It has a worked example** whose answer is known without the code. The tests check each one.
- **It keeps and changes nothing.** The result is kept on the answer that rests on it, in `steps`.

## Where the inputs come from

Seer keeps the method, and the inputs stay with their owners. A series is either `readings`, or a `tag` that Seer reads from Sigint
(`sigint.url`), at most 31 days back: then no model copies numbers. Sigint thins a long series, so Seer takes what each tag last
said in every thousandth of the time. Limits, curves and dates are given by whoever asks, or found by the model in the other pieces.

## Sigint or Seer

Sigint watches: it judges every reading as it comes, and an alarm needs nobody to ask. Seer works something out when a person, a
case or a model asks. Sigint keeps its own forecasts, lost production and virtual well tests, because it alarms on them. When a
result of Seer's should raise an alarm, Sigint has to watch it. That link isn't built yet.
