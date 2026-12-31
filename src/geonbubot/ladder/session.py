"""One-battle-at-a-time session.

Loopback games play a local opponent and write a CSV. A public Showdown
websocket is refused unless ``GEONBUBOT_ALLOW_LADDER=1`` is set, so this
process does not log in by accident. Passwords are never written or logged.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from poke_env import AccountConfiguration, ServerConfiguration

from geonbubot.agent.baselines import MaxDamagePlayer
from geonbubot.agent.player import GeonbuPlayer
from geonbubot.agent.smoke import require_local_websocket
from geonbubot.data.replays import hash_username
from geonbubot.env import showdown_settings
from geonbubot.formats import BATTLE_FORMAT
from geonbubot.models.net import LoadedNet

_LOCAL = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class LadderSummary:
    """Counts only. Usernames are not included."""

    games: int
    wins: int
    losses: int
    ties: int
    csv_path: Path


def play_ladder(
    *,
    games: int,
    websocket_url: str | None = None,
    username: str | None = None,
    password: str | None = None,
    csv_path: Path = Path("data/ladder/results.csv"),
    search_ms: int = 3000,
    net: LoadedNet | None = None,
    pause_s: float = 2.0,
    joint_sets: bool = True,
) -> LadderSummary:
    """Play ``games`` one at a time and append hashed results to ``csv_path``."""
    if games < 1:
        raise ValueError("games must be at least 1")
    settings = showdown_settings()
    url = websocket_url if websocket_url is not None else settings.websocket_uri
    user = username if username is not None else settings.username
    secret = password if password is not None else settings.password
    _guard_remote(url)
    return asyncio.run(
        _play(
            games=games,
            websocket_url=url,
            username=user,
            password=secret,
            csv_path=csv_path,
            search_ms=search_ms,
            net=net,
            pause_s=pause_s,
            joint_sets=joint_sets,
        )
    )


async def _play(
    *,
    games: int,
    websocket_url: str,
    username: str,
    password: str,
    csv_path: Path,
    search_ms: int,
    net: LoadedNet | None,
    pause_s: float,
    joint_sets: bool,
) -> LadderSummary:
    logging.getLogger("poke-env").setLevel(logging.WARNING)
    local = _is_local(websocket_url)
    if local:
        require_local_websocket(websocket_url)
    suffix = uuid.uuid4().hex[:6]
    account_name = username or f"gbot{suffix}"
    # An empty password is how the local server accepts a guest. It is not logged.
    secret = password or None
    server = ServerConfiguration(websocket_url, _http_base(websocket_url))
    agent = GeonbuPlayer(
        account_configuration=AccountConfiguration(account_name, secret),
        battle_format=BATTLE_FORMAT,
        server_configuration=server,
        max_concurrent_battles=1,
        search_ms=search_ms,
        net=net,
        pace_s=1.5,
        log_level=logging.WARNING,
        joint_sets=joint_sets,
    )
    opponent: MaxDamagePlayer | None = None
    wins = losses = ties = 0
    try:
        if local:
            opponent = MaxDamagePlayer(
                account_configuration=AccountConfiguration(f"gopp{suffix}", None),
                battle_format=BATTLE_FORMAT,
                server_configuration=server,
                max_concurrent_battles=1,
                log_level=logging.WARNING,
            )
            for _ in range(games):
                before = int(agent.n_won_battles)
                ties_before = int(agent.n_tied_battles)
                await agent.battle_against(opponent, n_battles=1)
                if int(agent.n_won_battles) > before:
                    result = "win"
                    wins += 1
                elif int(agent.n_tied_battles) > ties_before:
                    result = "tie"
                    ties += 1
                else:
                    result = "loss"
                    losses += 1
                _append_csv(csv_path, result=result, opponent=f"gopp{suffix}")
                if pause_s > 0:
                    await asyncio.sleep(pause_s)
        else:
            await agent.ladder(games)
            wins = int(agent.n_won_battles)
            ties = int(agent.n_tied_battles)
            losses = max(games - wins - ties, 0)
            for battle in agent.battles.values():
                opponent_name = str(getattr(battle, "opponent_username", "") or "")
                if not opponent_name:
                    continue
                if getattr(battle, "won", False):
                    result = "win"
                elif getattr(battle, "tied", False):
                    result = "tie"
                else:
                    result = "loss"
                _append_csv(csv_path, result=result, opponent=opponent_name)
    finally:
        await _stop(agent)
        if opponent is not None:
            await _stop(opponent)
    return LadderSummary(games=games, wins=wins, losses=losses, ties=ties, csv_path=csv_path)


def _append_csv(path: Path, *, result: str, opponent: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", encoding="utf-8") as handle:
        if new_file:
            handle.write("timestamp,format,result,opponent_hash\n")
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        handle.write(f"{stamp},{BATTLE_FORMAT},{result},{hash_username(opponent)}\n")


def _guard_remote(websocket_url: str) -> None:
    if _is_local(websocket_url):
        return
    if os.environ.get("GEONBUBOT_ALLOW_LADDER") != "1":
        raise RuntimeError(
            "Refusing a non-local Showdown websocket. "
            "Set GEONBUBOT_ALLOW_LADDER=1 to queue on the public ladder."
        )


def _is_local(websocket_url: str) -> bool:
    from urllib.parse import urlparse

    host = urlparse(websocket_url).hostname
    return host in _LOCAL


def _http_base(websocket_url: str) -> str:
    if _is_local(websocket_url):
        return "http://127.0.0.1:8000/"
    return "https://play.pokemonshowdown.com/"


async def _stop(player: GeonbuPlayer | MaxDamagePlayer) -> None:
    stop = cast(Callable[[], Awaitable[None]], player.ps_client.stop_listening)
    try:
        await stop()
    except Exception:
        return
