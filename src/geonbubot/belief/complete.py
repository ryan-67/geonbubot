"""Condition the team generator's complete sets on public information."""

from __future__ import annotations

import math
import random
from bisect import bisect_right
from itertools import accumulate
from typing import TypeVar

from geonbubot.belief.posterior import Evidence, normalize_name
from geonbubot.belief.teams import traits
from geonbubot.data.sets import FullSet, RandbatsSnapshot

_T = TypeVar("_T")


def sample_sets(
    options: tuple[FullSet, ...],
    evidence: Evidence,
    *,
    level: int,
    worlds: int,
    seed: str,
) -> list[FullSet]:
    """Systematic resampling gives each world the same posterior mass.

    A random offset places one point in each equal-width interval of the
    cumulative distribution. A species-specific shuffle avoids coupling the
    first set of every team member to the same unrevealed bench.
    """
    possible = compatible(options, evidence, level)
    return _resample(possible, [s.count for s in possible], worlds, seed)


def compatible(options: tuple[FullSet, ...], evidence: Evidence, level: int) -> list[FullSet]:
    moves = {normalize_name(move).removesuffix("60") for move in evidence.moves}
    hidden = "hiddenpower" in moves
    moves.discard("hiddenpower")
    item = normalize_name(evidence.item or "")
    ability = normalize_name(evidence.ability or "")
    possible = [
        s
        for s in options
        if (not level or level == s.level)
        and (not item or item == s.item)
        and (not ability or ability == s.ability)
        and moves.issubset(s.moves)
        and (not hidden or any(m.startswith("hiddenpower") for m in s.moves))
    ]
    if not possible:
        return []
    if not item and evidence.implied_item:
        hint = normalize_name(evidence.implied_item)
        possible = [s for s in possible if s.item == hint] or possible
    return possible


def _resample(possible: list[_T], counts: list[int], worlds: int, seed: str) -> list[_T]:
    if not possible or worlds <= 0:
        return []
    cumulative = list(accumulate(counts))
    rng = random.Random(seed)
    mass = cumulative[-1]
    offset = rng.randrange(mass)
    draws = [
        possible[bisect_right(cumulative, (i * mass + offset) // worlds)] for i in range(worlds)
    ]
    rng.shuffle(draws)
    return draws


def matching_forms(
    snapshot: RandbatsSnapshot, base: str, level: int, evidence: Evidence
) -> list[FullSet]:
    """Condition all base and Mega variants together, before choosing a stone."""
    keys = (base, base + "mega", base + "megax", base + "megay")
    return compatible(tuple(s for k in keys for s in snapshot.full.get(k, ())), evidence, level)


def allocate_mega(
    uncertain: dict[int, list[FullSet]], *, reserved: bool, worlds: int, seed: str
) -> dict[int, list[FullSet]]:
    """Draw at most one stone among holders that can also have a regular set.

    Condition the joint distribution on the species clause for Megas. For
    each possible owner (including none), its mass is the product of the
    compatible counts for all members. Then sample sets within that choice.
    """
    by_form = {
        key: (
            [s for s in sets if not traits(s.species).mega],
            [s for s in sets if traits(s.species).mega],
        )
        for key, sets in uncertain.items()
    }
    owners: list[int | None] = [None]
    if not reserved:
        owners.extend(by_form)
    weights = [
        math.prod(sum(s.count for s in forms[int(owner == k)]) for k, forms in by_form.items())
        for owner in owners
    ]
    selected = _resample(owners, weights, worlds, seed + ":owner")
    result = {}
    for key, forms in by_form.items():
        counts = selected.count(key)
        normal, mega = [
            iter(_resample(options, [s.count for s in options], n, seed + ":" + options[0].species))
            for options, n in zip(forms, [worlds - counts, counts], strict=True)
        ]
        result[key] = [next(mega if owner == key else normal) for owner in selected]
    return result
