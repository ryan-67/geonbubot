"""Fidelity checks for the optional gen6 poke-engine build."""

from __future__ import annotations

import pytest

from geonbubot.engine.bridge import engine_available, scripted_damage

pytestmark = pytest.mark.skipif(not engine_available(), reason="gen6 poke-engine is not installed")


def test_super_effective_and_resisted_moves_both_damage() -> None:
    ember = scripted_damage("ember", "charmander", "fire", "bulbasaur", "grass")
    watergun = scripted_damage("watergun", "squirtle", "water", "charmander", "fire")
    assert ember is not None and ember > 0.5
    assert watergun is not None and watergun > 0.5


def test_status_move_does_not_damage() -> None:
    growth = scripted_damage("growth", "bulbasaur", "grass", "squirtle", "water")
    assert growth == 0.0
