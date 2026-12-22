from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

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


def test_the_http_token_comes_from_the_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SEER_TOKEN", raising=False)
    monkeypatch.setenv("SEER_API_TOKEN", "s3")
    f = tmp_path / "seer.yaml"
    f.write_text('http: {token: "${SEER_API_TOKEN}"}')
    assert load_config(f).http.token == "s3"
    f.write_text("http: {token: plain}")
    assert load_config(f).http.token == "plain"
    assert load_config().http.token is None


@pytest.mark.parametrize("value", [None, ""])
def test_an_http_token_whose_variable_is_not_set_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    monkeypatch.delenv("SEER_TOKEN", raising=False)
    monkeypatch.delenv("SEER_API_TOKEN", raising=False)
    if value is not None:
        monkeypatch.setenv("SEER_API_TOKEN", value)
    f = tmp_path / "seer.yaml"
    f.write_text('http: {token: "${SEER_API_TOKEN}"}')
    with pytest.raises(ValidationError, match="isn't set"):
        load_config(f)
