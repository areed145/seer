from __future__ import annotations

from pathlib import Path

import pytest

from seer.config import load_config


def test_tokens_come_from_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEER_HELM_TOKEN", "s3")
    monkeypatch.delenv("UNSET", raising=False)
    f = tmp_path / "seer.yaml"
    f.write_text("""
dispatch: {url: "http://d", token: "${SEER_HELM_TOKEN}"}
lattice: {url: "http://l", token: "${UNSET}"}
neighbors: [{name: helm, url: "http://h/mcp", token: "${SEER_HELM_TOKEN}"}, {name: relay, url: "http://r/mcp", token: plain}]
""")
    cfg = load_config(f)
    assert cfg.dispatch.token == "s3" and cfg.lattice.token is None
    assert [n.token for n in cfg.neighbors] == ["s3", "plain"]
