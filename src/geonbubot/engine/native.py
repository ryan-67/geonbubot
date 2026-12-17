"""Native poke-engine MCTS.

The Python expectiminimax calls ``generate_instructions`` a few hundred
times and spends the rest of the budget in the interpreter. ``mcts`` runs
the tree in Rust. This module only builds the state and reads the visit
averages.
"""

from __future__ import annotations

from collections.abc import Mapping

from geonbubot.belief.posterior import normalize_name
from geonbubot.data.sets import RandbatsSnapshot
from geonbubot.engine.bridge import engine_available

_STATUS = {
    "brn": "BURN",
    "burn": "BURN",
    "par": "PARALYZE",
    "paralyze": "PARALYZE",
    "psn": "POISON",
    "poison": "POISON",
    "tox": "TOXIC",
    "toxic": "TOXIC",
    "slp": "SLEEP",
    "sleep": "SLEEP",
    "frz": "FREEZE",
    "freeze": "FREEZE",
}
_WEATHER = {
    "sun": "SUN",
    "sunnyday": "SUN",
    "rain": "RAIN",
    "raindance": "RAIN",
    "sand": "SAND",
    "sandstorm": "SAND",
    "hail": "HAIL",
}


def best_average(rows: list[object]) -> object | None:
    """The row with the highest total/visits. Ties go to more visits."""

    def key(row: object) -> tuple[float, int]:
        visits = int(getattr(row, "visits", 0) or 0)
        total = float(getattr(row, "total_score", 0.0) or 0.0)
        average = total / visits if visits else -1.0e9
        return (average, visits)

    if not rows:
        return None
    return max(rows, key=key)


def split_choice(choice: str) -> tuple[str, bool]:
    """``flamethrower-mega`` is the move plus the mega flag.

    A switch comes back as ``switch blissey``.
    """
    text = choice.strip().lower()
    if text.startswith("switch "):
        return normalize_name(text[len("switch ") :]), False
    if text.endswith("-mega"):
        return normalize_name(text[: -len("-mega")]), True
    return normalize_name(text), False


def mcts_pick(
    battle: object,
    snapshot: RandbatsSnapshot,
    search_ms: int,
    implied_item: str = "",
) -> tuple[str, bool] | None:
    """Search and return ``(id, mega)``. None when the engine cannot run."""
    if not engine_available() or search_ms <= 0:
        return None
    import poke_engine

    try:
        state = _state(poke_engine, battle, snapshot, implied_item)
        result = poke_engine.mcts(state, int(search_ms), 0, 1)
        row = best_average(list(getattr(result, "s1", []) or []))
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    if row is None:
        return None
    choice = str(getattr(row, "move_choice", "") or "")
    if not choice or choice.lower() == "no move":
        return None
    return split_choice(choice)


def _state(
    poke_engine: object,
    battle: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
) -> object:
    ours = getattr(battle, "active_pokemon", None)
    theirs = getattr(battle, "opponent_active_pokemon", None)
    side_one = _party(poke_engine, battle, getattr(battle, "team", {}), ours, snapshot, "")
    side_two = _party(
        poke_engine, battle, getattr(battle, "opponent_team", {}), theirs, snapshot, implied_item
    )
    if not side_one or not side_two:
        raise ValueError("mcts needs both sides")
    state = poke_engine.State(  # type: ignore[attr-defined]
        side_one=_side(poke_engine, side_one, ours, getattr(battle, "side_conditions", None)),
        side_two=_side(
            poke_engine, side_two, theirs, getattr(battle, "opponent_side_conditions", None)
        ),
        weather=_weather(getattr(battle, "weather", "")),
    )
    return state


def _party(
    poke_engine: object,
    battle: object,
    team: object,
    active: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
) -> list[object]:
    members: list[object] = []
    if active is not None:
        members.append(_pokemon(poke_engine, active, snapshot, implied_item, allow_fainted=True))
    if isinstance(team, dict):
        for pokemon in team.values():
            if pokemon is active or getattr(pokemon, "fainted", False):
                continue
            members.append(_pokemon(poke_engine, pokemon, snapshot, "", allow_fainted=False))
    return members[:6]


def _pokemon(
    poke_engine: object,
    pokemon: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
    *,
    allow_fainted: bool,
) -> object:
    species = _species(getattr(pokemon, "species", "") or "pikachu")
    max_hp = _positive(getattr(pokemon, "max_hp", 100), 100)
    current = getattr(pokemon, "current_hp", None)
    if current is None:
        fraction = float(getattr(pokemon, "current_hp_fraction", 1.0) or 0.0)
        hp = round(fraction * max_hp)
    else:
        hp = _positive(current, 0)
    if getattr(pokemon, "fainted", False) and allow_fainted:
        hp = 0
    hp = max(0, min(hp, max_hp))
    moves = _moves(pokemon, snapshot, species)
    return poke_engine.Pokemon(  # type: ignore[attr-defined]
        id=species,
        level=_positive(getattr(pokemon, "level", 80), 80),
        types=_types(pokemon),
        base_types=_types(pokemon),
        hp=hp,
        maxhp=max_hp,
        ability=_ability(pokemon),
        item=_item(pokemon, implied_item),
        nature="serious",
        attack=_stat(pokemon, "atk"),
        defense=_stat(pokemon, "def"),
        special_attack=_stat(pokemon, "spa"),
        special_defense=_stat(pokemon, "spd"),
        speed=_stat(pokemon, "spe"),
        status=_status(pokemon),
        moves=[poke_engine.Move(id=move, pp=16) for move in moves],  # type: ignore[attr-defined]
    )


def _side(
    poke_engine: object,
    pokemon: list[object],
    active: object,
    conditions: object,
) -> object:
    rocks, spikes, web, toxic_spikes = _hazards(conditions)
    boosts = _boosts(active)
    return poke_engine.Side(  # type: ignore[attr-defined]
        pokemon=pokemon,
        attack_boost=boosts[0],
        defense_boost=boosts[1],
        special_attack_boost=boosts[2],
        special_defense_boost=boosts[3],
        speed_boost=boosts[4],
        side_conditions=poke_engine.SideConditions(  # type: ignore[attr-defined]
            stealth_rock=rocks,
            spikes=spikes,
            sticky_web=web,
            toxic_spikes=toxic_spikes,
        ),
    )


def _moves(pokemon: object, snapshot: RandbatsSnapshot, species: str) -> list[str]:
    raw = getattr(pokemon, "moves", {}) or {}
    found: list[str] = []
    values = raw.values() if isinstance(raw, dict) else raw
    for move in values:
        if _spent(move):
            continue
        ident = normalize_name(getattr(move, "id", "") or "")
        if ident and ident not in found:
            found.append(ident)
        if len(found) == 4:
            return found
    if found:
        return found
    return _role_moves(snapshot, species)


def _role_moves(snapshot: RandbatsSnapshot, species: str) -> list[str]:
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != species or not species_stats.roles:
            continue
        role = max(species_stats.roles, key=lambda item: item.weight)
        names = [normalize_name(option.name) for option in role.moves[:4]]
        names = [name for name in names if name]
        return names or ["tackle"]
    return ["tackle"]


def _item(pokemon: object, implied: str) -> str:
    revealed = getattr(pokemon, "item", None)
    if revealed not in (None, "", "unknown_item"):
        return normalize_name(str(getattr(revealed, "name", revealed))) or "none"
    if implied:
        return normalize_name(implied) or "none"
    return "none"


def _ability(pokemon: object) -> str:
    revealed = getattr(pokemon, "ability", None)
    if revealed in (None, "", "unknown_ability"):
        return "none"
    return normalize_name(str(getattr(revealed, "name", revealed))) or "none"


def _status(pokemon: object) -> str:
    status = getattr(pokemon, "status", None)
    if status is None:
        return "NONE"
    key = normalize_name(str(getattr(status, "name", status)))
    return _STATUS.get(key, "NONE")


def _types(pokemon: object) -> tuple[str, str]:
    raw = getattr(pokemon, "types", ()) or ()
    names = [str(getattr(item, "name", item)).casefold() for item in raw if item is not None]
    if not names:
        return ("normal", "typeless")
    if len(names) == 1:
        return (names[0], "typeless")
    return (names[0], names[1])


def _species(name: object) -> str:
    return normalize_name(str(name)) or "pikachu"


def _stat(pokemon: object, key: str) -> int:
    stats = getattr(pokemon, "stats", None) or {}
    value = stats.get(key, 100) if isinstance(stats, Mapping) else getattr(stats, key, 100)
    return _positive(value, 100)


def _boosts(pokemon: object) -> tuple[int, int, int, int, int]:
    raw = getattr(pokemon, "boosts", {}) or {}
    keys = ("atk", "def", "spa", "spd", "spe")
    values: list[int] = []
    for key in keys:
        try:
            values.append(int(raw.get(key, 0) or 0))
        except (TypeError, ValueError, AttributeError):
            values.append(0)
    return (values[0], values[1], values[2], values[3], values[4])


def _hazards(conditions: object) -> tuple[int, int, int, int]:
    rocks = spikes = web = toxic_spikes = 0
    if not isinstance(conditions, Mapping):
        return (0, 0, 0, 0)
    for key, value in conditions.items():
        name = str(getattr(key, "name", key)).lower()
        try:
            level = int(value)
        except (TypeError, ValueError):
            level = 1
        if "stealth" in name:
            rocks = 1
        elif "toxic" in name and "spike" in name:
            toxic_spikes = max(1, min(2, level if 1 <= level <= 2 else 1))
        elif "sticky" in name:
            web = 1
        elif "spike" in name:
            spikes = max(1, min(3, level if 1 <= level <= 3 else 1))
    return (rocks, spikes, web, toxic_spikes)


def _weather(weather: object) -> str:
    if isinstance(weather, Mapping) and weather:
        weather = next(iter(weather))
    key = normalize_name(str(getattr(weather, "name", weather) or ""))
    return _WEATHER.get(key, "NONE")


def _spent(move: object) -> bool:
    current = getattr(move, "current_pp", None)
    if current is None:
        return False
    try:
        return int(current) <= 0
    except (TypeError, ValueError):
        return False


def _positive(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    number = int(value)
    return number if number > 0 else default
