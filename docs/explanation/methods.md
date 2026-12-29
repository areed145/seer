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
| `against_baseline` | How far something runs off how it ran while clean, at the same conditions | A filter's pressure drop at its flow, a house's heating at the outdoor temperature |
| `before_and_after` | Whether something changed when a change was made, or whether that can be chance | Energy use around a new setting, a pump around its repair |
| `against_peers` | Which of several alike is out of line with the others | One gate's cooling unit among twenty |
| `agreement` | Whether two instruments on the same thing agree, and whether they drift apart | Two meters on one line |
| `replace_when` | How often to replace something that wears out, by what a planned and an unplanned replacement cost | Belts, batteries |
| `spares` | How many spares to keep while a new one takes its time to come | Igniters, valves |
| `compare_options` | What each way to respond is expected to cost, with what is lost until it works, and the loss at which another is cheaper | [The options on a case](options.md) |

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

## Comparisons go by days

`against_baseline`, `before_and_after` and `agreement` compare days, not readings, because a thousand readings of one warm afternoon say one
thing. Days that follow each other are often alike too, as weather is, so they count for less. That keeps chance from looking like a
finding, but not fully: where each day is much like the one before, more than one in ten of these flags can still be chance. Compare
longer times then, or name what moves it as a driver.

They show that something is different, not why. `failure_history` gives the shape and life that `replace_when` takes, and that one refuses
when the failures don't clearly come from wear.

## What each project is offered

One Seer can serve several projects, and an oil well's decline is no use in a house. A site's [setup](../reference/configuration.md) says which packages of methods
a project gets, and which methods it leaves out, of Seer's own or of a package it has. An answer or an investigation offers the model only the methods of the project it is about. When
nobody can say which project that is, it offers what every project has. Seer doesn't know which trade a method belongs to: that is in the setup.

## Where the inputs come from

Seer keeps the method, and the inputs stay with their owners. A series is either `readings`, or a `tag` that Seer reads from Sigint
(`sigint.url`), at most 31 days back: then no model copies numbers. Put the site in front, as in `plant/P-101.flow`: when a site has a
historian of its own, Sigint otherwise finds only the tags that something watches. Sigint thins a long series, so Seer takes what each tag last
said in every thousandth of the time. A baseline from longer ago has to be given as readings. Limits, curves and dates are given by whoever asks, or found by the model in the other pieces.

## Sigint or Seer

Sigint watches: it judges every reading as it comes, and an alarm needs nobody to ask. Seer works something out when a person, a
case or a model asks. Sigint keeps its own forecasts, lost production and virtual well tests, because it alarms on them. When a
result of Seer's should raise an alarm, Sigint has to watch it. That link isn't built yet.
