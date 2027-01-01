"""Hearing from Dispatch that there is something to do, in place of asking every few seconds (Relay's decision 27).

Dispatch says on Relay when a task is made, a case opens or closes, and a retrospective is written. An event only says when to
look: what is true is still asked of Dispatch. One that was missed is made up for by looking now and then, every
``dispatch.recheck``. Until the first event is heard, and whenever there is no connection or something was left undone, Seer looks
every ``dispatch.poll``, so a Seer whose Relay doesn't carry Dispatch's events works as one without Relay does.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import TYPE_CHECKING

from .settings import parse_duration

if TYPE_CHECKING:
    from relay import Envelope

    from .bus import Bus
    from .config import DispatchLink

log = logging.getLogger("seer.news")

TASKS = ("work.task.created", "work.task.released", "work.task.handed_off")
CASES = ("work.case.opened", "work.case.updated")
CLOSED = ("work.case.closed", "work.retrospective.skipped")  # nobody is writing one, so the case may have a draft
RETROSPECTIVES = ("work.retrospective.written",)

TOGETHER = 1.0  # seconds to wait for what comes with an event: a flood of cases is one look, not one for each
AGAIN = 2.0  # seconds until the next try to listen


class Bell:
    """Rings when Dispatch says one of some kinds of event."""

    def __init__(self, news: News, kinds: tuple[str, ...]) -> None:
        self.news, self.kinds = news, kinds
        self.rung = asyncio.Event()

    async def wait(self, more: bool = False) -> None:
        """Until it is time to look again. ``more`` says that the last look left something undone."""
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.rung.wait(), self.news.patience(more))
            await asyncio.sleep(TOGETHER)
        self.rung.clear()


class News:
    def __init__(self, bus: Bus, link: DispatchLink) -> None:
        self.bus = bus
        self.poll = parse_duration(link.poll).total_seconds()
        self.recheck = max(self.poll, parse_duration(link.recheck).total_seconds())
        self.heard = False
        self.bells: list[Bell] = []

    def bell(self, kinds: tuple[str, ...]) -> Bell:
        self.bells.append(Bell(self, kinds))
        return self.bells[-1]

    def patience(self, more: bool) -> float:
        return self.recheck if self.heard and self.bus.connected and not more else self.poll

    async def take(self, env: Envelope) -> None:
        if not self.heard:
            self.heard = True
            log.info("hearing Dispatch's events: looking when one comes, and every %.0f s", self.recheck)
        for b in self.bells:
            if env.kind in b.kinds:
                b.rung.set()

    async def listen(self) -> None:
        """Start to hear Dispatch, however long the connection takes. It lasts through a lost connection."""
        while True:
            try:
                await self.bus.listen("work.>", self.take)
                return
            except Exception as e:
                log.debug("can't listen yet (%s)", e)
            await asyncio.sleep(AGAIN)
