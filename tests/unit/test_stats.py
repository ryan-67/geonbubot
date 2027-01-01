"""Gen 6 stat formula and the pinned-set overlay."""

from __future__ import annotations

from geonbubot.data.sets import load_sets
from geonbubot.engine.stats import compute_stats, gen6_stat, role_spreads


def test_level_100_base_100_matches_the_known_value() -> None:
    # 31 IVs, 0 EVs, base 100, level 100. HP is 341. A neutral other stat is 236.
    assert gen6_stat(100, 100, 31, 0, hp=True) == 341
    assert gen6_stat(100, 100, 31, 0, hp=False) == 236
    assert gen6_stat(1, 95, 31, 85, hp=True) == 1
    assert gen6_stat(1, 95, 31, 85, hp=False) > 1


def test_omitted_evs_stay_at_85_and_explicit_zero_attack_stays() -> None:
    snapshot = load_sets()
    level, evs, ivs = role_spreads(snapshot, "Alakazam", "Fast Attacker", ())
    assert level == 81
    assert evs["atk"] == 0
    assert ivs["atk"] == 0
    assert evs["spe"] == 85
    assert ivs["spe"] == 31


def test_hidden_power_ice_with_zero_attack_lowers_defense() -> None:
    snapshot = load_sets()
    _level, _evs, ivs = role_spreads(snapshot, "Ampharos", "Bulky Attacker", ("Hidden Power Ice",))
    assert ivs["atk"] == 0
    assert ivs["def"] == 30


def test_special_only_moves_zero_attack() -> None:
    from geonbubot.engine.stats import blank, finalize_attack

    evs, ivs = finalize_attack(blank(85), blank(31), ("psychic", "recover", "toxic"))
    assert evs["atk"] == 0
    assert ivs["atk"] == 0
    kept, _iv = finalize_attack(blank(85), blank(31), ("earthquake", "roost"))
    assert kept["atk"] == 85


def test_compute_stats_uses_every_input() -> None:
    stats = compute_stats(
        {"hp": 100, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
        level=100,
        evs={"hp": 0, "atk": 0, "def": 0, "spa": 0, "spd": 0, "spe": 0},
        ivs={"hp": 31, "atk": 31, "def": 31, "spa": 31, "spd": 31, "spe": 31},
    )
    assert stats.hp == 341
    assert stats.spe == 236
