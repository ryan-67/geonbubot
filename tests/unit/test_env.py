"""Env-file loading never prints secrets and does not clobber the process environment."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from geonbubot.env import load_env_file, showdown_settings


def test_load_env_file_sets_missing_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHOWDOWN_USERNAME", raising=False)
    monkeypatch.delenv("SHOWDOWN_PASSWORD", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# comment",
                "SHOWDOWN_USERNAME=local-bot",
                "export SHOWDOWN_PASSWORD='not-a-real-secret'",
                "",
            ]
        ),
        encoding="utf-8",
    )
    load_env_file(env_file)
    assert os.environ["SHOWDOWN_USERNAME"] == "local-bot"
    assert os.environ["SHOWDOWN_PASSWORD"] == "not-a-real-secret"


def test_load_env_file_does_not_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHOWDOWN_USERNAME", "already-set")
    env_file = tmp_path / ".env"
    env_file.write_text("SHOWDOWN_USERNAME=from-file\n", encoding="utf-8")
    load_env_file(env_file)
    assert os.environ["SHOWDOWN_USERNAME"] == "already-set"


def test_missing_env_file_is_ignored(tmp_path: Path) -> None:
    load_env_file(tmp_path / "does-not-exist")


def test_default_websocket_is_loopback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SHOWDOWN_WEBSOCKET_URI", raising=False)
    settings = showdown_settings(tmp_path / "missing.env")
    assert settings.websocket_uri.startswith("ws://127.0.0.1:")
