"""Command line for geonbubot.

S1 implements ``smoke`` against a local server. The other commands are named
now so the interface stays stable, and they refuse to run until their session.
"""

from __future__ import annotations

import asyncio
from typing import Annotated

import typer

from geonbubot import __version__
from geonbubot.agent.smoke import format_smoke_result, play_baseline_battle
from geonbubot.env import showdown_settings

app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Learning agent for Pokémon Showdown gen6randombattle.",
)


def _version(value: bool) -> None:
    if value:
        typer.echo(__version__)
        raise typer.Exit()


@app.callback()
def callback(
    version: Annotated[
        bool,
        typer.Option("--version", callback=_version, is_eager=True, help="Print the version."),
    ] = False,
) -> None:
    """Learning agent for Pokémon Showdown gen6randombattle."""


def _later(milestone: str, feature: str) -> None:
    typer.echo(f"{feature} lands in {milestone}.", err=True)
    raise typer.Exit(code=2)


@app.command()
def smoke(
    games: Annotated[int, typer.Option(min=1, max=5, help="Local games to play.")] = 1,
    websocket: Annotated[
        str | None,
        typer.Option(help="Loopback Showdown websocket. Defaults to SHOWDOWN_WEBSOCKET_URI."),
    ] = None,
) -> None:
    """Play random-legal versus max-damage on a local Showdown server."""
    settings = showdown_settings()
    url = websocket if websocket is not None else settings.websocket_uri
    try:
        result = asyncio.run(
            play_baseline_battle(websocket_url=url, n_battles=games),
        )
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from exc
    except TimeoutError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(format_smoke_result(result))
    if not result.finished:
        raise typer.Exit(code=1)


@app.command()
def play() -> None:
    """Play with the learned agent."""
    _later("S7", "The agent loop")


@app.command()
def ladder() -> None:
    """Queue games on the public ladder."""
    _later("S12", "Ladder play")


@app.command()
def arena() -> None:
    """Run a local evaluation match."""
    _later("S4", "The arena runner")


@app.command()
def train() -> None:
    """Train policy or value networks."""
    _later("S6", "Training")


@app.command("eval")
def evaluate() -> None:
    """Score a checkpoint in the arena."""
    _later("S4", "Evaluation")


@app.command("fetch-replays")
def fetch_replays() -> None:
    """Download public gen6randombattle replays."""
    _later("S2", "Replay fetch")


def main() -> None:
    """Console-script entry point."""
    app()
