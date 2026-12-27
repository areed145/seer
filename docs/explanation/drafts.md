# Drafts

"Tell me if the garage is open for an hour while we're away" becomes a draft alarm in Sigint: the same thing a person
makes with Conn's form, as far as the sentence goes. A person checks it and turns it on.

```mermaid
flowchart LR
  T[A sentence] --> A[Model: which things<br/>is it about?]
  A --> L[Seer looks them up:<br/>Lattice, then Sigint]
  L --> B[Model: fill in the form,<br/>from these readings only]
  B --> C[Seer checks it and lists<br/>what is missing]
  C --> D[Draft in Sigint]
  D --> P[A person checks it<br/>and turns it on]
```

The model is asked twice and is given no tools. Seer does the looking up, so:

- **A draft names only what is there.** The model picks each reading from a list of the ones Sigint has. When none fits,
  the reading is missing, the draft isn't saved, and the person picks one in the form.
- **A draft stays with its sensor.** It names the sensor itself, not the device and a role such as `temperature`, which can
  go to another sensor when one is added or taken away. When Sigint can't watch the sensor by itself, the draft names the
  device, and `left_out` says so.
- **What the sentence doesn't say stays open.** A limit nobody named is `missing`, not filled in with a usual one. What
  Seer worded or chose itself is `guessed`, so the person knows what to look at. Who hears about it is always the person's
  to say, in Dispatch.
- **What the alarm doesn't say is `left_out`,** such as "after dark" when nothing measures the light, a condition for which no
  reading was found, or a trend joined to another condition, which Sigint can't do.

Seer looks in the one namespace in `lattice.namespace`, at up to 20 things for each name in the sentence.

## How cases are worked

"After triage, have ops check the house within 30 minutes" becomes a draft change to a process in Dispatch, the same one a person
makes in Conn's picture of it. This takes one call to the model, which sees the steps there are and who can do one:

- **Only what the sentence names changes.** The model lists steps to add, change, move or take out, and Seer makes those
  changes. Every other step stays as it was, forms included.
- **Only people, roles and agents that Dispatch knows can be given a step.** Anyone else is `left_out`, and the step's `who` is
  `missing`.
- **What the sentence doesn't say of a new step is `missing`:** who does it, how long they have, and where it goes, which is last until a person moves it. An agent's step also needs
  someone it goes to when time runs out.
- **What steps can't say is `left_out`,** such as a step only at night.
- **It goes on from Seer's own draft,** so a second sentence adds to the first. A draft that a person made or edited is theirs:
  Seer doesn't start until it is turned on or dropped.

## What Seer can't do

Seer saves the draft as `agent:<name>`. A draft watches nothing, and Sigint refuses an agent that tries to turn one on or
to change an alarm that runs. The refusal is Sigint's, so it doesn't depend on what a model says.

It is the same in Dispatch: no case follows a draft, and Dispatch refuses an agent that tries to turn one on, to go back to the
site's steps, or to replace a person's draft.

Give Seer a token of its own in Sigint's and in Dispatch's `callers`, named `agent:seer`, so that they know the drafts are Seer's.

## What it costs

Two calls to the model for an alarm, one for a process. The `echo` provider has no model, so it can't draft; everything else about
making an alarm works without Seer.
