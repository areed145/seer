<div class="hero" markdown>

<p class="hero-eyebrow"><a href="#ops-os">Part of Ops OS</a></p>

![Seer logo](assets/logo.svg){ .hero-logo }

# Seer

<p class="hero-tag">Reasoning over every piece, and a memory of what was learned.</p>

</div>

<div class="principle" markdown>

**Seer owns reasoning over the other pieces, and memory of lessons.** **It owns nothing about any state the other
pieces own.**

[The guiding principle and what's in scope](explanation/scope.md)

</div>

Every case that gets closed teaches something: the make-up valve sticks after the night setback, a twenty-minute
rise after defrost is normal, the smart plug's clock drifts after a power cut. Without a place to keep those, the
next person (or agent) starts from zero.

Seer keeps them as **lessons**, tied to Lattice entities, and gives **answers** that draw on them, through a model
**provider** (Claude, or an offline one that needs no model). It works **agent steps** in Dispatch processes, and it
reads everything else from the piece that owns it. It never acts on equipment.

<div class="grid cards" markdown>

-   :material-book-open-variant: **Lessons**

    ---

    What was learned, tagged, tied to Lattice entities and to the case it came from, and searchable.

    [Lessons](explanation/lessons.md)

-   :material-message-question-outline: **Answers that cite**

    ---

    The lessons that bear on a question go to the model; the answer cites the ones it used.

    [Answers and providers](explanation/answers.md)

-   :material-robot-outline: **Agent steps**

    ---

    Seer works Dispatch's `agent:seer` queue: claim, answer, complete, with the answer on the task.

    [Agent steps in Dispatch](explanation/dispatch.md)

-   :material-power-plug-outline: **Providers as plug-ins**

    ---

    Claude through the Anthropic SDK, or `echo` for tests and running offline.

    [Answers and providers](explanation/answers.md#providers)

</div>

## Quick start

```bash
pip install "seer-agents[all] @ git+https://github.com/areed145/seer"
seer demo                                       # three lessons and a question, no model needed
seer -c examples/seer.local.yaml serve          # terminal console on http://localhost:8104
```

## Part of Ops OS { #ops-os }

Seer is one of the seven pieces of **Ops OS**, a small operating system of services where each piece owns one
question:

| Piece | Owns |
|---|---|
| [Lattice](https://areed145.github.io/lattice/) | What things exist, which records are the same thing, and how they connect |
| [Relay](https://areed145.github.io/relay/) | How the pieces reach each other: events on NATS, requests over HTTP |
| [Sigint](https://areed145.github.io/sigint/) | What's normal, what changed, why, and what comes next |
| [Dispatch](https://areed145.github.io/dispatch/) | Who does what about it, and by when |
| [Helm](https://areed145.github.io/helm/) | Changing the world safely, with approvals, interlocks, limits and a record of every command |
| **Seer** (this one) | Reasoning over the other pieces, and memory of lessons |
| [Conn](https://areed145.github.io/conn/) | One screen over all of it |

The pieces connect through Relay, with events on NATS and requests over HTTP, never by importing each other's code.
Lattice ids are the only keys they share.

How they work together, with one alert followed end to end: [Ops OS architecture](https://areed145.github.io/relay/ops-os/).

Seer reads each piece from its owner: cases and tasks from Dispatch, alerts from Sigint, entities from Lattice and
messages from Relay. It works `agent:seer` tasks in Dispatch, suggests changes to equipment only as Helm requests a
person approves, and publishes its answers on Relay as `agents.<site>.*`. Conn shows its answers and forwards a
person's question.
