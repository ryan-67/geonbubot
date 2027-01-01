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
_NICK = re.compile(r"^(\|[nN]\|)(.+)$")
_RENAME = re.compile(r"^(\|name\|)([^|]*)\|([^|]*)(.*)$")
SCRUBBER_VERSION = 1
_CHAT = re.compile(r"^(\|c\|)([^|]+)(\|.*)$")
_CHAT_AT = re.compile(r"^(\|c:\|[^|]*\|)([^|]+)(\|.*)$")
_CHAT_WORD = re.compile(r"^(\|chat\|)([^|]+)(\|.*)$")
_RANK = " +%@&#!^*$~★☆‽"
_REQUESTED = re.compile(r"requested by ([^)]+)")
_HAS_SECONDS = re.compile(r"^(\|inactive(?:off)?\|)(.+?)( has \d+ seconds)")


def record_id(battle_tag: str) -> str:
    """Stable file stem. The battle tag itself is not the filename."""
    return hashlib.sha256(battle_tag.encode()).hexdigest()[:16]


def display_name(name: str) -> str:
    """Strip a rank symbol and a trailing @!, and keep the rest of the display name."""
    bare = name.lstrip(_RANK)
    if bare.endswith("@!"):
        bare = bare[:-2]
    return bare


def canonical_name(name: str) -> str:
    """Showdown userid: strip rank and a trailing @!, then keep [a-z0-9]."""
    return "".join(ch for ch in display_name(name).lower() if ch.isalnum())


def hash_name(name: str) -> str:
    """Short hash of a Showdown username."""
    bare = canonical_name(name)
    digest = hashlib.sha256(f"{_NAME_SALT}{bare}".encode()).hexdigest()
    return digest[:12]


def scrub_protocol(log: str) -> str:
    """Replace player names in a protocol log. Other lines stay."""
    raw_lines = log.splitlines()
    names = _account_names(raw_lines)
    lines: list[str] = []
    for line in raw_lines:
        player = _PLAYER.match(line)
        if player is not None:
            lines.append(f"{player.group(1)}{hash_name(player.group(2))}{player.group(3)}")
            continue
        ended = _WIN.match(line) or _TIE.match(line)
        if ended is not None:
            lines.append(f"{ended.group(1)}{hash_name(ended.group(2))}")
            continue
        rename = _RENAME.match(line)
        if rename is not None:
            lines.append(
                f"{rename.group(1)}{hash_name(rename.group(2))}|"
                f"{hash_name(rename.group(3))}{rename.group(4)}"
            )
            continue
        joined = _JOIN.match(line)
        if joined is not None:
            lines.append(f"{joined.group(1)}{hash_name(joined.group(2))}")
            continue
        nick = _NICK.match(line)
        if nick is not None:
            fields = nick.group(2).split("|")
            hashed = [hash_name(fields[0])]
            if len(fields) > 1:
                hashed.append(hash_name(fields[1]) if fields[1] else "")
                hashed.extend(fields[2:])
            lines.append(nick.group(1) + "|".join(hashed))
            continue
        chat = _CHAT.match(line) or _CHAT_AT.match(line) or _CHAT_WORD.match(line)
        if chat is not None:
            text = _replace_names(chat.group(3), names)
            lines.append(f"{chat.group(1)}{hash_name(chat.group(2))}{text}")
            continue
        if (
            line.startswith("|inactive|")
            or line.startswith("|inactiveoff|")
            or line.startswith("|raw|")
        ):
            lines.append(_scrub_named_text(line, names))
            continue
        if line.startswith("|title|"):
            lines.append(_replace_names(line, names))
            continue
        lines.append(_scrub_side_line(line))
    return "\n".join(lines)


def _account_names(lines: list[str]) -> list[str]:
    names: list[str] = []
    for line in lines:
        player = _PLAYER.match(line)
        if player is not None and player.group(2):
            raw = player.group(2)
            names.append(display_name(raw))
            names.append(canonical_name(raw))
    # Longest first so a short name does not clip a longer one.
    return sorted({name for name in names if name}, key=len, reverse=True)


def _replace_names(text: str, names: list[str]) -> str:
    for name in names:
        if not name:
            continue
        pattern = re.compile(rf"(?i)(?<![A-Za-z0-9]){re.escape(name)}(?![A-Za-z0-9])")
        text = pattern.sub(hash_name(name), text)
    return text


def _scrub_named_text(line: str, names: list[str]) -> str:
    requested = _REQUESTED.search(line)
    if requested is not None:
        raw = requested.group(1)
        line = line.replace(f"requested by {raw}", f"requested by {hash_name(raw)}", 1)
    timed = _HAS_SECONDS.match(line)
    if timed is not None:
        line = f"{timed.group(1)}{hash_name(timed.group(2))}{timed.group(3)}{line[timed.end() :]}"
    return _replace_names(line, names)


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


def scrub_record(payload: dict[str, Any]) -> dict[str, Any]:
    """Scrub a record once. A record that already carries this scrubber version is unchanged."""
    if payload.get("scrubbed") is True and payload.get("scrubber") in {0, SCRUBBER_VERSION}:
        return payload
    cleaned = dict(payload)
    protocol = cleaned.get("protocol")
    if isinstance(protocol, str) and protocol:
        cleaned["protocol"] = scrub_protocol(protocol)
    cleaned["scrubbed"] = True
    cleaned["scrubber"] = SCRUBBER_VERSION
    return cleaned


def write_record(directory: Path, payload: dict[str, Any]) -> Path:
    """Write one finished game. The protocol is scrubbed unless the record is already marked."""
    directory.mkdir(parents=True, exist_ok=True)
    cleaned = scrub_record(payload)
    tag = str(cleaned.get("battle", ""))
    side = str(cleaned.get("side") or "side")
    path = directory / f"{record_id(tag)}-{side}.json"
    path.write_text(json.dumps(cleaned, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path
