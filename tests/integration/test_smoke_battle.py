"""One gen6randombattle on a local Showdown server.

Start the server with ``make showdown`` (or ``docker compose up showdown``)
before running ``pytest -m integration``.
"""

from __future__ import annotations

import socket

import pytest

from geonbubot.agent.smoke import play_baseline_battle
from geonbubot.formats import BATTLE_FORMAT


def _server_is_up(port: int = 8000) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            return True
    except OSError:
        return False


@pytest.fixture
def local_showdown() -> None:
    if not _server_is_up():
        pytest.fail("Local Showdown is not listening on 127.0.0.1:8000. Run `make showdown` first.")


@pytest.mark.integration
@pytest.mark.timeout(180)
async def test_random_legal_battles_max_damage_once(local_showdown: None) -> None:
    result = await play_baseline_battle(n_battles=1)
    assert result.battle_format == BATTLE_FORMAT
    assert result.games == 1
    assert result.finished
    assert result.random_legal_wins + result.max_damage_wins + result.ties == 1
