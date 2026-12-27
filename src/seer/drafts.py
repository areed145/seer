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

THINGS = 20  # looked up for each name in the sentence
READINGS = 25  # offered to the model for each name
AT_ONCE = 8  # questions to Sigint
LONGEST = 2000  # characters of a description

FIND = """A person describes an alarm they want on their site. List the physical things and places it is about, such as "garage
door" or "outdoor temperature", in the order they matter: the one the alarm is about first. Use the person's own words, two or
three at most for each, without what is wrong with it. What only says when it counts, such as being away or asleep, is not a
thing. List nothing when nothing is named."""

FILL = """You fill in the form for an alarm from a person's description. A person checks every field before it is turned on.

- about: the person's own words for each condition, such as "the porch is over 90".
- Pick each condition's reading from the list by its key. Use null when none of them is what the person means: never settle for
  one that is merely close.
- kind: below or above a limit; on (on or open too long) and off (off or shut too long) only for a reading that is on or off,
  where on, open, wet or moving is 1. When the reading has "on_is" and "off_is", go by those: a lock can be on when it is locked.
  silent when the reading stops coming; falling or rising when it is heading for a limit.
- limit is in the reading's own unit; convert what the person said. Give null when they named no number, whatever seems usual.
- minutes: how long it has to last, or for falling and rising how far ahead to look. null when they didn't say.
- Several conditions only when the person joins them. An "unless" is a condition with not set to true. The first condition is what
  the alarm is about, and can't be a not.
- modes: only names from the list, when the person limits it to being home, away and so on.
- summary: what a page says when it goes off, at most ten words, plain, no exclamation.
- consequence (what happens if nobody acts) and response (what to do) only when the description says it or plainly means it.
- severity only when the person says how bad it is. respond_minutes only when they say how fast.
- guessed: the names of the fields you worded or chose without the person having said it, a condition's own with the condition.
  The summary doesn't count.
- left_out: what the person asked for that this form can't say, in their words, such as "after dark" with no such reading. Empty
  when nothing was."""

KINDS = ["below", "above", "on", "off", "silent", "falling", "rising"]
SEVERITIES = ["minor", "major", "severe"]
WHERE = ("namespace", "tag_scheme", "role_attribute")  # where in Lattice the readings were found
IN_ONE = ["reading", "kind", "limit", "minutes"]  # the fields of one condition
IN_ALL = ["modes", "consequence", "response", "severity", "respond_minutes"]
NEEDS_TIME = ("silent", "falling", "rising")
OTHER = {"below": "above", "above": "below", "on": "off", "off": "on"}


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
        about=texts,
        reading={"anyOf": [{"type": "string", "enum": readings}, {"type": "null"}]} if readings else {"type": "null"},
        kind={"type": "string", "enum": KINDS}, limit=_maybe("number"), minutes=_maybe("number"),
        guessed={"type": "array", "items": {"type": "string", "enum": IN_ONE}}, **{"not": {"type": "boolean"}})
    return _obj(
        conditions={"type": "array", "items": one}, join={"type": "string", "enum": ["all", "any"]},
        modes={"type": "array", "items": {"type": "string", "enum": modes} if modes else {"type": "null"}},
        summary=texts, consequence=_maybe("string"), response=_maybe("string"),
        severity={"anyOf": [{"type": "string", "enum": SEVERITIES}, {"type": "null"}]}, respond_minutes=_maybe("number"),
        guessed={"type": "array", "items": {"type": "string", "enum": IN_ALL}}, left_out=texts)


def lasts(minutes: Any) -> str | None:
    """Minutes as Sigint writes a duration, and as the form in Conn offers it."""
    if not isinstance(minutes, int | float) or isinstance(minutes, bool) or not 0 < minutes <= 31 * 1440:
        return None
    n = max(1, round(minutes))
    return f"{n // 1440}D" if n % 1440 == 0 else f"{n // 60}h" if n % 60 == 0 else f"{n}min"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40].strip("-") or "alarm"


def _number(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def conditions_of(got: dict[str, Any], readings: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """The conditions in the form's words, each with what is ``missing`` or ``guessed`` in it, and what had to be left out, in
    the person's. The first is what the alarm is about. Only when nothing was found is there one without a reading. The model's
    word is taken for nothing that can be checked: a reading that wasn't offered is no reading."""
    rows: list[dict[str, Any]] = []
    out: list[str] = []
    for c in got.get("conditions") or []:
        if not isinstance(c, dict):
            continue
        kind, limit, minutes = c.get("kind"), c.get("limit"), c.get("minutes")
        kind = kind if kind in KINDS else None
        limit = limit if _number(limit) and kind not in ("on", "off", "silent") else None
        said = str(c.get("about") or "").strip()
        row = {"reading": readings.get(str(c.get("reading"))), "kind": kind, "limit": limit, "lasting": lasts(minutes),
               "not": bool(c.get("not")), "at_once": minutes == 0 and kind not in NEEDS_TIME,
               "about": said, "guessed": [g for g in c.get("guessed") or [] if g in IN_ONE]}
        if row["lasting"] is None and isinstance(minutes, int | float) and minutes > 1:
            out.append(f"a time longer than 31 days ({said})" if said else "a time longer than 31 days")
        rows.append(row)
    rows.sort(key=lambda r: r["not"])  # what it is about can't be a not
    keep = [r for r in rows if r["reading"]] or rows[:1]
    if len(keep) > 1:  # Sigint joins limits only
        keep = [r for r in keep if r["kind"] not in NEEDS_TIME] or keep[:1]
    main = rows[0] if rows and not rows[0]["not"] else None
    if main and main is not keep[0] and (keep[0]["not"] or got.get("join") != "any"):
        keep = [main]  # what is left without what it is about would be another alarm
    out += [r["about"] or "one more condition" for r in rows if not any(r is k for k in keep)]
    if keep and keep[0]["not"]:  # it is about something not being so: the same as its opposite being so
        first = keep[0]
        first |= {"not": False, "kind": OTHER.get(str(first["kind"])), "guessed": [*first["guessed"], "kind"]}
    for r in keep:
        has = {"reading": r["reading"], "kind": r["kind"], "minutes": r.pop("at_once") or r["lasting"],
               "limit": r["kind"] in ("on", "off", "silent") or r["limit"] is not None}
        r["missing"] = [k for k in IN_ONE if has[k] is None or has[k] is False]
        r["guessed"] = [g for g in dict.fromkeys(r["guessed"]) if g not in r["missing"]]
    return keep, out


def wrong_of(c: dict[str, Any]) -> dict[str, Any]:
    """When one condition is so, as Sigint has it. Empty as long as something it can't do without is missing."""
    kind, limit, lasting = c["kind"], c["limit"], c["lasting"]
    if kind == "silent":
        return {"silent_after": lasting} if lasting else {}
    if kind in ("falling", "rising"):
        toward = "low" if kind == "falling" else "high"
        return {"forecast": {toward: limit, "horizon": lasting}} if lasting and limit is not None else {}
    side = "low" if kind in ("below", "off") else "high"
    if kind in ("on", "off"):
        spec: dict[str, Any] = {side: 0.5, "holds": True}
    elif kind is None or limit is None:
        return {}
    else:
        spec = {side: limit}
    return {"limit": spec | ({"on_delay": lasting} if lasting else {})}


def alarm_of(got: dict[str, Any], rows: list[dict[str, Any]], modes: list[str]) -> tuple[dict[str, Any], list[str]]:
    """What the model filled in, as one alarm in Sigint's words, and the form's fields that are still missing."""
    alarm: dict[str, Any] = {"stage": "draft"}
    at = [{k: c["reading"][k] for k in ("entity", "role")} if c["reading"] else {} for c in rows]
    if rows and rows[0]["reading"]:
        alarm |= {k: rows[0]["reading"][k] for k in ("entity", *WHERE) if rows[0]["reading"].get(k)}
    if len(rows) == 1:
        alarm |= at[0] | wrong_of(rows[0])
    elif rows:
        leaves = [a | wrong_of(c).get("limit", {}) for a, c in zip(at, rows, strict=True)]
        alarm["conditions"] = {"any" if got.get("join") == "any" else "all": [
            {"not": x} if c["not"] else x for x, c in zip(leaves, rows, strict=True)]}
    for k in ("summary", "consequence", "response"):
        if isinstance(got.get(k), str) and got[k].strip():
            alarm[k] = got[k].strip()
    if got.get("severity") in SEVERITIES:
        alarm["severity"] = got["severity"]
    if within := lasts(got.get("respond_minutes")):
        alarm["respond_within"] = within
    if only := [m for m in got.get("modes") or [] if m in modes]:
        alarm["modes"] = only
    missing = [m for c in rows for m in c["missing"]] if rows else ["reading"]
    missing += [k for k, has in (("summary", "summary"), ("consequence", "consequence"), ("response", "response"),
                                 ("severity", "severity"), ("respond_minutes", "respond_within")) if has not in alarm]
    return alarm, [*dict.fromkeys(missing), "who"]  # Dispatch says who hears, and that is a person's to say


def states_of(reading: dict[str, Any]) -> dict[str, str]:
    """What on and off are for a lock, which nobody could tell from its role. Home Assistant has a lock (``lock.front``) as 1 when
    it is locked, and a sensor of the class ``lock`` (``binary_sensor.front``) as 1 when it is unlocked."""
    kind = str(reading.get("tag") or "").rpartition("/")[2].partition(".")[0]
    if kind == "lock":
        return {"on_is": "locked", "off_is": "unlocked"}
    if reading.get("role") == "lock" and kind == "binary_sensor":
        return {"on_is": "unlocked", "off_is": "locked"}
    return {}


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
        (found, unread), modes = await asyncio.gather(self._readings(names), self._modes())
        keyed = {f"r{i}": r for i, r in enumerate(found, 1)}
        seen = ("role", "unit", "steps", "now", "low", "high")
        lines = [json.dumps({"key": k, "thing": r["name"]} | {x: r[x] for x in seen if r.get(x) is not None} | states_of(r),
                            ensure_ascii=False) for k, r in keyed.items()]
        ask = "\n\n".join(["Readings, with what each is now and was in the last day (steps: it is only ever on or off):\n"
                           + ("\n".join(lines) or "none were found"),
                           f"Modes: {', '.join(modes) or 'none'}", f"Description: {said}"])
        got = await self.svc.fill(FILL, ask, form(list(keyed), modes))
        rows, out = conditions_of(got.data, keyed)
        out += await self._by_themselves(rows)
        alarm, missing = alarm_of(got.data, rows, modes)
        guessed = [g for c in rows for g in c["guessed"]] + [g for g in got.data.get("guessed") or [] if g in IN_ALL]
        guessed = [g for g in dict.fromkeys(guessed) if g in IN_ONE or g not in missing]
        if left := str(got.data.get("left_out") or "").strip():
            out.insert(0, left)
        if unread:
            out.append(f"anything about {unread} thing{'s' * (unread > 1)} that Sigint couldn't read")
        draft = AlarmDraft(text=said, alarm=alarm, conditions=rows, missing=missing, guessed=guessed,
                           left_out="; ".join(out), model=got.model,
                           usage={k: first.usage.get(k, 0) + got.usage.get(k, 0) for k in ("input_tokens", "output_tokens")})
        if rows and rows[0]["reading"]:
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

    async def _readings(self, names: list[str]) -> tuple[list[dict[str, Any]], int]:
        """The readings of the things in Lattice that fit the names, a name's best fits first, and how many couldn't be read."""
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

        few = asyncio.Semaphore(AT_ONCE)
        failed: list[DraftError] = []
        read_ok: list[str] = []

        async def read(entity: str) -> list[dict[str, Any]]:
            async with few:
                if len(failed) >= AT_ONCE:  # Sigint is away: don't wait for each
                    return []
                try:
                    g = await self._get("sigint", "/ops/readings", entity=entity, namespace=space)
                except DraftError as e:  # one that can't be read doesn't hide the others
                    failed.append(e)
                    return []
                read_ok.append(entity)
            return [r | {k: g.get(k) for k in ("entity", "name", *WHERE)} for r in g["readings"]] if g else []

        roles: dict[tuple[str, str], dict[str, Any]] = {}  # an alarm watches a role
        for found in await asyncio.gather(*map(things, names)):
            got = await asyncio.gather(*(read(t["id"]) for t in found))
            roles |= {(r["entity"], r["role"]): r for r in [r for rs in got for r in rs][:READINGS]}
        if failed and not read_ok:
            raise failed[0]
        return list(roles.values()), len(failed)

    async def _by_themselves(self, rows: list[dict[str, Any]]) -> list[str]:
        """Have each condition watch its sensor as a thing of its own, as Conn's form does. Sigint works out a thing's roles at
        each sync, so with two temperatures on a device a role can go to the other one (seer#24). Returns what to tell the
        person when that can't be done."""

        async def own(c: dict[str, Any]) -> str | None:
            r = c["reading"]
            if not r:
                return None
            g = None
            if r.get("tag") and r.get("tag_scheme"):
                space = {"namespace": r["namespace"]} if r.get("namespace") else {}
                try:
                    g = await self._get("sigint", "/ops/readings", entity=f"{r['tag_scheme']}={r['tag']}", **space)
                except DraftError:  # the draft is still worth having
                    g = None
            one = next((x for x in (g or {}).get("readings") or [] if x.get("tag") == r["tag"]), None)
            if g is None or one is None:
                name = str(r["name"]).rpartition("/")[2]
                return f"which sensor of {name} it watches for good, so look at it again when one is added or taken away"
            c["reading"] = r | {"role": one["role"]} | {k: g.get(k) for k in ("entity", "name", *WHERE)}
            return None

        return list(dict.fromkeys(w for w in await asyncio.gather(*map(own, rows)) if w))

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
                there = await http.get(f"/ops/alarms/{alarm_id}")
                if there.status_code == 200:
                    continue
                if there.status_code != 404:
                    raise DraftError(f"Sigint can't be read: it answered {there.status_code}")
                r = await http.put(f"/ops/alarms/{alarm_id}", params={"by": self.me}, json=alarm)
            except httpx.HTTPError as e:
                raise DraftError(f"Sigint didn't keep the draft: {e}") from e
            if r.status_code == 409:  # somebody took it meanwhile
                continue
            if r.status_code >= 400:
                raise DraftError(f"Sigint didn't keep the draft: {r.text[:300]}")
            return alarm_id, r.json().get("note") or None
        raise DraftError(f"Sigint has too many alarms called {base}")
