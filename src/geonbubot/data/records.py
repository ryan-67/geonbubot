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
_SIDE_LINE = frozenset({"-sidestart", "-sideend", "-swapsideconditions"})
_JOIN = re.compile(r"^(\|[jlJL]\|)(.+)$")
_CHAT = re.compile(r"^(\|c\|)([^|]+)(\|.*)$")
_CHAT_AT = re.compile(r"^(\|c:\|[^|]*\|)([^|]+)(\|.*)$")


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
        joined = _JOIN.match(line)
        if joined is not None:
            lines.append(f"{joined.group(1)}{hash_name(joined.group(2))}")
            continue
        chat = _CHAT.match(line) or _CHAT_AT.match(line)
        if chat is not None:
            lines.append(f"{chat.group(1)}{hash_name(chat.group(2))}{chat.group(3)}")
            continue
        lines.append(_scrub_side_line(line))
    return "\n".join(lines)


def _scrub_side_line(line: str) -> str:
    """Hash the account name on a side-level line. Pokémon idents stay."""
    parts = line.split("|")
    if len(parts) < 3 or parts[1] not in _SIDE_LINE:
        return line
    side = parts[2]
    if side.startswith("p1: ") or side.startswith("p2: "):
        parts[2] = f"{side[:4]}{hash_name(side[4:])}"
    return "|".join(parts)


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
