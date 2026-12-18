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


def test_sableye_gains_a_calm_mind_world() -> None:
    from geonbubot.engine.native import _fill_order, _role_move_names, _unmodeled_setup

    snapshot = load_sets()
    modeled = set(_fill_order(_role_move_names(snapshot, "sableye", "Bulky Support"))[:4])
    extra = _unmodeled_setup(snapshot, "sableye", frozenset(), modeled)
    assert extra is not None
    move, prob = extra
    assert move == "calmmind"
    assert prob > 0.5


def test_knock_off_rules_out_sableye_calm_mind() -> None:
    from geonbubot.engine.native import _fill_order, _role_move_names, _unmodeled_setup

    snapshot = load_sets()
    modeled = set(_fill_order(_role_move_names(snapshot, "sableye", "Bulky Support"))[:4])
    assert _unmodeled_setup(snapshot, "sableye", frozenset({"knockoff"}), modeled) is None


def test_a_modeled_setup_move_is_not_added_twice() -> None:
    from geonbubot.engine.native import _fill_order, _role_move_names, _unmodeled_setup

    snapshot = load_sets()
    modeled: set[str] = set()
    for role in ("Bulky Support", "Bulky Setup"):
        modeled.update(_fill_order(_role_move_names(snapshot, "altaria", role))[:4])
    assert "dragondance" in modeled
    assert _unmodeled_setup(snapshot, "altaria", frozenset(), modeled) is None


def test_our_roar_keeps_a_slot_in_a_long_list() -> None:
    from geonbubot.engine.native import _moves

    names = ("tackle", "scratch", "pound", "quickattack", "roar")
    mon = SimpleNamespace(moves={name: SimpleNamespace(id=name, current_pp=8) for name in names})
    kept = [
        name for name, _pp in _moves(mon, load_sets(), "charizard", None, fill=False, legal=None)
    ]
    assert "roar" in kept
    assert len(kept) == 4


def test_forced_setup_replaces_the_last_filler() -> None:
    from geonbubot.engine.native import _moves

    mon = SimpleNamespace(moves={})
    kept = [
        name
        for name, _pp in _moves(
            mon,
            load_sets(),
            "sableye",
            "Bulky Support",
            fill=True,
            legal=None,
            force_move="calmmind",
        )
    ]
    assert "calmmind" in kept
    assert len(kept) == 4


def test_process_pool_searches_two_worlds() -> None:
    from geonbubot.engine.native import WorldPool

    pool = WorldPool(workers=2)
    try:
        picked = mcts_pick(_battle(), load_sets(), 1000, worlds=2, pool=pool)
    finally:
        pool.close()
    assert picked is not None
    assert picked[0]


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
