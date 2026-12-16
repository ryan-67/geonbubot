"""One local gen6randombattle between the S1 baselines.

This runner refuses any websocket that is not a loopback address. It does not
read SHOWDOWN_PASSWORD and does not contact the public ladder.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import cast
from urllib.parse import urlparse

from poke_env import AccountConfiguration, ServerConfiguration

from geonbubot.agent.baselines import MaxDamagePlayer, RandomLegalPlayer
from geonbubot.env import DEFAULT_WEBSOCKET_URI
from geonbubot.formats import BATTLE_FORMAT

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class SmokeResult:
    """Outcome of one or more finished baseline games."""

    battle_format: str
    games: int
    random_legal_wins: int
    max_damage_wins: int
    ties: int

    @property
    def finished(self) -> bool:
        return self.random_legal_wins + self.max_damage_wins + self.ties == self.games


def require_local_websocket(websocket_url: str) -> None:
    """Raise unless ``websocket_url`` points at a loopback Showdown server."""
    parsed = urlparse(websocket_url)
    host = parsed.hostname
    if parsed.scheme not in {"ws", "wss"} or host not in _LOCAL_HOSTS:
        raise ValueError(
            "Baseline smoke battles only run against a local Showdown server "
            f"(got {websocket_url!r})."
        )


async def play_baseline_battle(
    *,
    websocket_url: str = DEFAULT_WEBSOCKET_URI,
    n_battles: int = 1,
    log_level: int = logging.WARNING,
    timeout_s: float = 120.0,
) -> SmokeResult:
    """Play ``n_battles`` of gen6randombattle: random-legal versus max-damage.

    Usernames are unique per call so a long-lived local server does not reject
    a rerun with ``nametaken``. Passwords are always empty.
    """
    if n_battles < 1:
        raise ValueError("n_battles must be at least 1")
    require_local_websocket(websocket_url)
    logging.getLogger("poke-env").setLevel(log_level)

    suffix = uuid.uuid4().hex[:6]
    server = ServerConfiguration(websocket_url, "http://127.0.0.1:8000/")
    random_player: RandomLegalPlayer | None = None
    max_player: MaxDamagePlayer | None = None
    try:
        random_player = RandomLegalPlayer(
            account_configuration=AccountConfiguration(f"gbrand{suffix}", None),
            battle_format=BATTLE_FORMAT,
            server_configuration=server,
            log_level=log_level,
            max_concurrent_battles=1,
        )
        max_player = MaxDamagePlayer(
            account_configuration=AccountConfiguration(f"gbmax{suffix}", None),
            battle_format=BATTLE_FORMAT,
            server_configuration=server,
            log_level=log_level,
            max_concurrent_battles=1,
        )
        await asyncio.wait_for(
            random_player.battle_against(max_player, n_battles=n_battles),
            timeout=timeout_s,
        )
    except TimeoutError as exc:
        raise TimeoutError(
            "The local battle did not finish in time. Start Showdown with `make showdown`."
        ) from exc
    finally:
        if random_player is not None:
            await _stop(random_player)
        if max_player is not None:
            await _stop(max_player)

    if random_player is None or max_player is None:
        raise RuntimeError("baseline players were not created")
    return SmokeResult(
        battle_format=BATTLE_FORMAT,
        games=n_battles,
        random_legal_wins=random_player.n_won_battles,
        max_damage_wins=max_player.n_won_battles,
        ties=random_player.n_tied_battles,
    )


def format_smoke_result(result: SmokeResult) -> str:
    """One-line summary safe to print. It contains no credentials."""
    return (
        f"{result.battle_format} finished {result.games} game(s): "
        f"random-legal {result.random_legal_wins}, "
        f"max-damage {result.max_damage_wins}, "
        f"ties {result.ties}"
    )


async def _stop(player: RandomLegalPlayer | MaxDamagePlayer) -> None:
    # poke-env's client method is untyped. Cast so the await stays in a typed context.
    stop = cast(Callable[[], Awaitable[None]], player.ps_client.stop_listening)
    try:
        await stop()
    except Exception:
        player.logger.debug("client already stopped", exc_info=True)
