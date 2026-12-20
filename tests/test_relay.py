"""Across a real Relay: lessons and answers land in JetStream as agents.<site>.*."""

from __future__ import annotations

from pathlib import Path

from relay import Relay

from seer.bus import RelayBus
from seer.db import Database
from seer.service import SeerService

from .conftest import config
from .natsutil import apply_streams, eventually, nats_server


async def test_events_over_relay(tmp_path: Path) -> None:
    with nats_server(tmp_path) as url:
        await apply_streams(url, ["agents"], site="lake")
        svc = SeerService(config(), Database("memory"), RelayBus("seer", "lake", [url]))
        await svc.connect()
        try:
            svc.add_lesson("Boiler", "valve sticks", entities=["ent_BOILER"])
            await svc.ask("boiler", entities=["ent_BOILER"])
            await eventually(lambda: svc.outbox.unsent() == 0)
            async with Relay("t", "lake", servers=[url]) as r:
                envs = await r.replay("agents.lake.>", limit=10)
            assert [e.kind for e in envs] == ["agents.lesson.added", "agents.answer.given"]
        finally:
            await svc.stop()
