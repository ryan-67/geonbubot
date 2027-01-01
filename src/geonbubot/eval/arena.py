"""Local evaluation matches.

Every game uses a loopback Showdown server. Results are counts, not invented
win rates. Opponent usernames are not returned.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast

from poke_env import AccountConfiguration, ServerConfiguration
from poke_env.player import Player

from geonbubot.agent.smoke import require_local_websocket
from geonbubot.eval.elo import RateInterval, wilson_interval
from geonbubot.eval.sprt import GAME_CAP, SprtState, sprt_decision

PlayerFactory = Callable[[AccountConfiguration, ServerConfiguration], Player]


@dataclass(frozen=True)
class MatchResult:
    """One matchup. ``interval`` treats ties as not wins."""

    opponent: str
    games: int
    wins: int
    losses: int
    ties: int
    interval: RateInterval
    sprt: SprtState | None = None


async def run_match(
    *,
    make_agent: PlayerFactory,
    make_opponent: PlayerFactory,
    opponent: str,
    games: int,
    websocket_url: str,
    timeout_s: float = 900.0,
) -> MatchResult:
    """Play ``games`` on a local server, alternating who sends the challenge."""
    if games < 1:
        raise ValueError("games must be at least 1")
    require_local_websocket(websocket_url)
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    suffix = uuid.uuid4().hex[:6]
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    agent = make_agent(AccountConfiguration(f"gbot{suffix}", None), server)
    other = make_opponent(AccountConfiguration(f"gopp{suffix}", None), server)
    try:
        first = games // 2
        second = games - first
        if first:
            await asyncio.wait_for(agent.battle_against(other, n_battles=first), timeout=timeout_s)
        if second:
            await asyncio.wait_for(other.battle_against(agent, n_battles=second), timeout=timeout_s)
    finally:
        await _stop(agent)
        await _stop(other)
    wins = int(agent.n_won_battles)
    ties = int(agent.n_tied_battles)
    losses = games - wins - ties
    return MatchResult(
        opponent=opponent,
        games=games,
        wins=wins,
        losses=max(losses, 0),
        ties=ties,
        interval=wilson_interval(wins, games),
    )


async def run_sprt_match(
    *,
    make_agent: PlayerFactory,
    make_opponent: PlayerFactory,
    opponent: str,
    websocket_url: str,
    cap: int = GAME_CAP,
    timeout_s: float = 900.0,
) -> MatchResult:
    """Play one game at a time until the SPRT stops or ``cap`` games finish.

    A tie counts as a loss for the sequential test. The Wilson interval
    still uses the finished game count.
    """
    if cap < 1:
        raise ValueError("cap must be at least 1")
    require_local_websocket(websocket_url)
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    suffix = uuid.uuid4().hex[:6]
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    agent = make_agent(AccountConfiguration(f"gbot{suffix}", None), server)
    other = make_opponent(AccountConfiguration(f"gopp{suffix}", None), server)
    wins = 0
    ties = 0
    games = 0
    state = sprt_decision(0, 0, cap=cap)
    try:
        while state.decision == "continue":
            before_wins = int(agent.n_won_battles)
            before_ties = int(agent.n_tied_battles)
            if games % 2 == 0:
                await asyncio.wait_for(agent.battle_against(other, n_battles=1), timeout=timeout_s)
            else:
                await asyncio.wait_for(other.battle_against(agent, n_battles=1), timeout=timeout_s)
            games += 1
            wins = int(agent.n_won_battles)
            ties = int(agent.n_tied_battles)
            if wins < before_wins or ties < before_ties:
                raise RuntimeError("battle counters moved backwards")
            state = sprt_decision(wins, games, cap=cap)
    finally:
        await _stop(agent)
        await _stop(other)
    losses = games - wins - ties
    return MatchResult(
        opponent=opponent,
        games=games,
        wins=wins,
        losses=max(losses, 0),
        ties=ties,
        interval=wilson_interval(wins, games) if games else wilson_interval(0, 1),
        sprt=state,
    )


def format_results_markdown(results: list[MatchResult], *, search_ms: int) -> str:
    """Markdown table. It only contains the numbers that were passed in."""
    lines = [
        "# Local evaluation",
        "",
        f"gen6randombattle on a local Showdown server. Search budget {search_ms} ms.",
        "Win rate counts ties as not-wins. The interval is a 95% Wilson interval.",
        "These are the games this process played. They are not a ladder rating.",
        "",
        "| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |",
    ]
    for result in results:
        interval = result.interval
        lines.append(
            f"| {result.opponent} | {result.games} | {result.wins} | {result.losses} | "
            f"{result.ties} | {interval.win_rate:.3f} | "
            f"{interval.low:.3f}-{interval.high:.3f} | {interval.elo:.0f} |"
        )
    lines.append("")
    return "\n".join(lines)


async def _stop(player: Player) -> None:
    stop = cast(Callable[[], Awaitable[None]], player.ps_client.stop_listening)
    try:
        await stop()
    except Exception:
        return
