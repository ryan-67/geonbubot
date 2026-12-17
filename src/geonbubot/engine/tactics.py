"""Exact-damage chooser for the lines the shallow tree missed.

SimpleHeuristics wins by setting hazards, switching out of a terrible
matchup, and clicking the move with the best type chart. Native MCTS, on
the engine's own rollout, lost a 20-game probe 4-16. This chooser keeps
those three checks and replaces the type chart with poke-engine damage,
so a guaranteed KO is taken and a move that loses the race is not.
"""

from __future__ import annotations

from collections.abc import Sequence

from geonbubot.belief.posterior import normalize_name
from geonbubot.engine.bridge import engine_available
from geonbubot.models.features import type_effectiveness

_HAZARDS = {
    "stealthrock": "stealthrock",
    "spikes": "spikes",
    "stickyweb": "stickyweb",
    "toxicspikes": "toxicspikes",
}
_REMOVAL = frozenset({"rapidspin", "defog"})


def guaranteed_ko(rolls: Sequence[int], hp: int) -> bool:
    """True when every roll knocks the target out."""
    if hp <= 0 or not rolls:
        return False
    return min(rolls) >= hp


def effective_speed(pokemon: object) -> float:
    """Speed after boosts, paralysis, and a Choice Scarf."""
    raw = float(_scaled(pokemon, "spe"))
    boosts = getattr(pokemon, "boosts", {}) or {}
    boost = int(boosts.get("spe", 0) or 0)
    if boost >= 0:
        raw *= (2 + boost) / 2
    else:
        raw *= 2 / (2 - boost)
    status = getattr(pokemon, "status", None)
    name = normalize_name(str(getattr(status, "name", status) or ""))
    if name in {"par", "paralyze"}:
        raw *= 0.25
    item = normalize_name(str(getattr(getattr(pokemon, "item", None), "name", "") or ""))
    if item == "choicescarf":
        raw *= 1.5
    return raw


def matchup(pokemon: object, opponent: object) -> float:
    """Positive when our typing and speed are the better side of the lead."""
    our_types = _type_names(pokemon)
    opp_types = _type_names(opponent)
    if not our_types or not opp_types:
        return 0.0
    incoming = max(type_effectiveness(attack, our_types) for attack in opp_types)
    outgoing = max(type_effectiveness(attack, opp_types) for attack in our_types)
    score = outgoing - incoming
    if effective_speed(pokemon) > effective_speed(opponent):
        score += 0.1
    elif effective_speed(opponent) > effective_speed(pokemon):
        score -= 0.1
    score += 0.4 * _fraction(pokemon) - 0.4 * _fraction(opponent)
    return score


def tactic_choice(battle: object) -> tuple[str, str] | None:
    """Return ``(kind, id)`` for one decision. None when there is nothing legal."""
    active = getattr(battle, "active_pokemon", None)
    opponent = getattr(battle, "opponent_active_pokemon", None)
    moves = list(getattr(battle, "available_moves", []) or [])
    switches = list(getattr(battle, "available_switches", []) or [])
    if active is None or opponent is None:
        return None
    if not moves and switches:
        return ("switch", _best_switch(switches, opponent))
    if not moves:
        return None

    opp_left = _remaining(getattr(battle, "opponent_team", {}), default=6)
    our_left = _remaining(getattr(battle, "team", {}), default=6)
    opp_side = getattr(battle, "opponent_side_conditions", {}) or {}
    our_side = getattr(battle, "side_conditions", {}) or {}

    if (
        switches
        and matchup(active, opponent) < -2
        and any(matchup(mon, opponent) > 0 for mon in switches)
    ):
        return ("switch", _best_switch(switches, opponent))

    for move in moves:
        ident = normalize_name(getattr(move, "id", ""))
        if opp_left >= 3 and ident in _HAZARDS and not _has(opp_side, _HAZARDS[ident]):
            return ("move", ident)
        if our_side and ident in _REMOVAL and our_left >= 2:
            return ("move", ident)

    faster = effective_speed(active) >= effective_speed(opponent)
    if _fraction(active) == 1 and matchup(active, opponent) > 0:
        for move in moves:
            boosts = getattr(move, "boosts", None) or {}
            target = str(getattr(move, "target", "") or "")
            if boosts and sum(boosts.values()) >= 2 and target == "self":
                return ("move", normalize_name(getattr(move, "id", "")))

    ko_move = _ko_move(active, opponent, moves, we_move_first=faster)
    they_ko = _ko_move(opponent, active, _threats(opponent), we_move_first=not faster)
    if ko_move is not None and (faster or they_ko is None):
        return ("move", normalize_name(getattr(ko_move, "id", "")))

    best = _best_damage(active, opponent, moves, we_move_first=faster)
    if best is not None:
        return ("move", normalize_name(getattr(best, "id", "")))
    return ("move", normalize_name(getattr(moves[0], "id", "")))


def _ko_move(
    attacker: object, defender: object, moves: list[object], *, we_move_first: bool
) -> object | None:
    if not engine_available():
        return None
    import poke_engine

    hp = max(1, round(_fraction(defender) * 100))
    for move in moves:
        priority = int(getattr(move, "priority", 0) or 0) > 0
        first = priority or we_move_first
        move_id = normalize_name(getattr(move, "id", ""))
        rolls = _rolls(poke_engine, attacker, defender, move_id, first)
        if guaranteed_ko(rolls, hp):
            return move
    return None


def _best_damage(
    attacker: object, defender: object, moves: list[object], *, we_move_first: bool
) -> object | None:
    if not engine_available() or not moves:
        return None
    import poke_engine

    scored: list[tuple[float, object]] = []
    for move in moves:
        first = int(getattr(move, "priority", 0) or 0) > 0 or we_move_first
        move_id = normalize_name(getattr(move, "id", ""))
        rolls = _rolls(poke_engine, attacker, defender, move_id, first)
        if not rolls:
            scored.append((0.0, move))
            continue
        scored.append((sum(rolls) / len(rolls) * _accuracy(move), move))
    if not scored:
        return None
    return max(scored, key=lambda item: item[0])[1]


def _rolls(
    poke_engine: object, attacker: object, defender: object, move: str, we_first: bool
) -> list[int]:
    try:
        state = poke_engine.State(  # type: ignore[attr-defined]
            side_one=poke_engine.Side(pokemon=[_stub(poke_engine, attacker, [move])]),  # type: ignore[attr-defined]
            side_two=poke_engine.Side(pokemon=[_stub(poke_engine, defender, ["tackle"])]),  # type: ignore[attr-defined]
        )
        rolls = poke_engine.calculate_damage(state, move, "tackle", we_first)  # type: ignore[attr-defined]
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return []
    # The binding returns (our rolls, their rolls), each a low/high pair
    # or a list of rolls. Our damage is the first sequence.
    if isinstance(rolls, tuple) and rolls:
        rolls = rolls[0]
    values: list[int] = []
    for roll in rolls:
        try:
            values.append(int(roll))
        except (TypeError, ValueError):
            continue
    return values


def _stub(poke_engine: object, pokemon: object, moves: list[str]) -> object:
    types = _type_pair(pokemon)
    # Opponent HP is a percent and their stats are often missing. Put both
    # sides on a 100 HP bar with level-scaled base stats so the rolls match.
    hp = max(1, round(_fraction(pokemon) * 100))
    item = getattr(pokemon, "item", None)
    item_id = "none"
    if item not in (None, "", "unknown_item"):
        item_id = normalize_name(str(getattr(item, "name", item))) or "none"
    return poke_engine.Pokemon(  # type: ignore[attr-defined]
        id=normalize_name(getattr(pokemon, "species", "") or "pikachu") or "pikachu",
        level=_positive(getattr(pokemon, "level", 80), 80),
        types=types,
        base_types=types,
        hp=hp,
        maxhp=100,
        ability="none",
        item=item_id,
        nature="serious",
        attack=_scaled(pokemon, "atk"),
        defense=_scaled(pokemon, "def"),
        special_attack=_scaled(pokemon, "spa"),
        special_defense=_scaled(pokemon, "spd"),
        speed=max(1, int(effective_speed(pokemon))),
        moves=[poke_engine.Move(id=move, pp=16) for move in moves],  # type: ignore[attr-defined]
    )


def _best_switch(switches: list[object], opponent: object) -> str:
    chosen = max(switches, key=lambda mon: matchup(mon, opponent))
    return normalize_name(getattr(chosen, "species", "") or "")


def _threats(opponent: object) -> list[object]:
    raw = getattr(opponent, "moves", {}) or {}
    values = list(raw.values()) if isinstance(raw, dict) else list(raw)
    return values or [type("M", (), {"id": "tackle", "priority": 0})()]


def _has(conditions: object, name: str) -> bool:
    if not isinstance(conditions, dict):
        return False
    for key in conditions:
        if name in str(getattr(key, "name", key)).lower().replace("_", ""):
            return True
    return False


def _remaining(team: object, *, default: int) -> int:
    if not isinstance(team, dict) or not team:
        return default
    alive = 0
    for pokemon in team.values():
        if not getattr(pokemon, "fainted", False):
            alive += 1
    return alive or 1


def _type_names(pokemon: object) -> tuple[str, ...]:
    raw = getattr(pokemon, "types", ()) or ()
    return tuple(str(getattr(item, "name", item)) for item in raw if item is not None)


def _type_pair(pokemon: object) -> tuple[str, str]:
    names = [name.casefold() for name in _type_names(pokemon)]
    if not names:
        return ("normal", "typeless")
    if len(names) == 1:
        return (names[0], "typeless")
    return (names[0], names[1])


def _fraction(pokemon: object) -> float:
    value = getattr(pokemon, "current_hp_fraction", None)
    if value is None:
        return 1.0
    return float(value)


def _hp_points(pokemon: object) -> int:
    current = getattr(pokemon, "current_hp", None)
    if current is None:
        return round(_fraction(pokemon) * 100)
    return _positive(current, 0) if int(current or 0) > 0 else 0


def _scaled(pokemon: object, key: str) -> int:
    """Level-scaled base stat, before boosts. Falls back to a revealed stat."""
    base_stats = getattr(pokemon, "base_stats", None) or {}
    base = base_stats.get(key) if isinstance(base_stats, dict) else None
    level = _positive(getattr(pokemon, "level", 80), 80)
    if base:
        return max(1, int((2 * int(base) + 31) * level / 100 + 5))
    stats = getattr(pokemon, "stats", None) or {}
    raw = stats.get(key) if isinstance(stats, dict) else None
    return _positive(raw, 100)


def _accuracy(move: object) -> float:
    raw = getattr(move, "accuracy", 1.0)
    if raw is True or raw is None:
        return 1.0
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 1.0
    if value > 1:
        return value / 100.0
    return value if value > 0 else 1.0


def _positive(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    number = int(value)
    return number if number > 0 else default
