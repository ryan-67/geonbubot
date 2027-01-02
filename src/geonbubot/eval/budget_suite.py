"""Offline Foul Play positions and the budget-shape harness.

The suite is a random sample of decisions from recent local Foul Play
games. It is not filtered by the move that was played. The oracle for a
position is the majority move of three long searches.
"""

from __future__ import annotations

import functools
import hashlib
import importlib.metadata
import json
import logging
import os
import random
import tempfile
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from poke_env.battle import Battle

from geonbubot.data.records import scrub_record
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.engine.native import WorldPool, mcts_pick

SUITE_SEED = 20261229
SUITE_SIZE = 150
ORACLE_WORLDS = 24
ORACLE_WORLD_MS = 4000
ORACLE_SEEDS = 3
# The unit-test CI job does not install poke-engine. The oracle was built
# with this gen6 build, so a missing install still fingerprints that version.
PINNED_POKE_ENGINE = "0.0.48"

# Named arms. Wall time depends on the worker count; the sweep records it.
ARMS: dict[str, tuple[int, int]] = {
    "12x400": (12, 400),
    "6x800": (6, 800),
    "4x800": (4, 800),
    "8x600": (8, 600),
}


def move_key(picked: tuple[str, bool] | None) -> str:
    """Stable id for a search pick."""
    if picked is None:
        return ""
    move, mega = picked
    return f"{move}:mega" if mega else move


def majority_move(votes: Sequence[str]) -> str:
    """Most common non-empty vote. Ties keep the first vote's move."""
    counted = Counter(vote for vote in votes if vote)
    if not counted:
        return ""
    best = max(counted.values())
    for vote in votes:
        if vote and counted[vote] == best:
            return vote
    return ""


def sample_positions(
    records: Sequence[Mapping[str, Any]],
    *,
    size: int = SUITE_SIZE,
    seed: int = SUITE_SEED,
) -> list[dict[str, Any]]:
    """Draw ``size`` decisions uniformly from wins and losses."""
    pool: list[dict[str, Any]] = []
    for record in records:
        decisions = record.get("decisions") or []
        if not isinstance(decisions, list):
            continue
        for index, decision in enumerate(decisions):
            if not isinstance(decision, dict):
                continue
            request = decision.get("request")
            if not isinstance(request, dict):
                continue
            pool.append(
                {
                    "battle": str(record.get("battle") or ""),
                    "won": bool(record.get("won")),
                    "side": str(record.get("side") or "p1"),
                    "index": index,
                    "turn": int(decision.get("turn") or 0),
                    "action": str(decision.get("action") or ""),
                    "protocol": str(record.get("protocol") or ""),
                    "request": request,
                }
            )
    if size > len(pool):
        raise ValueError(f"need {size} decisions, found {len(pool)}")
    rng = random.Random(seed)
    chosen = rng.sample(pool, size)
    for offset, row in enumerate(chosen):
        row["id"] = f"p{offset:03d}"
    return chosen


def write_suite(path: Path, rows: Sequence[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


def load_suite(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


def _norm(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum())


def _request_active_name(request: object) -> str:
    mon = _request_active(request)
    if mon is None:
        return ""
    return str(mon.get("ident") or "").split(": ", 1)[-1]


def _request_active(request: object) -> Mapping[str, Any] | None:
    if not isinstance(request, dict):
        return None
    side = request.get("side")
    if not isinstance(side, dict):
        return None
    for mon in side.get("pokemon") or []:
        if isinstance(mon, dict) and mon.get("active"):
            return mon
    return None


_PIVOT_MOVES = frozenset({"uturn", "voltswitch", "batonpass"})


def _our_pivot_move(parts: list[str], side: str) -> bool:
    if len(parts) < 4 or parts[1] != "move" or not parts[2].startswith(f"{side}a:"):
        return False
    return _norm(parts[3]) in _PIVOT_MOVES


def _eject_trigger(line: str, side: str) -> bool:
    """True for the public Eject Button trigger, not the later replacement."""
    if "|switch|" in line or not line.startswith("|"):
        return False
    parts = line.split("|")
    if len(parts) < 3 or not parts[2].startswith(f"{side}a:"):
        return False
    return "Eject Button" in line


def _pivot_cutoff_index(lines: list[str], side: str, target: int) -> int | None:
    """Index of our replacement switch after the last pivot event this turn."""
    seen_turn = False
    last_event = -1
    for index, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        parts = line.split("|")
        if len(parts) > 2 and parts[1] == "turn" and parts[2] == str(target):
            seen_turn = True
            continue
        if not seen_turn:
            continue
        if len(parts) > 2 and parts[1] == "turn":
            break
        if _our_pivot_move(parts, side) or _eject_trigger(line, side):
            last_event = index
    if last_event < 0:
        return None
    for index in range(last_event + 1, len(lines)):
        line = lines[index]
        if not line.startswith("|"):
            continue
        parts = line.split("|")
        if len(parts) > 2 and parts[1] == "turn":
            break
        if len(parts) > 2 and parts[1] == "switch" and parts[2].startswith(f"{side}a:"):
            return index
    return None


def _request_active_fainted(request: object) -> bool:
    mon = _request_active(request)
    if mon is None:
        return False
    return "fnt" in str(mon.get("condition") or "")


def rebuild_position(row: Mapping[str, Any]) -> Battle:
    """Rebuild one suite position from its protocol and request."""
    protocol = str(row.get("protocol") or "")
    side = str(row.get("side") or "p1")
    username = "replay"
    for line in protocol.splitlines():
        if line.startswith(f"|player|{side}|"):
            username = line.split("|")[3]
            break
    tag = str(row.get("battle") or "").strip() or "battle-gen6randombattle-suite"
    battle = Battle(
        tag,
        username,
        logging.getLogger("budget-suite"),
        gen=6,
    )
    target = int(row.get("turn") or 0)
    request = row.get("request")
    force = isinstance(request, dict) and bool(request.get("forceSwitch"))
    fainted = _request_active_name(request) if force else ""
    # U-turn, Volt Switch, and Baton Pass ask for a replacement while the
    # user is still alive. That switch is chosen after the request.
    pivot = force and not _request_active_fainted(request)
    kept: list[str] = []
    seen_turn = False
    seen_faint = False
    replacement_phase = False
    protocol_lines = protocol.splitlines()
    pivot_stop = _pivot_cutoff_index(protocol_lines, side, target) if pivot else None
    for index, line in enumerate(protocol_lines):
        if not line.startswith("|"):
            continue
        parts = line.split("|")
        if len(parts) > 1 and parts[1] in {"win", "tie"}:
            break
        if pivot_stop is not None and index == pivot_stop:
            break
        # Both replacements are chosen before either is revealed. Once this
        # turn's upkeep has passed, the first switch with no [from] is a
        # replacement and is not public at the request. Mid-turn switches,
        # including Eject Button, Red Card, and Volt Switch, stay in.
        if (
            force
            and seen_turn
            and seen_faint
            and replacement_phase
            and len(parts) > 1
            and parts[1] == "switch"
            and "[from]" not in line
        ):
            break
        # A later turn is after this request, whether or not the
        # replacement switch is still in the protocol.
        if force and seen_turn and len(parts) > 2 and parts[1] == "turn":
            break
        kept.append(line)
        battle.parse_message(parts)
        if len(parts) > 2 and parts[1] == "turn" and parts[2] == str(target):
            seen_turn = True
            if not force:
                break
            continue
        if force and seen_turn and len(parts) > 2 and parts[1] == "faint":
            faint_name = parts[2].split(": ", 1)[-1]
            if _norm(fainted) and _norm(faint_name) == _norm(fainted):
                seen_faint = True
        if force and seen_turn and seen_faint and len(parts) > 1 and parts[1] == "upkeep":
            replacement_phase = True
    if isinstance(request, dict):
        battle.parse_request(request)
    battle.replay_log = "\n".join(kept)  # type: ignore[attr-defined]
    return battle


def retained_oracle_rows(
    suite_rows: list[Mapping[str, Any]],
    oracle_rows: list[Mapping[str, Any]],
    *,
    joint_sets: bool,
) -> list[dict[str, Any]]:
    """Keep oracle rows whose fingerprint still matches the full suite."""
    digest = snapshot_hash()
    expected = {
        str(row["id"]): position_fingerprint(row, joint_sets=joint_sets, snapshot_digest=digest)
        for row in suite_rows
    }
    kept: list[dict[str, Any]] = []
    for item in oracle_rows:
        ident = str(item.get("id") or "")
        if item.get("fingerprint") == expected.get(ident):
            kept.append(dict(item))
    return kept


def snapshot_hash(snapshot: RandbatsSnapshot | None = None) -> str:
    """Hash the pinned randbats files that an oracle search reads."""
    if snapshot is None:
        return _pinned_snapshot_hash()
    return _hash_manifest(snapshot)


@functools.cache
def _pinned_snapshot_hash() -> str:
    return _hash_manifest(default_snapshot())


def _hash_manifest(snapshot: RandbatsSnapshot) -> str:
    manifest = snapshot.manifest
    parts = [manifest.sets.sha256, manifest.stats.sha256]
    if manifest.full is not None:
        parts.append(manifest.full.sha256)
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()


def poke_engine_version() -> str:
    """Installed poke-engine version, or the pin used to build the oracle."""
    for name in ("poke-engine", "poke_engine"):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            continue
    return PINNED_POKE_ENGINE


def position_fingerprint(
    row: Mapping[str, Any],
    *,
    joint_sets: bool,
    snapshot_digest: str | None = None,
) -> str:
    """Hash the rebuilt public state and the inputs used for an oracle row."""
    battle = rebuild_position(row)
    payload = {
        "joint_sets": joint_sets,
        "battle_tag": battle.battle_tag,
        "replay_log": getattr(battle, "replay_log", ""),
        "request": row.get("request"),
        "oracle_worlds": ORACLE_WORLDS,
        "oracle_world_ms": ORACLE_WORLD_MS,
        "snapshot_hash": snapshot_digest if snapshot_digest is not None else snapshot_hash(),
        "poke_engine": poke_engine_version(),
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def write_jsonl_atomic(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    """Replace ``path`` by writing a sibling temp file and renaming it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def search_position(
    row: Mapping[str, Any],
    snapshot: RandbatsSnapshot,
    pool: WorldPool,
    *,
    worlds: int,
    world_ms: int,
    joint_sets: bool = False,
    seed_turn: bool = False,
    visit_share: bool = False,
    action_belief: bool = False,
) -> tuple[str, float, dict[tuple[str, bool], int]]:
    """Search one position. Returns the move key, seconds, and visit map."""
    battle = rebuild_position(row)
    visits: list[dict[tuple[str, bool], int]] = []
    started = time.perf_counter()
    picked = mcts_pick(
        battle,
        snapshot,
        3000,
        "",
        worlds=worlds,
        pool=pool,
        world_ms=world_ms,
        visits_record=visits,
        joint_sets=joint_sets,
        seed_turn=seed_turn,
        visit_share=visit_share,
        action_belief=action_belief,
    )
    elapsed = time.perf_counter() - started
    visit_map = visits[0] if visits else {}
    return move_key(picked), elapsed, visit_map


def visit_lead(visits: Mapping[tuple[str, bool], int]) -> float:
    """Share of visits on the most-visited action, or 0 when there are none."""
    total = sum(visits.values())
    if total <= 0:
        return 0.0
    return max(visits.values()) / total


def percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * fraction)))
    return ordered[index]


def load_records(directory: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in sorted(directory.glob("*.json")):
        payload = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            records.append(scrub_record(payload))
    return records


def agreement(rows: Iterable[Mapping[str, Any]], arm: str) -> float:
    matched = 0
    total = 0
    for row in rows:
        oracle = str(row.get("oracle") or "")
        choice = str(row.get(arm) or "")
        if not oracle:
            continue
        total += 1
        if choice == oracle:
            matched += 1
    return matched / total if total else 0.0


def default_snapshot() -> RandbatsSnapshot:
    return load_sets()
