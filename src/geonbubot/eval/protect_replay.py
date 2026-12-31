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
from types import SimpleNamespace
from typing import Any

from poke_env.battle import Battle, Move, MoveCategory

from geonbubot.belief.observe import BattleMemory
from geonbubot.belief.posterior import normalize_name
from geonbubot.data.records import hash_name
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.engine.native import (
    WorldPool,
    _accumulate,
    _complete_samples,
    _parse_turn,
    _penalize_passive,
    _pokedex_bases,
    _protect_count,
    _search_one,
    _state,
    _world_plans,
    weighted_visit_shares,
)

_PROTECT_MOVES = frozenset({"protect", "detect", "kingsshield", "spikyshield"})
_SETUP_MOVES = frozenset(
    {
        "agility",
        "bellydrum",
        "bulkup",
        "calmmind",
        "coil",
        "dragondance",
        "growth",
        "honeclaws",
        "nastyplot",
        "quiverdance",
        "rockpolish",
        "shellsmash",
        "shiftgear",
        "swordsdance",
        "tailglow",
        "workup",
    }
)
_STATUS_SETUP = frozenset({"status", "setup"})
_ATTACK_SKIP = _PROTECT_MOVES | {
    "healorder",
    "milkdrink",
    "moonlight",
    "morningsun",
    "recover",
    "rest",
    "roost",
    "shoreup",
    "slackoff",
    "softboiled",
    "strengthsap",
    "synthesis",
    "wish",
}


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
    opponent_top_visit: str = ""
    opponent_top_visit_share: float = 0.0
    opponent_total_visits: int = 0
    opponent_top_visit_kind: str = ""


@dataclass(frozen=True)
class OpponentRootLine:
    """Top-visit opponent root action from one search."""

    move: str
    visits: int
    total_visits: int
    visit_share: float
    kind: str
    mega: bool = False


@dataclass(frozen=True)
class CounterfactualRow:
    """Protect versus the best attack after the opponent line is constrained."""

    replacement: str
    replacement_kind: str
    available: bool
    protect_score: float | None
    best_attack: str
    best_attack_score: float | None
    argmax: str
    flipped: bool
    mechanics: str


def protect_action_id(action: str) -> str | None:
    """Normalized protect-like move id, or ``None`` when the order is something else."""
    parts = action.strip().lower().replace("_", "").split()
    if len(parts) >= 3 and parts[0] == "/choose" and parts[1] == "move":
        tokens = [
            ident
            for part in parts[2:]
            if (ident := "".join(ch for ch in part if ch.isalnum())) and ident != "mega"
        ]
        if not tokens:
            return None
        ident = "".join(tokens)
        if ident.endswith("mega") and ident[: -len("mega")] in _PROTECT_MOVES:
            ident = ident[: -len("mega")]
        return ident if ident in _PROTECT_MOVES else None
    ident = "".join(ch for ch in action.casefold() if ch.isalnum())
    if ident.endswith("mega") and ident[: -len("mega")] in _PROTECT_MOVES:
        ident = ident[: -len("mega")]
    return ident if ident in _PROTECT_MOVES else None


def is_protect_action(action: str) -> bool:
    """True when a recorded order clicked a protect-like move."""
    return protect_action_id(action) is not None


def opponent_line_kind(choice: str) -> str:
    """Classify an opponent root line as damaging, status, setup, switch, or other."""
    text = str(choice or "").strip()
    lowered = text.casefold()
    if lowered.startswith("switch ") or lowered == "switch":
        return "switch"
    ident = normalize_name(text)
    if ident.endswith("mega") and ident not in _SETUP_MOVES:
        ident = ident[: -len("mega")] or ident
    if not ident or ident in {"none", "recharge", "fight"}:
        return "other"
    if ident in _SETUP_MOVES:
        return "setup"
    category = _move_category(ident)
    if category is None:
        return "switch"
    if category in {MoveCategory.PHYSICAL, MoveCategory.SPECIAL}:
        return "damaging"
    if category is MoveCategory.STATUS:
        return "status"
    return "other"


def top_visit_line(visits: Mapping[tuple[str, bool], int]) -> OpponentRootLine:
    """Opponent root line with the most visits. Ties keep the first max key."""
    total = sum(max(0, int(count)) for count in visits.values())
    if not visits or total <= 0:
        return OpponentRootLine(move="", visits=0, total_visits=0, visit_share=0.0, kind="other")
    key = max(visits, key=lambda item: (int(visits[item]), item[0], item[1]))
    count = max(0, int(visits[key]))
    move = key[0]
    return OpponentRootLine(
        move=move,
        visits=count,
        total_visits=total,
        visit_share=count / total,
        kind=opponent_line_kind(move),
        mega=bool(key[1]),
    )


def best_status_or_setup(
    visits: Mapping[tuple[str, bool], int],
    averages: Mapping[tuple[str, bool], float] | None = None,
) -> tuple[str, str] | None:
    """Highest-visit opponent status or setup move, or ``None`` when none exist."""
    ranked: list[tuple[int, float, str, str]] = []
    keys = set(visits) | set(averages or {})
    for key in keys:
        kind = opponent_line_kind(key[0])
        if kind not in _STATUS_SETUP:
            continue
        ranked.append(
            (
                int(visits.get(key, 0) or 0),
                float((averages or {}).get(key, 0.0) or 0.0),
                key[0],
                kind,
            )
        )
    if not ranked:
        return None
    ranked.sort(reverse=True)
    _visits, _avg, move, kind = ranked[0]
    return move, kind


def counterfactual_flipped(
    protect_score: float | None,
    best_attack_score: float | None,
) -> bool:
    """True when Protect is strictly below the best remaining attack."""
    if protect_score is None or best_attack_score is None:
        return False
    return protect_score < best_attack_score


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
    constrain_opponent: str | None = None,
    joint_sets: bool = False,
    sample_teams: bool = False,
    sampled_visits: bool = False,
) -> tuple[
    dict[tuple[str, bool], float],
    list[dict[str, object]],
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], int],
]:
    """Search ``worlds`` belief states.

    Returns aggregate scores, per-world rows, opponent averages, and the
    summed opponent visit map. Visits are kept; they are not discarded.
    """
    import poke_engine

    sample_teams = sample_teams or sampled_visits
    target = max(1, worlds)
    plans = _world_plans(
        battle, snapshot, target, implied_item, joint_sets=joint_sets or sample_teams
    )
    parsed = _parse_turn(battle)
    jobs: list[tuple[object, float]] = []
    for role, weight, salt, sampled in plans:
        try:
            state = _state(
                poke_engine,
                battle,
                snapshot,
                implied_item,
                role,
                salt,
                parsed=parsed,
                sampled=sampled,
                sample_teams=sample_teams,
            )
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue
        if constrain_opponent:
            state = _constrain_opponent_moves(poke_engine, state, constrain_opponent)
        jobs.append((state, weight))
    totals: dict[tuple[str, bool], float] = {}
    theirs: dict[tuple[str, bool], float] = {}
    visit_totals: dict[tuple[str, bool], int] = {}
    mass = 0.0
    per_world: list[dict[str, object]] = []
    if pool is not None and len(jobs) > 1:
        blobs = [str(state.to_string()) for state, _weight in jobs]  # type: ignore[attr-defined]
        pairs = pool.search(blobs, world_ms)
        scored = [
            (scores, opponent, visits, opp_visits, weight)
            for (scores, opponent, visits, opp_visits), (_state_obj, weight) in zip(
                pairs, jobs, strict=True
            )
        ]
    else:
        scored = []
        for state, weight in jobs:
            scores, opponent, visits, opp_visits = _search_one(poke_engine, state, world_ms)
            scored.append((scores, opponent, visits, opp_visits, weight))
    for scores, opponent, _visits, opp_visits, weight in scored:
        mass, totals, theirs = _accumulate(mass, totals, theirs, scores, opponent, weight)
        for key, count in opp_visits.items():
            visit_totals[key] = visit_totals.get(key, 0) + int(count)
        protect_score = scores.get((move_id, False))
        best = max(scores, key=lambda key: scores[key]) if scores else None
        top = top_visit_line(opp_visits)
        per_world.append(
            {
                "weight": weight,
                "best": best[0] if best is not None else "",
                "protect": protect_score,
                "best_score": scores[best] if best is not None else None,
                "opponent_top_visit": top.move,
                "opponent_top_visit_share": top.visit_share,
                "opponent_total_visits": top.total_visits,
                "opponent_top_visit_kind": top.kind,
            }
        )
    if mass > 0:
        totals = {key: value / mass for key, value in totals.items()}
        theirs = {key: value / mass for key, value in theirs.items()}
    totals = _penalize_passive(totals, theirs)
    if sampled_visits and plans and _complete_samples(battle, snapshot, plans[0][3]):
        totals = (
            weighted_visit_shares(
                [(weight, visits) for scores, _, visits, _, weight in scored if scores]
            )
            or totals
        )
    return totals, per_world, theirs, visit_totals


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
    totals, per_world, theirs, opp_visits = world_search(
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
    top = top_visit_line(opp_visits)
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
        opponent_top_visit=top.move,
        opponent_top_visit_share=top.visit_share,
        opponent_total_visits=top.total_visits,
        opponent_top_visit_kind=top.kind,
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


def curated_protect_positions() -> list[dict[str, object]]:
    """Synthetic stall positions named in the 2026-12-25 Protect replay note."""
    return [
        _stall_battle(
            label="Gliscor vs Weavile, 40% HP, protect=0",
            our_species="gliscor",
            our_types=("ground", "flying"),
            our_moves=("protect", "earthquake", "substitute", "toxic"),
            our_hp=0.40,
            our_item="toxicorb",
            our_ability="poisonheal",
            opp_species="weavile",
            opp_types=("dark", "ice"),
            opp_moves=("iceshard", "knockoff", "iciclecrash", "swordsdance"),
            opp_item="lifeorb",
            opp_ability="pickpocket",
            protect_counter=0,
        ),
        _stall_battle(
            label="Gliscor vs Weavile, 40% HP, protect=1",
            our_species="gliscor",
            our_types=("ground", "flying"),
            our_moves=("protect", "earthquake", "substitute", "toxic"),
            our_hp=0.40,
            our_item="toxicorb",
            our_ability="poisonheal",
            opp_species="weavile",
            opp_types=("dark", "ice"),
            opp_moves=("iceshard", "knockoff", "iciclecrash", "swordsdance"),
            opp_item="lifeorb",
            opp_ability="pickpocket",
            protect_counter=1,
        ),
        _stall_battle(
            label="Ferrothorn vs Infernape, 70% HP",
            our_species="ferrothorn",
            our_types=("grass", "steel"),
            our_moves=("protect", "powerwhip", "gyroball", "leechseed"),
            our_hp=0.70,
            our_item="leftovers",
            our_ability="ironbarbs",
            opp_species="infernape",
            opp_types=("fire", "fighting"),
            opp_moves=("closecombat", "flareblitz", "machpunch", "swordsdance"),
            opp_item="lifeorb",
            opp_ability="ironfist",
            protect_counter=0,
        ),
        _stall_battle(
            label="Vaporeon vs Raikou, 45% HP",
            our_species="vaporeon",
            our_types=("water", "typeless"),
            our_moves=("protect", "scald", "toxic", "wish"),
            our_hp=0.45,
            our_item="leftovers",
            our_ability="waterabsorb",
            opp_species="raikou",
            opp_types=("electric", "typeless"),
            opp_moves=("thunderbolt", "hiddenpowerice60", "aurasphere", "calmmind"),
            opp_item="leftovers",
            opp_ability="pressure",
            protect_counter=0,
        ),
    ]


def evaluate_protect_position(
    battle: object,
    snapshot: RandbatsSnapshot,
    *,
    label: str,
    source: str,
    pool: WorldPool | None = None,
    worlds: int = 12,
    world_ms: int = 400,
) -> dict[str, object]:
    """Search one Protect position and run the status/setup counterfactual."""
    totals, per_world, theirs, opp_visits = world_search(
        battle,
        snapshot,
        worlds=worlds,
        world_ms=world_ms,
        pool=pool,
        move_id="protect",
    )
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    argmax = ranked[0][0][0] if ranked else ""
    protect_score = totals.get(("protect", False))
    attack_id, attack_score = _best_attack(totals)
    top = top_visit_line(opp_visits)
    replacement = best_status_or_setup(opp_visits, theirs)
    counter = _run_counterfactual(
        battle,
        snapshot,
        replacement=replacement,
        pool=pool,
        worlds=worlds,
        world_ms=world_ms,
    )
    worlds_prefer = sum(1 for item in per_world if item.get("best") == "protect")
    return {
        "label": label,
        "source": source,
        "argmax": argmax,
        "protect_score": protect_score,
        "best_attack": attack_id,
        "best_attack_score": attack_score,
        "worlds_prefer_protect": worlds_prefer,
        "worlds": len(per_world),
        "opponent_best_average": _best_move(theirs),
        "opponent_top_visit": top.move,
        "opponent_top_visits": top.visits,
        "opponent_total_visits": top.total_visits,
        "opponent_top_visit_share": top.visit_share,
        "opponent_top_visit_kind": top.kind,
        "opponent_visit_map": {
            f"{move}{'-mega' if mega else ''}": count
            for (move, mega), count in sorted(opp_visits.items())
        },
        "counterfactual": {
            "replacement": counter.replacement,
            "replacement_kind": counter.replacement_kind,
            "available": counter.available,
            "protect_score": counter.protect_score,
            "best_attack": counter.best_attack,
            "best_attack_score": counter.best_attack_score,
            "argmax": counter.argmax,
            "flipped": counter.flipped,
            "mechanics": counter.mechanics,
        },
        "protect_is_argmax": argmax == "protect",
        "damaging_root": top.kind == "damaging",
    }


def gate_opponent_root(rows: list[Mapping[str, object]]) -> dict[str, object]:
    """Apply the 80% / 80% diagnosis gate to Protect-argmax rows."""
    eligible = [row for row in rows if bool(row.get("protect_is_argmax"))]
    damaging = sum(1 for row in eligible if bool(row.get("damaging_root")))
    flipped = 0
    for row in eligible:
        raw = row.get("counterfactual")
        if isinstance(raw, Mapping) and bool(raw.get("flipped")):
            flipped += 1
    n = len(eligible)
    damaging_rate = (damaging / n) if n else 0.0
    flip_rate = (flipped / n) if n else 0.0
    damaging_pass = n > 0 and damaging_rate >= 0.80
    flip_pass = n > 0 and flip_rate >= 0.80
    return {
        "eligible": n,
        "damaging_root": damaging,
        "damaging_rate": damaging_rate,
        "flipped": flipped,
        "flip_rate": flip_rate,
        "damaging_gate": "PASS" if damaging_pass else "FAIL",
        "flip_gate": "PASS" if flip_pass else "FAIL",
        "passed": damaging_pass and flip_pass,
    }


def _run_counterfactual(
    battle: object,
    snapshot: RandbatsSnapshot,
    *,
    replacement: tuple[str, str] | None,
    pool: WorldPool | None,
    worlds: int,
    world_ms: int,
) -> CounterfactualRow:
    mechanics = (
        "poke_engine.mcts has no forced opponent choice. Each world's opponent "
        "moves are disabled except the chosen status/setup move and switches, "
        "then the same 400 ms search is rerun."
    )
    if replacement is None:
        return CounterfactualRow(
            replacement="",
            replacement_kind="",
            available=False,
            protect_score=None,
            best_attack="",
            best_attack_score=None,
            argmax="",
            flipped=False,
            mechanics=mechanics + " No status or setup move was present.",
        )
    move, kind = replacement
    totals, _per_world, _theirs, _visits = world_search(
        battle,
        snapshot,
        worlds=worlds,
        world_ms=world_ms,
        pool=pool,
        move_id="protect",
        constrain_opponent=move,
    )
    ranked = sorted(totals.items(), key=lambda item: item[1], reverse=True)
    argmax = ranked[0][0][0] if ranked else ""
    protect_score = totals.get(("protect", False))
    attack_id, attack_score = _best_attack(totals)
    return CounterfactualRow(
        replacement=move,
        replacement_kind=kind,
        available=True,
        protect_score=protect_score,
        best_attack=attack_id,
        best_attack_score=attack_score,
        argmax=argmax,
        flipped=counterfactual_flipped(protect_score, attack_score),
        mechanics=mechanics,
    )


def _best_attack(scores: Mapping[tuple[str, bool], float]) -> tuple[str, float | None]:
    attacks = [
        (key[0], value)
        for key, value in scores.items()
        if opponent_line_kind(key[0]) == "damaging" and key[0] not in _ATTACK_SKIP
    ]
    if not attacks:
        return "", None
    move, score = max(attacks, key=lambda item: item[1])
    return move, score


def _move_category(ident: str) -> MoveCategory | None:
    try:
        return Move(ident, gen=6).category
    except (ValueError, KeyError, TypeError):
        if ident.startswith("hiddenpower"):
            return MoveCategory.SPECIAL
        return None


def _constrain_opponent_moves(poke_engine: object, state: object, keep_move: str) -> object:
    """Rebuild ``state`` so the opponent active keeps ``keep_move`` and switches.

    ``_disable_damaging`` turns off every other damaging move and every other
    status or setup move on the active Pokémon. ``keep_move`` stays enabled.
    Switches stay legal. Bench Pokémon keep their current disabled flags.
    This is the documented replacement for a missing forced-choice API.
    """
    side = getattr(state, "side_two", None)
    if side is None:
        return state
    keep = normalize_name(keep_move)
    rebuilt: list[object] = []
    for mon in list(getattr(side, "pokemon", []) or []):
        rebuilt.append(_disable_damaging(poke_engine, mon, keep=keep, active=not rebuilt))
    try:
        replacement = poke_engine.Side(  # type: ignore[attr-defined]
            pokemon=rebuilt,
            side_conditions=getattr(side, "side_conditions", None),
            wish=getattr(side, "wish", (0, 0)),
            future_sight=getattr(side, "future_sight", (0, "0")),
            volatile_status_durations=getattr(side, "volatile_status_durations", None),
            accuracy_boost=int(getattr(side, "accuracy_boost", 0) or 0),
            evasion_boost=int(getattr(side, "evasion_boost", 0) or 0),
            attack_boost=int(getattr(side, "attack_boost", 0) or 0),
            defense_boost=int(getattr(side, "defense_boost", 0) or 0),
            special_attack_boost=int(getattr(side, "special_attack_boost", 0) or 0),
            special_defense_boost=int(getattr(side, "special_defense_boost", 0) or 0),
            speed_boost=int(getattr(side, "speed_boost", 0) or 0),
            volatile_statuses=set(getattr(side, "volatile_statuses", set()) or set()),
            substitute_health=int(getattr(side, "substitute_health", 0) or 0),
            last_used_move=str(getattr(side, "last_used_move", "move:none") or "move:none"),
        )
        return poke_engine.State(  # type: ignore[attr-defined]
            side_one=state.side_one,  # type: ignore[attr-defined]
            side_two=replacement,
            weather=getattr(state, "weather", "NONE"),
            weather_turns_remaining=int(getattr(state, "weather_turns_remaining", 0) or 0),
            trick_room=bool(getattr(state, "trick_room", False)),
            trick_room_turns_remaining=int(getattr(state, "trick_room_turns_remaining", 0) or 0),
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return state


def _disable_damaging(poke_engine: object, mon: object, *, keep: str, active: bool) -> object:
    moves = []
    for move in list(getattr(mon, "moves", []) or []):
        ident = str(getattr(move, "id", "") or "none")
        kind = opponent_line_kind(ident)
        disabled = bool(getattr(move, "disabled", False))
        if active and kind == "damaging" and normalize_name(ident) != keep:
            disabled = True
        if active and kind in _STATUS_SETUP and normalize_name(ident) != keep:
            disabled = True
        moves.append(
            poke_engine.Move(  # type: ignore[attr-defined]
                id=ident,
                pp=int(getattr(move, "pp", 16) or 0),
                disabled=disabled,
            )
        )
    try:
        return poke_engine.Pokemon(  # type: ignore[attr-defined]
            id=getattr(mon, "id", "pikachu"),
            level=int(getattr(mon, "level", 80) or 80),
            types=getattr(mon, "types", ("normal", "typeless")),
            base_types=getattr(mon, "base_types", ("normal", "typeless")),
            hp=int(getattr(mon, "hp", 1) or 1),
            maxhp=int(getattr(mon, "maxhp", 1) or 1),
            ability=getattr(mon, "ability", "none"),
            item=getattr(mon, "item", "none"),
            nature=getattr(mon, "nature", "serious"),
            attack=int(getattr(mon, "attack", 1) or 1),
            defense=int(getattr(mon, "defense", 1) or 1),
            special_attack=int(getattr(mon, "special_attack", 1) or 1),
            special_defense=int(getattr(mon, "special_defense", 1) or 1),
            speed=int(getattr(mon, "speed", 1) or 1),
            status=getattr(mon, "status", "none"),
            sleep_turns=int(getattr(mon, "sleep_turns", 0) or 0),
            rest_turns=int(getattr(mon, "rest_turns", 0) or 0),
            mega_evolved=bool(getattr(mon, "mega_evolved", False)),
            moves=moves,
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return mon


def _stall_battle(
    *,
    label: str,
    our_species: str,
    our_types: tuple[str, str],
    our_moves: tuple[str, ...],
    our_hp: float,
    our_item: str,
    our_ability: str,
    opp_species: str,
    opp_types: tuple[str, str],
    opp_moves: tuple[str, ...],
    opp_item: str,
    opp_ability: str,
    protect_counter: int,
) -> dict[str, object]:
    ours = _probe_mon(
        our_species,
        our_hp,
        our_types,
        our_moves,
        item=our_item,
        ability=our_ability,
        protect_counter=protect_counter,
    )
    theirs = _probe_mon(
        opp_species,
        1.0,
        opp_types,
        opp_moves,
        item=opp_item,
        ability=opp_ability,
    )
    # No living bench: the 2026-12-25 Protect scores sat near 0.003, which is
    # the lost-matchup scale. A healthy Blissey switch dominated that scale.
    battle = SimpleNamespace(
        active_pokemon=ours,
        opponent_active_pokemon=theirs,
        team={"a": ours},
        opponent_team={"c": theirs},
        side_conditions={},
        opponent_side_conditions={},
        weather=None,
        fields={},
        turn=8,
        player_role="p1",
        replay_log="",
        battle_tag=label,
        available_moves=[SimpleNamespace(id=move) for move in our_moves],
        available_switches=[],
    )
    return {"label": label, "source": "synthetic-curated", "battle": battle}


def _probe_mon(
    species: str,
    hp: float,
    types: tuple[str, str],
    moves: tuple[str, ...],
    *,
    item: str | None = None,
    ability: str | None = None,
    protect_counter: int = 0,
) -> SimpleNamespace:
    return SimpleNamespace(
        species=species,
        current_hp=round(hp * 100),
        current_hp_fraction=hp,
        max_hp=100,
        fainted=hp <= 0,
        level=80,
        types=types,
        item=item,
        ability=ability,
        status=None,
        boosts={},
        stats=None,
        base_stats=_pokedex_bases(species),
        moves={move: SimpleNamespace(id=move, current_pp=16) for move in moves},
        last_move=None,
        protect_counter=protect_counter,
        effects={},
    )
