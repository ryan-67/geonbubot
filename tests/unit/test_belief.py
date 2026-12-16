"""Exact role posteriors and world samples. No network."""

from __future__ import annotations

import random

from geonbubot.belief.posterior import Evidence, update_posterior
from geonbubot.data.sets import (
    RandbatsSnapshot,
    RoleStats,
    SpeciesStats,
    StatSpread,
    WeightedOption,
    load_sets,
)
from geonbubot.search.worlds import sample_worlds


def _options(names: tuple[str, ...]) -> tuple[WeightedOption, ...]:
    return tuple(WeightedOption(name=name, weight=1.0) for name in names)


def _role(
    name: str,
    weight: float,
    moves: tuple[str, ...],
    *,
    abilities: tuple[str, ...] = ("Intimidate",),
    items: tuple[str, ...] = (),
) -> RoleStats:
    return RoleStats(
        role=name,
        weight=weight,
        abilities=_options(abilities),
        items=_options(items),
        moves=_options(moves),
        evs=StatSpread(),
        ivs=StatSpread(),
    )


def _snapshot() -> RandbatsSnapshot:
    species = SpeciesStats(
        species="Absol",
        level=83,
        abilities=_options(("Justified",)),
        items=_options(("Choice Band", "Life Orb")),
        roles=(
            _role(
                "Wallbreaker",
                0.6,
                ("Knock Off", "Sucker Punch", "Superpower"),
                items=("Choice Band",),
            ),
            _role(
                "Setup Sweeper",
                0.4,
                ("Knock Off", "Swords Dance", "Sucker Punch"),
                abilities=("Justified",),
                items=("Life Orb",),
            ),
        ),
        evs=StatSpread(),
        ivs=StatSpread(),
    )
    manifest = load_sets().manifest
    return RandbatsSnapshot(manifest=manifest, sets=(), stats=(species,))


def test_prior_sums_to_one_and_keeps_both_roles() -> None:
    posterior = update_posterior("Absol", Evidence(), _snapshot())
    assert posterior.consistent
    assert abs(posterior.total - 1.0) < 1e-9
    weights = {role.role: role.posterior for role in posterior.roles}
    assert weights["Wallbreaker"] == 0.6
    assert weights["Setup Sweeper"] == 0.4


def test_revealed_move_eliminates_incompatible_roles() -> None:
    posterior = update_posterior(
        "Absol",
        Evidence(moves=frozenset({"Swords Dance"})),
        _snapshot(),
    )
    assert posterior.consistent
    assert abs(posterior.total - 1.0) < 1e-9
    alive = [role for role in posterior.roles if role.posterior > 0]
    assert [role.role for role in alive] == ["Setup Sweeper"]


def test_item_id_and_display_name_match() -> None:
    posterior = update_posterior("Absol", Evidence(item="choiceband"), _snapshot())
    alive = [role.role for role in posterior.roles if role.posterior > 0]
    assert alive == ["Wallbreaker"]


def test_implied_item_from_damage_filters_the_role() -> None:
    posterior = update_posterior(
        "Absol",
        Evidence(implied_item="Life Orb"),
        _snapshot(),
    )
    alive = [role.role for role in posterior.roles if role.posterior > 0]
    assert alive == ["Setup Sweeper"]


def test_contradictory_evidence_falls_back_to_the_prior() -> None:
    posterior = update_posterior(
        "Absol",
        Evidence(ability="Pressure"),
        _snapshot(),
    )
    assert posterior.consistent is False
    assert abs(posterior.total - 1.0) < 1e-9
    weights = {role.role: role.posterior for role in posterior.roles}
    assert weights["Wallbreaker"] == 0.6


def test_unknown_species_is_a_single_fallback_role() -> None:
    posterior = update_posterior("Missingno", Evidence(), _snapshot())
    assert posterior.consistent is False
    assert posterior.roles[0].role == "unknown"
    assert posterior.total == 1.0


def test_worlds_only_use_roles_with_posterior_mass() -> None:
    posterior = update_posterior(
        "Absol",
        Evidence(moves=frozenset({"swordsdance"})),
        _snapshot(),
    )
    worlds = sample_worlds((posterior,), n=8, rng=random.Random(0))
    assert len(worlds) == 8
    assert {world.role_for("Absol") for world in worlds} == {"Setup Sweeper"}


def test_pinned_snapshot_posterior_sums_to_one() -> None:
    snapshot = load_sets()
    posterior = update_posterior("Abomasnow", Evidence(moves=frozenset({"Earthquake"})), snapshot)
    assert posterior.consistent
    assert abs(posterior.total - 1.0) < 1e-6
    assert any(role.posterior > 0 for role in posterior.roles)
