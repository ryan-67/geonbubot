"""Condition the team generator's complete sets on public information."""

from __future__ import annotations

import random
from bisect import bisect_right
from itertools import accumulate

from geonbubot.belief.posterior import Evidence, normalize_name
from geonbubot.data.sets import FullSet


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
    if not possible or worlds <= 0:
        return []
    if not item and evidence.implied_item:
        hint = normalize_name(evidence.implied_item)
        possible = [s for s in possible if s.item == hint] or possible
    cumulative = list(accumulate(s.count for s in possible))
    rng = random.Random(seed)
    mass = cumulative[-1]
    offset = rng.randrange(mass)
    draws = [
        possible[bisect_right(cumulative, (i * mass + offset) // worlds)] for i in range(worlds)
    ]
    rng.shuffle(draws)
    return draws
