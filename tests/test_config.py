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


def test_an_empty_token_variable_is_the_same_as_an_unset_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    f = tmp_path / "seer.yaml"
    f.write_text("http: {token: from-the-file}")
    monkeypatch.setenv("SEER_TOKEN", "")
    assert load_config(f).http.token == "from-the-file"
    f.write_text('http: {token: "${SEER_TOKEN}"}')
    for value in ("", None):
        monkeypatch.setenv("SEER_TOKEN", value) if value is not None else monkeypatch.delenv("SEER_TOKEN")
        with pytest.raises(ValidationError, match="isn't set"):
            load_config(f)
    monkeypatch.setenv("SEER_TOKEN", "s3")
    assert load_config(f).http.token == "s3"


@pytest.mark.parametrize("text", ["", "http: {port: 8000}", 'http: {token: ""}'])
def test_a_file_that_asks_for_no_token_still_runs_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    f = tmp_path / "seer.yaml"
    f.write_text(text)
    monkeypatch.setenv("SEER_TOKEN", "")
    assert not load_config(f).http.token
    monkeypatch.delenv("SEER_TOKEN")
    assert not load_config(f).http.token
