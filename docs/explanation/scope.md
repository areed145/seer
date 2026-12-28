# Principle and scope

!!! abstract "The guiding principle"
    **Seer owns reasoning over the other pieces, and memory of lessons.** **It owns nothing about any state the other
    pieces own.**

## Deciding where something goes

Ask these in order. The first "yes" decides.

1. **Is it what a thing is or how things connect?** Lattice. Seer asks Lattice.
2. **Does something have to watch it all the time** (abnormal behavior, a forecast that raises an alert)? Sigint. Seer can explain a Sigint alert
   and [draft an alarm](drafts.md) for a person to turn on; it doesn't raise alerts.
3. **Is it a case, a task, an owner or a due date?** Dispatch. Seer works tasks given to it and writes its answer on
   the task.
4. **Is it a change to equipment?** Helm. Seer may preview and request a command; a person approves it.
5. **Is it getting a message there?** Relay.
6. **Is it reasoning over what the pieces know, or remembering what was learned** (lessons, answers, [looks into a case](investigations.md), retrieval,
   providers), or a [calculation](methods.md) run for a question (a decline, a remaining life)? **It belongs in Seer.** Its inputs
   stay with their owners, and the result is kept only on the answer that rests on it.

A shorter test: *if deleting Seer's database would lose it, it must be a lesson, an answer or an investigation; anything else belongs
to another piece.*

## Outside Seer

| Belongs elsewhere | Where |
|---|---|
| The asset hierarchy, which records are the same pump | Lattice |
| Detecting that the boiler is behaving oddly | Sigint |
| The case about the boiler, its tasks and SLA | Dispatch |
| Closing the make-up valve | Helm, with a person's approval |
| Readings over time | The time series store |
| Calculations that only one trade needs | A package that brings [methods](../how-to/add-a-method.md) |
