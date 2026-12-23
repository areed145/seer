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
- **What the sentence doesn't say stays open.** A limit nobody named is `missing`, not filled in with a usual one. What
  Seer worded or chose itself is `guessed`, so the person knows what to look at. Who hears about it is always the person's
  to say, in Dispatch.
- **What the alarm doesn't say is `left_out`,** such as "after dark" when nothing measures the light, a condition for which no
  reading was found, or a trend joined to another condition, which Sigint can't do.

Seer looks in the one namespace in `lattice.namespace`, at up to 20 things for each name in the sentence.

## What Seer can't do

Seer saves the draft as `agent:<name>`. A draft watches nothing, and Sigint refuses an agent that tries to turn one on or
to change an alarm that runs. The refusal is Sigint's, so it doesn't depend on what a model says.

Give Seer a token of its own in Sigint's `callers`, named `agent:seer`, so that Sigint knows the drafts are Seer's.

## What it costs

Two calls to the model for each sentence. The `echo` provider has no model, so it can't draft; everything else about
making an alarm works without Seer.
