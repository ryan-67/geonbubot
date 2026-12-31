"""Complete a partially revealed Gen 6 team from the pinned generator sample.

Draw a base species by its total count, then a compatible forme and complete
set by their joint count. The order in which the generator filled the team is
unknown. Treat public members as fixed and apply the generator's composition
limits to additions, including the roles already filled in this world.
"""

from __future__ import annotations

import math
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import accumulate

from poke_env.data import GenData

from geonbubot.data.sets import FullSet, RandbatsSnapshot, normalize_name


@dataclass(frozen=True)
class Member:
    """Generator forme, even when the physical Pokémon has yet to Mega Evolve."""

    key: str
    level: int
    ability: str
    moves: frozenset[str]


@dataclass(frozen=True)
class Draw:
    key: str
    completion: FullSet

    def member(self) -> Member:
        s = self.completion
        return Member(self.key, s.level, s.ability, frozenset(s.moves))


@dataclass(frozen=True)
class _Traits:
    base: str
    mega: bool
    types: tuple[str, ...]
    weak: frozenset[str]
    double: frozenset[str]
    freeze_dry: bool
    neutral_fire: bool


@lru_cache(maxsize=1024)
def traits(key: str) -> _Traits:
    data = GenData.from_gen(6)
    entry = data.pokedex.get(key)
    if not entry:
        raise ValueError(f"Unrecognized Gen 6 species {key}")
    types = tuple(t.upper() for t in entry["types"])
    # Showdown's generator counts type-chart weaknesses separately from
    # immunities and in-battle ability effects.
    factors = {
        attack: math.prod(data.type_chart[t][attack] or 1 for t in types)
        for attack in data.type_chart
    }
    return _Traits(
        normalize_name(entry.get("baseSpecies") or key),
        entry.get("forme") in {"Mega", "Mega-X", "Mega-Y"},
        types,
        frozenset(k for k, v in factors.items() if v > 1),
        frozenset(k for k, v in factors.items() if v > 2),
        factors["ICE"] > 1 or ("WATER" in types and factors["ICE"] > 0.25),
        factors["FIRE"] == 1,
    )


# Compatibility groups for Gen 6 singles, including setters whose particular
# four-move draw does not happen to carry the support move.
_WEB = {"ariados", "galvantula", "kricketune", "leavanny", "masquerain", "shuckle", "smeargle"}
_SCREENS = {"carbink", "meowstic"}
_EXCLUSIONS = (
    ({"chansey"}, {"blissey"}),
    ({"illumise"}, {"volbeat"}),
    (_WEB, _WEB),
    (_SCREENS, _SCREENS),
    ({"heliolisk", "jynx", "parasect", "toxicroak"}, {"charizardmegay", "groudon", "ninetales"}),
    (
        {"shedinja"},
        {"abomasnow", "abomasnowmega", "aurorus", "hippowdon", "tyranitar", "tyranitarmega"},
    ),
)


def _weaknesses(mon: Member) -> frozenset[str]:
    profile = traits(mon.key)
    if mon.ability == "dryskin" and profile.neutral_fire:
        return profile.weak | {"FIRE"}
    return profile.weak


def _roles(moves: frozenset[str]) -> set[str]:
    roles = {"spikes", "stealthrock", "stickyweb", "toxicspikes"} & moves
    if moves & {"defog", "rapidspin"}:
        roles.add("removal")
    if moves & {"aromatherapy", "healbell"}:
        roles.add("cleric")
    if {"reflect", "lightscreen"} <= moves:
        roles.add("screens")
    return roles


class Team:
    """Fixed choices in one world. Fainted Pokémon still count."""

    def __init__(self, known: list[Member]) -> None:
        self.bases: set[str] = set()
        self.blocked: set[str] = set()
        self.mega = False
        self.types: Counter[str] = Counter()
        self.weak: Counter[str] = Counter()
        self.double: set[str] = set()
        self.roles: Counter[str] = Counter()
        self.max_level = False
        self.freeze_dry = 0
        for member in known:
            self.add(member)

    def add(self, mon: Member) -> None:
        p = traits(mon.key)
        self.bases.add(p.base)
        self.mega |= p.mega
        self.types.update(p.types)
        self.weak.update(_weaknesses(mon))
        self.double.update(p.double)
        self.freeze_dry += p.freeze_dry
        self.max_level |= mon.level == 100
        self.roles.update(_roles(mon.moves))
        for first, second in _EXCLUSIONS:
            if mon.key in first:
                self.blocked.update(second)
            if mon.key in second:
                self.blocked.update(first)

    def accepts(self, mon: Member) -> bool:
        p = traits(mon.key)
        return not (
            p.base in self.bases
            or mon.key in self.blocked
            or (self.mega and p.mega)
            or (self.max_level and mon.level == 100)
            or any(self.types[t] >= 2 for t in p.types)
            or any(self.weak[t] >= 3 for t in _weaknesses(mon))
            or self.double & p.double
            or (p.freeze_dry and self.freeze_dry >= 4)
            or any(self.roles[r] >= (2 if r == "spikes" else 1) for r in _roles(mon.moves))
        )


@dataclass(frozen=True)
class _Family:
    regular: tuple[Draw, ...]
    mega: tuple[Draw, ...]
    count: int


@dataclass(frozen=True)
class _Pool:
    families: tuple[_Family, ...]
    cumulative: tuple[int, ...]
    mega_bases: frozenset[str]


@lru_cache(maxsize=2)
def _pool(snapshot: RandbatsSnapshot) -> _Pool:
    families: dict[str, list[Draw]] = defaultdict(list)
    for key, sets in snapshot.full.items():
        families[traits(key).base].extend(Draw(key, option) for option in sets)
    groups = tuple(
        _Family(
            tuple(x for x in options if not traits(x.key).mega),
            tuple(x for x in options if traits(x.key).mega),
            sum(x.completion.count for x in options),
        )
        for options in families.values()
    )
    return _Pool(
        groups,
        tuple(accumulate(f.count for f in groups)),
        frozenset(traits(f.mega[0].key).base for f in groups if f.mega),
    )


def _draw(team: Team, pool: _Pool, rng: random.Random, require_mega: bool) -> Draw | None:
    # Showdown prefers the Mega over the ordinary forme while the slot is open.
    # Rejection sampling keeps the count prior on compatible completions.
    for _ in range(96):
        group = rng.choices(pool.families, cum_weights=pool.cumulative, k=1)[0]
        if require_mega and not group.mega:
            continue
        options = group.mega if group.mega and not team.mega else group.regular
        if not options:
            continue
        draw = rng.choices(options, weights=[x.completion.count for x in options], k=1)[0]
        if team.accepts(draw.member()):
            return draw
    # Rare constraints (e.g. a final Mega) can leave little prior mass.
    # Enumerate feasible choices instead of relaxing type or species limits.
    valid: list[Draw] = []
    weights = []
    for group in pool.families:
        if require_mega and not group.mega:
            continue
        options = group.mega if group.mega and not team.mega else group.regular
        total = sum(x.completion.count for x in options)
        for draw in options:
            if team.accepts(draw.member()):
                valid.append(draw)
                weights.append(group.count * draw.completion.count / total)
    return rng.choices(valid, weights=weights, k=1)[0] if valid else None


def complete_team(
    snapshot: RandbatsSnapshot, known: list[Member], need: int, rng: random.Random
) -> list[Draw]:
    """Draw the unseen slots only. Never sample another copy of a revealed base."""
    if need <= 0 or not snapshot.full:
        return []
    pool = _pool(snapshot)
    team = Team(known)
    # A base-form set for a Mega-capable species implies another Mega was
    # already selected by the generator, even if that slot is still unseen.
    needs_mega = bool(team.bases & pool.mega_bases)
    result: list[Draw] = []
    for left in range(need, 0, -1):
        required = needs_mega and not team.mega and left == 1
        draw = _draw(team, pool, rng, required)
        if draw is None and required:
            # A conflicting public observation takes priority over this inference.
            draw = _draw(team, pool, rng, False)
        if draw is None:
            raise ValueError("No complete set satisfies this team")
        result.append(draw)
        team.add(draw.member())
    # Illusion needs a teammate to copy. When the order within the unseen
    # part is free, leave a different Pokémon at the back.
    if len(result) > 1 and result[-1].completion.ability == "illusion":
        index = rng.randrange(len(result) - 1)
        result[index], result[-1] = result[-1], result[index]
    return result
