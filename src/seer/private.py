"""What a model isn't told: who somebody is, and where a home stands (#88).

Everything that goes to a model goes through a :class:`Veil`. It writes "person 1" for a person, the same number for the same
one throughout a request, and leaves out street addresses, coordinates, email addresses and phone numbers. In what comes back it
puts the names again, so a person still reads them.

:class:`People` knows whose names to look for: those in the fields that say who did something (``by``, ``assignee`` and the
like) of whatever Seer has read, and those the config lists. A name that is only ever in free text, and that nobody listed,
can't be told from any other word.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .config import PrivateConfig
from .db import Database
from .models import RecalledLesson

OUT = "(left out)"
DDL = "CREATE TABLE IF NOT EXISTS seer_people (name TEXT PRIMARY KEY)"
WHO = {
    "accepted_by", "acknowledged_by", "actor", "approved_by", "asked_by", "assignee", "author", "by", "changed_by",
    "closed_by", "created_by", "decided_by", "decision_owed_by", "declined_by", "handed_by", "offered_by", "on_call",
    "opened_by", "owner", "people", "person", "rejected_by", "requested_by", "retrospective_owed_by", "started_by",
    "updated_by", "user", "user_name", "username", "written_by",
}  # fmt: skip
WHERE = {
    "coordinates", "email", "geohash", "home_address", "lat", "lng", "lon", "phone", "phone_number", "postal_code",
    "postcode", "street", "street_address", "zip", "zip_code", "zipcode",
}  # fmt: skip
# what stands in such a field and names nobody: Ops OS itself, roles and times
NOBODY = {
    "admin", "agent", "anyone", "api", "cli", "conn", "day", "dispatch", "dossier", "helm", "hour", "lattice", "mcp",
    "minute", "month", "nobody", "none", "operator", "owner", "person", "relay", "role", "seer", "service", "sigint",
    "someone", "system", "unknown", "user", "week", "year",
}  # fmt: skip
# first names that are words too, so they count only with their capital
WORDS = set("ace april art august autumn bill bob brook chance chase chip clay cliff dale dawn dean drew faith frank "
            "gene glen grace grant guy heath hope hunter iris ivy jack joy june lane lee mark mason max may miles mill "
            "noble page pat penny pierce ray reed rich rob robin rock rod rose rusty sandy sky skip sue summer victor "
            "wade will".split())  # fmt: skip

_NUMBER = r"[-+]?\d{1,3}\.\d"
_STREET = r"Avenue|Ave|Boulevard|Blvd|Drive|Highway|Hwy|Lane|Ln|Parkway|Pkwy|Road|Rd|Street|St|Trail"
_MAYBE = r"Circle|Cir|Court|Ct|Dr|Loop|Place|Pl|Terrace|Ter|Trl|Way"  # equipment has these too: a long number only
_NAMED = r"\s+(?:(?:[NSEW]{1,2}\.?|[A-Z0-9][\w'’.-]*)\s+){1,4}"  # one to four words that begin with a capital
PLACES = re.compile(
    "|".join([
        r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+",
        # a street address, with the town, the state and its code if they follow
        rf"\b(?:\d{{1,6}}[A-Za-z]?{_NAMED}(?:{_STREET})|\d{{3,6}}[A-Za-z]?{_NAMED}(?:{_MAYBE}))\b\.?"
        r"(?:,?\s+(?:Apt|Unit|Suite|#)\.?\s*\w+)?(?:,\s*[A-Z][\w .'’-]*?,?\s+[A-Z]{2}(?:\s+\d{5}(?:-\d{4})?)?\b)?",
        r"\b[A-Z][\w.'’-]*,\s*[A-Z]{2}\s+\d{5}(?:-\d{4})?\b",
        r"(?i:latitude|longitude)\b[\"']?\s*(?:[:=]|is(?: now)?)?\s*[-+]?\d{1,3}(?:\.\d+)?",
        r"(?<![^\W_])(?i:lat|lng|long?)\b[\"']?\s*[:=]?\s*[-+]?\d{1,3}\.\d{2,}",
        rf"(?<![\w.]){_NUMBER}{{3,}}\s*°?\s*[NSEW]?\s*[,;/ ]\s*{_NUMBER}{{3,}}(?:\s*°?\s*[NSEW]\b)?",
        r"(?<![\w.])(?:\+?1[-. ]?)?(?:\(\d{3}\)\s*|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\w.])",
    ])
)  # fmt: skip

FIELD = re.compile(r'"(\w+)": ?"((?:[^"\\]|\\.)*)"')  # of JSON


def _somebody(v: Any) -> str | None:
    """The name in a field for a person, or None when it can't be one: an agent, a service, an id or a sentence."""
    if not isinstance(v, str):
        return None
    kind, colon, rest = v.strip().partition(":")
    if kind.strip().lower() in ("agent", "service"):
        return None
    s = (rest if colon and rest.strip() else kind).strip()
    if not 2 <= len(s) <= 80 or len(s.split()) > 4 or s.lower() in NOBODY or re.fullmatch(r"[a-z]+_[0-9A-Z]{20,}", s):
        return None
    return s if any(map(str.isalpha, s)) else None


def _place(key: Any, v: Any) -> bool:
    k = str(key).lower()
    return (k in WHERE or k.startswith("gps") or k.endswith(("latitude", "longitude", "_lat", "_lon", "_lng"))
            or (k == "address" and isinstance(v, str) and " " in v.strip()))  # fmt: skip


class People:
    """The names Seer has met, and those it was given."""

    def __init__(self, cfg: PrivateConfig, *more: str | None, db: Database | None = None) -> None:
        self.words = [w.strip() for w in cfg.words if w.strip()]
        self.given = [n.strip() for n in (*cfg.people, *more) if n and n.strip()]
        self.db = db  # a name met before a restart can still be in a lesson
        if db:
            db.script(DDL)
        self.met = {str(r["name"]) for r in db.query("SELECT name FROM seer_people")} if db else set()

    def meet(self, *names: Any) -> None:
        for name in filter(None, map(_somebody, names)):
            if name not in self.met:
                self.met.add(name)
                if self.db:
                    self.db.execute("INSERT INTO seer_people (name) VALUES (?) ON CONFLICT DO NOTHING", (name,))

    def read(self, x: Any) -> None:
        """Learn who is in something another piece answered."""
        if isinstance(x, dict):
            for k, v in x.items():
                if str(k).lower() in WHO:
                    self.meet(*(v if isinstance(v, list) else [v]))
                self.read(v)
        elif isinstance(x, list):
            for v in x:
                self.read(v)

    def veil(self) -> Veil:
        return Veil(self)


class Veil:
    """One request to a model, and what comes back."""

    def __init__(self, people: People) -> None:
        self._people = people
        self._met = -1  # how many names there were when the patterns were made
        self._number: dict[str, str] = {}  # each person's, by the whole name
        self._back: dict[str, str] = {}  # and what to write for it again: the name as it was first written
        self._picks: dict[str, str] = {}  # what a model can pick from, as it was
        some = sorted(set(people.words), key=len, reverse=True)
        self._words = re.compile(rf"(?<![^\W_])(?i:{'|'.join(map(re.escape, some))})(?![^\W_])") if some else None

    def _patterns(self) -> None:
        """Made again when a tool's answer named somebody new. Who has a number keeps it."""
        self._met = len(self._people.met)
        parts = {n: [p for p in re.split(r"[\s._@-]+", n.partition("@")[0]) if p] or [n]
                 for n in [*self._people.given, *sorted(self._people.met)]}  # fmt: skip
        self._of: dict[str, str] = {}  # each way a name can be written, in lowercase, and the whole name
        exact: list[str] = []  # a last name can be a word too, such as reed, so it has to have its capital
        whole: list[str] = []
        for name, (first, *rest) in sorted(parts.items(), key=lambda x: -len(x[1])):  # Ann Lee before ann: they are one
            for w in dict.fromkeys((name, first)):
                if len(w) > 1:
                    self._of.setdefault(w.lower(), name)
                    if w.lower() in WORDS:
                        exact += [w[0].upper() + w[1:], w.upper()]
                    else:
                        whole.append(w)
            for w in rest:
                if len(w) > 2:
                    self._of.setdefault(w.lower(), name)
                    exact += [w[0].upper() + w[1:], w.upper()]
        ways = [f"(?i:{re.escape(w)})" for w in sorted(set(whole), key=len, reverse=True)]
        ways += [re.escape(w) for w in sorted(set(exact), key=len, reverse=True)]
        one = rf"(?:{'|'.join(ways)})(?![^\W_])"
        more = rf"(?i:{'|'.join(re.escape(w) for w in sorted(self._of, key=len, reverse=True))})(?![^\W_])"  # ann.lee is one name
        self._one = re.compile(one)
        self._names = re.compile(rf"(?<![^\W_]){one}(?: {one}|[._]{more})*") if ways else None

    def _person(self, m: re.Match[str]) -> str:
        said = m[0]
        first = self._one.match(said)
        name = self._of.get((first[0] if first else said).lower(), said)
        if name not in self._number:
            n = len(self._number) + 1
            self._number[name] = f"person {n}"
            self._back[f"person {n}"] = said
        return self._number[name]

    def hide(self, text: str) -> str:
        if self._met != len(self._people.met):
            self._patterns()
        text = PLACES.sub(OUT, text)
        if self._words:
            text = self._words.sub(OUT, text)
        return self._names.sub(self._person, text) if self._names else text

    def hide_all(self, x: Any) -> Any:
        """The same for everything in it. A field for a place is left out whole."""
        if isinstance(x, str):
            return self.hide(x)
        if isinstance(x, dict):
            return {self.hide_all(k): OUT if _place(k, v) and v not in (None, "") else self.hide_all(v) for k, v in x.items()}
        return [self.hide_all(v) for v in x] if isinstance(x, (list, tuple)) else x

    def hide_form(self, schema: Any) -> Any:
        """A JSON Schema, in which only what can be picked can name somebody."""
        if isinstance(schema, dict):
            return {k: [self._pick(v) for v in x] if k == "enum" else self.hide_form(x) for k, x in schema.items()}
        return [self.hide_form(v) for v in schema] if isinstance(schema, list) else schema

    def _pick(self, v: Any) -> Any:
        if not isinstance(v, str):
            return v
        said, n = self.hide(v), 1
        while self._picks.get(said, v) != v:  # two that would read alike
            n += 1
            said = f"{self.hide(v)} ({n})"
        self._picks[said] = v
        return said

    def lesson(self, x: RecalledLesson) -> RecalledLesson:
        return x.model_copy(update={"title": self.hide(x.title), "body": self.hide(x.body), "why": self.hide(x.why)})

    def show(self, text: str) -> str:
        """What a model said, with the names in it again."""
        if text in self._picks:
            return self._picks[text]
        return re.sub(r"(?<![^\W_])([Pp]erson \d+)(?!\d)", lambda m: self._back.get(m[1].lower(), m[1]), text)

    def show_all(self, x: Any) -> Any:
        if isinstance(x, str):
            return self.show(x)
        if isinstance(x, dict):
            return {k: self.show_all(v) for k, v in x.items()}
        return [self.show_all(v) for v in x] if isinstance(x, list) else x


class VeiledTools:
    """The neighbors' tools and the methods as a model uses them: it may name somebody as it was told to, and is told no more."""

    def __init__(self, tools: Any, veil: Veil, people: People) -> None:
        self._tools, self._veil, self._people = tools, veil, people

    def __getattr__(self, name: str) -> Any:
        return getattr(self._tools, name)

    def __bool__(self) -> bool:
        return bool(self._tools)

    async def call(self, name: str, args: dict[str, Any], *, context: dict[str, Any] | None = None) -> tuple[str, Any]:
        text, record = await self._tools.call(name, self._veil.show_all(args), context=context)
        return self._told(text), record

    def _told(self, text: str) -> str:
        try:
            data = json.loads(text)
        except ValueError:  # words, or JSON that was cut off
            for k, v in FIELD.findall(text):
                self._people.read({k: v})
            return self._veil.hide(FIELD.sub(lambda m: f'"{m[1]}": "{OUT}"' if _place(m[1], m[2]) else m[0], text))
        self._people.read(data)
        return json.dumps(self._veil.hide_all(data), ensure_ascii=False)
