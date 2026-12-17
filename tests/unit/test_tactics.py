"""Damage checks used by the live chooser."""

from __future__ import annotations

from types import SimpleNamespace

from geonbubot.engine.tactics import effective_speed, guaranteed_ko, matchup


def test_guaranteed_ko_needs_every_roll() -> None:
    assert guaranteed_ko([100, 110, 120], 100)
    assert guaranteed_ko([90, 110], 100) is False
    assert guaranteed_ko([], 50) is False


def test_scarf_and_paralysis_change_speed() -> None:
    scarfed = SimpleNamespace(
        stats={"spe": 140},
        boosts={"spe": 0},
        item=SimpleNamespace(name="Choice Scarf"),
        status=None,
    )
    paralyzed = SimpleNamespace(
        stats={"spe": 200}, boosts={"spe": 0}, item=None, status=SimpleNamespace(name="par")
    )
    assert effective_speed(scarfed) == 210
    assert effective_speed(paralyzed) == 50
    assert effective_speed(scarfed) > effective_speed(
        SimpleNamespace(stats={"spe": 140}, boosts={"spe": 0}, item=None, status=None)
    )


def test_matchup_prefers_the_resistance() -> None:
    flying = SimpleNamespace(
        types=("flying",),
        stats={"spe": 100},
        boosts={"spe": 0},
        item=None,
        status=None,
        current_hp_fraction=1.0,
    )
    ground = SimpleNamespace(
        types=("ground",),
        stats={"spe": 100},
        boosts={"spe": 0},
        item=None,
        status=None,
        current_hp_fraction=1.0,
    )
    assert matchup(flying, ground) > matchup(ground, ground)
