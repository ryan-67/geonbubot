"""Expert iteration against a local Showdown server.

Each iteration plays the current net, trains on the search actions from those
games, and keeps the new weights when they win more games than the previous
net. The server must be loopback.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import math
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player import Player
from poke_env.player.baselines import SimpleHeuristicsPlayer

from geonbubot.agent.baselines import MaxDamagePlayer
from geonbubot.agent.player import GeonbuPlayer
from geonbubot.agent.smoke import require_local_websocket
from geonbubot.data.decisions import DecisionRow
from geonbubot.eval.elo import wilson_interval
from geonbubot.formats import BATTLE_FORMAT
from geonbubot.models.features import ActionOption, PublicState, action_vector, state_vector
from geonbubot.models.net import LoadedNet, PolicyValueNet, load_net, save_net
from geonbubot.train.bc import train_policy


@dataclass(frozen=True)
class SelfPlayReport:
    """One iteration. ``kept`` is true when the new net replaced the previous one."""

    iteration: int
    games: int
    wins: int
    rows: int
    kept: bool
    train_accuracy: float
    elo: float


def run_selfplay(
    *,
    iterations: int,
    games: int,
    websocket_url: str,
    weights: Path,
    search_ms: int = 3000,
    compare_games: int = 4,
) -> list[SelfPlayReport]:
    """Play, train, and maybe replace ``weights``. Returns one report per iteration."""
    if iterations < 1 or games < 1:
        raise ValueError("iterations and games must be at least 1")
    require_local_websocket(websocket_url)
    reports: list[SelfPlayReport] = []
    current = load_net(weights) if weights.is_file() else None
    for index in range(1, iterations + 1):
        rows, wins = asyncio.run(
            _collect(websocket_url, games, current, search_ms),
        )
        elo = wilson_interval(wins, games).elo if games else 1000.0
        if not rows:
            reports.append(
                SelfPlayReport(
                    iteration=index,
                    games=games,
                    wins=wins,
                    rows=0,
                    kept=False,
                    train_accuracy=0.0,
                    elo=elo,
                )
            )
            continue
        start = copy.deepcopy(current.module) if current is not None else None
        module, stats = train_policy(rows, epochs=2, seed=index, module=start)
        candidate = LoadedNet(
            module=module, state_dim=module.state_dim, action_dim=module.action_dim
        )
        kept = True
        if current is not None and compare_games > 0:
            new_wins = asyncio.run(
                _compare(websocket_url, compare_games, candidate, current, search_ms),
            )
            kept = wilson_interval(new_wins, compare_games).low > 0.5
        if kept:
            save_net(
                module,
                weights,
                metadata={"source": "selfplay", "iteration": index, "rows": len(rows)},
            )
            current = candidate
        reports.append(
            SelfPlayReport(
                iteration=index,
                games=games,
                wins=wins,
                rows=len(rows),
                kept=kept,
                train_accuracy=stats.train_accuracy,
                elo=elo,
            )
        )
    return reports


async def _collect(
    websocket_url: str,
    games: int,
    net: LoadedNet | None,
    search_ms: int,
) -> tuple[list[DecisionRow], int]:
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    suffix = uuid.uuid4().hex[:6]
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    agent = GeonbuPlayer(
        account_configuration=AccountConfiguration(f"gself{suffix}", None),
        battle_format=BATTLE_FORMAT,
        server_configuration=server,
        max_concurrent_battles=1,
        search_ms=search_ms,
        net=net,
        log_level=logging.WARNING,
    )
    roster: list[Player] = [
        MaxDamagePlayer(
            account_configuration=AccountConfiguration(f"gmax{suffix}", None),
            battle_format=BATTLE_FORMAT,
            server_configuration=server,
            max_concurrent_battles=1,
            log_level=logging.WARNING,
        ),
        SimpleHeuristicsPlayer(
            account_configuration=AccountConfiguration(f"gheu{suffix}", None),
            battle_format=BATTLE_FORMAT,
            server_configuration=server,
            max_concurrent_battles=1,
            log_level=logging.WARNING,
        ),
    ]
    if net is not None:
        roster.append(
            GeonbuPlayer(
                account_configuration=AccountConfiguration(f"gold{suffix}", None),
                battle_format=BATTLE_FORMAT,
                server_configuration=server,
                max_concurrent_battles=1,
                search_ms=search_ms,
                net=net,
                log_level=logging.WARNING,
            )
        )
    rows: list[DecisionRow] = []
    wins = 0
    try:
        for index in range(games):
            opponent = roster[index % len(roster)]
            agent.traces.clear()
            before = int(agent.n_won_battles)
            await agent.battle_against(opponent, n_battles=1)
            won = int(agent.n_won_battles) > before
            if won:
                wins += 1
            rows.extend(_rows_from_traces(agent.traces, won))
    finally:
        await _stop(agent)
        for opponent in roster:
            await _stop(opponent)
    return rows, wins


async def _compare(
    websocket_url: str,
    games: int,
    challenger: LoadedNet,
    incumbent: LoadedNet,
    search_ms: int,
) -> int:
    suffix = uuid.uuid4().hex[:6]
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    new_player = GeonbuPlayer(
        account_configuration=AccountConfiguration(f"gnew{suffix}", None),
        battle_format=BATTLE_FORMAT,
        server_configuration=server,
        max_concurrent_battles=1,
        search_ms=search_ms,
        net=challenger,
        log_level=logging.WARNING,
    )
    new_player.policy_weight = 0.25
    old_player = GeonbuPlayer(
        account_configuration=AccountConfiguration(f"gold{suffix}", None),
        battle_format=BATTLE_FORMAT,
        server_configuration=server,
        max_concurrent_battles=1,
        search_ms=search_ms,
        net=incumbent,
        log_level=logging.WARNING,
    )
    try:
        await new_player.battle_against(old_player, n_battles=games)
        return int(new_player.n_won_battles)
    finally:
        await _stop(new_player)
        await _stop(old_player)


def _rows_from_traces(
    traces: Sequence[tuple[PublicState, tuple[ActionOption, ...], int, tuple[float, ...]]],
    won: bool,
) -> list[DecisionRow]:
    rows: list[DecisionRow] = []
    for state, actions, label, scores in traces:
        vectors = tuple(tuple(action_vector(action)) for action in actions)
        if not vectors:
            continue
        rows.append(
            DecisionRow(
                state=tuple(state_vector(state)),
                actions=vectors,
                label=label,
                won=won,
                distribution=_softmax(scores),
            )
        )
    return rows


def _softmax(scores: tuple[float, ...], temperature: float = 0.15) -> tuple[float, ...]:
    if not scores:
        return ()
    peak = max(scores)
    weights = [math.exp((score - peak) / temperature) for score in scores]
    total = sum(weights) or 1.0
    return tuple(weight / total for weight in weights)


def fresh_module() -> PolicyValueNet:
    """An untrained net, used when self-play starts with no checkpoint."""
    return PolicyValueNet()


async def _stop(player: Player) -> None:
    stop = cast(Callable[[], Awaitable[None]], player.ps_client.stop_listening)
    try:
        await stop()
    except Exception:
        return
