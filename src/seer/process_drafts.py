"""A sentence turned into a draft of how cases are worked, for a person to check (areed145/dispatch#66).

"After triage, have ops check the house within 30 minutes" becomes a change to a process's steps. The model is asked once and
has no tools: it is shown the steps there are and who can do one, and says which steps to add, change, move or take out. Seer
makes those changes itself, so a step the sentence doesn't name stays word for word as it was. Nobody is offered that Dispatch
doesn't know. What the sentence doesn't say of a new step is ``missing``, and what the model chose itself is ``guessed``.

The draft is Dispatch's to keep. Seer saves it there as ``agent:<name>``. No case follows a draft, and Dispatch refuses an agent
anything more, a draft in place of a person's own included.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx

from .drafts import LONGEST, DraftError, _maybe, _number, _obj, slug
from .models import ProcessDraft

if TYPE_CHECKING:
    from .service import SeerService

PATIENCE = 15.0  # seconds for each answer from Dispatch
YEAR = 366 * 1440  # minutes, the longest Dispatch takes
FIRST = "(first)"  # before every step
WHOEVER = "whoever has the case"
STAYS = "nobody else"
DOES = ["change", "move", "add", "remove"]  # in the order they are made, whatever the order they are listed in
MAY_GUESS = ["who", "minutes", "late"]

TASK = """A person says how the steps of a process should change. A process is the list of steps every new case goes through,
one after the other. List the changes that make it so. A person checks them before any case follows them.

- Only change what the person asks for. A step you don't list stays exactly as it is.
- do: add a new step, change what a step says, move it, or remove it.
- step: the name of the step to change, move or remove. null for a new one.
- after: the step that a new or moved step comes after, or "(first)". New steps with the same after stay in the order you list
  them. null when you change or remove one.
- title: what is to be done, short, in the person's words, such as "Check the house". For a change, null unless it is reworded.
- who: pick from the list. A role is whoever holds it at the time. "whoever has the case" is the person who accepted it. For a
  change, null when it stays. For a new step, null when the person didn't say, or named someone who isn't in the list.
- minutes: how long they have. 0 for no limit, only when the person says so. null when they didn't say, or when it stays.
- late: the role it goes to when time runs out, or "nobody else" when it is to stay with them. null when the person didn't
  say, or when it stays.
- about: the person's own words for this change.
- guessed: which of who, minutes and late you chose without the person having said it.
- left_out: what the person asked for that steps can't say, in their words, such as a step only at night, two steps at the same
  time, or somebody who isn't in the list. Empty when nothing was."""


class TakenError(DraftError):
    """Someone else's change is in the way, and it is theirs to settle."""


def form(steps: list[str], who: list[str], roles: list[str]) -> dict[str, Any]:
    """The changes a model can ask for, with only the steps, people and roles there are."""

    def one_of(names: list[str]) -> dict[str, Any]:
        return {"anyOf": [{"type": "string", "enum": names}, {"type": "null"}]}

    change = _obj(
        do={"type": "string", "enum": DOES}, step=one_of(steps), after=one_of([FIRST, *steps]), title=_maybe("string"),
        who=one_of(who), minutes=_maybe("number"), late=one_of([STAYS, *roles]), about={"type": "string"},
        guessed={"type": "array", "items": {"type": "string", "enum": MAY_GUESS}})
    return _obj(changes={"type": "array", "items": change}, left_out={"type": "string"})


def spell(minutes: float) -> str:
    """Minutes as Dispatch writes a duration, and as the form in Conn offers it."""
    n = max(1, round(minutes))
    return f"{n // 1440}d" if n % 1440 == 0 else f"{n // 60}h" if n % 60 == 0 else f"{n}m"


def _text(x: Any, most: int = 200) -> str:
    said = x.encode("utf-8", "ignore").decode() if isinstance(x, str) else ""  # half an emoji can't be sent on
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", said)).strip()[:most].strip()


def _list(x: Any) -> list[Any]:
    return x if isinstance(x, list) else []


def _fill(step: dict[str, Any], c: dict[str, Any], who: dict[str, dict[str, str]], roles: list[str]) -> list[str]:
    """Put what a change says into the step. Returns the fields it says something about."""
    said = []
    if title := _text(c.get("title")):
        step["title"] = title
        said.append("title")
    if str(c.get("who")) in who:
        for k in ("role", "person", "agent"):
            step.pop(k, None)
        step |= who[c["who"]]
        said.append("who")
    minutes: Any = c.get("minutes")
    if _number(minutes) and 0 <= minutes <= YEAR:
        step.pop("sla", None)
        if minutes:
            step["sla"] = spell(minutes)
        said.append("minutes")
    if c.get("late") == STAYS or c.get("late") in roles:
        step.pop("escalate_to", None)
        if c["late"] != STAYS:
            step["escalate_to"] = c["late"]
        said.append("late")
    return said


def apply(steps: list[dict[str, Any]], got: dict[str, Any], who: dict[str, dict[str, str]], roles: list[str],
          taken: set[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """The steps with the changes made, what was done to each, and what couldn't be, in the person's words. The model's word is
    taken for nothing that can be checked. ``taken`` are names a new step can't have.

    Steps are moved before new ones are put in and taken out last, so a new step lands after the one it names wherever that goes,
    and in the place of one it replaces."""
    steps = [dict(s) for s in steps]
    done: list[dict[str, Any]] = []
    out: list[str] = []
    last: dict[str, str] = {}  # the step that the next one with the same `after` follows

    def at(name: Any) -> int | None:
        return next((i for i, s in enumerate(steps) if s["name"] == name), None)

    def take(i: int) -> dict[str, Any]:
        step = steps.pop(i)
        for after in [a for a, name in last.items() if step["name"] in (a, name)]:
            del last[after]
        return step

    def put(step: dict[str, Any], after: str) -> None:
        here = at(last.get(after, after))
        steps.insert(0 if here is None else here + 1, step)
        last[after] = step["name"]

    changes = [c for c in _list(got.get("changes")) if isinstance(c, dict)]
    out += [_text(c.get("about")) or "one more change" for c in changes if c.get("do") not in DOES]
    for c in sorted((c for c in changes if c.get("do") in DOES), key=lambda c: DOES.index(c["do"])):
        do, about, after = c.get("do"), _text(c.get("about")), str(c.get("after") or "")
        note: dict[str, Any] = {"do": do, "step": None, "about": about, "missing": [], "guessed": []}
        there = after == FIRST or at(after) is not None
        i = at(c.get("step"))
        long = _number(c.get("minutes")) and c["minutes"] > YEAR
        if do == "add" and (title := _text(c.get("title")) or about):
            base = slug(title)
            name = next(n for k in range(1, 1000) if (n := base if k == 1 else f"{base}-{k}") not in taken)
            taken.add(name)
            step = {"name": name, "title": title}
            said = _fill(step, c, who, roles)
            # who it goes to when time runs out is only asked where it can't be turned on without: an agent's step
            note["missing"] = [k for k in ("who", "minutes", *(["late"] if "agent" in step else [])) if k not in said]
            if there:
                put(step, after)
            else:
                steps.append(step)
                note["missing"].append("place")
        elif do == "change" and i is not None:
            name, was = steps[i]["name"], dict(steps[i])
            said = _fill(steps[i], c, who, roles)
            if steps[i] == was:
                if not said or long:
                    out.append(about or f"a change to {was.get('title') or name}")
                continue
        elif do == "move" and i is not None and there and after != c["step"]:
            name, said, was_at = steps[i]["name"], [], [s["name"] for s in steps]
            put(take(i), after)
            if [s["name"] for s in steps] == was_at:
                continue
        elif do == "remove" and i is not None and len(steps) > 1:
            name, said = take(i)["name"], []
            done = [d for d in done if d["step"] != name]
        else:
            out.append(about or f"one more change ({do})")
            continue
        lost = [k for k in ("who", "late") if c.get(k) is not None and k not in [*said, *note["missing"]]]
        if do in ("add", "change") and lost:  # it named someone who wasn't offered
            out.append(f"{' and '.join(lost)} ({about})" if about else " and ".join(lost))
        if long:
            out.append(f"a time longer than a year ({about})" if about else "a time longer than a year")
        note["step"] = name
        note["guessed"] = [g for g in MAY_GUESS if g in _list(c.get("guessed")) and g in said]
        done.append(note)
    return steps, done, out


class ProcessDrafter:
    """Drafts changes to a process, reading Dispatch and saving them there."""

    def __init__(self, svc: SeerService) -> None:
        self.svc, self.link = svc, svc.cfg.dispatch

    async def draft(self, process: str, text: str) -> ProcessDraft:
        said = text.encode("utf-8", "ignore").decode().strip()
        if not said:
            raise ValueError("say what should change")
        if len(said) > LONGEST:
            raise ValueError(f"a description is at most {LONGEST} characters")
        if not self.link.url:
            raise DraftError("Seer needs dispatch.url in its config to draft a process")
        where = f"/api/processes/{quote(process, safe='')}"
        p, held = await asyncio.gather(self._ask("GET", where), self._ask("GET", "/api/on-call"))
        if not p.get("can_change"):
            raise ValueError(f"the steps of {process} can't be changed: they are built in, or a plug-in's")
        old = p.get("draft")
        if old and not str(old.get("by") or "").startswith("agent:"):
            raise TakenError(f"{old['by']} has a draft of it: turn that on or drop it first")
        steps: list[dict[str, Any]] = (old or p)["steps"]
        roles = {str(r["role"]): [str(x) for x in r.get("people") or []] for r in held}
        roles |= {s[k]: [] for s in [*p["steps"], *steps] for k in ("role", "escalate_to") if s.get(k) and s[k] not in roles}
        people = {x for r in roles.values() for x in r} | {s["person"] for s in [*p["steps"], *steps] if s.get("person")}
        agents = {s["agent"] for s in [*p["steps"], *steps] if s.get("agent")}
        who: dict[str, dict[str, str]] = {WHOEVER: {}} | {f"{kind}:{n}": {kind: n} for kind, names in (
            ("role", roles), ("person", sorted(people)), ("agent", sorted(agents))) for n in names}
        ask = "\n\n".join([
            f"The process: {process}. {p.get('description') or ''}".strip(),
            "Its steps now, in order:\n" + "\n".join(json.dumps({k: v for k, v in s.items() if k != "form"} | (
                {"form": "they fill in a form"} if s.get("form") else {}), ensure_ascii=False) for s in steps),
            "Who can do a step:\n" + "\n".join(
                k + (f" (now: {', '.join(roles[v['role']])})" if roles.get(v.get("role", "")) else "") for k, v in who.items()),
            f"The person says: {said}"])
        got = await self.svc.fill(TASK, ask, form([s["name"] for s in steps], list(who), list(roles)))
        site = (p.get("changed") or {}).get("site_steps") or []
        new, changes, out = apply(steps, got.data, who, list(roles), {s["name"] for s in [*p["steps"], *steps, *site]})
        if left := _text(got.data.get("left_out"), 1000):
            out.insert(0, left)
        draft = ProcessDraft(text=said, process=process, saved=False, steps=new, changes=changes, left_out="; ".join(out),
                             version=p["version"], model=got.model, usage=got.usage)
        if new != steps:
            plan = await self._ask("PUT", where, params={"version": p["version"], "by": f"agent:{self.link.agent}"},
                                   json={"steps": new, "stage": "draft"})
            draft.saved, draft.version = True, plan["version"]
            draft.problems, draft.warnings = plan.get("problems") or [], plan.get("warnings") or []
        return draft

    async def _ask(self, method: str, path: str, **more: Any) -> Any:
        assert self.link.url is not None
        try:
            r = await self.svc.links.client(self.link.url, self.link.token, PATIENCE).request(method, path, **more)
            if r.status_code < 400:
                return r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise DraftError(f"Dispatch didn't answer: {e or type(e).__name__}") from e
        try:
            why = r.json()["detail"]
        except (ValueError, KeyError, TypeError):
            why = r.text
        why = str(why)[:300]
        if r.status_code == 404:
            raise LookupError(why)
        if r.status_code == 409:
            raise TakenError(why)
        if r.status_code == 422:
            raise ValueError(f"Dispatch can't keep these steps: {why}")
        raise DraftError(f"Dispatch didn't {'keep the draft' if method == 'PUT' else 'answer'}: {why}")
