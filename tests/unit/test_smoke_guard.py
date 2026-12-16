"""The smoke runner refuses the public ladder before it opens a socket."""

from __future__ import annotations

import pytest

from geonbubot.agent.smoke import require_local_websocket


@pytest.mark.parametrize(
    "url",
    [
        "ws://127.0.0.1:8000/showdown/websocket",
        "ws://localhost:8000/showdown/websocket",
        "ws://[::1]:8000/showdown/websocket",
    ],
)
def test_loopback_websockets_are_allowed(url: str) -> None:
    require_local_websocket(url)


@pytest.mark.parametrize(
    "url",
    [
        "wss://sim3.psim.us/showdown/websocket",
        "ws://pokemonshowdown.com/showdown/websocket",
        "http://127.0.0.1:8000/showdown/websocket",
        "ws://example.com/showdown/websocket",
    ],
)
def test_public_websockets_are_refused(url: str) -> None:
    with pytest.raises(ValueError, match="local Showdown"):
        require_local_websocket(url)
