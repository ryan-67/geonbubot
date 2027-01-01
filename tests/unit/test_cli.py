"""CLI surface for commands that are not implemented yet."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from geonbubot import __version__
from geonbubot.cli import app
from geonbubot.data.replays import FetchReplaysResult

_ANSI = re.compile(r"\x1b\[[0-9;]*m")

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_help_lists_smoke() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "smoke" in result.stdout
    assert "fetch-sets" in result.stdout
    assert "fetch-replays" in result.stdout
    assert "probe-replays" in result.stdout


@pytest.mark.parametrize("command", ["arena", "eval", "play", "ladder"])
def test_local_evaluation_exposes_joint_sets(command: str) -> None:
    result = runner.invoke(app, [command, "--help"])
    assert result.exit_code == 0
    text = _ANSI.sub("", result.stdout)
    assert "--joint-sets" in text
    assert "--no-joint-sets" in text
    if command in {"arena", "eval"}:
        assert "--promotion" in text
        assert "--infer-forms" in text


def test_league_exposes_the_search_budget() -> None:
    result = runner.invoke(app, ["train", "league", "--help"])
    assert result.exit_code == 0
    text = _ANSI.sub("", result.stdout)
    assert "--worlds" in text
    assert "--world-ms" in text
    assert "local 12" in text
    assert "local 400" in text
    assert "--promotion" in text
    assert "890" in text
    assert "0.50" in text


def test_data_commands_document_their_options() -> None:
    replays = runner.invoke(app, ["fetch-replays", "--help"])
    assert replays.exit_code == 0
    replays_text = _ANSI.sub("", replays.stdout)
    assert "--limit" in replays_text
    assert "--min-rating" in replays_text
    probe = runner.invoke(app, ["probe-replays", "--help"])
    assert probe.exit_code == 0
    assert "--max-requests" in _ANSI.sub("", probe.stdout)


def test_fetch_replays_cli_passes_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake(
        cache: Path,
        *,
        limit: int,
        min_rating: int | None,
        max_requests: int,
        min_interval: float = 1.0,
        client: object = None,
    ) -> FetchReplaysResult:
        captured["cache"] = cache
        captured["limit"] = limit
        captured["min_rating"] = min_rating
        captured["max_requests"] = max_requests
        return FetchReplaysResult(
            downloaded=0,
            skipped_cached=0,
            skipped_rating=0,
            skipped_private=0,
            requests=0,
            exhausted=True,
            cache_dir=cache,
        )

    monkeypatch.setattr("geonbubot.cli.fetch_replays", fake)
    result = runner.invoke(
        app,
        [
            "fetch-replays",
            "--limit",
            "3",
            "--min-rating",
            "1500",
            "--max-requests",
            "10",
            "--cache",
            str(tmp_path),
        ],
    )
    assert result.exit_code == 0
    assert captured == {
        "cache": tmp_path,
        "limit": 3,
        "min_rating": 1500,
        "max_requests": 10,
    }
    assert "Downloaded 0" in result.stdout


def test_train_help_lists_selfplay() -> None:
    result = runner.invoke(app, ["train", "--help"])
    assert result.exit_code == 0
    assert "selfplay" in result.stdout
    assert "bc" in result.stdout
