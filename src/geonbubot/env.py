"""Environment loading.

Credentials stay in the process environment. This module never logs values.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

_ENV_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")

DEFAULT_WEBSOCKET_URI = "ws://127.0.0.1:8000/showdown/websocket"


@dataclass(frozen=True)
class ShowdownSettings:
    """Connection settings. Empty username and password are valid for a local server."""

    username: str
    password: str
    websocket_uri: str


def load_env_file(path: Path = Path(".env"), *, override: bool = False) -> None:
    """Load KEY=VALUE lines from ``path`` into ``os.environ``.

    Existing variables are kept unless ``override`` is set. Missing files are ignored.
    Values are never logged.
    """
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE.match(line)
        if match is None:
            continue
        key, value = match.group(1), _unquote(match.group(2).strip())
        if override or key not in os.environ:
            os.environ[key] = value


def showdown_settings(path: Path = Path(".env")) -> ShowdownSettings:
    """Read Showdown settings from the environment, after loading ``path``."""
    load_env_file(path)
    return ShowdownSettings(
        username=os.environ.get("SHOWDOWN_USERNAME", ""),
        password=os.environ.get("SHOWDOWN_PASSWORD", ""),
        websocket_uri=os.environ.get("SHOWDOWN_WEBSOCKET_URI", DEFAULT_WEBSOCKET_URI),
    )


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value
