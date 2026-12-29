"""The register of methods: those Seer brings and those installed beside it, and how one is run."""

from __future__ import annotations

import logging
import re
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import replace
from importlib.metadata import entry_points
from typing import Any

from .base import Inputs, Method, Reading, Refusal, Result, Series
from .builtin import BUILTIN
from .choosing import CHOOSING
from .comparing import COMPARING
from .keeping import KEEPING

log = logging.getLogger("seer.methods")

GROUP = "seer.methods"
OWN = (*BUILTIN, *CHOOSING, *COMPARING, *KEEPING)
History = Callable[[list[str], str], Awaitable[dict[str, list[Reading]]]]


def installed() -> list[Method]:
    """Methods that other packages bring. One that can't be loaded is left out: it mustn't stop Seer."""
    out = []
    for ep in entry_points(group=GROUP):
        try:
            m = ep.load()
            if not isinstance(m, Method):
                raise TypeError(f"it is {type(m).__name__}, not a Method")
            if not re.fullmatch(r"[a-z][a-z0-9_]{0,50}", m.name):
                raise ValueError(f"{m.name!r} can't be a method's name")
        except Exception as e:
            log.warning("the method %s of %s was left out: %s", ep.name, ep.value, e)
            continue
        out.append(replace(m, package=ep.dist.name if ep.dist else ep.value.split(".")[0]))
    return out


class Register:
    """``history`` reads tags from Sigint. Without it, only readings that are given can be used."""

    def __init__(self, history: History | None = None, more: list[Method] | None = None) -> None:
        self.history = history
        self._all: dict[str, Method] = {}
        for m in (*OWN, *(installed() if more is None else more)):
            if m.name in self._all:
                log.warning("a second method called %s was left out", m.name)
                continue
            self._all[m.name] = m

    def all(self) -> list[Method]:
        return [self._all[k] for k in sorted(self._all)]

    def only(self, keep: Callable[[Method], bool]) -> Register:
        """The same register with fewer in it."""
        less = Register(self.history, more=[])
        less._all = {k: m for k, m in self._all.items() if keep(m)}
        return less

    def get(self, name: str) -> Method:
        if name not in self._all:
            raise LookupError(f"no method {name!r}: there are {', '.join(sorted(self._all))}")
        return self._all[name]

    async def run(self, name: str, raw: dict[str, Any]) -> Result:
        """``LookupError`` for a method there isn't, ``ValueError`` for inputs that don't fit it."""
        m = self.get(name)
        inputs = m.takes.model_validate(raw)
        used: dict[str, dict[str, Any]] = {
            k: {"from": f"sigint:{s.tag}" if s.tag else "given"} for k, s in _series(inputs).items()
        }
        try:
            inputs = await self._read(inputs)
        except Refusal as e:
            return Result(method=m.name, version=m.version, standard=m.standard, refused=e.name, says=str(e), used=used)
        for k, s in _series(inputs).items():
            pts = s.points()
            used[k] |= {"readings": len(pts)}
            used[k] |= {"first": pts[0][0].isoformat(), "last": pts[-1][0].isoformat()} if pts else {}
        return m.answer(inputs).model_copy(update={"used": used})

    async def _read(self, inputs: Inputs) -> Inputs:
        """The inputs with each tag's readings in place of it. Those over the same time are read at once, so that they line up."""
        wanted: dict[str, list[str]] = defaultdict(list)
        for s in _series(inputs).values():
            if s.tag:
                wanted[s.since].append(s.tag)
        if not wanted:
            return inputs
        if self.history is None:
            raise Refusal("missing_input", "Seer isn't set up to read tags from Sigint (sigint.url). Give the readings instead.")
        got = {since: await self.history(list(dict.fromkeys(tags)), since) for since, tags in wanted.items()}
        if none := sorted({t for since, tags in wanted.items() for t in tags if not got[since].get(t)}):
            raise Refusal("missing_input", f"Sigint has no readings of {', '.join(none)} in that time. A tag needs its "
                                           "site in front, such as plant/P-101.flow, when the site has a historian of its own.")

        def read(v: Any) -> Any:
            if isinstance(v, dict):
                return {k: read(x) for k, x in v.items()}
            return Series(readings=got[v.since][v.tag]) if isinstance(v, Series) and v.tag else v

        return inputs.model_copy(update={k: read(getattr(inputs, k)) for k in type(inputs).model_fields})


def _series(inputs: Inputs) -> dict[str, Series]:
    """Every series among the inputs, by its name. One of several under a name is ``name.key``."""
    out: dict[str, Series] = {}
    for k in type(inputs).model_fields:
        v = getattr(inputs, k)
        for name, x in ({f"{k}.{n}": x for n, x in v.items()} if isinstance(v, dict) else {k: v}).items():
            if isinstance(x, Series):
                out[name] = x
    return out
