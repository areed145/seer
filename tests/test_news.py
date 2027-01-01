"""Seer looks when Dispatch says there is something, and now and then in case it missed that (#94)."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from relay import Envelope, Relay, Source

from seer import news
from seer.bus import MemoryBus, RelayBus
from seer.db import Database
from seer.service import SeerService
from seer.worker import DispatchWorker

from .conftest import config
from .natsutil import apply_streams, eventually, nats_server
from .test_worker import FakeDispatch

DISPATCH = {"url": "http://dispatch:8100", "agent": "seer"}


class Quiet(FakeDispatch):
    """A Dispatch with nothing to do yet, that counts how often it is asked."""

    def __init__(self) -> None:
        super().__init__()
        self.later, self.tasks = self.tasks, []
        self.asked = 0

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.asked += req.url.path == "/work"
        return super().__call__(req)


def said(kind: str) -> Envelope:
    return Envelope(source=Source(service="dispatch", site="lake"), kind=kind, data={})


@contextlib.asynccontextmanager
async def working(link: dict[str, Any], bus: Any = None) -> AsyncIterator[tuple[SeerService, Quiet]]:
    svc, fake = SeerService(config(dispatch=DISPATCH | link), Database("memory"), bus or MemoryBus("seer", "lake")), Quiet()
    worker = DispatchWorker(svc, transport=httpx.MockTransport(fake))
    await svc.news.listen()
    task = asyncio.create_task(worker.run())
    await eventually(lambda: fake.asked >= 1)
    try:
        yield svc, fake
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


@pytest.fixture(autouse=True)
def at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(news, "TOGETHER", 0.01)


async def test_a_new_task_is_worked_when_dispatch_says_so() -> None:
    async with working({"poll": "1h", "recheck": "2h"}) as (svc, fake):
        fake.tasks = fake.later
        await svc.bus.deliver(said("work.case.opened"))  # not about tasks
        await asyncio.sleep(0.1)
        assert fake.asked == 1
        await svc.bus.deliver(said("work.task.created"))
        await eventually(lambda: "task_1" in fake.completed)


async def test_one_whose_event_was_lost_is_worked_on_the_timer() -> None:
    async with working({"poll": "1s", "recheck": "1s"}) as (svc, fake):
        await svc.bus.deliver(said("work.case.opened"))
        fake.tasks = fake.later
        await eventually(lambda: "task_1" in fake.completed)


async def test_it_trusts_events_only_while_it_hears_them_and_has_nothing_left() -> None:
    svc = SeerService(config(dispatch=DISPATCH), Database("memory"), MemoryBus("seer", "lake"))
    n = svc.news
    assert n.patience(False) == 15  # nothing heard yet: this Relay may not carry Dispatch's events
    await n.take(said("work.case.opened"))
    assert (n.patience(False), n.patience(True)) == (300, 15)
    n.bus = RelayBus("seer", "lake", ["nats://127.0.0.1:1"])
    assert n.patience(False) == 15  # no connection


async def test_a_failed_look_is_tried_again_soon() -> None:
    async with working({"poll": "1s", "recheck": "1h"}) as (svc, fake):
        await svc.bus.deliver(said("work.case.opened"))
        fake.tasks = [{"id": "task_2", "case_id": "gone", "step": "x", "title": "?"}]
        await svc.bus.deliver(said("work.task.created"))
        await eventually(lambda: fake.asked >= 2)
        fake.tasks = fake.later
        await eventually(lambda: "task_1" in fake.completed)


async def test_over_a_real_relay(tmp_path: Path) -> None:
    with nats_server(tmp_path) as url:
        await apply_streams(url, ["work", "agents"], site="lake")
        bus = RelayBus("seer", "lake", [url])
        await bus.start()
        try:
            link = {"poll": "1h", "recheck": "2h"}
            async with working(link, bus) as (_, fake), Relay("dispatch", "lake", servers=[url]) as dispatch:
                fake.tasks = fake.later
                await dispatch.publish("work.task.created", {})
                await eventually(lambda: "task_1" in fake.completed)
        finally:
            await bus.close()
