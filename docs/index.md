<div class="hero" markdown>

![Seer logo](assets/logo.svg){ .hero-logo }

# Seer

<p class="hero-tag">Reasoning over every piece, and a memory of what was learned.</p>

</div>

<div class="principle" markdown>

**Seer owns reasoning over the other pieces, and memory of lessons.** **It owns nothing about any state the other
pieces own.**

[The guiding principle and what's in scope](how-it-works/scope.md)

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

    [Lessons](how-it-works/lessons.md)

-   :material-message-question-outline: **Answers that cite**

    ---

    The lessons that bear on a question go to the model; the answer cites the ones it used.

    [Answers and providers](how-it-works/answers.md)

-   :material-robot-outline: **Agent steps**

    ---

    Seer works Dispatch's `agent:seer` queue: claim, answer, complete, with the answer on the task.

    [Agent steps in Dispatch](how-it-works/dispatch.md)

-   :material-power-plug-outline: **Providers as plug-ins**

    ---

    Claude through the Anthropic SDK, or `echo` for tests and running offline.

    [Answers and providers](how-it-works/answers.md#providers)

</div>

## Quick start

```bash
pip install "seer-agents[all] @ git+https://github.com/areed145/seer"
seer demo                                       # three lessons and a question, no model needed
seer -c examples/seer.local.yaml serve          # API and console on http://localhost:8104
```
