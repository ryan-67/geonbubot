"""Replay saved Protect decisions through the live twelve-world search.

The JSONL rows stay in gitignored ``data/games/``. This module rebuilds a
poke-env battle from the stored protocol and request, then records whether
the clicked protect-like move is still the search argmax.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from poke_env.battle import Battle

from geonbubot.belief.observe import BattleMemory
from geonbubot.data.records import hash_name
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.engine.native import (
    WorldPool,
    _accumulate,
    _expand_worlds,
    _parse_turn,
    _penalize_passive,
    _protect_count,
    _role_weights,
    _search_one,
    _state,
)

_PROTECT_MOVES = frozenset({"protect", "detect", "kingsshield", "spikyshield"})


@dataclass(frozen=True)
class ProtectReplay:
    """One replayed protect-like click."""

    battle: str
    turn: int
    won: bool | None
    our_species: str
    opp_species: str
    our_hp: float
    protect_counter: int
    engine_protect: int
    live_choice: str
    argmax: str
    protect_score: float | None
    second: str
    second_score: float | None
    margin: float | None
    worlds_prefer_protect: int
    worlds: int
    world_protect_scores: tuple[float, ...]
    opponent_best: str


def protect_action_id(action: str) -> str | None:
    """Normalized protect-like move id, or ``None`` when the order is something else."""
    parts = action.strip().lower().replace("_", "").split()
    if len(parts) >= 3 and parts[0] == "/choose" and parts[1] == "move":
        ident = "".join(ch for ch in "".join(parts[2:]) if ch.isalnum())
        return ident if ident in _PROTECT_MOVES else None
    ident = "".join(ch for ch in action.casefold() if ch.isalnum())
    return ident if ident in _PROTECT_MOVES else None


def is_protect_action(action: str) -> bool:
    """True when a recorded order clicked a protect-like move."""
    return protect_action_id(action) is not None


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read decision and game rows from a session JSONL file."""
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        payload = json.loads(line)
        if isinstance(payload, dict):
            rows.append(payload)
    return rows


def rebuild_battle(row: Mapping[str, Any]) -> Battle:
    """Rebuild the decision battle from a saved protocol prefix and request."""
    username = str(row.get("username") or "")
    hashed = hash_name(username) if username else "replay"
    protocol = str(row.get("protocol") or "")
    battle = Battle(
        "battle-gen6randombattle-replay",
        hashed,
        logging.getLogger("protect-replay"),
        gen=6,
    )
    for line in protocol.splitlines():
        if line.startswith("|"):
            battle.parse_message(line.split("|"))
    request = row.get("request")
    if isinstance(request, dict):
        battle.parse_request(request)
    return battle


def world_search(
    battle: object,
    snapshot: RandbatsSnapshot,
    *,
    implied_item: str = "",
    worlds: int = 12,
    world_ms: int = 400,
    pool: WorldPool | None = None,
    move_id: str = "protect",
) -> tuple[
    dict[tuple[str, bool], float],
    list[dict[str, object]],
    dict[tuple[str, bool], float],
]:
    """Search ``worlds`` belief states and return aggregate, per-world rows, and opponent scores."""
    import poke_engine

    target = max(1, worlds)
    roles = _role_weights(battle, snapshot, target)
    plans = _expand_worlds(roles, target)
    parsed = _parse_turn(battle)
    jobs: list[tuple[object, float]] = []
    for role, weight, salt in plans:
        try:
            state = _state(
                poke_engine,
                battle,
                snapshot,
                implied_item,
                role,
                salt,
                parsed=parsed,
            )
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue
        jobs.append((state, weight))
    totals: dict[tuple[str, bool], float] = {}
    theirs: dict[tuple[str, bool], float] = {}
    mass = 0.0
    per_world: list[dict[str, object]] = []
    if pool is not None and len(jobs) > 1:
        blobs = [str(state.to_string()) for state, _weight in jobs]  # type: ignore[attr-defined]
        pairs = pool.search(blobs, world_ms)
        scored = [
            (scores, opponent, weight)
            for (scores, opponent, _visits), (_state_obj, weight) in zip(pairs, jobs, strict=True)
        ]
    else:
        scored = []
        for state, weight in jobs:
            scores, opponent, _visits = _search_one(poke_engine, state, world_ms)
            scored.append((scores, opponent, weight))
    for scores, opponent, weight in scored:
        mass, totals, theirs = _accumulate(mass, totals, theirs, scores, opponent, weight)
        protect_score = scores.get((move_id, False))
        best = max(scores, key=lambda key: scores[key]) if scores else None
        per_world.append(
            {
                "weight": weight,
                "best": best[0] if best is not None else "",
                "protect": protect_score,
                "best_score": scores[best] if best is not None else None,
            }
        )
    if mass > 0:
        totals = {key: value / mass for key, value in totals.items()}
        theirs = {key: value / mass for key, value in theirs.items()}
    totals = _penalize_passive(totals, theirs)
    return totals, per_world, theirs


def _best_move(scores: dict[tuple[str, bool], float]) -> str:
    if not scores:
        return ""
    return max(scores, key=lambda key: scores[key])[0]


def replay_protect_row(
    row: Mapping[str, Any],
    snapshot: RandbatsSnapshot,
    *,
    implied_item: str = "",
    won: bool | None = None,
    pool: WorldPool | None = None,
    worlds: int = 12,
    world_ms: int = 400,
) -> ProtectReplay:
    """Rebuild one protect-like decision and search it."""
    move_id = protect_action_id(str(row.get("action") or "")) or "protect"
    battle = rebuild_battle(row)
    totals, per_world, theirs = world_search(
        battle,
        snapshot,
        implied_item=implied_item,
        worlds=worlds,
        world_ms=world_ms,
        pool=pool,
        move_id=move_id,
    )
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    argmax = ranked[0][0][0] if ranked else ""
    second = ranked[1][0][0] if len(ranked) > 1 else ""
    protect_score = totals.get((move_id, False))
    second_score = ranked[1][1] if len(ranked) > 1 else None
    margin = None
    if protect_score is not None and second_score is not None:
        margin = protect_score - second_score if argmax == move_id else protect_score - ranked[0][1]
    worlds_prefer = sum(1 for item in per_world if item.get("best") == move_id)
    engine_protect = 0
    try:
        import poke_engine

        built = _state(poke_engine, battle, snapshot, implied_item, None)
        engine_protect = int(built.side_one.side_conditions.protect)  # type: ignore[attr-defined]
    except (TypeError, ValueError, RuntimeError, AttributeError, ImportError):
        engine_protect = _protect_count(getattr(battle, "active_pokemon", None))
    return ProtectReplay(
        battle=str(row.get("battle") or ""),
        turn=int(row.get("turn") or 0),
        won=won,
        our_species=str(row.get("our_species") or ""),
        opp_species=str(row.get("opp_species") or ""),
        our_hp=float(row.get("our_hp") or 0.0),
        protect_counter=int(row.get("protect_counter") or 0),
        engine_protect=engine_protect,
        live_choice=move_id,
        argmax=argmax,
        protect_score=protect_score,
        second=second,
        second_score=second_score,
        margin=margin,
        worlds_prefer_protect=worlds_prefer,
        worlds=len(per_world),
        world_protect_scores=tuple(
            float(score)
            for item in per_world
            if isinstance((score := item.get("protect")), int | float)
        ),
        opponent_best=_best_move(theirs),
    )


def replay_session(
    rows: Iterable[Mapping[str, Any]],
    *,
    snapshot: RandbatsSnapshot | None = None,
    pool: WorldPool | None = None,
    include_wins: bool = True,
) -> list[ProtectReplay]:
    """Replay every protect-like click, optionally dropping wins."""
    loaded = snapshot if snapshot is not None else load_sets()
    by_battle: dict[str, list[Mapping[str, Any]]] = {}
    outcomes: dict[str, bool] = {}
    for row in rows:
        kind = str(row.get("kind") or "")
        tag = str(row.get("battle") or "")
        if kind == "game":
            outcomes[tag] = bool(row.get("won"))
        elif kind == "decision":
            by_battle.setdefault(tag, []).append(row)
    results: list[ProtectReplay] = []
    from geonbubot.agent.player import _observe

    for tag, decisions in by_battle.items():
        won = outcomes.get(tag)
        if won is True and not include_wins:
            continue
        memory = BattleMemory()
        for row in decisions:
            battle = rebuild_battle(row)
            _observe(battle, memory, loaded)
            if protect_action_id(str(row.get("action") or "")) is None:
                continue
            results.append(
                replay_protect_row(
                    row,
                    loaded,
                    implied_item=memory.implied_item,
                    won=won,
                    pool=pool,
                )
            )
    return results


def summarize(replays: list[ProtectReplay]) -> dict[str, float | int]:
    """Counts for a protect-like replay table."""
    if not replays:
        return {
            "clicks": 0,
            "still_argmax": 0,
            "argmax_rate": 0.0,
            "mean_margin": 0.0,
            "mean_worlds_prefer_protect": 0.0,
        }
    still = sum(1 for row in replays if row.argmax == row.live_choice)
    margins = [row.margin for row in replays if row.margin is not None]
    worlds = [row.worlds_prefer_protect for row in replays]
    return {
        "clicks": len(replays),
        "still_argmax": still,
        "argmax_rate": still / len(replays),
        "mean_margin": (sum(margins) / len(margins)) if margins else 0.0,
        "mean_worlds_prefer_protect": (sum(worlds) / len(worlds)) if worlds else 0.0,
    }
