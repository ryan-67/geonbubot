"""Command line for geonbubot.

``smoke`` plays a local baseline game. ``fetch-sets``, ``fetch-replays``, and
``probe-replays`` read public data. The other commands are named now so the
interface stays stable, and they refuse to run until their session.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player import Player
from poke_env.player.baselines import SimpleHeuristicsPlayer

from geonbubot import __version__
from geonbubot.agent.baselines import MaxDamagePlayer, RandomLegalPlayer
from geonbubot.agent.player import GeonbuPlayer
from geonbubot.agent.smoke import format_smoke_result, play_baseline_battle
from geonbubot.data.decisions import rows_from_cache
from geonbubot.data.http import HttpError
from geonbubot.data.probe import probe_replays, render_probe_markdown
from geonbubot.data.replays import ReplayFetchError, fetch_replays
from geonbubot.data.sets import FULL_URL, SetDataError, fetch_sets, load_sets, pinned_snapshot_dir
from geonbubot.env import showdown_settings
from geonbubot.eval.arena import format_results_markdown, run_match, run_sprt_match
from geonbubot.eval.sprt import FIXED_GAMES, GAME_CAP
from geonbubot.formats import BATTLE_FORMAT
from geonbubot.ladder.session import play_ladder
from geonbubot.models.net import LoadedNet, load_net, save_net
from geonbubot.train.bc import train_policy
from geonbubot.train.collect import collect_foul_play, collect_local
from geonbubot.train.league import fit_league, run_league
from geonbubot.train.learn import (
    load_opponent_rows,
    load_value_rows,
    save_models,
    train_opponent,
    train_value,
)
from geonbubot.train.selfplay import run_selfplay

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


train_app = typer.Typer(
    add_completion=False,
    no_args_is_help=True,
    help="Train the policy and value net.",
)
app.add_typer(train_app, name="train")


@app.command()
def play(
    games: Annotated[int, typer.Option(min=1, max=20)] = 1,
    search_ms: Annotated[int, typer.Option(min=0, max=10000)] = 3000,
    websocket: Annotated[str | None, typer.Option()] = None,
    weights: Annotated[Path | None, typer.Option()] = None,
    joint_sets: Annotated[bool, typer.Option(help="Sample complete opponent sets.")] = True,
) -> None:
    """Play the learning agent against max-damage on a local server."""
    url = _local_websocket(websocket)
    result = asyncio.run(
        run_match(
            make_agent=_agent_factory(search_ms, weights, pace_s=1.5, joint_sets=joint_sets),
            make_opponent=_baseline_factory(MaxDamagePlayer),
            opponent="max-damage",
            games=games,
            websocket_url=url,
        )
    )
    typer.echo(
        f"play finished {result.games}: wins {result.wins} "
        f"losses {result.losses} ties {result.ties}"
    )


@app.command()
def ladder(
    games: Annotated[int, typer.Option(min=1)] = 1,
    search_ms: Annotated[int, typer.Option(min=0, max=10000)] = 3000,
    pause_s: Annotated[float, typer.Option(min=0, max=30)] = 2.0,
    csv: Annotated[Path, typer.Option()] = Path("data/ladder/results.csv"),
    weights: Annotated[Path | None, typer.Option()] = None,
    joint_sets: Annotated[bool, typer.Option(help="Sample complete opponent sets.")] = True,
) -> None:
    """Play one battle at a time. Public ladder needs GEONBUBOT_ALLOW_LADDER=1."""
    net = load_net(weights) if weights is not None and weights.is_file() else None
    try:
        summary = play_ladder(
            games=games,
            search_ms=search_ms,
            csv_path=csv,
            net=net,
            pause_s=pause_s,
            joint_sets=joint_sets,
        )
    except (RuntimeError, ValueError, TimeoutError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"games {summary.games}: wins {summary.wins} losses {summary.losses} ties {summary.ties}"
    )
    typer.echo(f"wrote {summary.csv_path}")


@app.command()
def arena(
    games: Annotated[int, typer.Option(min=1, max=890)] = 20,
    search_ms: Annotated[int, typer.Option(min=0, max=10000)] = 3000,
    websocket: Annotated[str | None, typer.Option()] = None,
    weights: Annotated[Path | None, typer.Option()] = None,
    output: Annotated[Path, typer.Option()] = Path("docs/results.md"),
    joint_sets: Annotated[bool, typer.Option(help="Sample complete opponent sets.")] = True,
    identity_evidence: Annotated[
        bool, typer.Option("--infer-forms", help="Resolve Mega ambiguity and Illusion.")
    ] = False,
    promotion: Annotated[
        str,
        typer.Option(help="games, sprt, or fixed. fixed is a 200-game screen."),
    ] = "games",
) -> None:
    """Run the local arena. Same matchups as eval."""
    evaluate(
        games=games,
        search_ms=search_ms,
        websocket=websocket,
        weights=weights,
        output=output,
        joint_sets=joint_sets,
        identity_evidence=identity_evidence,
        promotion=promotion,
    )


@app.command("eval")
def evaluate(
    games: Annotated[int, typer.Option(min=1, max=890)] = 20,
    search_ms: Annotated[int, typer.Option(min=0, max=10000)] = 3000,
    websocket: Annotated[str | None, typer.Option()] = None,
    weights: Annotated[Path | None, typer.Option()] = None,
    output: Annotated[Path, typer.Option()] = Path("docs/results.md"),
    joint_sets: Annotated[bool, typer.Option(help="Sample complete opponent sets.")] = True,
    identity_evidence: Annotated[
        bool, typer.Option("--infer-forms", help="Resolve Mega ambiguity and Illusion.")
    ] = False,
    promotion: Annotated[
        str,
        typer.Option(help="games, sprt, or fixed. fixed is a 200-game screen."),
    ] = "games",
) -> None:
    """Score the agent against random, max-damage, and simple heuristics."""
    if promotion not in {"games", "sprt", "fixed"}:
        raise typer.BadParameter("promotion must be games, sprt, or fixed")
    url = _local_websocket(websocket)
    opponents = (
        ("random-legal", RandomLegalPlayer),
        ("max-damage", MaxDamagePlayer),
        ("simple-heuristics", SimpleHeuristicsPlayer),
    )
    arm_games = FIXED_GAMES if promotion == "fixed" else games
    results = []
    for name, cls in opponents:
        if promotion == "sprt":
            typer.echo(f"playing SPRT vs {name}, cap {GAME_CAP}")
            results.append(
                asyncio.run(
                    run_sprt_match(
                        make_agent=_agent_factory(
                            search_ms,
                            weights,
                            joint_sets=joint_sets,
                            identity_evidence=identity_evidence,
                        ),
                        make_opponent=_baseline_factory(cls),
                        opponent=name,
                        websocket_url=url,
                        cap=GAME_CAP,
                        timeout_s=900.0,
                    )
                )
            )
            continue
        typer.echo(f"playing {arm_games} games vs {name}")
        results.append(
            asyncio.run(
                run_match(
                    make_agent=_agent_factory(
                        search_ms,
                        weights,
                        joint_sets=joint_sets,
                        identity_evidence=identity_evidence,
                    ),
                    make_opponent=_baseline_factory(cls),
                    opponent=name,
                    games=arm_games,
                    websocket_url=url,
                    timeout_s=max(180.0, arm_games * 45.0),
                )
            )
        )
    text = format_results_markdown(results, search_ms=search_ms)
    if identity_evidence:
        text += "\nMega and Illusion evidence enabled.\n"
    if joint_sets:
        text += "\nComplete opponent set sampling enabled.\n"
    if promotion != "games":
        text += f"\nPromotion mode: {promotion}.\n"
        for result in results:
            if result.sprt is not None:
                text += (
                    f"{result.opponent}: SPRT {result.sprt.decision} "
                    f"after {result.sprt.games} games, llr {result.sprt.llr:.3f}.\n"
                )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text, encoding="utf-8")
    typer.echo(text)


@train_app.command("bc")
def train_bc(
    cache: Annotated[Path, typer.Option()] = Path("data/replays"),
    epochs: Annotated[int, typer.Option(min=1, max=30)] = 4,
    weights: Annotated[Path, typer.Option()] = Path("src/geonbubot/models/checkpoints/policy.npz"),
) -> None:
    """Behavior-clone a policy and value net from cached replays."""
    rows = rows_from_cache(cache, load_sets())
    if len(rows) < 8:
        typer.echo(f"Need at least 8 decision rows, found {len(rows)}.", err=True)
        raise typer.Exit(code=1)
    module, stats = train_policy(rows, epochs=epochs)
    save_net(
        module,
        weights,
        metadata={
            "source": "behavior-cloning",
            "rows": stats.rows,
            "epochs": stats.epochs,
            "train_accuracy": round(stats.train_accuracy, 4),
            "holdout_accuracy": round(stats.holdout_accuracy, 4),
            "holdout_top3": round(stats.holdout_top3, 4),
            "holdout_rows": stats.holdout_rows,
            "holdout_brier": round(stats.holdout_brier, 4),
            "holdout_auc": round(stats.holdout_auc, 4),
        },
    )
    typer.echo(
        f"rows {stats.rows} epochs {stats.epochs} "
        f"train_acc {stats.train_accuracy:.3f} holdout_top1 {stats.holdout_accuracy:.3f} "
        f"holdout_top3 {stats.holdout_top3:.3f} "
        f"brier {stats.holdout_brier:.3f} auc {stats.holdout_auc:.3f}"
    )
    typer.echo(f"wrote {weights}")


@train_app.command("collect")
def train_collect_cmd(
    opponent: Annotated[str, typer.Option()] = "foul-play",
    games: Annotated[int, typer.Option(min=1, max=400)] = 20,
    workers: Annotated[int, typer.Option(min=1, max=2)] = 2,
    websocket: Annotated[str | None, typer.Option()] = None,
    foul_play_dir: Annotated[Path, typer.Option()] = Path("/tmp/foul-play"),
    foul_play_python: Annotated[Path, typer.Option()] = Path("/tmp/fp-venv/bin/python"),
    log_dir: Annotated[Path, typer.Option()] = Path("data/learn/foul-play"),
    record_dir: Annotated[Path, typer.Option()] = Path("data/games"),
) -> None:
    """Play local games and save training records."""
    url = _local_websocket(websocket)
    if opponent == "foul-play":
        wins, finished = collect_foul_play(
            games=games,
            workers=workers,
            websocket_url=url,
            foul_play_dir=foul_play_dir,
            foul_play_python=foul_play_python,
            log_dir=log_dir,
            record_dir=record_dir,
        )
    elif opponent in {"heuristic", "self"}:
        wins, finished = collect_local(
            games=games,
            opponent=opponent,
            websocket_url=url,
            record_dir=record_dir,
        )
    else:
        typer.echo("opponent must be foul-play, heuristic, or self", err=True)
        raise typer.Exit(code=2)
    typer.echo(f"{opponent} wins {wins} finished {finished} requested {games}")


@train_app.command("learn")
def train_learn_cmd(
    replay_dir: Annotated[Path, typer.Option()] = Path("data/replays"),
    game_dir: Annotated[Path, typer.Option()] = Path("data/games"),
    foul_play_logs: Annotated[Path, typer.Option()] = Path("data/learn/foul-play"),
    dest: Annotated[Path, typer.Option()] = Path("data/learn"),
) -> None:
    """Train the opponent-category model and the value model."""
    opponent_rows = load_opponent_rows(replay_dir, game_dir, foul_play_logs)
    value_rows = load_value_rows(game_dir)
    opponent, opponent_metrics = train_opponent(opponent_rows)
    value, value_metrics = train_value(value_rows)
    save_models(opponent, value, dest)
    typer.echo(
        f"opponent rows {opponent_metrics.rows} holdout {opponent_metrics.holdout_rows} "
        f"acc {opponent_metrics.holdout_accuracy:.3f} "
        f"baseline {opponent_metrics.baseline_accuracy:.3f}"
    )
    typer.echo(
        f"value rows {value_metrics.rows} holdout {value_metrics.holdout_rows} "
        f"auc {value_metrics.holdout_auc:.3f} brier {value_metrics.holdout_brier:.3f} "
        f"baseline_auc {value_metrics.baseline_auc:.3f} "
        f"baseline_brier {value_metrics.baseline_brier:.3f}"
    )


@train_app.command("league")
def train_league_cmd(
    replay_dir: Annotated[Path, typer.Option()] = Path("data/replays"),
    game_dir: Annotated[Path, typer.Option()] = Path("data/games"),
    foul_play_logs: Annotated[Path | None, typer.Option()] = None,
    dest: Annotated[Path, typer.Option()] = Path("data/learn"),
    iterations: Annotated[int, typer.Option(min=0, max=10)] = 0,
    games: Annotated[int, typer.Option(min=1, max=40)] = 4,
    compare_games: Annotated[int, typer.Option(min=1, max=40)] = 8,
    websocket: Annotated[str | None, typer.Option()] = None,
    foul_play_dir: Annotated[Path, typer.Option()] = Path("/tmp/foul-play"),
    foul_play_python: Annotated[Path, typer.Option()] = Path("/tmp/fp-venv/bin/python"),
    worlds: Annotated[
        int | None,
        typer.Option(
            min=1,
            max=24,
            help="Search worlds for Foul Play and local players. Unset keeps local 12.",
        ),
    ] = None,
    world_ms: Annotated[
        int | None,
        typer.Option(
            min=50,
            max=4000,
            help="Milliseconds per world for Foul Play and local players. Unset keeps local 400.",
        ),
    ] = None,
    promotion: Annotated[
        str,
        typer.Option(help="sprt promotes only on accept. fixed is a 200-game screen."),
    ] = "sprt",
) -> None:
    """Fit counts, and with ``--iterations`` play Foul Play, heuristics, and the champion.

    SPRT mode can play up to 890 Foul Play games in one cycle. The
    simulated average is about 362 games, roughly 8 hours, and a run
    that reaches the cap is about 20 hours. Promotion also requires that
    the head-to-head Wilson upper bound against the champion is at least
    0.50.
    """
    logs = foul_play_logs if foul_play_logs is not None else Path("data/learn/foul-play")
    if iterations <= 0:
        report = fit_league(
            replay_dir=replay_dir,
            game_dir=game_dir,
            foul_play_logs=logs if logs.is_dir() else foul_play_logs,
            dest=dest,
        )
        typer.echo(
            f"opponent_rows {report.opponent_rows} setup_rows {report.setup_rows} "
            f"switch_rows {report.switch_rows} value_rows {report.value_rows}"
        )
        return
    cycles = run_league(
        iterations=iterations,
        games=games,
        compare_games=compare_games,
        websocket_url=_local_websocket(websocket),
        replay_dir=replay_dir,
        game_dir=game_dir,
        foul_play_logs=logs,
        dest=dest,
        foul_play_dir=foul_play_dir,
        foul_play_python=foul_play_python,
        worlds=worlds,
        world_ms=world_ms,
        promotion=promotion,
    )
    for cycle in cycles:
        typer.echo(
            f"iter {cycle.iteration} fp {cycle.foul_play_wins}/{cycle.foul_play_games} "
            f"sh {cycle.heuristic_wins}/{cycle.heuristic_games} "
            f"self {cycle.self_wins}/{cycle.self_games} "
            f"head {cycle.head_wins}/{cycle.head_games} "
            f"sprt {cycle.sprt_decision} promoted {cycle.promoted} "
            f"opponent_rows {cycle.fit.opponent_rows} value_rows {cycle.fit.value_rows}"
        )


@train_app.command("selfplay")
def train_selfplay_cmd(
    iterations: Annotated[int, typer.Option(min=1, max=20)] = 3,
    games: Annotated[int, typer.Option(min=1, max=100)] = 20,
    compare_games: Annotated[int, typer.Option(min=0, max=200)] = 100,
    search_ms: Annotated[int, typer.Option(min=0, max=10000)] = 3000,
    websocket: Annotated[str | None, typer.Option()] = None,
    weights: Annotated[Path, typer.Option()] = Path("src/geonbubot/models/checkpoints/policy.npz"),
) -> None:
    """Improve the net on local self-play. Keeps a checkpoint that does not lose."""
    url = _local_websocket(websocket)
    reports = run_selfplay(
        iterations=iterations,
        games=games,
        websocket_url=url,
        weights=weights,
        search_ms=search_ms,
        compare_games=compare_games,
    )
    for report in reports:
        typer.echo(
            f"iter {report.iteration} games {report.games} wins {report.wins} "
            f"rows {report.rows} acc {report.train_accuracy:.3f} "
            f"elo {report.elo:.0f} kept {report.kept}"
        )


@app.command("fetch-sets")
def fetch_sets_cmd(
    dest: Annotated[
        Path | None,
        typer.Option(help="Snapshot directory. Defaults to data/sets/gen6randombattle."),
    ] = None,
) -> None:
    """Download and pin the gen6randombattle roles, stats and complete sets."""
    directory = dest if dest is not None else _default_snapshot_dest()
    try:
        manifest = fetch_sets(directory, full_url=FULL_URL)
    except (SetDataError, HttpError) as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc
    typer.echo(
        f"Pinned {manifest.format_id}: {manifest.species_count} species, "
        f"{manifest.role_count} roles, fetched {manifest.fetched_on}."
    )
    typer.echo(f"sets sha256 {manifest.sets.sha256}")
    typer.echo(f"stats sha256 {manifest.stats.sha256}")
    if manifest.full is not None:
        typer.echo(f"full sha256 {manifest.full.sha256}")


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


def _local_websocket(websocket: str | None) -> str:
    settings = showdown_settings()
    return websocket if websocket is not None else settings.websocket_uri


def _agent_factory(
    search_ms: int,
    weights: Path | None,
    pace_s: float = 0.0,
    joint_sets: bool = True,
    identity_evidence: bool = False,
) -> Callable[[AccountConfiguration, ServerConfiguration], Player]:
    net = load_net(weights) if weights is not None and weights.is_file() else _default_net()

    def factory(account: AccountConfiguration, server: ServerConfiguration) -> Player:
        return GeonbuPlayer(
            account_configuration=account,
            server_configuration=server,
            battle_format=BATTLE_FORMAT,
            max_concurrent_battles=1,
            log_level=30,
            search_ms=search_ms,
            net=net,
            pace_s=pace_s,
            joint_sets=joint_sets,
            identity_evidence=identity_evidence,
        )

    return factory


def _baseline_factory(
    cls: type[Player],
) -> Callable[[AccountConfiguration, ServerConfiguration], Player]:
    def factory(account: AccountConfiguration, server: ServerConfiguration) -> Player:
        return cls(
            account_configuration=account,
            server_configuration=server,
            battle_format=BATTLE_FORMAT,
            max_concurrent_battles=1,
            log_level=30,
        )

    return factory


def _default_net() -> LoadedNet | None:
    path = Path("src/geonbubot/models/checkpoints/policy.npz")
    if path.is_file():
        return load_net(path)
    return None


def _default_snapshot_dest() -> Path:
    try:
        return pinned_snapshot_dir()
    except FileNotFoundError:
        return Path("data") / "sets" / BATTLE_FORMAT


def main() -> None:
    """Console-script entry point."""
    app()
