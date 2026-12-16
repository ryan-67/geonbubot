"""Command line for geonbubot.

``smoke`` plays a local baseline game. ``fetch-sets``, ``fetch-replays``, and
``probe-replays`` read public data. The other commands are named now so the
interface stays stable, and they refuse to run until their session.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

import typer

from geonbubot import __version__
from geonbubot.agent.smoke import format_smoke_result, play_baseline_battle
from geonbubot.data.http import HttpError
from geonbubot.data.probe import probe_replays, render_probe_markdown
from geonbubot.data.replays import ReplayFetchError, fetch_replays
from geonbubot.data.sets import SetDataError, fetch_sets, pinned_snapshot_dir
from geonbubot.env import showdown_settings
from geonbubot.formats import BATTLE_FORMAT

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


@app.command("fetch-sets")
def fetch_sets_cmd(
    dest: Annotated[
        Path | None,
        typer.Option(help="Snapshot directory. Defaults to data/sets/gen6randombattle."),
    ] = None,
) -> None:
    """Download and pin the gen6randombattle sets and stats."""
    directory = dest if dest is not None else _default_snapshot_dest()
    try:
        manifest = fetch_sets(directory)
    except (SetDataError, HttpError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Pinned {manifest.format_id}: {manifest.species_count} species, "
        f"{manifest.role_count} roles, fetched {manifest.fetched_on}."
    )
    typer.echo(f"sets sha256 {manifest.sets.sha256}")
    typer.echo(f"stats sha256 {manifest.stats.sha256}")


@app.command("fetch-replays")
def fetch_replays_cmd(
    limit: Annotated[int, typer.Option(min=1, help="Full replays to download this run.")] = 20,
    min_rating: Annotated[
        int | None,
        typer.Option(
            min=0,
            help="Keep replays rated at least this high. Unrated replays are skipped.",
        ),
    ] = None,
    max_requests: Annotated[
        int,
        typer.Option(min=1, max=8000, help="Stop after this many HTTP requests."),
    ] = 100,
    min_interval: Annotated[
        float,
        typer.Option(min=0.5, max=5.0, help="Seconds between requests. Floor is 0.5."),
    ] = 1.0,
    cache: Annotated[
        Path,
        typer.Option(help="Cache directory. Gitignored. Raw replays stay here."),
    ] = Path("data/replays"),
) -> None:
    """Download public gen6randombattle replays into a local cache."""
    try:
        result = fetch_replays(
            cache,
            limit=limit,
            min_rating=min_rating,
            max_requests=max_requests,
            min_interval=min_interval,
        )
    except (ReplayFetchError, HttpError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Downloaded {result.downloaded} replays "
        f"(cached skips {result.skipped_cached}, "
        f"below min rating {result.skipped_rating}, "
        f"private {result.skipped_private}) "
        f"in {result.requests} requests."
    )
    if result.exhausted:
        typer.echo("Search cursor is exhausted.")


@app.command("probe-replays")
def probe_replays_cmd(
    max_requests: Annotated[
        int,
        typer.Option(min=1, max=300, help="Search requests to spend, including one control."),
    ] = 50,
    output: Annotated[
        Path | None,
        typer.Option(help="Write the markdown report to this path."),
    ] = None,
) -> None:
    """Count recent public gen6randombattle replays by rating."""
    try:
        report = probe_replays(max_requests=max_requests)
    except (ReplayFetchError, HttpError, ValueError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    text = render_probe_markdown(report)
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(text, encoding="utf-8")
    typer.echo(text)


def _default_snapshot_dest() -> Path:
    try:
        return pinned_snapshot_dir()
    except FileNotFoundError:
        return Path("data") / "sets" / BATTLE_FORMAT


def main() -> None:
    """Console-script entry point."""
    app()
