# What is known about a thing

A [lesson](lessons.md) comes from one event. What is known is where things stand now: a page for each thing in Lattice, made of short
statements, such as how it normally runs, a quirk it has, or what was tried and whether it helped. Seer drafts it, a person accepts it, and
answers cite it.

## Where it comes from

With [`draft_knowledge`](../reference/configuration.md) set, Seer looks every hour at each thing that has a lesson or a page. When a lesson or a document
about it is new or changed, it gathers:

- the lessons about it
- its closed cases in Dispatch, and what people decided on them
- what documents in Dossier say about it: passages, notes, rows and connections. A tag on a drawing only names it, so that isn't used
- what the page rests on already

The model is asked once which statements to add, change or take out, and which lines each rests on. Seer holds it to those lines: a statement
that rests on none is thrown away. What couldn't be read is listed on the draft.

Ratings, settings and readings stay where they are kept. A statement says which document or lesson gives one.

## A person accepts it

**A draft isn't known.** No answer or investigation uses it. A person can accept it, put a change in their own words, leave some out, or decline it.
Seer refuses an agent or a service. After a decline, Seer drafts about that thing again only when there is something new to go by, and tells the
model what was declined and why.

Drafts wait under **Changes** in the [console](../reference/console.md) and at `GET /drafts/knowledge`. `POST /drafts/knowledge` drafts about any thing now, also
one that has no lesson yet.

## When it no longer holds

A statement is **in doubt** when a lesson it rests on was changed or removed, or a document no longer says what it said. A new version that says the
same changes nothing, and neither does Dossier being away. Seer sees a changed lesson at once and a document at its next look.

An answer that uses such a statement is told so. The doubt goes away when a person accepts a change to it, or says that it still holds: then what
failed is dropped and their word takes its place. Every version a person made is kept, at `GET /knowledge/{entity}/versions`.

## In answers

A question about a thing gets everything on its page. The answer cites a statement by its id, such as `[stm_01ABC]`, and its `known` lists what was on
hand and what it cited. A [look into a case](investigations.md) has the statements as evidence. A new lesson can't rest on them alone.

## Not yet

- Pages are about single things. What is true of every thing of a kind has no page yet.
- When two things are merged in Lattice, the page of the one that goes isn't moved to the other.
- A thing about which there are more than 500 facts in Dossier gets no lines from documents, and the draft says so.
