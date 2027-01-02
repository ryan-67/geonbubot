"""State-based opponent priors and carried belief particles."""

from __future__ import annotations

from types import SimpleNamespace

import poke_engine
import pytest

from geonbubot.belief.actions import opponent_action_prior
from geonbubot.belief.particles import drop_inconsistent, particle_consistent
from geonbubot.data.sets import FullSet
from geonbubot.engine.native import _PARTICLES, carried_particles


def _mon(
    name: str,
    *,
    hp: int = 200,
    item: str = "none",
    moves: tuple[str, ...] = ("tackle", "recover", "swordsdance"),
) -> object:
    return poke_engine.Pokemon(
        id=name,
        level=80,
        types=("normal", "typeless"),
        hp=hp,
        maxhp=200,
        ability="none",
        item=item,
        nature="serious",
        attack=100,
        defense=100,
        special_attack=100,
        special_defense=100,
        speed=100,
        status="NONE",
        moves=[poke_engine.Move(id=move, pp=16) for move in moves],
    )


def _state(
    *,
    hp: int = 200,
    item: str = "none",
    force_switch: bool = False,
    bench: bool = True,
) -> object:
    ours = poke_engine.Side(pokemon=[_mon("snorlax", moves=("bodyslam", "earthquake"))])
    party = [_mon("kangaskhan", hp=hp, item=item)]
    if bench:
        party.append(_mon("chansey", moves=("softboiled",)))
    theirs = poke_engine.Side(pokemon=party, force_switch=force_switch)
    return poke_engine.State(side_one=ours, side_two=theirs)


def test_prior_is_a_distribution_and_deterministic() -> None:
    state = _state()
    first = opponent_action_prior(state, seed="battle:3")
    second = opponent_action_prior(state, seed="battle:3")
    assert first == second
    assert first
    assert sum(first.values()) == pytest.approx(1.0)
    assert all(weight > 0 for weight in first.values())
    assert opponent_action_prior(state, seed="other") == first


def test_forced_switch_and_faint_only_offer_switches() -> None:
    forced = opponent_action_prior(_state(force_switch=True))
    assert forced
    assert all(key[0] not in {"tackle", "recover", "swordsdance"} for key in forced)
    assert ("chansey", False) in forced
    fainted = opponent_action_prior(_state(hp=0))
    assert ("chansey", False) in fainted
    assert ("tackle", False) not in fainted


def test_mega_stone_adds_mega_actions() -> None:
    plain = opponent_action_prior(_state())
    mega = opponent_action_prior(_state(item="kangaskhanite"))
    assert ("tackle", True) not in plain
    assert ("tackle", True) in mega
    assert sum(mega.values()) == pytest.approx(1.0)


def test_illusion_species_still_yields_a_prior() -> None:
    ours = poke_engine.Side(pokemon=[_mon("snorlax", moves=("bodyslam",))])
    theirs = poke_engine.Side(
        pokemon=[
            _mon("zoroark", moves=("darkpulse", "uturn")),
            _mon("tropius", moves=("leechseed",)),
        ]
    )
    prior = opponent_action_prior(poke_engine.State(side_one=ours, side_two=theirs))
    assert ("darkpulse", False) in prior
    assert sum(prior.values()) == pytest.approx(1.0)


def _set(*moves: str, item: str = "leftovers") -> FullSet:
    return FullSet(80, item, "none", moves, "Bulky Attacker", 1, "kangaskhan")


def test_particle_drops_a_world_that_contradicts_a_revealed_move() -> None:
    mon = SimpleNamespace(
        species="kangaskhan",
        item="leftovers",
        fainted=False,
        moves={"bodyslam": SimpleNamespace(id="bodyslam")},
    )
    battle = SimpleNamespace(opponent_active_pokemon=mon, opponent_team={"a": mon})
    matching = {"kangaskhan": _set("bodyslam", "earthquake")}
    other = {"kangaskhan": _set("return", "earthquake")}
    assert particle_consistent(matching, battle)
    assert not particle_consistent(other, battle)
    kept = drop_inconsistent([(0.5, matching), (0.5, other)], battle)
    assert len(kept) == 1
    assert kept[0][1] == matching
    assert kept[0][0] == pytest.approx(1.0)


def test_carried_particles_drop_a_contradicted_sample() -> None:
    mon = SimpleNamespace(
        species="kangaskhan",
        item="unknown_item",
        fainted=False,
        moves={"bodyslam": SimpleNamespace(id="bodyslam")},
    )
    battle = SimpleNamespace(
        battle_tag="carry",
        opponent_active_pokemon=mon,
        opponent_team={"a": mon},
    )
    _PARTICLES["carry"] = [
        (0.5, {id(mon): _set("bodyslam", "earthquake")}),
        (0.5, {id(mon): _set("return", "earthquake")}),
    ]
    kept = carried_particles(battle)
    assert len(kept) == 1
    assert kept[0][1][id(mon)].moves == ("bodyslam", "earthquake")
    _PARTICLES.pop("carry", None)
