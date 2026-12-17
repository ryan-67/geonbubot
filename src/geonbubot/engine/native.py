"""Native poke-engine MCTS.

The Python expectiminimax calls ``generate_instructions`` a few hundred
times and spends the rest of the budget in the interpreter. ``mcts`` runs
the tree in Rust. This module only builds the state and reads the visit
averages.
"""

from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from geonbubot.belief.posterior import Evidence, normalize_name, update_posterior
from geonbubot.data.sets import RandbatsSnapshot
from geonbubot.engine.bridge import engine_available
from geonbubot.engine.stats import compute_stats, finalize_attack, role_spreads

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


@dataclass(frozen=True)
class _Nums:
    level: int
    hp: int
    atk: int
    defn: int
    spa: int
    spd: int
    spe: int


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
    worlds: int = 4,
) -> tuple[str, bool] | None:
    """Search several belief worlds and return ``(id, mega)``.

    None only when every world fails. A forced switch still returns the
    bench species id.
    """
    if not engine_available() or search_ms <= 0:
        return None
    import poke_engine

    roles = _role_weights(battle, snapshot, worlds)
    each = max(200, min(400, search_ms // max(len(roles), 1)))
    jobs: list[tuple[object, float]] = []
    for role, weight in roles:
        try:
            state = _state(poke_engine, battle, snapshot, implied_item, role)
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue
        jobs.append((state, weight))
    if not jobs:
        return None
    totals: dict[tuple[str, bool], float] = {}
    mass = 0.0
    with ThreadPoolExecutor(max_workers=min(4, len(jobs))) as pool:
        futures = [pool.submit(_search_one, poke_engine, state, each) for state, _w in jobs]
        for future, (_state_obj, weight) in zip(futures, jobs, strict=True):
            scores = future.result()
            if not scores:
                continue
            mass += weight
            for key, average in scores.items():
                totals[key] = totals.get(key, 0.0) + weight * average
    if mass <= 0 or not totals:
        return None
    return max(totals, key=lambda key: totals[key])


def _search_one(
    poke_engine: object, state: object, duration_ms: int
) -> dict[tuple[str, bool], float]:
    try:
        result = poke_engine.mcts(state, int(duration_ms), 0, 1)  # type: ignore[attr-defined]
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return {}
    scores: dict[tuple[str, bool], float] = {}
    for row in list(getattr(result, "s1", []) or []):
        visits = int(getattr(row, "visits", 0) or 0)
        if visits <= 0:
            continue
        total = float(getattr(row, "total_score", 0.0) or 0.0)
        choice = str(getattr(row, "move_choice", "") or "")
        if not choice or choice.lower() == "no move":
            continue
        scores[split_choice(choice)] = total / visits
    return scores


def _role_weights(
    battle: object, snapshot: RandbatsSnapshot, worlds: int
) -> list[tuple[str | None, float]]:
    """The heaviest roles for the active opponent, renormalized."""
    active = getattr(battle, "opponent_active_pokemon", None)
    species = str(getattr(active, "species", "") or "")
    if not species:
        return [(None, 1.0)]
    revealed = tuple(normalize_name(getattr(move, "id", "")) for move in _move_values(active))
    posterior = update_posterior(species, Evidence(moves=frozenset(revealed)), snapshot)
    ranked = sorted(posterior.roles, key=lambda role: role.posterior, reverse=True)
    ranked = [role for role in ranked if role.posterior > 0][: max(1, worlds)]
    if not ranked:
        return [(None, 1.0)]
    total = sum(role.posterior for role in ranked)
    return [(role.role, role.posterior / total) for role in ranked]


def _state(
    poke_engine: object,
    battle: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
    role: str | None = None,
) -> object:
    ours = getattr(battle, "active_pokemon", None)
    theirs = getattr(battle, "opponent_active_pokemon", None)
    side_one = _party(poke_engine, battle, getattr(battle, "team", {}), ours, snapshot, "", None)
    side_two = _party(
        poke_engine,
        battle,
        getattr(battle, "opponent_team", {}),
        theirs,
        snapshot,
        implied_item,
        role,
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
    role: str | None,
) -> list[object]:
    members: list[object] = []
    if active is not None:
        members.append(
            _pokemon(poke_engine, active, snapshot, implied_item, role, allow_fainted=True)
        )
    if isinstance(team, dict):
        for pokemon in team.values():
            if pokemon is active or getattr(pokemon, "fainted", False):
                continue
            members.append(_pokemon(poke_engine, pokemon, snapshot, "", None, allow_fainted=False))
    return members[:6]


def _pokemon(
    poke_engine: object,
    pokemon: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
    role: str | None,
    *,
    allow_fainted: bool,
) -> object:
    species = _species(getattr(pokemon, "species", "") or "pikachu")
    moves = _moves(pokemon, snapshot, species)
    numbers = _numbers(pokemon, snapshot, species, role, moves)
    fraction = float(getattr(pokemon, "current_hp_fraction", 1.0) or 0.0)
    if getattr(pokemon, "fainted", False):
        fraction = 0.0
    hp = (
        0
        if allow_fainted and fraction <= 0 and getattr(pokemon, "fainted", False)
        else max(0, min(numbers.hp, round(fraction * numbers.hp)))
    )
    if hp == 0 and not (allow_fainted and getattr(pokemon, "fainted", False)):
        hp = max(1, numbers.hp)
    return poke_engine.Pokemon(  # type: ignore[attr-defined]
        id=species,
        level=numbers.level,
        types=_types(pokemon),
        base_types=_types(pokemon),
        hp=hp,
        maxhp=max(1, numbers.hp),
        ability=_ability(pokemon, snapshot, species, role),
        item=_item(pokemon, implied_item, snapshot, species, role),
        nature="serious",
        attack=numbers.atk,
        defense=numbers.defn,
        special_attack=numbers.spa,
        special_defense=numbers.spd,
        speed=numbers.spe,
        status=_status(pokemon),
        moves=[poke_engine.Move(id=move, pp=16) for move in moves],  # type: ignore[attr-defined]
    )


def _numbers(
    pokemon: object,
    snapshot: RandbatsSnapshot,
    species: str,
    role: str | None,
    moves: list[str],
) -> _Nums:
    stats = getattr(pokemon, "stats", None) or {}
    level = _positive(getattr(pokemon, "level", 0), 0)
    if isinstance(stats, Mapping) and stats.get("hp") and level:
        return _Nums(
            level=level,
            hp=int(stats["hp"]),
            atk=_positive(stats.get("atk"), 1),
            defn=_positive(stats.get("def"), 1),
            spa=_positive(stats.get("spa"), 1),
            spd=_positive(stats.get("spd"), 1),
            spe=_positive(stats.get("spe"), 1),
        )
    bases = getattr(pokemon, "base_stats", None) or {}
    base_map = {
        key: int(bases[key]) for key in ("hp", "atk", "def", "spa", "spd", "spe") if key in bases
    }
    if len(base_map) < 6:
        base_map = {"hp": 80, "atk": 80, "def": 80, "spa": 80, "spd": 80, "spe": 80}
    set_level, evs, ivs = role_spreads(snapshot, species, role, tuple(moves))
    evs, ivs = finalize_attack(evs, ivs, tuple(moves))
    computed = compute_stats(base_map, level=set_level, evs=evs, ivs=ivs)
    return _Nums(
        level=set_level,
        hp=computed.hp,
        atk=computed.atk,
        defn=computed.defn,
        spa=computed.spa,
        spd=computed.spd,
        spe=computed.spe,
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
            reflect=_flag(conditions, "reflect"),
            light_screen=_flag(conditions, "lightscreen"),
            tailwind=_flag(conditions, "tailwind"),
        ),
    )


def _move_values(pokemon: object) -> list[object]:
    raw = getattr(pokemon, "moves", {}) or {}
    if isinstance(raw, dict):
        return list(raw.values())
    return list(raw)


def _moves(pokemon: object, snapshot: RandbatsSnapshot, species: str) -> list[str]:
    found: list[str] = []
    for move in _move_values(pokemon):
        if _spent(move):
            continue
        ident = engine_move_id(getattr(move, "id", "") or "")
        if ident and ident not in found:
            found.append(ident)
        if len(found) == 4:
            return found
    for extra in _role_moves(snapshot, species):
        if extra not in found:
            found.append(extra)
        if len(found) == 4:
            break
    return found or ["tackle"]


def _role_moves(snapshot: RandbatsSnapshot, species: str) -> list[str]:
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != species or not species_stats.roles:
            continue
        role = max(species_stats.roles, key=lambda item: item.weight)
        names = [engine_move_id(option.name) for option in role.moves[:4]]
        names = [name for name in names if name]
        return names or ["tackle"]
    return ["tackle"]


def _item(
    pokemon: object, implied: str, snapshot: RandbatsSnapshot, species: str, role: str | None
) -> str:
    revealed = getattr(pokemon, "item", None)
    if revealed not in (None, "", "unknown_item"):
        return normalize_name(str(getattr(revealed, "name", revealed))) or "none"
    if implied:
        return normalize_name(implied) or "none"
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != species:
            continue
        for role_set in species_set.roles:
            if role is not None and role_set.role != role:
                continue
            if role_set.items:
                return normalize_name(role_set.items[0]) or "none"
        if species_set.items:
            return normalize_name(species_set.items[0]) or "none"
    return "none"


def _ability(pokemon: object, snapshot: RandbatsSnapshot, species: str, role: str | None) -> str:
    revealed = getattr(pokemon, "ability", None)
    if revealed not in (None, "", "unknown_ability"):
        return normalize_name(str(getattr(revealed, "name", revealed))) or "none"
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != species:
            continue
        for role_set in species_set.roles:
            if role is not None and role_set.role != role:
                continue
            if role_set.abilities:
                return normalize_name(role_set.abilities[0]) or "none"
        if species_set.abilities:
            return normalize_name(species_set.abilities[0]) or "none"
    return "none"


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


def engine_move_id(name: object) -> str:
    """Showdown ``Hidden Power Ice`` is the engine id ``hiddenpowerice60``."""
    ident = normalize_name(str(name))
    if ident.startswith("hiddenpower") and not ident[-1].isdigit() and ident != "hiddenpower":
        return ident + "60"
    return ident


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


def _flag(conditions: object, needle: str) -> int:
    """5 when a screen or tailwind is up. 0 otherwise."""
    if not isinstance(conditions, Mapping):
        return 0
    for key in conditions:
        name = str(getattr(key, "name", key)).lower().replace("_", "")
        if needle in name:
            return 5
    return 0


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
