"""What the model costs, and a month's limit that can't be passed.

Before a request goes out, the most it could cost is written down as spent. When the answer comes, what it did cost takes its
place. A request whose answer never came keeps the most: whether it was charged for isn't known. So the sum is never less than
what was spent, whatever stops Seer in between, and a request that could take it past the limit isn't sent.

Money is in millionths of a dollar, rounded up. A dollar for a million tokens is one of them for each token.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from relay import new_id

from .config import Price, SpendingConfig
from .db import Database, dumps, iso, loads, now
from .providers import SpendingLimit

log = logging.getLogger("seer.spending")

DDL = """
CREATE TABLE IF NOT EXISTS seer_spending (
  id     TEXT PRIMARY KEY,
  month  TEXT NOT NULL,
  model  TEXT NOT NULL,
  micros BIGINT NOT NULL,
  state  TEXT NOT NULL,
  tokens TEXT,
  at     TEXT NOT NULL,
  ended  TEXT
);
CREATE INDEX IF NOT EXISTS seer_spending_month ON seer_spending (month)
"""

# https://platform.claude.com/docs/en/about-claude/pricing on December 28, 2026. `spending.prices` adds to it or corrects it.
PRICES = {
    "claude-sonnet-5-6": Price(input=2, output=10, cache_read=0.10),
    "claude-sonnet-5-5": Price(input=2, output=10, cache_read=0.10),
    "claude-sonnet-5": Price(input=2, output=10, cache_read=0.20),
    "claude-opus-5-6": Price(input=4, output=20, cache_read=0.20),
    "claude-opus-5-5": Price(input=4, output=20, cache_read=0.20),
    "claude-opus-5": Price(input=5, output=25, cache_read=0.50),
    "claude-opus-4-8": Price(input=5, output=25, cache_read=0.50),
    "claude-haiku-5-5": Price(input=0.50, output=2.50, cache_read=0.05),  # a long prompt's; a short one costs a fifth
}
CACHE_WRITE = 1.25  # times the price of input, for the five minutes that Seer keeps a prompt
UNSEEN = 2000  # tokens that the API adds to a request: how to use tools, how to fill in a form
SILENT = ((3, timedelta(hours=1), "hour"), (5, timedelta(days=1), "day"))  # requests without an answer before Seer waits


@dataclass
class Tokens:
    """What one attempt used, and the model that ran it."""

    model: str
    input: int
    output: int
    cache_read: int = 0
    cache_write: int = 0


def used(msg: Any) -> list[Tokens]:
    """What a response used. One for each model that was tried: a request that one declines can be answered by another."""

    def one(u: Any, model: str) -> Tokens:
        return Tokens(model, u.input_tokens, u.output_tokens, getattr(u, "cache_read_input_tokens", 0) or 0,
                      getattr(u, "cache_creation_input_tokens", 0) or 0)  # fmt: skip

    tried = getattr(msg.usage, "iterations", None) or []
    return [one(u, getattr(u, "model", None) or msg.model) for u in tried] or [one(msg.usage, msg.model)]


def dollars(micros: int) -> float:
    return round(micros / 1e6, 4)


def next_month(t: datetime) -> datetime:
    return (t.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=32)).replace(day=1)


class Spending:
    def __init__(self, db: Database, cfg: SpendingConfig | None = None) -> None:
        self.db = db
        self.limit = None if cfg is None else math.floor(cfg.monthly * 1e6)
        self.prices = PRICES | (cfg.prices if cfg else {})
        self.stopping = False  # Seer itself gives up on what it asked, which says nothing of the model
        db.script(DDL)
        self._price_again()

    def _price_again(self) -> None:
        """Count what was asked while a price wasn't known, now that it may be."""
        for r in self.db.query("SELECT id, tokens FROM seer_spending WHERE micros = 0 AND state = 'answered'"):
            costs = [self._cost(Tokens(**t)) for t in loads(r["tokens"])]
            if None not in costs:
                self.db.execute("UPDATE seer_spending SET micros = ? WHERE id = ?", (sum(c for c in costs if c), r["id"]))

    # -- what a request costs --------------------------------------------------------------------------------
    def _cost(self, t: Tokens) -> int | None:
        p = self.prices.get(t.model)
        if p is None:
            return None
        return math.ceil((t.input + CACHE_WRITE * t.cache_write) * p.input + t.cache_read * p.cache_read + t.output * p.output)

    def most(self, models: list[str], request: int, max_tokens: int) -> int | None:
        """The most a request of so many bytes can cost, when each of these models may be tried in turn. A token is at least a
        byte, and writing to the cache is the dearest way to read one. None when a price isn't known."""
        costs = [self._cost(Tokens(m, 0, max_tokens, 0, request + UNSEEN)) for m in models]
        return None if None in costs else sum(c for c in costs if c is not None)

    # -- keeping count ---------------------------------------------------------------------------------------
    def spent(self, t: datetime | None = None) -> int:
        """This month's sum. A request under way as the month turned counts in both, as does one from the hour before that never
        had an answer: which month it is charged to isn't known."""
        t = (t or now()).astimezone(UTC)
        month, turned = t.strftime("%Y-%m"), t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        row = self.db.one("SELECT CAST(COALESCE(SUM(micros), 0) AS BIGINT) AS n FROM seer_spending WHERE month = ? OR ended = ? "
                          "OR (state <> 'answered' AND at >= ?)", (month, month, iso(turned - timedelta(hours=1))))  # fmt: skip
        return int(row["n"]) if row else 0

    def ask(self, model: str, most: int | None) -> str:
        """Set aside the most a request can cost, before it is sent. Returns its id."""
        if most is None and self.limit is not None:
            raise SpendingLimit(f"the price of {model} isn't known, so its spending can't be limited. Add it to spending.prices")
        t, i = now(), f"ask_{new_id()}"
        with self.db.transaction() as cur:
            if self.db.dialect == "postgres":
                cur.execute("LOCK TABLE seer_spending IN EXCLUSIVE MODE")
            # Written before the sum is read, so that nobody else can write in between; going over takes it back.
            self.db.execute("INSERT INTO seer_spending (id, month, model, micros, state, at) VALUES (?, ?, ?, ?, 'asked', ?)",
                            (i, t.strftime("%Y-%m"), model, most or 0, iso(t)))  # fmt: skip
            if self.limit is not None:
                if why := self.closed(t):
                    log.warning("a request to %s wasn't sent: %s", model, why)
                    raise SpendingLimit(why)
        return i

    def answered(self, i: str, tokens: list[Tokens]) -> float | None:
        """Write down what a request did cost, in dollars. With a price that isn't known, the most stays."""
        costs = [self._cost(t) for t in tokens]
        cost = None if None in costs else sum(c for c in costs if c is not None)
        self.db.execute("UPDATE seer_spending SET micros = COALESCE(?, micros), state = 'answered', tokens = ?, ended = ? "
                        "WHERE id = ?",
                        (cost, dumps([vars(t) for t in tokens]), now().strftime("%Y-%m"), i))  # fmt: skip
        return None if cost is None else dollars(cost)

    def not_sent(self, i: str) -> None:
        """It never reached the model, or was turned away before the model ran."""
        self.db.execute("DELETE FROM seer_spending WHERE id = ?", (i,))

    def unanswered(self, i: str) -> None:
        """No answer came, so nobody can say what it cost: the most stays."""
        state = "stopped" if self.stopping else "unanswered"
        self.db.execute("UPDATE seer_spending SET state = ?, ended = ? WHERE id = ?", (state, now().strftime("%Y-%m"), i))

    # -- saying so -------------------------------------------------------------------------------------------
    def closed(self, t: datetime, more: int = 0) -> str:
        """Why Seer may not spend this much more now, or nothing when it may."""
        if self.limit is None:
            return ""
        if self.spent(t) + more > self.limit:
            back = next_month(t)
            return (f"the model may cost ${self.limit / 1e6:,.2f} a month, and another question could go over that. "
                    f"Seer asks it again from {back:%B} {back.day}")  # fmt: skip
        for most, span, name in SILENT:
            sql = "SELECT COUNT(*) AS n FROM seer_spending WHERE state = 'unanswered' AND at >= ?"
            row = self.db.one(sql, (iso(t - span),))
            if row and row["n"] >= most:
                return (f"the model left {most} questions without an answer in the last {name}, and each may have cost money. "
                        "Seer waits before it asks again")  # fmt: skip
        return ""

    def info(self, least: int = 0) -> dict[str, Any]:
        """``least`` is the least that must be left to ask anything."""
        t, spent = now(), self.spent()
        out: dict[str, Any] = {"month": t.strftime("%Y-%m"), "spent": dollars(spent), "limit": None}
        if self.limit is not None:
            out |= {"limit": dollars(self.limit), "left": dollars(max(0, self.limit - spent)),
                    "reached": spent + least > self.limit, "again": iso(next_month(t))}  # fmt: skip
        return out
