"""What a model isn't told: who somebody is, and where a home stands (#88).

Everything that goes to a model goes through a :class:`Veil`. It writes "person 1" for a person, the same number for the same
name throughout a request, and leaves out street addresses, coordinates, email addresses and phone numbers. In what comes back it
puts the names again, so a person still reads them.

:class:`People` knows whose names to look for: those in the fields that say who did something (``by``, ``assignee`` and the
like) of whatever Seer has read, and those the config lists. A name that is only ever in free text, and that nobody listed,
can't be told from any other word.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable
from typing import Any

from .config import PrivateConfig
from .db import Database
from .models import RecalledLesson

log = logging.getLogger("seer.private")

OUT = "(left out)"
DDL = "CREATE TABLE IF NOT EXISTS seer_people (name TEXT PRIMARY KEY)"
# Fields that say who. So does any that ends in _by, but for those that say what or how.
WHO = {"actor", "assignee", "author", "by", "holder", "on_call", "owner", "people", "person", "user", "user_name", "username"}
WHAT = {
    *(
        "ahead_by",
        "answered_by",
        "approve_by",
        "caused_by",
        "day_by",
        "driven_by",
        "explained_by",
        "group_by",
        "in_by",
        "open_by",
    ),
    *("order_by", "out_by", "powered_by", "replaced_by", "sort_by"),
}
WHERE = {
    *(
        "coordinates",
        "email",
        "geohash",
        "geometry",
        "home_address",
        "lat",
        "latlng",
        "latlon",
        "lng",
        "lon",
        "phone",
        "phone_number",
    ),
    *("postal_code", "postcode", "street", "street_address", "zip", "zip_code", "zipcode"),
}
CALL = {"cell", "mobile", "sms", "tel", "telephone"}  # a phone number, or something else
# what stands in a field that says who and names nobody: Ops OS itself, roles and times
NOBODY = set(
    "admin agent anyone api cli conn day dispatch dossier everyone helm hour lattice mcp minute month nobody none operator owner "
    "paging person relay role seer service sigint someone system unknown user visits week year".split()
)
# first names that are words too, so they count only with their capital
WORDS = set(
    "ace amber an april art august autumn bay bill bob brook chance chase chip clay cliff dale dawn dean do drew faith frank "
    "gene glen grace grant guy hazel heath holly hope hunter iris ivy jack jade joy june lane lee long mark mason max may miles "
    "mill noble olive page pat pearl penny pierce ray reed rich rob robin rock rod rose ruby rusty sandy sky skip sue summer "
    "victor van violet wade will young".split()
)
MONTHS = {"april", "august", "may", "june"}

_GAP = r"[ \t]{0,3}"
_STREET = r"Avenue|Ave|Boulevard|Blvd|Highway|Hwy|Lane|Ln|Parkway|Pkwy|Road|Rd|Street|St"  # in any letters
_FULL = r"Avenue|Boulevard|Lane|Road|Street|St|Rd|Ave|Blvd"
_CAPITAL = r"Circle|Court|Cove"
_MAYBE = r"Cir|Ct|Dr|Drive|Loop|Pl|Place|Ter|Terrace|Trail|Trl|Way"  # equipment has these too: a long number only
_NAMED = r"[ \t]{1,3}(?:[A-Z0-9][\w'’.-]{0,20}[ \t]{1,3}){1,4}"  # one to four words that begin with a capital
_SMALL = (
    r"a|an|and|at|by|down|from|in|is|near|of|off|on|per|the|to|up|was|"
    r"amps?|bar|bbl|days?|feet|ft|gpm|hours?|hp|hz|kw|minutes?|psi|rpm|seconds?|volts?"
)
_ANY = rf"[ \t]{{1,3}}(?:(?!(?:{_SMALL})\b)[a-zA-Z][\w'’-]{{0,20}}[ \t]{{1,3}}){{1,3}}"
_FINER = r"[-+]?\d{2,3}\.\d{4,20}"
_FINE = rf"{_FINER}{_GAP}°?{_GAP}"
PLACES = re.compile(
    "|".join(
        [
            r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}",
            # a street address, with the town, the state and its code if they follow
            rf"\b(?:\d{{1,6}}[A-Za-z]?{_NAMED}(?i:{_STREET})|\d{{3,6}}(?i:{_ANY}(?:{_FULL}))|\d{{1,6}}[A-Za-z]?{_NAMED}(?:{_CAPITAL})"
            rf"|\d{{3,6}}[A-Za-z]?{_NAMED}(?:{_MAYBE}))\b\.?"
            r"(?:,?[ \t]{1,3}(?:Apt|Unit|Suite|#)\.?[ \t]{0,3}\w{1,8})?"
            r"(?:,[ \t]{0,3}[A-Z][\w.'’-]{0,20}(?:[ \t][A-Z][\w.'’-]{0,20}){0,3},?"
            r"[ \t]{1,3}[A-Z]{2}(?:[ \t]{1,3}\d{5}(?:-\d{4})?)?\b)?",
            r"\b[A-Z][\w.'’-]{0,30},[ \t]{0,3}[A-Z]{2}[ \t]{1,3}\d{5}(?:-\d{4})?\b",
            rf"(?i:latitude|longitude)\b[\"']?{_GAP}(?:[:=]|is(?: now)?)?{_GAP}[-+]?\d{{1,3}}(?:\.\d{{1,20}})?",
            rf"(?<![^\W_])(?i:lat|lng|long?)\b[\"']?{_GAP}[:=]?{_GAP}[-+]?\d{{1,3}}\.\d{{2,20}}",
            # two numbers with four decimals or more, or a latitude and a longitude west of Greenwich with fewer
            rf"(?<![\w.]){_FINE}(?:[NSEW]\b)?[,;/ ]{_GAP}{_FINER}(?:{_GAP}°)?(?:{_GAP}[NSEW]\b)?",
            r"(?<![\w.-])[1-7]\d\.\d{2,20},[ \t]{0,3}-(?:[6-9]\d|1[0-7]\d)\.\d{2,20}",
            r"(?<![\w.])\d{1,3}°[ \t]?\d{1,2}(?:\.\d{1,6})?['′’][ \t]?(?:\d{1,2}(?:\.\d{1,6})?[\"″”][ \t]?)?[NSEW]\b",
            r"(?<![\w.+])\+[1-9]\d{7,14}(?![\d.])",
            r"(?<![\w.+])\+\d{1,3}(?:[ -]\(?\d{2,5}\)?){2,5}(?![\d.])",
            r"(?<![\w.])(?:1[-. ]?)?(?:\(\d{3}\)[ \t]{0,3}|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\w.]\d|\w)",
            r"(?i:(?<=call )|(?<=cell )|(?<=phone )|(?<=text )|(?<=mobile )|(?<=phone: ))\d{10}(?!\w)",  # not a serial number
        ]
    )
)
TOKEN = re.compile(r"\w[\w/.-]*")
# a field of JSON that was cut off or stands among words
FIELD = re.compile(r'"(\w{1,60})"\s{0,4}:\s{0,4}(?:"((?:[^"\\]|\\.)*)"?|(\[[^][{}]*\]?)|([-+]?\d[\d.]*))')


def _somebody(v: Any) -> str | None:
    """The name in a field for a person, or None when it can't be one: an agent, a trigger, an id, a time or a sentence."""
    if not isinstance(v, str):
        return None
    s = v.strip()
    kind, colon, rest = s.partition(":")
    if colon:
        if kind.strip().lower() not in ("person", "user"):
            return None
        s = rest.strip()
    s = re.sub(r"^(?:person|user)\.", "", s)
    if not 2 <= len(s) <= 80 or not s.isprintable() or not s[0].isalpha() or len(words := s.split()) > 4 or s.lower() in NOBODY:
        return None
    if any(w.isdigit() for w in words) or re.fullmatch(r"[a-z]+_[0-9A-Z]{20,}", s):
        return None
    return s


def _says_who(key: Any) -> bool:
    k = str(key).lower()
    return k in WHO or (k.endswith("_by") and k not in WHAT)


def _numbers(v: Any) -> bool:
    return isinstance(v, (list, tuple)) and len(v) >= 2 and all(isinstance(x, float) for x in v[:2])


def _place(key: Any, v: Any) -> bool:
    k = str(key).lower()
    if v in (None, "") or isinstance(v, bool):
        return False
    if k in CALL:
        return sum(map(str.isdigit, str(v))) >= 7
    if k == "address":
        return isinstance(v, (dict, list)) or (isinstance(v, str) and " " in v.strip())
    if k in ("location", "position", "center"):
        return _numbers(v)
    if k == "long":
        return isinstance(v, float)
    return k in WHERE or k.startswith("gps") or k.endswith(("latitude", "longitude", "_lat", "_lon", "_lng"))


def _json(text: str) -> Any:
    """What JSON in a string holds, or None when the string is something else."""
    if text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        return json.loads(text)
    except (ValueError, RecursionError):
        return None


class People:
    """The names Seer has met, and those it was given."""

    def __init__(self, cfg: PrivateConfig, *more: str | None, db: Database | None = None) -> None:
        self.words = [w.strip() for w in cfg.words if w.strip()]
        self.never = {n.strip().lower() for n in cfg.not_people}
        self.given = [n.strip() for n in (*cfg.people, *more) if n and n.strip() and n.strip().lower() not in self.never]
        self.db = db  # a name met before a restart can still be in a lesson
        if db:
            db.script(DDL)
        kept = [str(r["name"]) for r in db.query("SELECT name FROM seer_people")] if db else []
        self.met = {n for n in kept if _somebody(n) and n.lower() not in self.never}

    def meet(self, *names: Any) -> None:
        for name in filter(None, map(_somebody, names)):
            if name in self.met or name.lower() in self.never:
                continue
            self.met.add(name)
            if self.db:
                try:
                    self.db.execute("INSERT INTO seer_people (name) VALUES (?) ON CONFLICT DO NOTHING", (name,))
                except Exception:  # reading goes on, and the name is known until a restart
                    log.exception("a name couldn't be kept")

    def read(self, x: Any) -> None:
        """Learn who is in something another piece answered."""
        try:
            self._read(x)
        except RecursionError:
            log.warning("an answer is nested too deep to read the names in it")

    def _read(self, x: Any) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                if _says_who(k):
                    self.meet(*(y.get("name") if isinstance(y, dict) else y for y in (v if isinstance(v, list) else [v])))
                self._read(v)
        elif isinstance(x, list):
            for v in x:
                self._read(v)
        elif isinstance(x, str) and (inner := _json(x)) is not None:
            self._read(inner)

    def veil(self) -> Veil:
        return Veil(self)


def _any(ways: set[str]) -> str:
    return "|".join(re.escape(w) for w in sorted(ways, key=lambda w: (-len(w), w))) or "(?!)"


class Veil:
    """One request to a model, and what comes back."""

    def __init__(self, people: People) -> None:
        self._people = people
        self._met = -1  # how many names there were when the patterns were made
        self._number: dict[str, str] = {}  # each person's, by the whole name
        self._taken: set[str] = set()  # numbers that a text used by itself
        self._back: dict[str, str] = {}  # and what to write for it again: the name as it was first written
        self._name: dict[str, str] = {}  # and the whole name
        self._picks: dict[str, str] = {}  # what a model can pick from, as it was
        self._ids: dict[str, str] = {}  # ids with a name in them, as they were
        self._words = re.compile(rf"(?<![^\W_])(?i:{_any(set(people.words))})(?![^\W_])")

    def _patterns(self) -> None:
        """Made again when a tool's answer named somebody new. Who has a number keeps it."""
        self._met = len(self._people.met)
        self._of: dict[str, str] = {}  # each way a name can be written, in lowercase, and the whole name
        parts: dict[str, set[str]] = {}
        anyhow: set[str] = set()
        exact: set[str] = set()  # a last name can be a word too, such as reed, so it has to have its capital
        given = {*self._people.given}
        for name in [*self._people.given, *sorted(self._people.met)]:
            plain = name.partition("@")[0] or name
            for w in {name, plain, *(re.sub(r"[\s._]+", sep, plain) for sep in " ._")}:
                self._of.setdefault(w.lower(), name)
                if w.lower() in WORDS:
                    exact |= {w[0].upper() + w[1:], w.upper()}
                else:
                    anyhow.add(w)
            split = [p for p in re.split(r"[\s._]+", plain) if p]
            # one that was only met has to look like a name to be taken apart: the front desk isn't somebody called Front
            like = all(p[0].isupper() for p in split) or re.fullmatch(r"[a-z-]+\.[a-z-]+", plain)
            if len(split) < 2 or not (name in given or like):
                continue
            for i, w in enumerate(split):
                if len(w) < (2 if i == 0 else 3) or w.lower() in NOBODY:
                    continue
                parts.setdefault(w.lower(), set()).add(self._of[name.lower()])  # ann.lee is Ann Lee
                if i or w.lower() in WORDS:
                    exact |= {w[0].upper() + w[1:], w.upper()}
                else:
                    anyhow.add(w)
        for w, names in parts.items():  # an Ann who could be either of two is a third
            self._of.setdefault(w, next(iter(names)) if len(names) == 1 else w)
        some = f"(?:(?i:{_any(anyhow)})|{_any(exact)})"
        # a name that is a word, in small letters, where only a name can stand
        said = r"decided:|asked for|did “|said that"
        at = r"(?<=\bby )|(?<=person:)|(?<=\(now: )|(?<=\"person\": \")"
        some += rf"|(?:{at})(?i:{_any(exact)})|(?i:{_any(exact)})(?= (?:{said}))"
        self._names = re.compile(rf"(?<![^\W_])(?:{some})(?![^\W_])")
        self._in_ids = re.compile(rf"(?<![^\W_])(?i:{_any(anyhow)})(?![^\W_])|(?<![^\W_])(?:{_any(exact)})(?![^\W_])")

    def _written(self, m: re.Match[str]) -> str:
        who = self._person(m)
        self._back.setdefault(who, m[0])
        return who

    def _person(self, m: re.Match[str]) -> str:
        said = m[0]
        if said.lower() in MONTHS and re.match(r" \d", m.string[m.end() :]):
            return said
        name = self._of.get(said.lower(), said)
        if name not in self._number:
            n = len(self._number) + 1
            while f"person {n}" in self._taken or f"person {n}" in self._name:
                n += 1
            self._number[name] = f"person {n}"
            self._name[f"person {n}"] = name
        return self._number[name]

    def _id(self, m: re.Match[str]) -> str:
        """An id that has a name in it stays one word, and is kept to be written again just as it was."""
        said = m[0].rstrip(".-/")
        if not re.search(r"[_/.-]", said) or said.lower() in self._of:
            return m[0]
        new = self._in_ids.sub(self._person, said).replace("person ", "person_")
        if new == said:
            return m[0]
        base, n = new, 1
        while self._ids.get(new, said) != said:
            n += 1
            new = f"{base}_{n}"
        self._ids[new] = said
        return new + m[0][len(said) :]

    def hide(self, text: str) -> str:
        if self._met != len(self._people.met):
            self._patterns()
        self._taken |= {x.lower() for x in re.findall(r"(?i:person \d{1,6})", text)} - self._name.keys()
        text = self._words.sub(OUT, PLACES.sub(OUT, text))
        return self._names.sub(self._written, TOKEN.sub(self._id, text))

    def hide_all(self, x: Any) -> Any:
        """The same for everything in it. A field for a place is left out whole."""
        if isinstance(x, str):
            inner = _json(x)
            return self.hide(x) if inner is None else json.dumps(self.hide_all(inner), ensure_ascii=False)
        if isinstance(x, dict):
            out: dict[Any, Any] = {}
            for k, v in x.items():
                key, n = self.hide(k) if isinstance(k, str) else k, 1
                while key in out:  # two that would read alike
                    n += 1
                    key = f"{self.hide(str(k))} ({n})"
                out[key] = OUT if _place(k, v) else self._who(v) if _says_who(k) else self.hide_all(v)
            return out
        return [self.hide_all(v) for v in x] if isinstance(x, (list, tuple)) else x

    def _who(self, v: Any) -> Any:
        """A field that says who, in which a name that is a word too needs no capital."""
        if isinstance(v, list):
            return [self._who(x) for x in v]
        self.hide("")
        return re.sub(r".+", self._written, v) if isinstance(v, str) and v.lower() in self._of else self.hide_all(v)

    def hide_form(self, schema: Any) -> Any:
        """A JSON Schema, in which what can be picked and what explains it can name somebody."""
        if isinstance(schema, dict):
            return {
                k: [self._pick(v) for v in x] if k == "enum" and isinstance(x, list)
                else self.hide(x) if k in ("title", "description") and isinstance(x, str) else self.hide_form(x)
                for k, x in schema.items()
            }  # fmt: skip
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
        new = {"title": self.hide(x.title), "body": self.hide(x.body), "why": self.hide(x.why)}
        return x.model_copy(update=new | {"entities": [self.hide(e) for e in x.entities]})

    def show(self, text: str) -> str:
        """What a model said, with the names in it again."""
        if text in self._picks:
            return self._picks[text]
        if self._ids:
            text = re.sub(rf"(?<!\w)(?:{_any(set(self._ids))})(?!\w)", lambda m: self._ids[m[0]], text)

        def again(m: re.Match[str]) -> str:
            who = f"person {m[1]}"
            return self._back.get(who) or self._name.get(who, m[0])

        return re.sub(r"(?<![^\W_])[Pp]erson[ _](\d+)(?!\d)", again, text)

    def show_all(self, x: Any) -> Any:
        if isinstance(x, str):
            return self._picks.get(x) or self._name.get(x.lower().replace("_", " ")) or self.show(x)
        if isinstance(x, dict):
            return {self.show(k) if isinstance(k, str) else k: self.show_all(v) for k, v in x.items()}
        return [self.show_all(v) for v in x] if isinstance(x, list) else x

    def told(self, text: str) -> str:
        """What a tool said: JSON, words, or words with JSON in them."""
        try:
            data = _json(text)
            if data is not None:
                self._people.read(data)
                return json.dumps(self.hide_all(data), ensure_ascii=False)
        except RecursionError:
            return "The answer is nested too deep to read."
        for k, s, some, _ in FIELD.findall(text):
            if _says_who(k):
                self._people.meet(s, *re.findall(r'"([^"]*)"', some))

        def out(m: re.Match[str]) -> str:
            if _says_who(m[1]):
                return re.sub(r'(?<=")[^"]+(?="|$)', lambda x: str(self._who(x[0])), m[0])
            v = m[2] if m[2] is not None else (["-"] if m[3] else float(m[4]) if re.fullmatch(r"[-+]?\d+\.\d+", m[4]) else m[4])
            hidden = _place(m[1], v) or (m[1].lower() in ("address", "location", "position", "center") and "." in (m[3] or ""))
            return f'"{m[1]}": "{OUT}"' if hidden else m[0]

        # a line break written as \n would stick to the name after it
        return self.hide(re.sub(r"\\[nrt]", " ", FIELD.sub(out, text)))


class VeiledTools:
    """The neighbors' tools and the methods as a model uses them: it may name somebody as it was told to, and is told no more."""

    def __init__(self, tools: Any, veil: Veil) -> None:
        self._tools, self._veil = tools, veil

    def __getattr__(self, name: str) -> Any:
        return getattr(self._tools, name)

    def __bool__(self) -> bool:
        return bool(self._tools)

    async def specs(self) -> list[dict[str, Any]]:
        def one(t: dict[str, Any]) -> dict[str, Any]:
            return t | {"description": self._veil.hide(t["description"]), "input_schema": self._veil.hide_form(t["input_schema"])}

        return [one(t) for t in await self._tools.specs()]

    async def call(self, name: str, args: dict[str, Any], *, context: dict[str, Any] | None = None) -> tuple[str, Any]:
        tell: Callable[[str], str] = self._veil.told
        text, record = await self._tools.call(name, self._veil.show_all(args), context=context, tell=tell)
        return text, record
