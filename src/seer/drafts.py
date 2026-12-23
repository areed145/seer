"""A sentence turned into a draft alarm for a person to check (areed145/relay#226).

"Tell me if the garage is open for an hour while we're away" becomes the same alarm the form in Conn makes. The model is
asked twice and does nothing else: which things the sentence names, and then what the form's fields are, where a reading can
only be one that Sigint has. In between Seer looks the things up, in Lattice and Sigint, so a draft never names something that
isn't there. What the sentence doesn't say is left out and listed as ``missing``; what Seer worded itself is ``guessed``.

The draft is Sigint's to keep. Seer saves it there as ``agent:<name>`` with the stage ``draft``, which watches nothing, and
Sigint refuses an agent anything more. One that doesn't come to a reading isn't saved: a person starts from what there is.
"""

from __future__ import annotations

import asyncio
import json
import re
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx

from .models import AlarmDraft

if TYPE_CHECKING:
    from .service import SeerService

THINGS = 6  # looked up for each name in the sentence
READINGS = 60  # offered to the model
LONGEST = 2000  # characters of a description

FIND = """A person describes an alarm they want on their site. List the physical things and places it is about, such as "garage
door" or "outdoor temperature", in the order they matter: the one the alarm is about first. Use the person's own words, two or
three at most for each, without what is wrong with it. What only says when it counts, such as being away or asleep, is not a
thing. List nothing when nothing is named."""

FILL = """You fill in the form for an alarm from a person's description. A person checks every field before it is turned on.

- Pick each condition's reading from the list by its key. Use null when none of them is what the person means: never settle for
  one that is merely close.
- kind: below or above a limit; on (on or open too long) and off (off or shut too long) only for a reading that is on or off,
  where on, open, wet or moving is 1; silent when the reading stops coming; falling or rising when it is heading for a limit.
- limit is in the reading's own unit; convert what the person said. Give null when they named no number, whatever seems usual.
- minutes: how long it has to last, or for falling and rising how far ahead to look. null when they didn't say.
- Several conditions only when the person joins them. An "unless" is a condition with not set to true. The first condition is what
  the alarm is about, and can't be a not.
- modes: only names from the list, when the person limits it to being home, away and so on.
- summary: what a page says when it goes off, at most ten words, plain, no exclamation.
- consequence (what happens if nobody acts) and response (what to do) only when the description says it or plainly means it.
- severity only when the person says how bad it is. respond_minutes only when they say how fast.
- guessed: the names of the fields you worded or chose without the person having said it. The summary doesn't count.
- left_out: what the person asked for that this form can't say, in their words, such as "after dark" with no such reading. Empty
  when nothing was."""

KINDS = ["below", "above", "on", "off", "silent", "falling", "rising"]
SEVERITIES = ["minor", "major", "severe"]
WHERE = ("namespace", "tag_scheme", "role_attribute")  # where in Lattice the readings were found
GUESSABLE = ["reading", "kind", "limit", "minutes", "modes", "consequence", "response", "severity", "respond_minutes"]


class DraftError(Exception):
    """A draft that couldn't be made: a piece Seer needs is away, or the model gave nothing to use."""


def _obj(**props: Any) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _maybe(kind: str) -> dict[str, Any]:
    return {"anyOf": [{"type": kind}, {"type": "null"}]}


FOUND = _obj(things={"type": "array", "items": {"type": "string"}})


def form(readings: list[str], modes: list[str]) -> dict[str, Any]:
    """The form's fields, with only the readings and the modes there are."""
    texts: dict[str, Any] = {"type": "string"}
    one = _obj(
        reading={"anyOf": [{"type": "string", "enum": readings}, {"type": "null"}]} if readings else {"type": "null"},
        kind={"type": "string", "enum": KINDS}, limit=_maybe("number"), minutes=_maybe("number"),
        **{"not": {"type": "boolean"}})
    return _obj(
        conditions={"type": "array", "items": one}, join={"type": "string", "enum": ["all", "any"]},
        modes={"type": "array", "items": {"type": "string", "enum": modes} if modes else {"type": "null"}},
        summary=texts, consequence=_maybe("string"), response=_maybe("string"),
        severity={"anyOf": [{"type": "string", "enum": SEVERITIES}, {"type": "null"}]}, respond_minutes=_maybe("number"),
        guessed={"type": "array", "items": {"type": "string", "enum": GUESSABLE}}, left_out=texts)


def lasts(minutes: Any) -> str | None:
    """Minutes as Sigint writes a duration, and as the form in Conn offers it."""
    if not isinstance(minutes, int | float) or isinstance(minutes, bool) or not 0 < minutes <= 31 * 1440:
        return None
    n = max(1, round(minutes))
    return f"{n // 1440}D" if n % 1440 == 0 else f"{n // 60}h" if n % 60 == 0 else f"{n}min"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "alarm"


def condition(c: dict[str, Any], reading: dict[str, Any] | None, missing: list[str]) -> dict[str, Any]:
    """One condition as Sigint has it. What it lacks is added to ``missing``."""
    kind, limit, lasting = c.get("kind"), c.get("limit"), lasts(c.get("minutes"))
    out: dict[str, Any] = {"entity": reading["entity"], "role": reading["role"]} if reading else {}
    if not reading:
        missing.append("reading")
    if kind == "silent":
        if lasting is None:
            missing.append("minutes")
        return out | ({"silent_after": lasting} if lasting else {})
    if kind in ("on", "off"):
        spec: dict[str, Any] = {"high" if kind == "on" else "low": 0.5, "holds": True}
        return out | {"limit": spec | ({"on_delay": lasting} if lasting else {})}
    if not isinstance(limit, int | float) or isinstance(limit, bool):
        missing.append("limit")
        return out
    if kind in ("falling", "rising"):
        if lasting is None:
            missing.append("minutes")
        return out | {"forecast": {"low" if kind == "falling" else "high": limit} | ({"horizon": lasting} if lasting else {})}
    return out | {"limit": {"low" if kind == "below" else "high": limit} | ({"on_delay": lasting} if lasting else {})}


def rows_of(got: dict[str, Any]) -> list[dict[str, Any]]:
    """The conditions filled in, with what the alarm is about first: that can't be a not."""
    return sorted((c for c in got.get("conditions") or [] if isinstance(c, dict)), key=lambda c: bool(c.get("not")))


def first_of(got: dict[str, Any]) -> dict[str, Any] | None:
    """The first condition in the form's words. An alarm can't say "above" without a limit, and the form can."""
    c = next(iter(rows_of(got)), None)
    return {"kind": c.get("kind"), "limit": c.get("limit"), "lasting": lasts(c.get("minutes"))} if c else None


def alarm_of(got: dict[str, Any], readings: dict[str, dict[str, Any]], modes: list[str]) -> tuple[dict[str, Any], list[str]]:
    """What the model filled in, as one alarm in Sigint's words, and the form's fields that are still missing. The model's word is
    taken for nothing that can be checked: a reading or a mode that wasn't offered counts as missing."""
    missing: list[str] = []
    rows = rows_of(got)
    parts = [(c, condition(c, readings.get(str(c.get("reading"))), missing)) for c in rows]
    alarm: dict[str, Any] = {"stage": "draft"}
    if not parts:
        missing.append("reading")
    elif len(parts) == 1:
        alarm |= parts[0][1]
        if parts[0][0].get("not"):
            missing.append("kind")
    else:
        leaves = []
        for c, p in parts:
            if "forecast" in p or "silent_after" in p:  # Sigint joins limits only
                missing.append("kind")
            leaf = {k: v for k, v in p.items() if k in ("entity", "role")} | p.get("limit", {})
            leaves.append({"not": leaf} if c.get("not") else leaf)
        alarm |= {k: v for k, v in parts[0][1].items() if k == "entity"}
        alarm["conditions"] = {"any" if got.get("join") == "any" else "all": leaves}
    first = readings.get(str(rows[0].get("reading"))) if rows else None
    alarm |= {k: first[k] for k in WHERE if first and first.get(k)}
    for k in ("summary", "consequence", "response"):
        if isinstance(got.get(k), str) and got[k].strip():
            alarm[k] = got[k].strip()
    if got.get("severity") in SEVERITIES:
        alarm["severity"] = got["severity"]
    if within := lasts(got.get("respond_minutes")):
        alarm["respond_within"] = within
    if only := [m for m in got.get("modes") or [] if m in modes]:
        alarm["modes"] = only
    missing += [k for k, has in (("summary", "summary"), ("consequence", "consequence"), ("response", "response"),
                                 ("severity", "severity"), ("respond_minutes", "respond_within")) if has not in alarm]
    return alarm, [*dict.fromkeys(missing), "who"]  # Dispatch says who hears, and that is a person's to say


class Drafter:
    """Drafts alarms, reading Lattice and Sigint through the service's own links."""

    def __init__(self, svc: SeerService) -> None:
        self.svc, self.me = svc, f"agent:{svc.cfg.dispatch.agent}"

    async def alarm(self, text: str) -> AlarmDraft:
        said = text.strip()
        if not said:
            raise ValueError("say what the alarm is for")
        if len(said) > LONGEST:
            raise ValueError(f"a description is at most {LONGEST} characters")
        cfg = self.svc.cfg
        if not cfg.lattice.url or not cfg.sigint.url:
            raise DraftError("Seer needs lattice.url and sigint.url in its config to draft an alarm")
        first = await self.svc.fill(FIND, f"Description: {said}", FOUND)
        names = [n.strip() for n in first.data.get("things") or [] if isinstance(n, str) and n.strip()][:4]
        found, modes = await asyncio.gather(self._readings(names), self._modes())
        keyed = {f"r{i}": r for i, r in enumerate(found, 1)}
        seen = ("role", "unit", "steps", "now", "low", "high")
        lines = [json.dumps({"key": k, "thing": r["name"]} | {x: r[x] for x in seen if r.get(x) is not None}, ensure_ascii=False)
                 for k, r in keyed.items()]
        ask = "\n\n".join(["Readings, with what each is now and was in the last day (steps: it is only ever on or off):\n"
                           + ("\n".join(lines) or "none were found"),
                           f"Modes: {', '.join(modes) or 'none'}", f"Description: {said}"])
        got = await self.svc.fill(FILL, ask, form(list(keyed), modes))
        alarm, missing = alarm_of(got.data, keyed, modes)
        guessed = [g for g in dict.fromkeys(got.data.get("guessed") or []) if g in GUESSABLE and g not in missing]
        draft = AlarmDraft(text=said, alarm=alarm, missing=missing, model=got.model, guessed=guessed, first=first_of(got.data),
                           left_out=str(got.data.get("left_out") or "").strip(),
                           usage={k: first.usage.get(k, 0) + got.usage.get(k, 0) for k in ("input_tokens", "output_tokens")})
        if "reading" not in missing:
            draft.id, draft.note = await self._save(alarm)
        return draft

    async def _get(self, piece: str, path: str, **params: Any) -> Any:
        link = getattr(self.svc.cfg, piece)
        try:
            r = await self.svc.links.client(link.url, link.token, link.timeout).get(path, params=params)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            raise DraftError(f"{piece.capitalize()} can't be read: {e}") from e

    async def _readings(self, names: list[str]) -> list[dict[str, Any]]:
        """The readings of the things in Lattice that fit the names, a name's best fits first."""
        space = self.svc.cfg.lattice.namespace

        async def things(name: str) -> list[dict[str, Any]]:
            words = re.findall(r"\w+", name.lower())
            pages = [await self._get("lattice", f"/api/ns/{quote(space, safe='')}/entities", q=name, limit=100)]
            if not (pages[0] or {}).get("entities") and len(words) > 1:  # no one thing has all of it in its name
                pages = await asyncio.gather(*(self._get("lattice", f"/api/ns/{quote(space, safe='')}/entities", q=w, limit=100)
                                               for w in words if len(w) > 2))
            rows = {e["id"]: str(e.get("name") or e["id"]) for p in pages for e in (p or {}).get("entities") or []}
            fits = {i: sum(w in n.lower() for w in words) for i, n in rows.items()}
            return [{"id": i, "name": rows[i]} for i in sorted(rows, key=lambda i: (-fits[i], len(rows[i]), rows[i]))[:THINGS]]

        each = {t["id"]: t for ts in await asyncio.gather(*map(things, names)) for t in ts}
        got = await asyncio.gather(*(self._get("sigint", "/ops/readings", entity=i, namespace=space) for i in each))
        roles = {(g["entity"], r["role"]): r | {k: g.get(k) for k in ("entity", "name", *WHERE)}  # an alarm watches a role
                 for g in got if g for r in g["readings"]}
        return list(roles.values())[:READINGS]

    async def _modes(self) -> list[str]:
        """The names of the operating modes any site has. None from a Sigint older than modes."""
        return list(dict.fromkeys(m for s in await self._get("sigint", "/ops/modes") or [] for m in s.get("modes") or []))

    async def _save(self, alarm: dict[str, Any]) -> tuple[str, str | None]:
        """Keep it in Sigint, under an id nobody has. Returns the id and what Sigint says it still needs."""
        link, base = self.svc.cfg.sigint, slug(alarm.get("summary") or "alarm")
        assert link.url is not None
        http = self.svc.links.client(link.url, link.token, link.timeout)
        for n in range(1, 21):
            alarm_id = base if n == 1 else f"{base}-{n}"
            try:
                if (await http.get(f"/ops/alarms/{alarm_id}")).status_code != 404:
                    continue
                r = await http.put(f"/ops/alarms/{alarm_id}", params={"by": self.me}, json=alarm)
            except httpx.HTTPError as e:
                raise DraftError(f"Sigint didn't keep the draft: {e}") from e
            if r.status_code == 409:  # somebody took it meanwhile
                continue
            if r.status_code >= 400:
                raise DraftError(f"Sigint didn't keep the draft: {r.text[:300]}")
            return alarm_id, r.json().get("note") or None
        raise DraftError(f"Sigint has too many alarms called {base}")
