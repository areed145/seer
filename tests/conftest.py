from __future__ import annotations

from typing import Any

import pytest

from seer.bus import MemoryBus
from seer.config import Config
from seer.db import Database
from seer.service import SeerService


def config(**kw: Any) -> Config:
    raw: dict[str, Any] = {"site": "lake", "provider": {"type": "echo"}}
    raw.update(kw)
    return Config.model_validate(raw)


@pytest.fixture
def svc() -> SeerService:
    s = SeerService(config(), Database("memory"), MemoryBus("seer", "lake"))
    s.add_lesson("Boiler pressure drops at 6 am", "The make-up valve sticks when the night setback ends.",
                 tags=["boiler", "valve"], entities=["ent_BOILER"])
    s.add_lesson("Freezer warms after defrost", "A 20 minute rise after defrost is normal.", tags=["freezer"],
                 entities=["ent_FREEZER"])
    s.add_lesson("Valve packing leaks", "Tighten the packing nut a quarter turn; replace after three.", tags=["valve"])
    return s
