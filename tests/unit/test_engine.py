"""Fidelity checks for the optional gen6 poke-engine build."""

from __future__ import annotations

import pytest

from geonbubot.engine.bridge import engine_available, scripted_damage
from geonbubot.models.features import blank_state, move_option
from geonbubot.search.duct import search

pytestmark = pytest.mark.skipif(not engine_available(), reason="gen6 poke-engine is not installed")


def test_super_effective_and_resisted_moves_both_damage() -> None:
    ember = scripted_damage("ember", "charmander", "fire", "bulbasaur", "grass")
    watergun = scripted_damage("watergun", "squirtle", "water", "charmander", "fire")
    assert ember is not None and ember > 0.5
    assert watergun is not None and watergun > 0.5


def test_default_search_is_deeper_than_one_ply() -> None:
    state = blank_state()
    flamethrower = move_option("flamethrower", ("WATER", "FLYING"))
    earthquake = move_option("earthquake", ("WATER", "FLYING"))
    threats = (
        move_option("waterfall", ("ELECTRIC",)),
        move_option("icefang", ("ELECTRIC",)),
    )
    choice = search(
        state,
        [flamethrower, earthquake],
        opponent_moves=threats,
        our_types=("ELECTRIC",),
        search_ms=800,
    )
    assert choice.depth >= 2
    assert choice.source.startswith("engine-depth-")
    assert choice.index == 0


def test_life_orb_damage_is_higher_than_no_item() -> None:
    import poke_engine

    from geonbubot.belief.damage import _fraction, consistent_items

    bare = _fraction(
        poke_engine,
        move="flamethrower",
        attacker="charizard",
        defender="blastoise",
        attacker_types=("fire", "flying"),
        defender_types=("water", "typeless"),
        item="none",
    )
    orb = _fraction(
        poke_engine,
        move="flamethrower",
        attacker="charizard",
        defender="blastoise",
        attacker_types=("fire", "flying"),
        defender_types=("water", "typeless"),
        item="lifeorb",
    )
    assert bare is not None and orb is not None
    assert orb > bare
    kept = consistent_items(
        move="flamethrower",
        attacker="charizard",
        defender="blastoise",
        attacker_types=("fire", "flying"),
        defender_types=("water", "typeless"),
        observed_fraction=orb,
        items=("lifeorb", "none"),
        tolerance=0.08,
    )
    assert kept == ("lifeorb",)


def test_status_move_does_not_damage() -> None:
    growth = scripted_damage("growth", "bulbasaur", "grass", "squirtle", "water")
    assert growth == 0.0
