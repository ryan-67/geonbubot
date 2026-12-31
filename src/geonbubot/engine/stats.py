"""Gen 6 stats for a random-battle set.

``data/random-battles/gen6/teams.ts`` starts every set at 85 EVs and 31
IVs, then writes the exceptions (0 Attack, Hidden Power IVs, the HP
value left after the Stealth Rock loop). The pinned JSON stores those
exceptions. Omitted stats stay at 85 and 31. Nature is Serious, so the
formula has no 1.1 or 0.9.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from geonbubot.belief.posterior import normalize_name
from geonbubot.data.sets import RandbatsSnapshot, StatSpread

_STATS = ("hp", "atk", "def", "spa", "spd", "spe")

# Attack is already 0. From gen7 ``ZeroAttackHPIVs``, which gen6 imports.
_ZERO_ATK_HP: dict[str, dict[str, int]] = {
    "grass": {"hp": 30, "spa": 30},
    "fire": {"spa": 30, "spe": 30},
    "ice": {"def": 30},
    "ground": {"spa": 30, "spd": 30},
    "fighting": {"def": 30, "spa": 30, "spd": 30, "spe": 30},
    "electric": {"def": 30, "spe": 30},
    "psychic": {"spe": 30},
    "flying": {"spa": 30, "spd": 30, "spe": 30},
    "rock": {"def": 30, "spd": 30, "spe": 30},
}

# Attack stays 31. From the type chart's HPivs.
_HP_IVS: dict[str, dict[str, int]] = {
    "bug": {"atk": 30, "def": 30, "spd": 30},
    "dragon": {"atk": 30},
    "electric": {"spa": 30},
    "fighting": {"def": 30, "spa": 30, "spd": 30, "spe": 30},
    "fire": {"atk": 30, "spa": 30, "spe": 30},
    "flying": {"hp": 30, "atk": 30, "def": 30, "spa": 30, "spd": 30},
    "ghost": {"def": 30, "spd": 30},
    "grass": {"atk": 30, "spa": 30},
    "ground": {"spa": 30, "spd": 30},
    "ice": {"def": 30, "spa": 30, "spd": 30, "spe": 30},
    "normal": {"spa": 30, "spd": 30},
    "poison": {"def": 30, "spa": 30, "spd": 30, "spe": 30},
    "psychic": {"atk": 30, "spe": 30},
    "rock": {"def": 30, "spd": 30, "spe": 30},
    "steel": {"spd": 30},
    "water": {"atk": 30, "def": 30, "spa": 30},
}


@dataclass(frozen=True)
class SixStats:
    """One Pokémon's six stats."""

    hp: int
    atk: int
    defn: int
    spa: int
    spd: int
    spe: int


def gen6_stat(base: int, level: int, iv: int, ev: int, *, hp: bool) -> int:
    """Gen 6 stat. HP adds the level and 10. Every other stat adds 5."""
    if hp and base == 1:
        # Shedinja is the only Gen 6 species with base HP 1.
        return 1
    inner = math.floor((2 * base + iv + math.floor(ev / 4)) * level / 100)
    if hp:
        return inner + level + 10
    return inner + 5


def blank(default: int) -> dict[str, int]:
    """Six stats, each set to ``default``."""
    return {stat: default for stat in _STATS}


def apply_numbers(base: dict[str, int], overlay: StatSpread | None) -> dict[str, int]:
    """Overwrite ``base`` with every number the set actually stored."""
    values = dict(base)
    if overlay is None:
        return values
    named = {
        "hp": overlay.hp,
        "atk": overlay.atk,
        "def": overlay.defense,
        "spa": overlay.spa,
        "spd": overlay.spd,
        "spe": overlay.spe,
    }
    for stat, number in named.items():
        if number is not None:
            values[stat] = number
    return values


def hidden_power_ivs(moves: tuple[str, ...], ivs: dict[str, int]) -> dict[str, int]:
    """Fill Hidden Power IVs that the set left at the default."""
    kind = ""
    for move in moves:
        ident = normalize_name(move)
        if ident.startswith("hiddenpower") and len(ident) > len("hiddenpower"):
            kind = ident[len("hiddenpower") :]
    if not kind:
        return ivs
    table = _ZERO_ATK_HP if ivs.get("atk", 31) == 0 else _HP_IVS
    updated = dict(ivs)
    for stat, number in table.get(kind, {}).items():
        if stat == "atk" and updated.get("atk") == 0:
            continue
        if updated.get(stat, 31) == 31:
            updated[stat] = number
    return updated


def compute_stats(
    bases: dict[str, int],
    *,
    level: int,
    evs: dict[str, int],
    ivs: dict[str, int],
) -> SixStats:
    """All six stats."""
    return SixStats(
        hp=gen6_stat(bases["hp"], level, ivs["hp"], evs["hp"], hp=True),
        atk=gen6_stat(bases["atk"], level, ivs["atk"], evs["atk"], hp=False),
        defn=gen6_stat(bases["def"], level, ivs["def"], evs["def"], hp=False),
        spa=gen6_stat(bases["spa"], level, ivs["spa"], evs["spa"], hp=False),
        spd=gen6_stat(bases["spd"], level, ivs["spd"], evs["spd"], hp=False),
        spe=gen6_stat(bases["spe"], level, ivs["spe"], evs["spe"], hp=False),
    )


def finalize_attack(
    evs: dict[str, int], ivs: dict[str, int], moves: tuple[str, ...]
) -> tuple[dict[str, int], dict[str, int]]:
    """Zero Attack when the concrete moves are not physical.

    Gen 6 random battles do this unless the set has a real physical attack.
    Foul Play and Rapid Spin do not count.
    """
    if not moves or _has_physical(moves):
        return evs, ivs
    updated_ev = dict(evs)
    updated_iv = dict(ivs)
    updated_ev["atk"] = 0
    updated_iv["atk"] = 0
    return updated_ev, hidden_power_ivs(moves, updated_iv)


def _has_physical(moves: tuple[str, ...]) -> bool:
    from poke_env.battle import Move, MoveCategory

    for move in moves:
        ident = normalize_name(move)
        if ident in {"foulplay", "rapidspin"}:
            continue
        try:
            category = Move(ident, gen=6).category
        except (ValueError, KeyError):
            continue
        if category is MoveCategory.PHYSICAL:
            return True
    return False


def role_spreads(
    snapshot: RandbatsSnapshot,
    species: str,
    role: str | None,
    moves: tuple[str, ...],
) -> tuple[int, dict[str, int], dict[str, int]]:
    """Level, EVs, and IVs. The role overlay replaces the species overlay."""
    evs = blank(85)
    ivs = blank(31)
    level = 80
    role_moves = moves
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != normalize_name(species):
            continue
        level = species_set.level or level
        evs = apply_numbers(evs, species_set.evs)
        ivs = apply_numbers(ivs, species_set.ivs)
        chosen = None
        for role_set in species_set.roles:
            if role is not None and role_set.role == role:
                chosen = role_set
                break
        if chosen is None and species_set.roles:
            chosen = max(species_set.roles, key=lambda item: len(item.moves))
        if chosen is not None:
            evs = apply_numbers(evs, chosen.evs)
            ivs = apply_numbers(ivs, chosen.ivs)
            if not role_moves:
                role_moves = chosen.moves
        break
    return level, evs, hidden_power_ivs(role_moves, ivs)
