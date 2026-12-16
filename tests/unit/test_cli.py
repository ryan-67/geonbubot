"""CLI surface for commands that are not implemented yet."""

from __future__ import annotations

from typer.testing import CliRunner

from geonbubot import __version__
from geonbubot.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_help_lists_smoke() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "smoke" in result.stdout
    assert "fetch-replays" in result.stdout


FUTURE_COMMANDS = ("play", "ladder", "arena", "train", "eval", "fetch-replays")


def test_future_commands_refuse_to_run() -> None:
    for command in FUTURE_COMMANDS:
        result = runner.invoke(app, [command])
        assert result.exit_code == 2, command
        assert "lands in S" in result.stderr
