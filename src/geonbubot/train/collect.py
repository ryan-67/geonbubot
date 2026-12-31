"""Collect local training games against Foul Play, heuristics, and ourselves.

Foul Play stays an external process. Two collectors can run at once. A game
that produces no finished record within the timeout is logged and the
collector moves on.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
import time
import uuid
from pathlib import Path

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player.baselines import SimpleHeuristicsPlayer

from geonbubot.agent.player import GeonbuPlayer
from geonbubot.agent.smoke import require_local_websocket
from geonbubot.data.sets import load_sets
from geonbubot.formats import BATTLE_FORMAT

_TIMEOUT_S = 720.0


def collect_foul_play(
    *,
    games: int,
    workers: int,
    websocket_url: str,
    foul_play_dir: Path,
    foul_play_python: Path,
    log_dir: Path,
    record_dir: Path,
) -> tuple[int, int]:
    """Play ``games`` against external Foul Play. Returns wins and finished games."""
    require_local_websocket(websocket_url)
    if games < 1:
        return 0, 0
    workers = max(1, min(workers, 2))
    log_dir.mkdir(parents=True, exist_ok=True)
    names = [f"fpg{index}" for index in range(workers)]
    procs = [_start_foul_play(foul_play_dir, foul_play_python, name, games) for name in names]
    try:
        time.sleep(4)
        return asyncio.run(
            _collect_challenges(
                games=games,
                names=names,
                websocket_url=websocket_url,
                log_dir=log_dir,
                record_dir=record_dir,
            )
        )
    finally:
        for proc in procs:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()


def collect_local(
    *,
    games: int,
    opponent: str,
    websocket_url: str,
    record_dir: Path,
) -> tuple[int, int]:
    """Play SimpleHeuristics or a mirror match and save records."""
    require_local_websocket(websocket_url)
    return asyncio.run(_collect_local(games, opponent, websocket_url, record_dir))


def _start_foul_play(
    directory: Path, python: Path, username: str, games: int
) -> subprocess.Popen[bytes]:
    return subprocess.Popen(
        [
            str(python),
            "-u",
            "run.py",
            "--websocket-uri",
            "local",
            "--ps-username",
            username,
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
            str(games),
            "--save-replay",
            "never",
            "--log-level",
            "WARNING",
        ],
        cwd=directory,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


async def _collect_challenges(
    *,
    games: int,
    names: list[str],
    websocket_url: str,
    log_dir: Path,
    record_dir: Path,
) -> tuple[int, int]:
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    share = [games // len(names)] * len(names)
    for index in range(games % len(names)):
        share[index] += 1
    results = await asyncio.gather(
        *[
            _challenge_loop(name, count, websocket_url, log_dir, record_dir)
            for name, count in zip(names, share, strict=True)
            if count
        ]
    )
    wins = sum(item[0] for item in results)
    finished = sum(item[1] for item in results)
    return wins, finished


async def _challenge_loop(
    opponent: str,
    games: int,
    websocket_url: str,
    log_dir: Path,
    record_dir: Path,
) -> tuple[int, int]:
    player = _player(websocket_url, record_dir, "foul-play", workers=2)
    player._save_replays = str(log_dir)
    wins = 0
    finished = 0
    try:
        for index in range(1, games + 1):
            before = int(player.n_finished_battles)
            started = time.perf_counter()
            try:
                await asyncio.wait_for(player.send_challenges(opponent, 1), timeout=_TIMEOUT_S)
            except TimeoutError:
                print(f"stuck {opponent} game {index}", flush=True)
                await _stop_stuck(player)
                continue
            if int(player.n_finished_battles) > before:
                finished += 1
                wins = int(player.n_won_battles)
            print(
                f"{opponent} game {index} wins={wins} finished={finished} "
                f"seconds={time.perf_counter() - started:.0f}",
                flush=True,
            )
    finally:
        await player.ps_client.stop_listening()  # type: ignore[no-untyped-call]
    return wins, finished


async def _collect_local(
    games: int, opponent: str, websocket_url: str, record_dir: Path
) -> tuple[int, int]:
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    suffix = uuid.uuid4().hex[:6]
    agent = _player(websocket_url, record_dir, opponent, workers=2)
    if opponent == "heuristic":
        other: SimpleHeuristicsPlayer | GeonbuPlayer = SimpleHeuristicsPlayer(
            account_configuration=AccountConfiguration(f"gsh{suffix}", None),
            server_configuration=server,
            battle_format=BATTLE_FORMAT,
            max_concurrent_battles=1,
            log_level=30,
        )
    else:
        other = _player(websocket_url, record_dir, "self", workers=2)
    wins = 0
    finished = 0
    try:
        for index in range(1, games + 1):
            before = int(agent.n_finished_battles)
            started = time.perf_counter()
            try:
                await asyncio.wait_for(agent.battle_against(other, n_battles=1), timeout=_TIMEOUT_S)
            except TimeoutError:
                print(f"stuck {opponent} game {index}", flush=True)
                await _stop_stuck(agent)
                await _stop_stuck(other)
                continue
            if int(agent.n_finished_battles) > before:
                finished += 1
                wins = int(agent.n_won_battles)
            print(
                f"{opponent} game {index} wins={wins} finished={finished} "
                f"seconds={time.perf_counter() - started:.0f}",
                flush=True,
            )
    finally:
        await agent.ps_client.stop_listening()  # type: ignore[no-untyped-call]
        await other.ps_client.stop_listening()  # type: ignore[no-untyped-call]
    return wins, finished


async def _stop_stuck(player: object) -> None:
    """Forfeit unfinished battles so a timed-out game does not keep running."""
    battles = getattr(player, "battles", {})
    client = getattr(player, "ps_client", None)
    if client is None or not isinstance(battles, dict):
        return
    for battle in list(battles.values()):
        if getattr(battle, "finished", False):
            continue
        tag = str(getattr(battle, "battle_tag", "") or "")
        if tag:
            await client.send_message("/forfeit", tag)
    await asyncio.sleep(2)


def _player(websocket_url: str, record_dir: Path, opponent: str, workers: int) -> GeonbuPlayer:
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    suffix = uuid.uuid4().hex[:6]
    player = GeonbuPlayer(
        account_configuration=AccountConfiguration(f"gcl{suffix}", None),
        server_configuration=server,
        battle_format=BATTLE_FORMAT,
        snapshot=load_sets(),
        search_ms=3000,
        max_concurrent_battles=1,
        log_level=30,
        record_dir=record_dir,
        pool_workers=workers,
    )
    # Live search is 4 worlds at 800 ms. Leave 12x400 only when a caller asks.
    player.record_opponent = opponent
    return player
