"""Native MCTS parsing and one scripted fainted-active search."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from geonbubot.data.sets import load_sets
from geonbubot.engine.bridge import engine_available
from geonbubot.engine.native import _state, best_average, mcts_pick, split_choice

pytestmark = pytest.mark.skipif(not engine_available(), reason="gen6 poke-engine is not installed")


def test_species_and_move_ids_are_accepted() -> None:
    import poke_engine

    cases = (
        ("rotomwash", "hydropump"),
        ("hooh", "sacredfire"),
        ("nidoranm", "poisonjab"),
        ("pikachu", "hiddenpowerice60"),
        ("scizor", "uturn"),
    )
    for species, move in cases:
        mon = poke_engine.Pokemon(
            id=species,
            level=80,
            types=("normal", "typeless"),
            base_types=("normal", "typeless"),
            hp=100,
            maxhp=100,
            ability="none",
            item="none",
            nature="serious",
            speed=100,
            moves=[poke_engine.Move(id=move, pp=16)],
        )
        other = poke_engine.Pokemon(
            id="geodude",
            level=80,
            types=("rock", "ground"),
            base_types=("rock", "ground"),
            hp=100,
            maxhp=100,
            ability="none",
            item="none",
            nature="serious",
            speed=50,
            moves=[poke_engine.Move(id="tackle", pp=16)],
        )
        state = poke_engine.State(
            side_one=poke_engine.Side(pokemon=[mon]),
            side_two=poke_engine.Side(pokemon=[other]),
        )
        groups = poke_engine.generate_instructions(state, move, "tackle")
        assert groups


def test_split_choice_marks_mega() -> None:
    assert split_choice("Flamethrower-mega") == ("flamethrower", True)
    assert split_choice("earthquake") == ("earthquake", False)
    assert split_choice("switch blissey") == ("blissey", False)


def test_best_average_prefers_the_mean_not_the_raw_total() -> None:
    low_visits = SimpleNamespace(move_choice="a", total_score=100.0, visits=10)
    high_mean = SimpleNamespace(move_choice="b", total_score=50.0, visits=4)
    assert best_average([low_visits, high_mean]) is high_mean


def test_one_revealed_opponent_is_a_full_team() -> None:
    import poke_engine

    battle = _battle()
    battle.opponent_active_pokemon.item = "unknown_item"
    state = _state(poke_engine, battle, load_sets(), "", None)
    alive = [mon for mon in state.side_two.pokemon if mon.hp > 0]
    assert len(alive) == 6
    ids = [mon.id for mon in alive]
    assert "golem" in ids
    assert len(set(ids)) == 6
    golem = next(mon for mon in alive if mon.id == "golem")
    assert golem.item not in ("", "none", "unknownitem")

    battle.opponent_active_pokemon.item = None
    knocked = _state(poke_engine, battle, load_sets(), "", None)
    golem = next(mon for mon in knocked.side_two.pokemon if mon.id == "golem")
    assert golem.item == "none"


def test_encore_without_a_last_move_is_left_off() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.effects = {"encore": 2}
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.last_used_move == "move:none"
    poke_engine.mcts(state, 40, 0, 1)


def test_status_clocks_stay_off_by_default() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.status = "slp"
    battle.active_pokemon.status_counter = 2
    battle.opponent_active_pokemon.status = "tox"
    battle.opponent_active_pokemon.status_counter = 3
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.pokemon[0].sleep_turns == 0
    assert state.side_two.side_conditions.toxic_count == 0


def test_status_clocks_copy_sleep_and_toxic_counters() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.status = "slp"
    battle.active_pokemon.status_counter = 2
    battle.active_pokemon.last_move = SimpleNamespace(id="rest")
    battle.opponent_active_pokemon.status = "tox"
    battle.opponent_active_pokemon.status_counter = 3
    state = _state(poke_engine, battle, load_sets(), "", None, status_clocks=True)
    assert state.side_one.pokemon[0].status.lower() == "sleep"
    assert state.side_one.pokemon[0].sleep_turns == 2
    assert state.side_one.pokemon[0].rest_turns == 0
    assert state.side_two.side_conditions.toxic_count == 3

    battle.active_pokemon.status_counter = 4
    capped = _state(poke_engine, battle, load_sets(), "", None, status_clocks=True)
    assert capped.side_one.pokemon[0].sleep_turns == 3
    poke_engine.mcts(capped, 40, 0, 1)


def test_encore_locks_the_last_move_slot() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.effects = {"encore": 2}
    battle.active_pokemon.last_move = SimpleNamespace(id="flamethrower")
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.last_used_move == "move:0"


def test_blend_can_override_a_weak_search_score() -> None:
    from geonbubot.engine.native import _blend

    totals = {("tackle", False): 0.9, ("thunderbolt", False): 0.1}
    prior = {("thunderbolt", False): 1.0}
    assert _blend(totals, prior, 0.95)[0] == "thunderbolt"


def test_passive_moves_drop_when_the_opponent_line_is_setup() -> None:
    from geonbubot.engine.native import _penalize_passive

    ours = {("slackoff", False): 0.51, ("scald", False): 0.48}
    setup = {("calmmind", False): 0.60, ("moonblast", False): 0.40}
    attack = {("earthquake", False): 0.70}
    penalized = _penalize_passive(ours, setup)
    assert max(penalized, key=penalized.get) == ("scald", False)
    kept = _penalize_passive(ours, attack)
    assert max(kept, key=kept.get) == ("slackoff", False)


def test_cosmetic_forme_uses_the_base_species_set() -> None:
    from geonbubot.engine.native import _moves, set_species

    species = set_species(load_sets(), "florgesyellow")
    assert species == "florges"
    mon = SimpleNamespace(moves={})
    names = [
        name
        for name, _pp in _moves(mon, load_sets(), species, "Bulky Setup", fill=True, legal=None)
    ]
    assert "calmmind" in names
    assert "moonblast" in names


def test_a_lower_weight_setup_move_keeps_a_slot() -> None:
    from geonbubot.engine.native import _fill_order

    ordered = _fill_order(["earthquake", "circlethrow", "rest", "sleeptalk", "bulkup"])
    assert ordered[0] == "bulkup"
    assert "earthquake" in ordered[:4]


def test_process_pool_searches_two_worlds() -> None:
    from geonbubot.engine.native import WorldPool

    pool = WorldPool(workers=2)
    try:
        picked = mcts_pick(_battle(), load_sets(), 1000, worlds=2, pool=pool)
    finally:
        pool.close()
    assert picked is not None
    assert picked[0]


def test_switch_rate_uses_the_replay_counts() -> None:
    from geonbubot.engine.native import _hidden_prior, _switch_rate

    rows = _hidden_prior()["switch"]
    behind = rows["disadvantage"]
    ahead = rows["advantage"]
    assert _switch_rate(("FIRE",), ("GRASS",)) == behind["switch"] / (
        behind["switch"] + behind["stay"]
    )
    assert _switch_rate(("GRASS",), ("FIRE",)) == ahead["switch"] / (
        ahead["switch"] + ahead["stay"]
    )


def test_hidden_sample_skips_a_revealed_base_and_a_second_mega() -> None:
    import random

    from geonbubot.engine.native import _sample_hidden

    picked = _sample_hidden(load_sets(), {"sableye", "charizardmega"}, 6, random.Random(0))
    assert "sableye" not in picked
    assert "sableyemega" not in picked
    assert not any("mega" in species for species in picked)
    assert len(picked) == 6
    assert len(set(picked)) == 6


def test_two_salts_draw_different_hidden_teams() -> None:
    import random

    from geonbubot.engine.native import _sample_hidden

    one = _sample_hidden(load_sets(), set(), 5, random.Random(1))
    two = _sample_hidden(load_sets(), set(), 5, random.Random(2))
    assert one != two


def test_a_presumed_switch_brings_in_the_bench() -> None:
    import poke_engine

    from geonbubot.engine.native import _state, _switched_state

    battle = _battle()
    battle.active_pokemon = _mon("blissey", 100, ("normal",), ("softboiled",))
    state = _state(poke_engine, battle, load_sets(), "", None, 1, plausible=True)
    before = state.side_two.pokemon[0].id
    switched = _switched_state(state, ("NORMAL",))
    assert switched.side_two.pokemon[0].id != before
    assert switched.side_two.attack_boost == 0


def test_fainted_active_switches_to_the_healthy_bench() -> None:
    battle = _battle()
    picked = mcts_pick(battle, load_sets(), 150)
    assert picked is not None
    assert picked[0] == "blissey"
    assert picked[1] is False


def _mon(species: str, hp: int, types: tuple[str, str], moves: tuple[str, ...]) -> SimpleNamespace:
    return SimpleNamespace(
        species=species,
        current_hp=hp,
        max_hp=100,
        fainted=hp <= 0,
        level=80,
        types=types,
        item=None,
        ability=None,
        status=None,
        boosts={},
        stats={"atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
        moves={move: SimpleNamespace(id=move, current_pp=16) for move in moves},
    )


def _battle() -> SimpleNamespace:
    active = _mon("charizard", 0, ("fire", "flying"), ("flamethrower",))
    blissey = _mon("blissey", 100, ("normal",), ("softboiled", "toxic"))
    golem = _mon("golem", 100, ("rock", "ground"), ("earthquake",))
    return SimpleNamespace(
        active_pokemon=active,
        opponent_active_pokemon=golem,
        team={"a": active, "b": blissey},
        opponent_team={"c": golem},
        side_conditions={},
        opponent_side_conditions={},
        weather=None,
    )
