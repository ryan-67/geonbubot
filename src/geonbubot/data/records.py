"""Local training records for finished battles.

Each file is named by a hash of the battle tag. The file keeps our request
(team, moves, HP), the public protocol with player names hashed, the action
we chose, the search scores and visits, and the outcome. Old logs that never
stored the request cannot be filled in later.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

_NAME_SALT = "geonbubot-record:v1:"
_PLAYER = re.compile(r"^(\|player\|p[12]\|)([^|]*)(.*)$")
_WIN = re.compile(r"^(\|win\|)(.+)$")
_TIE = re.compile(r"^(\|tie\|)(.+)$")
_SIDE = re.compile(r"(p[12]: )([^|]+)")


def record_id(battle_tag: str) -> str:
    """Stable file stem. The battle tag itself is not the filename."""
    return hashlib.sha256(battle_tag.encode()).hexdigest()[:16]


def hash_name(name: str) -> str:
    """Short hash of a Showdown username."""
    digest = hashlib.sha256(f"{_NAME_SALT}{name}".encode()).hexdigest()
    return digest[:12]


def scrub_protocol(log: str) -> str:
    """Replace player names in a protocol log. Other lines stay."""
    lines: list[str] = []
    for line in log.splitlines():
        player = _PLAYER.match(line)
        if player is not None:
            lines.append(f"{player.group(1)}{hash_name(player.group(2))}{player.group(3)}")
            continue
        ended = _WIN.match(line) or _TIE.match(line)
        if ended is not None:
            lines.append(f"{ended.group(1)}{hash_name(ended.group(2))}")
            continue
        lines.append(_SIDE.sub(lambda match: f"{match.group(1)}{hash_name(match.group(2))}", line))
    return "\n".join(lines)


def scrub_request(request: dict[str, Any]) -> dict[str, Any]:
    """Copy a request and drop the side's display name."""
    cleaned: dict[str, Any] = json.loads(json.dumps(request))
    side = cleaned.get("side")
    if isinstance(side, dict):
        side.pop("name", None)
        side.pop("id", None)
    return cleaned


def write_record(directory: Path, payload: dict[str, Any]) -> Path:
    """Write one finished game. ``payload`` must already be scrubbed."""
    directory.mkdir(parents=True, exist_ok=True)
    tag = str(payload.get("battle", ""))
    side = str(payload.get("side") or "side")
    path = directory / f"{record_id(tag)}-{side}.json"
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
