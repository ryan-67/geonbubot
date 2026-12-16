"""Sample concrete opponent teams from the belief posterior.

Each Pokémon is drawn independently. A world is consistent when every draw
lands on a role the posterior still allows.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from geonbubot.belief.posterior import SpeciesPosterior


@dataclass(frozen=True)
class World:
    """Role assignment for each opposing species in the battle."""

    roles: tuple[tuple[str, str], ...]

    def role_for(self, species: str) -> str | None:
        for name, role in self.roles:
            if name == species:
                return role
        return None


def sample_worlds(
    posteriors: Sequence[SpeciesPosterior],
    *,
    n: int,
    rng: random.Random | None = None,
) -> tuple[World, ...]:
    """Draw ``n`` worlds. Every sampled role has positive posterior mass."""
    if n < 1:
        raise ValueError("n must be at least 1.")
    chooser = rng if rng is not None else random.Random()
    return tuple(_one_world(posteriors, chooser) for _ in range(n))


def _one_world(posteriors: Sequence[SpeciesPosterior], rng: random.Random) -> World:
    assignment: list[tuple[str, str]] = []
    for posterior in posteriors:
        assignment.append((posterior.species, _sample_role(posterior, rng)))
    return World(roles=tuple(assignment))


def _sample_role(posterior: SpeciesPosterior, rng: random.Random) -> str:
    support = [role for role in posterior.roles if role.posterior > 0]
    if not support:
        return posterior.roles[0].role
    weights = [role.posterior for role in support]
    chosen = rng.choices(support, weights=weights, k=1)[0]
    return chosen.role
