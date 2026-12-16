"""Exact posterior over an opponent's random-battle role.

Each species has a handful of roles. Revealed moves, ability, item, and an
item implied by a damage or residual effect zero out roles that cannot
produce that evidence. The surviving roles keep their occurrence weights,
renormalized so the posterior sums to 1.

If the evidence matches nothing, the result is the prior again and
``consistent`` is false. Search can still sample a world instead of crashing.
"""

from __future__ import annotations

from dataclasses import dataclass

from geonbubot.data.sets import RandbatsSnapshot, RoleStats, SpeciesStats


@dataclass(frozen=True)
class Evidence:
    """Public observations for one opposing Pokémon.

    Names may be Showdown ids (``lifeorb``) or display names (``Life Orb``).
    ``implied_item`` is a damage or residual hint, such as Life Orb recoil
    or Leftovers recovery. It is treated as a hard item constraint.
    """

    moves: frozenset[str] = frozenset()
    ability: str | None = None
    item: str | None = None
    implied_item: str | None = None


@dataclass(frozen=True)
class RolePosterior:
    """One role after conditioning."""

    role: str
    prior: float
    likelihood: float
    posterior: float


@dataclass(frozen=True)
class SpeciesPosterior:
    """Posterior over roles for one species. ``roles`` is never empty."""

    species: str
    roles: tuple[RolePosterior, ...]
    consistent: bool

    @property
    def total(self) -> float:
        return sum(role.posterior for role in self.roles)


def update_posterior(
    species: str,
    evidence: Evidence,
    snapshot: RandbatsSnapshot,
) -> SpeciesPosterior:
    """Condition the pinned role prior on ``evidence``."""
    stats = _species_stats(snapshot).get(normalize_name(species))
    if stats is None:
        return SpeciesPosterior(
            species=species,
            roles=(RolePosterior(role="unknown", prior=1.0, likelihood=0.0, posterior=1.0),),
            consistent=False,
        )
    weighted = _with_likelihood(stats, evidence)
    consistent = any(item.likelihood > 0 and item.prior > 0 for item in weighted)
    if not consistent:
        weighted = tuple(
            RolePosterior(role=item.role, prior=item.prior, likelihood=1.0, posterior=0.0)
            for item in weighted
        )
    return SpeciesPosterior(
        species=stats.species,
        roles=_normalize(weighted),
        consistent=consistent,
    )


def normalize_name(name: str) -> str:
    """Compare Showdown ids and display names on the same key."""
    return "".join(char for char in name.casefold() if char.isalnum())


def _species_stats(snapshot: RandbatsSnapshot) -> dict[str, SpeciesStats]:
    return {normalize_name(species.species): species for species in snapshot.stats}


def _with_likelihood(
    stats: SpeciesStats,
    evidence: Evidence,
) -> tuple[RolePosterior, ...]:
    rows: list[RolePosterior] = []
    for role in stats.roles:
        likely = 1.0 if _compatible(role, evidence) else 0.0
        rows.append(
            RolePosterior(
                role=role.role,
                prior=role.weight,
                likelihood=likely,
                posterior=0.0,
            )
        )
    return tuple(rows)


def _compatible(role: RoleStats, evidence: Evidence) -> bool:
    moves = {normalize_name(option.name) for option in role.moves}
    if any(normalize_name(move) not in moves for move in evidence.moves):
        return False
    if evidence.ability is not None:
        abilities = {normalize_name(option.name) for option in role.abilities}
        if normalize_name(evidence.ability) not in abilities:
            return False
    items = {normalize_name(option.name) for option in role.items}
    return _items_allow(items, evidence.item) and _items_allow(items, evidence.implied_item)


def _items_allow(items: set[str], name: str | None) -> bool:
    return name is None or normalize_name(name) in items


def _normalize(rows: tuple[RolePosterior, ...]) -> tuple[RolePosterior, ...]:
    mass = sum(row.prior * row.likelihood for row in rows)
    if mass <= 0:
        mass = sum(row.prior for row in rows)
        if mass <= 0:
            share = 1.0 / len(rows)
            return tuple(
                RolePosterior(
                    role=row.role,
                    prior=row.prior,
                    likelihood=row.likelihood,
                    posterior=share,
                )
                for row in rows
            )
        return tuple(
            RolePosterior(
                role=row.role,
                prior=row.prior,
                likelihood=row.likelihood,
                posterior=row.prior / mass,
            )
            for row in rows
        )
    return tuple(
        RolePosterior(
            role=row.role,
            prior=row.prior,
            likelihood=row.likelihood,
            posterior=(row.prior * row.likelihood) / mass,
        )
        for row in rows
    )
