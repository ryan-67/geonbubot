"""League training against Foul Play, past play, and SimpleHeuristics.

``run_league`` plays the games. ``fit_league`` only counts.

The opponent counts come from rated replay logs and from Foul Play's public
actions. The value counts come from our own finished games. A learned score
may nudge a close search choice. It does not replace the search. Promotion
requires the Foul Play SPRT to accept. The old Wilson gate is reporting only.
The fixed 200-game mode is a screen and does not promote.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import time
import uuid
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player.baselines import SimpleHeuristicsPlayer

from geonbubot.agent.player import GeonbuPlayer
from geonbubot.agent.smoke import require_local_websocket
from geonbubot.belief.posterior import normalize_name
from geonbubot.data.sets import load_sets
from geonbubot.eval.arena import run_match
from geonbubot.eval.elo import RateInterval, wilson_interval
from geonbubot.eval.sprt import FIXED_GAMES, GAME_CAP, SprtState, league_promoted, sprt_decision
from geonbubot.formats import BATTLE_FORMAT

_SETUP = {
    "swordsdance",
    "dragondance",
    "nastyplot",
    "calmmind",
    "quiverdance",
    "shellsmash",
    "bulkup",
    "coil",
    "agility",
    "rockpolish",
    "tailglow",
    "bellydrum",
    "shiftgear",
    "honeclaws",
    "workup",
    "growth",
}


@dataclass(frozen=True)
class LeagueFit:
    """Counts written by one fit. No player names."""

    opponent_rows: int
    value_rows: int
    setup_rows: int
    switch_rows: int


def fit_league(
    *,
    replay_dir: Path,
    game_dir: Path,
    foul_play_logs: Path | None,
    dest: Path,
) -> LeagueFit:
    """Fit opponent and value counts and write them under ``dest``."""
    opponent: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    opponent_rows = 0
    setup_rows = 0
    switch_rows = 0
    for log in _replay_logs(replay_dir):
        added, setups, switches = _count_opponent(log, opponent)
        opponent_rows += added
        setup_rows += setups
        switch_rows += switches
    if foul_play_logs is not None and foul_play_logs.is_dir():
        for path in sorted(foul_play_logs.glob("*.html")):
            log = _html_log(path)
            added, setups, switches = _count_named(log, "fpguest", opponent)
            opponent_rows += added
            setup_rows += setups
            switch_rows += switches
    value: dict[str, dict[str, int]] = {"win": defaultdict(int), "loss": defaultdict(int)}
    value_rows = 0
    if game_dir.is_dir():
        for path in sorted(game_dir.glob("*.json")):
            value_rows += _count_value(path, value)
    dest.mkdir(parents=True, exist_ok=True)
    payload = {
        "opponent": {species: dict(moves) for species, moves in opponent.items()},
        "value": {"win": dict(value["win"]), "loss": dict(value["loss"])},
        "opponent_rows": opponent_rows,
        "value_rows": value_rows,
        "setup_rows": setup_rows,
        "switch_rows": switch_rows,
    }
    (dest / "league.json").write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return LeagueFit(opponent_rows, value_rows, setup_rows, switch_rows)


def should_promote(
    head_to_head: RateInterval,
    candidate_fp: RateInterval | None,
    champion_fp: RateInterval | None,
) -> bool:
    """Old Wilson gate. Reporting only. It does not promote a league cycle."""
    if head_to_head.low <= 0.5:
        return False
    if candidate_fp is None or champion_fp is None:
        return False
    return candidate_fp.high >= champion_fp.low


def interval(wins: int, games: int) -> RateInterval:
    """Wilson interval for a finished match."""
    return wilson_interval(wins, games)


@dataclass(frozen=True)
class IterationReport:
    """One league cycle. Counts are games actually finished."""

    iteration: int
    foul_play_wins: int
    foul_play_games: int
    heuristic_wins: int
    heuristic_games: int
    self_wins: int
    self_games: int
    head_wins: int
    head_games: int
    promoted: bool
    promotion: str
    sprt_decision: str
    fit: LeagueFit


def run_league(
    *,
    iterations: int,
    games: int,
    compare_games: int,
    websocket_url: str,
    replay_dir: Path,
    game_dir: Path,
    foul_play_logs: Path,
    dest: Path,
    foul_play_dir: Path,
    foul_play_python: Path,
    worlds: int | None = None,
    world_ms: int | None = None,
    promotion: str = "sprt",
) -> list[IterationReport]:
    """Play a few cycles and promote only when the Foul Play SPRT accepts."""
    if promotion not in {"sprt", "fixed"}:
        raise ValueError("promotion must be sprt or fixed")
    require_local_websocket(websocket_url)
    reports: list[IterationReport] = []
    champion_fp: RateInterval | None = None
    for iteration in range(1, iterations + 1):
        fit = fit_league(
            replay_dir=replay_dir,
            game_dir=game_dir,
            foul_play_logs=foul_play_logs if foul_play_logs.is_dir() else None,
            dest=dest,
        )
        fp_wins, fp_games, sprt = _play_foul_play(
            games=games,
            websocket_url=websocket_url,
            foul_play_dir=foul_play_dir,
            foul_play_python=foul_play_python,
            logs=foul_play_logs,
            learn=True,
            worlds=worlds,
            world_ms=world_ms,
            promotion=promotion,
        )
        fp_interval = wilson_interval(fp_wins, fp_games) if fp_games else None
        if champion_fp is None:
            champion_fp = wilson_interval(41, 100)
        heuristic = asyncio.run(
            _play_local(
                websocket_url,
                games,
                opponent="heuristic",
                learn=False,
                worlds=worlds,
                world_ms=world_ms,
            )
        )
        mirror = asyncio.run(
            _play_local(
                websocket_url,
                games,
                opponent="self",
                learn=False,
                worlds=worlds,
                world_ms=world_ms,
            )
        )
        head = asyncio.run(
            _play_local(
                websocket_url,
                compare_games,
                opponent="champion",
                learn=True,
                worlds=worlds,
                world_ms=world_ms,
            )
        )
        head_interval = wilson_interval(head[0], head[1])
        # Kept so the cycle file can still print the old Wilson comparison.
        should_promote(head_interval, fp_interval, champion_fp)
        decision = sprt.decision if sprt is not None else "none"
        promoted = league_promoted(
            mode=promotion,
            decision=decision,
            head_to_head_high=head_interval.high,
        )
        reports.append(
            IterationReport(
                iteration=iteration,
                foul_play_wins=fp_wins,
                foul_play_games=fp_games,
                heuristic_wins=heuristic[0],
                heuristic_games=heuristic[1],
                self_wins=mirror[0],
                self_games=mirror[1],
                head_wins=head[0],
                head_games=head[1],
                promoted=promoted,
                promotion=promotion,
                sprt_decision=decision,
                fit=fit,
            )
        )
        _write_cycle(dest, reports[-1], fp_interval, head_interval)
    return reports


def _write_cycle(
    dest: Path,
    report: IterationReport,
    fp_interval: RateInterval | None,
    head_interval: RateInterval,
) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    fp = "none"
    if fp_interval is not None:
        fp = f"{fp_interval.win_rate:.3f} {fp_interval.low:.3f}-{fp_interval.high:.3f}"
    text = (
        f"iteration {report.iteration}\n"
        f"foul_play {report.foul_play_wins}/{report.foul_play_games} {fp}\n"
        f"heuristic {report.heuristic_wins}/{report.heuristic_games}\n"
        f"self {report.self_wins}/{report.self_games}\n"
        f"head {report.head_wins}/{report.head_games} "
        f"{head_interval.low:.3f}-{head_interval.high:.3f}\n"
        f"promotion {report.promotion} sprt {report.sprt_decision}\n"
        f"promoted {report.promoted}\n"
        f"opponent_rows {report.fit.opponent_rows} value_rows {report.fit.value_rows}\n"
    )
    (dest / f"cycle-{report.iteration}.txt").write_text(text, encoding="utf-8")


async def _play_local(
    websocket_url: str,
    games: int,
    *,
    opponent: str,
    learn: bool,
    worlds: int | None = None,
    world_ms: int | None = None,
) -> tuple[int, int]:
    if games < 1:
        return 0, 0
    snapshot = load_sets()
    # Unset flags keep the legacy local budget. The Foul Play challenge uses
    # the live default unless the same flags are set.
    local_worlds = 12 if worlds is None else worlds
    local_world_ms = 400 if world_ms is None else world_ms

    def agent(account: AccountConfiguration, server: ServerConfiguration) -> GeonbuPlayer:
        player = GeonbuPlayer(
            account_configuration=account,
            server_configuration=server,
            battle_format=BATTLE_FORMAT,
            snapshot=snapshot,
            search_ms=3000,
            max_concurrent_battles=1,
            log_level=30,
        )
        player.world_ms = local_world_ms
        player.search_worlds = local_worlds
        player.learn = learn
        return player

    def other(account: AccountConfiguration, server: ServerConfiguration) -> object:
        if opponent == "heuristic":
            return SimpleHeuristicsPlayer(
                account_configuration=account,
                server_configuration=server,
                battle_format=BATTLE_FORMAT,
                max_concurrent_battles=1,
                log_level=30,
            )
        rival = GeonbuPlayer(
            account_configuration=account,
            server_configuration=server,
            battle_format=BATTLE_FORMAT,
            snapshot=snapshot,
            search_ms=3000,
            max_concurrent_battles=1,
            log_level=30,
        )
        rival.world_ms = local_world_ms
        rival.search_worlds = local_worlds
        rival.learn = False
        return rival

    result = await run_match(
        make_agent=agent,
        make_opponent=other,  # type: ignore[arg-type]
        opponent=opponent,
        games=games,
        websocket_url=websocket_url,
        timeout_s=max(900.0, games * 180.0),
    )
    return result.wins, result.games


def _play_foul_play(
    *,
    games: int,
    websocket_url: str,
    foul_play_dir: Path,
    foul_play_python: Path,
    logs: Path,
    learn: bool,
    worlds: int | None = None,
    world_ms: int | None = None,
    promotion: str = "sprt",
) -> tuple[int, int, SprtState | None]:
    limit = GAME_CAP if promotion == "sprt" else FIXED_GAMES
    if limit < 1 or not foul_play_dir.is_dir() or not foul_play_python.is_file():
        return 0, 0, None
    del games
    logs.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            str(foul_play_python),
            "-u",
            "run.py",
            "--websocket-uri",
            "local",
            "--ps-username",
            "fpguest",
            "--bot-mode",
            "accept_challenge",
            "--pokemon-format",
            BATTLE_FORMAT,
            "--search-time-ms",
            "800",
            "--search-parallelism",
            "2",
            "--search-threads",
            "1",
            "--run-count",
            str(limit),
            "--save-replay",
            "never",
            "--log-level",
            "WARNING",
        ],
        cwd=foul_play_dir,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(3)
        wins, played, state = asyncio.run(
            _challenge_foul_play(
                websocket_url,
                limit,
                logs,
                learn,
                worlds=worlds,
                world_ms=world_ms,
                promotion=promotion,
            )
        )
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    return wins, played, state


async def _challenge_foul_play(
    websocket_url: str,
    games: int,
    logs: Path,
    learn: bool,
    *,
    worlds: int | None = None,
    world_ms: int | None = None,
    promotion: str = "sprt",
) -> tuple[int, int, SprtState]:
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    suffix = uuid.uuid4().hex[:6]
    player = GeonbuPlayer(
        account_configuration=AccountConfiguration(f"gbl{suffix}", None),
        server_configuration=server,
        battle_format=BATTLE_FORMAT,
        snapshot=load_sets(),
        search_ms=3000,
        max_concurrent_battles=1,
        log_level=30,
    )
    # Defaults follow the live player: 4 worlds at 800 ms. 12x400 is legacy.
    if worlds is not None:
        player.search_worlds = worlds
    if world_ms is not None:
        player.world_ms = world_ms
    player.learn = learn
    player._save_replays = str(logs)
    wins = 0
    played = 0
    state = sprt_decision(0, 0, cap=games)
    try:
        for _game in range(games):
            before = int(player.n_finished_battles)
            await player.send_challenges("fpguest", 1)
            if int(player.n_finished_battles) <= before:
                break
            played += 1
            wins = int(player.n_won_battles)
            if promotion == "sprt":
                state = sprt_decision(wins, played, cap=games)
                if state.decision != "continue":
                    break
            else:
                state = SprtState(games=played, wins=wins, llr=0.0, decision="cap")
    finally:
        await player.ps_client.stop_listening()  # type: ignore[no-untyped-call]
    if promotion == "sprt" and state.decision == "continue":
        state = sprt_decision(wins, played, cap=max(played, 1))
    return wins, played, state


def _replay_logs(replay_dir: Path) -> list[str]:
    raw = replay_dir / "raw"
    if not raw.is_dir():
        return []
    logs: list[str] = []
    for path in sorted(raw.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and isinstance(payload.get("log"), str):
            logs.append(payload["log"])
    return logs


def _html_log(path: Path) -> str:
    text = path.read_text(errors="replace")
    start = text.find("|player|")
    end = text.find("</script>", start)
    if start < 0 or end < 0:
        return ""
    return text[start:end]


def _count_opponent(log: str, opponent: dict[str, dict[str, int]]) -> tuple[int, int, int]:
    """Count both sides. Replay logs do not say which side was Foul Play."""
    return _count_named(log, "", opponent)


def _count_named(
    log: str, marker: str, opponent: dict[str, dict[str, int]]
) -> tuple[int, int, int]:
    sides = _sides(log, marker)
    active: dict[str, str] = {}
    rows = setups = switches = 0
    for raw in log.splitlines():
        if not raw.startswith("|"):
            continue
        parts = raw.split("|")
        kind = parts[1] if len(parts) > 1 else ""
        if kind in {"switch", "drag"} and len(parts) > 3:
            side = parts[2][:2]
            species = normalize_name(parts[3].split(",")[0])
            if side in sides and active.get(side) and species:
                opponent[active[side]]["switch"] += 1
                rows += 1
                switches += 1
            if side:
                active[side] = species
        elif kind == "move" and len(parts) > 3:
            side = parts[2][:2]
            move = normalize_name(parts[3])
            species = active.get(side, "")
            if side in sides and species and move:
                opponent[species][move] += 1
                rows += 1
                if move in _SETUP:
                    setups += 1
    return rows, setups, switches


def _sides(log: str, marker: str) -> set[str]:
    if not marker:
        return {"p1", "p2"}
    found: set[str] = set()
    for raw in log.splitlines():
        if raw.startswith("|player|") and marker in raw.casefold():
            parts = raw.split("|")
            if len(parts) > 2:
                found.add(parts[2])
    return found or {"p1", "p2"}


def _count_value(path: Path, value: dict[str, dict[str, int]]) -> int:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return 0
    if not isinstance(payload, dict):
        return 0
    won = payload.get("won")
    bucket = "win" if won is True else "loss" if won is False else ""
    if not bucket:
        return 0
    decisions = payload.get("decisions")
    if not isinstance(decisions, list):
        return 0
    rows = 0
    for decision in decisions:
        if not isinstance(decision, dict):
            continue
        action = str(decision.get("action") or "")
        kind = "switch" if " switch " in f" {action} " else "move"
        value[bucket][kind] += 1
        rows += 1
    return rows
