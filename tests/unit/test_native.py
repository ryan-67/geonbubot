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

    from geonbubot.engine.native import _is_mega_species, _is_mega_stone

    battle = _battle()
    battle.opponent_active_pokemon.item = "unknown_item"
    state = _state(poke_engine, battle, load_sets(), "", None)
    alive = [mon for mon in state.side_two.pokemon if mon.hp > 0]
    assert len(alive) == 6
    ids = [mon.id for mon in alive]
    assert "golem" in ids
    assert len(set(ids)) == 6
    assert all(not _is_mega_species(mon_id) for mon_id in ids)
    stones = [mon for mon in alive if _is_mega_stone(mon.item)]
    assert len(stones) <= 1
    golem = next(mon for mon in alive if mon.id == "golem")
    assert golem.item not in ("", "none", "unknownitem")

    battle.opponent_active_pokemon.item = None
    knocked = _state(poke_engine, battle, load_sets(), "", None)
    golem = next(mon for mon in knocked.side_two.pokemon if mon.id == "golem")
    assert golem.item == "none"

    battle.opponent_active_pokemon.item = ""
    emptied = _state(poke_engine, battle, load_sets(), "", None)
    golem = next(mon for mon in emptied.side_two.pokemon if mon.id == "golem")
    assert golem.item == "none"

    battle.active_pokemon = battle.team["b"]
    battle.active_pokemon.item = "leftovers"
    held = _state(poke_engine, battle, load_sets(), "", None)
    blissey = next(mon for mon in held.side_one.pokemon if mon.id == "blissey")
    assert blissey.item == "leftovers"
    battle.active_pokemon.item = ""
    battle.team["b"].item = ""
    ours = _state(poke_engine, battle, load_sets(), "", None)
    blissey = next(mon for mon in ours.side_one.pokemon if mon.id == "blissey")
    assert blissey.item == "none"

    battle.opponent_active_pokemon.item = "unknown_item"
    leaked = _state(poke_engine, battle, load_sets(), "eviolite", None)
    golem = next(mon for mon in leaked.side_two.pokemon if mon.id == "golem")
    assert golem.item != "eviolite"


def test_opponent_stats_use_the_showdown_level() -> None:
    import poke_engine

    from geonbubot.engine.native import _pokedex_bases
    from geonbubot.engine.stats import compute_stats, finalize_attack, role_spreads

    battle = _battle()
    golem = battle.opponent_active_pokemon
    golem.level = 75
    golem.stats = {}
    golem.base_stats = {}
    state = _state(poke_engine, battle, load_sets(), "", None)
    mapped = next(mon for mon in state.side_two.pokemon if mon.id == "golem")
    bases = _pokedex_bases("golem")
    assert bases is not None
    snapshot = load_sets()
    _set_level, evs, ivs = role_spreads(snapshot, "golem", None, ("earthquake",))
    evs, ivs = finalize_attack(evs, ivs, ("earthquake",))
    expected = compute_stats(bases, level=75, evs=evs, ivs=ivs)
    wrong = compute_stats(bases, level=85, evs=evs, ivs=ivs)
    assert mapped.level == 75
    assert mapped.maxhp == expected.hp
    assert mapped.attack == expected.atk
    assert mapped.speed == expected.spe
    assert mapped.maxhp != wrong.hp


def test_encore_without_a_last_move_is_left_off() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.effects = {"encore": 2}
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.last_used_move == "move:none"
    poke_engine.mcts(state, 40, 0, 1)


def test_status_clocks_can_still_be_left_off() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.status = "slp"
    battle.active_pokemon.status_counter = 2
    battle.opponent_active_pokemon.status = "tox"
    battle.opponent_active_pokemon.status_counter = 3
    state = _state(poke_engine, battle, load_sets(), "", None, status_clocks=False)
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
    # Rest sleep uses rest_turns only. sleep_turns stays 0.
    assert state.side_one.pokemon[0].sleep_turns == 0
    # Rest clock 3 on the request after Rest; counter 2 means one turn left.
    assert state.side_one.pokemon[0].rest_turns == 1
    assert state.side_two.side_conditions.toxic_count == 3

    battle.active_pokemon.status_counter = 4
    capped = _state(poke_engine, battle, load_sets(), "", None, status_clocks=True)
    assert capped.side_one.pokemon[0].sleep_turns == 0
    assert capped.side_one.pokemon[0].rest_turns == 1
    poke_engine.mcts(capped, 40, 0, 1)


def test_wish_and_yawn_are_copied_into_the_engine_state() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.active_pokemon.current_hp_fraction = 0.5
    battle.active_pokemon.effects = {"yawn": 0}
    battle.replay_log = "\n".join(
        [
            "|turn|1",
            "|move|p1a: Blissey|Wish",
            "|-start|p1a: Blissey|move: Wish",
            "|-start|p1a: Blissey|move: Yawn",
            "|turn|2",
        ]
    )
    battle.turn = 2
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.wish[0] == 1
    assert state.side_one.wish[1] > 0
    assert "yawn" in {str(item).lower() for item in state.side_one.volatile_statuses}
    assert state.side_one.volatile_status_durations.yawn == 1


def test_disable_marks_the_named_move() -> None:
    import poke_engine

    battle = _battle()
    battle.opponent_active_pokemon.moves = {
        "earthquake": SimpleNamespace(id="earthquake", current_pp=16),
        "stoneedge": SimpleNamespace(id="stoneedge", current_pp=16),
        "rockslide": SimpleNamespace(id="rockslide", current_pp=16),
        "explosion": SimpleNamespace(id="explosion", current_pp=16),
    }
    battle.opponent_active_pokemon.effects = {"disable": 1}
    battle.opponent_active_pokemon.last_move = SimpleNamespace(id="earthquake")
    battle.replay_log = "\n".join(
        [
            "|move|p2a: Golem|Earthquake",
            "|move|p1a: Charizard|Flamethrower",
            "|-start|p2a: Golem|Disable|Earthquake",
            "|turn|2",
        ]
    )
    battle.turn = 2
    state = _state(poke_engine, battle, load_sets(), "", None)
    moves = {move.id: move.disabled for move in state.side_two.pokemon[0].moves}
    assert moves.get("earthquake") is True
    assert moves.get("stoneedge") is False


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

    from geonbubot.engine.native import _is_mega_species, _sample_hidden

    picked = _sample_hidden(load_sets(), {"sableye", "charizardmega"}, 6, random.Random(0))
    assert "sableye" not in picked
    assert "sableyemega" not in picked
    assert not any(_is_mega_species(species) for species in picked)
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


def test_weather_upkeep_is_not_treated_as_turns_remaining() -> None:
    import poke_engine

    from geonbubot.engine.native import _weather

    battle = _battle()
    battle.turn = 8
    battle.weather = {"SANDSTORM": 7}
    battle.replay_log = "\n".join(
        [
            "|turn|6",
            "|-weather|Sandstorm|[from] ability: Sand Stream|[of] p2a: Hippowdon",
            "|-weather|Sandstorm|[upkeep]",
            "|turn|7",
            "|-weather|Sandstorm|[upkeep]",
            "|turn|8",
        ]
    )
    assert _weather(battle) == ("SAND", 3)
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert str(state.weather).lower() == "sand"
    assert state.weather_turns_remaining == 3


def test_weather_before_turn_one_keeps_the_full_duration() -> None:
    from geonbubot.engine.native import _weather

    battle = _battle()
    battle.turn = 1
    battle.weather = {"SANDSTORM": 0}
    battle.replay_log = "\n".join(
        [
            "|-weather|Sandstorm|[from] ability: Sand Stream|[of] p2a: Hippowdon",
            "|turn|1",
        ]
    )
    assert _weather(battle) == ("SAND", 5)


def test_heat_rock_extends_move_weather() -> None:
    from geonbubot.engine.native import _weather

    battle = _battle()
    battle.turn = 3
    battle.weather = {"SUNNYDAY": 2}
    battle.active_pokemon.item = "heatrock"
    battle.replay_log = "\n".join(
        [
            "|turn|2",
            "|-weather|SunnyDay",
            "|-weather|SunnyDay|[upkeep]",
            "|turn|3",
        ]
    )
    assert _weather(battle) == ("SUN", 7)


def test_smooth_rock_extends_ability_weather() -> None:
    from geonbubot.engine.native import _weather

    battle = _battle()
    battle.turn = 3
    battle.weather = {"SANDSTORM": 2}
    battle.opponent_active_pokemon.item = "smoothrock"
    battle.replay_log = "\n".join(
        [
            "|turn|2",
            "|-weather|Sandstorm|[from] ability: Sand Stream|[of] p2a: Hippowdon",
            "|-weather|Sandstorm|[upkeep]",
            "|turn|3",
        ]
    )
    assert _weather(battle) == ("SAND", 7)


def test_screen_and_tailwind_use_start_turns() -> None:
    import poke_engine

    battle = _battle()
    battle.turn = 10
    battle.side_conditions = {"REFLECT": 8, "TAILWIND": 8}
    battle.opponent_side_conditions = {"LIGHT_SCREEN": 6}
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.side_conditions.reflect == 3
    assert state.side_one.side_conditions.tailwind == 2
    assert state.side_two.side_conditions.light_screen == 1


def test_light_clay_extends_screens() -> None:
    import poke_engine

    battle = _battle()
    battle.turn = 10
    battle.active_pokemon.item = "lightclay"
    battle.side_conditions = {"REFLECT": 8}
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.side_conditions.reflect == 6


def test_trick_room_uses_the_field_start_turn() -> None:
    import poke_engine

    battle = _battle()
    battle.turn = 6
    battle.fields = {"TRICK_ROOM": 4}
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.trick_room is True
    assert state.trick_room_turns_remaining == 3


def test_protect_counter_is_copied() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.protect_counter = 2
    battle.opponent_active_pokemon.protect_counter = 3
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.side_conditions.protect == 2
    assert state.side_two.side_conditions.protect == 3


def _slaking_battle(*, recharge: bool, loaf: bool) -> SimpleNamespace:
    slaking = _mon(
        "slaking",
        80,
        ("normal", "typeless"),
        ("gigaimpact", "earthquake", "nightslash", "retaliate"),
    )
    slaking.ability = "truant"
    slaking.stats = {"hp": 320, "atk": 180, "def": 120, "spa": 110, "spd": 80, "spe": 120}
    slaking.must_recharge = recharge
    slaking.last_move = SimpleNamespace(id="gigaimpact" if recharge else "earthquake")
    slaking.current_hp_fraction = 0.8
    blissey = _mon("blissey", 100, ("normal", "typeless"), ("softboiled", "toxic"))
    golem = _mon("golem", 100, ("rock", "ground"), ("earthquake",))
    golem.ability = "sturdy"
    log = [
        "|switch|p1a: Slaking|Slaking, L82, M|100/100",
        "|switch|p2a: Golem|Golem, L80, F|100/100",
        "|turn|1",
    ]
    if recharge:
        log.extend(
            [
                "|move|p1a: Slaking|Giga Impact",
                "|-mustrecharge|p1a: Slaking",
                "|turn|2",
            ]
        )
    elif loaf:
        log.extend(["|move|p1a: Slaking|Earthquake", "|turn|2"])
    battle = SimpleNamespace(
        active_pokemon=slaking,
        opponent_active_pokemon=golem,
        team={"a": slaking, "b": blissey},
        opponent_team={"c": golem},
        side_conditions={},
        opponent_side_conditions={},
        weather=None,
        fields={},
        turn=2 if recharge or loaf else 1,
        player_role="p1",
        replay_log="\n".join(log),
        available_moves=(
            [SimpleNamespace(id="recharge")]
            if recharge
            else [
                SimpleNamespace(id=move)
                for move in ("gigaimpact", "earthquake", "nightslash", "retaliate")
            ]
        ),
        available_switches=[] if recharge else [blissey],
    )
    return battle


def test_parse_turn_hoists_recharge_and_truant_clocks(monkeypatch: pytest.MonkeyPatch) -> None:
    from geonbubot.engine import native

    recharge = _slaking_battle(recharge=True, loaf=False)
    parsed = native._parse_turn(recharge)
    assert parsed.has_replay_log is True
    assert parsed.our_must_recharge is True
    # The Giga Impact line sets the loaf clock. Recharge still wins in
    # `_truant_loafing`, so the engine gets mustrecharge rather than truant.
    assert parsed.our_truant_loaf is True
    assert parsed.opp_must_recharge is False
    assert parsed.opp_truant_loaf is False

    loaf = _slaking_battle(recharge=False, loaf=True)
    loaf_parsed = native._parse_turn(loaf)
    assert loaf_parsed.our_must_recharge is False
    assert loaf_parsed.our_truant_loaf is True

    calls = {"n": 0}
    real = native._replay_text

    def counted(battle: object) -> str:
        calls["n"] += 1
        return real(battle)

    monkeypatch.setattr(native, "_replay_text", counted)
    again = native._parse_turn(recharge)
    assert calls["n"] == 1
    assert native._must_recharge_now(
        recharge.active_pokemon, recharge, ours_side=True, parsed=again
    )
    assert not native._truant_loafing(
        recharge.active_pokemon,
        [SimpleNamespace(ability="truant")],
        recharge,
        ours_side=True,
        parsed=again,
    )
    assert calls["n"] == 1

    empty = _slaking_battle(recharge=True, loaf=False)
    empty.replay_log = ""
    empty_parsed = native._parse_turn(empty)
    assert empty_parsed.has_replay_log is False
    assert native._must_recharge_now(
        empty.active_pokemon, empty, ours_side=True, parsed=empty_parsed
    )


def test_must_recharge_keeps_real_moves_and_returns_recharge() -> None:
    import poke_engine

    battle = _slaking_battle(recharge=True, loaf=False)
    state = _state(poke_engine, battle, load_sets(), "", None)
    moves = [move.id for move in state.side_one.pokemon[0].moves if move.id != "none"]
    assert "gigaimpact" in moves
    assert "recharge" not in moves
    assert "mustrecharge" in {str(item).lower() for item in state.side_one.volatile_statuses}
    result = poke_engine.mcts(state, 40, 0, 1)
    assert {row.move_choice for row in result.s1} == {"No Move"}
    picked = mcts_pick(battle, load_sets(), 150)
    assert picked == ("recharge", False)


def test_truant_loaf_sets_the_engine_volatile() -> None:
    import poke_engine

    battle = _slaking_battle(recharge=False, loaf=True)
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert "truant" in {str(item).lower() for item in state.side_one.volatile_statuses}
    picked = mcts_pick(battle, load_sets(), 150)
    assert picked is not None
    assert picked[0] in {"gigaimpact", "earthquake", "nightslash", "retaliate", "blissey"}
    groups = poke_engine.generate_instructions(state, "earthquake", "earthquake")
    assert groups
    loaf_damage = [
        text
        for group in groups
        for text in getattr(group, "instruction_list", [])
        if "Damage SideTwo" in str(text)
    ]
    assert loaf_damage == []


def test_stale_must_recharge_flag_clears_after_the_recharge_cant() -> None:
    import poke_engine

    battle = _slaking_battle(recharge=True, loaf=False)
    battle.active_pokemon.must_recharge = True
    battle.available_moves = [
        SimpleNamespace(id=move) for move in ("gigaimpact", "earthquake", "nightslash", "retaliate")
    ]
    battle.available_switches = [battle.team["b"]]
    battle.replay_log += "\n|cant|p1a: Slaking|recharge\n|turn|3"
    battle.turn = 3
    state = _state(poke_engine, battle, load_sets(), "", None)
    volatiles = {str(item).lower() for item in state.side_one.volatile_statuses}
    assert "mustrecharge" not in volatiles
    picked = mcts_pick(battle, load_sets(), 150)
    assert picked is not None
    assert picked[0] != "recharge"


def test_truant_does_not_loaf_after_switch_in_or_after_the_cant() -> None:
    import poke_engine

    switched = _slaking_battle(recharge=False, loaf=False)
    state = _state(poke_engine, switched, load_sets(), "", None)
    assert "truant" not in {str(item).lower() for item in state.side_one.volatile_statuses}

    after_cant = _slaking_battle(recharge=False, loaf=True)
    after_cant.replay_log += "\n|cant|p1a: Slaking|ability: Truant\n|turn|3"
    after_cant.turn = 3
    cleared = _state(poke_engine, after_cant, load_sets(), "", None)
    assert "truant" not in {str(item).lower() for item in cleared.side_one.volatile_statuses}
    picked = mcts_pick(after_cant, load_sets(), 150)
    assert picked is not None


def test_choice_lock_disables_the_other_moves_without_dropping_them() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.opponent_active_pokemon.item = "choicescarf"
    battle.opponent_active_pokemon.last_move = SimpleNamespace(id="earthquake")
    battle.opponent_active_pokemon.moves = {
        "earthquake": SimpleNamespace(id="earthquake", current_pp=16),
        "stoneedge": SimpleNamespace(id="stoneedge", current_pp=16),
        "rockslide": SimpleNamespace(id="rockslide", current_pp=16),
        "explosion": SimpleNamespace(id="explosion", current_pp=16),
    }
    state = _state(poke_engine, battle, load_sets(), "", None)
    moves = [move for move in state.side_two.pokemon[0].moves if move.id != "none"]
    assert [move.id for move in moves] == ["earthquake", "stoneedge", "rockslide", "explosion"]
    assert moves[0].disabled is False
    assert all(move.disabled for move in moves[1:])
    assert state.side_two.last_used_move == "move:0"
    result = poke_engine.mcts(state, 40, 0, 1)
    choices = {row.move_choice for row in result.s2}
    assert "earthquake" in choices
    assert choices.isdisjoint({"stoneedge", "rockslide", "explosion"})


def test_log_last_move_resets_when_the_opponent_switches() -> None:
    from geonbubot.engine.native import _last_move_from_log

    battle = _battle()
    battle.player_role = "p1"
    battle.replay_log = "\n".join(
        [
            "|move|p2a: Golem|Earthquake",
            "|switch|p2a: Blissey|Blissey, L80, F|100/100",
        ]
    )
    assert _last_move_from_log(battle, ours_side=False) == ""
    battle.replay_log += "\n|move|p2a: Blissey|Soft-Boiled"
    assert _last_move_from_log(battle, ours_side=False) == "softboiled"


def test_log_last_move_skips_called_from_moves() -> None:
    from geonbubot.engine.native import _last_move_from_log

    battle = _battle()
    battle.player_role = "p1"
    battle.replay_log = "\n".join(
        [
            "|move|p2a: Golem|Sleep Talk",
            "|move|p2a: Golem|Earthquake|[from] move: Sleep Talk",
        ]
    )
    assert _last_move_from_log(battle, ours_side=False) == "sleeptalk"


def test_protean_types_keep_the_original_base_types() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.species = "greninja"
    battle.active_pokemon.types = ("water",)
    battle.active_pokemon.moves = {
        "hydropump": SimpleNamespace(id="hydropump", current_pp=16),
    }
    battle.team = {"a": battle.active_pokemon, "b": battle.team["b"]}
    state = _state(poke_engine, battle, load_sets(), "", None)
    mon = state.side_one.pokemon[0]
    assert tuple(typ.lower() for typ in mon.types) == ("water", "typeless")
    assert tuple(typ.lower() for typ in mon.base_types) == ("water", "dark")


def test_kecleon_keeps_normal_base_types_after_color_change() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon.species = "kecleon"
    battle.active_pokemon.types = ("fire",)
    battle.active_pokemon.moves = {
        "shadowsneak": SimpleNamespace(id="shadowsneak", current_pp=16),
    }
    battle.team = {"a": battle.active_pokemon, "b": battle.team["b"]}
    state = _state(poke_engine, battle, load_sets(), "", None)
    mon = state.side_one.pokemon[0]
    assert tuple(typ.lower() for typ in mon.types) == ("fire", "typeless")
    assert tuple(typ.lower() for typ in mon.base_types) == ("normal", "typeless")


def test_poke_env_protocol_clocks_match_remaining_turns() -> None:
    import logging

    import poke_engine
    from poke_env.battle import Battle

    from geonbubot.engine.native import _flag, _trick_room, _weather

    parsed = Battle("battle-gen6randombattle-1", "probe", logging.getLogger("native"), gen=6)
    for message in (
        ["", "player", "p1", "probe", "", ""],
        ["", "player", "p2", "opp", "", ""],
        ["", "switch", "p1a: Charizard", "Charizard, L80, M", "100/100"],
        ["", "switch", "p2a: Hippowdon", "Hippowdon, L80, F", "100/100"],
        ["", "-weather", "Sandstorm", "[from] ability: Sand Stream", "[of] p2a: Hippowdon"],
        ["", "turn", "1"],
        ["", "-weather", "Sandstorm", "[upkeep]"],
        ["", "turn", "2"],
        ["", "-sidestart", "p1: probe", "Reflect"],
        ["", "-fieldstart", "move: Trick Room", "[of] p1a: Charizard"],
        ["", "turn", "3"],
    ):
        parsed.parse_message(message)
    assert parsed.weather
    assert next(iter(parsed.weather.values())) == 1
    assert _weather(parsed) == ("SAND", 3)
    assert _flag(parsed.side_conditions, "reflect", parsed.turn, duration=5) == 4
    assert _trick_room(parsed) == (True, 4)

    battle = _battle()
    battle.turn = parsed.turn
    battle.weather = parsed.weather
    battle.fields = parsed.fields
    battle.side_conditions = parsed.side_conditions
    battle.replay_log = parsed._build_replay_log()
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.weather_turns_remaining == 3
    assert state.side_one.side_conditions.reflect == 4
    assert state.trick_room_turns_remaining == 4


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
        last_move=None,
        protect_counter=0,
        effects={},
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
        fields={},
        turn=1,
        player_role="p1",
        replay_log="",
        force_switch=False,
        trapped=False,
    )


def test_pokedex_weight_is_copied_into_the_engine_state() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    state = _state(poke_engine, battle, load_sets(), "", None)
    blissey = state.side_one.pokemon[0]
    golem = state.side_two.pokemon[0]
    assert blissey.id == "blissey"
    assert blissey.weight_kg == pytest.approx(46.8)
    assert golem.weight_kg == pytest.approx(300.0)
    padded = [mon for mon in state.side_two.pokemon if mon.hp > 0 and mon.id != "golem"]
    assert padded
    assert all(mon.weight_kg > 0 for mon in padded)


def test_taunt_keeps_status_moves_on_the_pokemon() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.available_moves = [SimpleNamespace(id="seismictoss")]
    battle.active_pokemon.effects = {"taunt": 1}
    state = _state(poke_engine, battle, load_sets(), "", None)
    moves = {move.id for move in state.side_one.pokemon[0].moves if move.id != "none"}
    assert "softboiled" in moves
    assert "toxic" in moves
    assert "taunt" in {str(item).lower() for item in state.side_one.volatile_statuses}


def test_force_switch_request_only_offers_switches() -> None:
    import poke_engine

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.force_switch = True
    battle.available_moves = []
    battle.available_switches = [battle.team["a"]]
    battle.team["a"].fainted = False
    battle.team["a"].current_hp_fraction = 1.0
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_one.force_switch is True
    result = poke_engine.mcts(state, 40, 0, 1)
    assert {row.move_choice for row in result.s1} == {"switch charizard"}


def test_fainted_mega_still_blocks_a_second_mega() -> None:
    import poke_engine

    battle = _battle()
    mega = _mon("charizardmegax", 0, ("fire", "dragon"), ("flareblitz",))
    mega.fainted = True
    venu = _mon("venusaur", 100, ("grass", "poison"), ("gigadrain",))
    venu.item = "venusaurite"
    battle.active_pokemon = venu
    battle.team = {"a": mega, "b": venu}
    state = _state(poke_engine, battle, load_sets(), "", None)
    fainted = [mon for mon in state.side_one.pokemon if mon.id == "charizardmegax"]
    assert fainted and fainted[0].hp == 0
    assert fainted[0].mega_evolved is True
    result = poke_engine.mcts(state, 40, 0, 1)
    assert all(not row.move_choice.endswith("-mega") for row in result.s1)


def test_padded_opponent_team_is_not_a_mega_stack() -> None:
    import poke_engine

    from geonbubot.engine.native import _base_species, _is_mega_species, _is_mega_stone

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    state = _state(poke_engine, battle, load_sets(), "", None)
    alive = [mon for mon in state.side_two.pokemon if mon.hp > 0]
    assert len(alive) == 6
    assert all(not _is_mega_species(mon.id) for mon in alive)
    bases = [_base_species(mon.id) for mon in alive]
    assert len(set(bases)) == 6
    assert sum(1 for mon in alive if _is_mega_stone(mon.item)) <= 1


def test_hidden_power_engine_id_maps_back_to_showdown() -> None:
    from geonbubot.agent.player import _showdown_move_id

    assert _showdown_move_id("hiddenpowerice60") == "hiddenpowerice"
    assert _showdown_move_id("flamethrower") == "flamethrower"


def test_our_choice_lock_disables_the_other_moves() -> None:
    import poke_engine

    battle = _battle()
    charizard = battle.team["a"]
    charizard.fainted = False
    charizard.current_hp_fraction = 1.0
    charizard.item = "choicescarf"
    charizard.last_move = SimpleNamespace(id="flamethrower")
    charizard.moves = {
        "flamethrower": SimpleNamespace(id="flamethrower", current_pp=16),
        "airslash": SimpleNamespace(id="airslash", current_pp=16),
        "dragonpulse": SimpleNamespace(id="dragonpulse", current_pp=16),
        "roost": SimpleNamespace(id="roost", current_pp=16),
    }
    battle.active_pokemon = charizard
    battle.available_moves = [SimpleNamespace(id="flamethrower")]
    state = _state(poke_engine, battle, load_sets(), "", None)
    moves = [move for move in state.side_one.pokemon[0].moves if move.id != "none"]
    assert [move.id for move in moves] == [
        "flamethrower",
        "airslash",
        "dragonpulse",
        "roost",
    ]
    assert moves[0].disabled is False
    assert all(move.disabled for move in moves[1:])


def test_mega_stone_helper_and_pad_limit() -> None:
    import poke_engine

    from geonbubot.engine.native import _is_mega_stone, _pad_unrevealed

    assert _is_mega_stone("venusaurite")
    assert _is_mega_stone("Charizardite X")
    assert _is_mega_stone("scizorite")
    assert not _is_mega_stone("eviolite")
    assert not _is_mega_stone("leftovers")
    assert not _is_mega_stone("lifeorb")

    battle = _battle()
    battle.battle_tag = "pad-stone-limit"
    members: list[object] = []
    _pad_unrevealed(poke_engine, load_sets(), battle, members, set(), 0)
    stones = [mon for mon in members if _is_mega_stone(getattr(mon, "item", ""))]
    assert len(members) == 6
    assert len(stones) <= 1

    held = _mon("venusaur", 100, ("grass", "poison"), ("gigadrain",))
    held.item = "venusaurite"
    battle.opponent_active_pokemon = held
    battle.opponent_team = {"c": held}
    state = _state(poke_engine, battle, load_sets(), "", None)
    padded = [mon for mon in state.side_two.pokemon if mon.hp > 0 and mon.id != "venusaur"]
    assert padded
    assert all(not _is_mega_stone(mon.item) for mon in padded)


def test_yanmega_and_meganium_are_not_mega_evolved() -> None:
    import poke_engine

    from geonbubot.agent.player import _forme_key
    from geonbubot.engine.native import _is_mega_species

    assert not _is_mega_species("yanmega")
    assert not _is_mega_species("meganium")
    assert _is_mega_species("venusaurmega")
    assert _is_mega_species("charizardmegax")
    assert _forme_key("yanmega") == "yanmega"
    assert _forme_key("meganium") == "meganium"
    assert _forme_key("venusaurmega") == "venusaur"

    battle = _battle()
    yanmega = _mon("yanmega", 100, ("bug", "flying"), ("bugbuzz",))
    meganium = _mon("meganium", 100, ("grass",), ("gigadrain",))
    venu = _mon("venusaur", 100, ("grass", "poison"), ("gigadrain",))
    venu.item = "venusaurite"
    battle.active_pokemon = venu
    battle.team = {"a": venu, "b": yanmega, "c": meganium}
    state = _state(poke_engine, battle, load_sets(), "", None)
    by_id = {mon.id: mon for mon in state.side_one.pokemon}
    assert by_id["yanmega"].mega_evolved is False
    assert by_id["meganium"].mega_evolved is False
    assert by_id["venusaur"].mega_evolved is False
    result = poke_engine.mcts(state, 40, 0, 1)
    assert any(row.move_choice.endswith("-mega") for row in result.s1)


def test_struggle_is_kept_when_every_known_move_is_spent() -> None:
    import poke_engine

    battle = _battle()
    active = battle.team["b"]
    active.moves = {
        "softboiled": SimpleNamespace(id="softboiled", current_pp=0),
        "toxic": SimpleNamespace(id="toxic", current_pp=0),
    }
    battle.active_pokemon = active
    battle.available_moves = [SimpleNamespace(id="struggle")]
    state = _state(poke_engine, battle, load_sets(), "", None)
    moves = [move.id for move in state.side_one.pokemon[0].moves if move.id != "none"]
    assert moves == ["struggle"]
    assert "tackle" not in moves


def test_public_level_selects_the_mega_randbats_set() -> None:
    import poke_engine

    from geonbubot.engine.native import belief_set_key

    snapshot = load_sets()
    mega = _mon("manectric", 100, ("electric",), ("thunderbolt",))
    mega.level = 78
    mega.item = "unknown_item"
    assert belief_set_key(snapshot, mega) == "manectricmega"
    base = _mon("manectric", 100, ("electric",), ("thunderbolt",))
    base.level = 84
    base.item = "unknown_item"
    assert belief_set_key(snapshot, base) == "manectric"
    charizard = _mon("charizard", 100, ("fire", "flying"), ("dragondance", "flareblitz"))
    charizard.level = 74
    charizard.item = "unknown_item"
    assert belief_set_key(snapshot, charizard) == "charizardmegax"

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.opponent_active_pokemon = mega
    battle.opponent_team = {"m": mega}
    state = _state(poke_engine, battle, snapshot, "", None)
    active = state.side_two.pokemon[0]
    assert active.id == "manectric"
    assert active.item == "manectite"
    assert active.level == 78
    assert active.mega_evolved is False
    result = poke_engine.mcts(state, 40, 0, 1)
    assert any(row.move_choice.endswith("-mega") for row in result.s2)


def test_hidden_power_does_not_promote_a_base_manectric_to_mega() -> None:
    from geonbubot.engine.native import belief_set_key

    snapshot = load_sets()
    manectric = _mon("manectric", 100, ("electric",), ("hiddenpowerice", "thunderbolt"))
    manectric.level = 84
    manectric.item = "unknown_item"
    assert belief_set_key(snapshot, manectric) == "manectric"

    import poke_engine

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.opponent_active_pokemon = manectric
    battle.opponent_team = {"m": manectric}
    state = _state(poke_engine, battle, snapshot, "", None)
    active = state.side_two.pokemon[0]
    assert active.id == "manectric"
    assert active.item == "choicespecs"
    assert active.level == 84


def test_mega_rayquaza_blocks_a_second_pad_mega() -> None:
    import poke_engine

    from geonbubot.engine.native import _is_mega_stone, belief_set_key

    snapshot = load_sets()
    rayquaza = _mon(
        "rayquaza",
        100,
        ("dragon", "flying"),
        ("dragonascent", "dragondance", "earthquake", "extremespeed"),
    )
    rayquaza.level = 65
    rayquaza.item = "unknown_item"
    assert belief_set_key(snapshot, rayquaza) == "rayquazamega"

    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.opponent_active_pokemon = rayquaza
    battle.opponent_team = {"r": rayquaza}
    battle.battle_tag = "rayquaza-mega-pad"
    for salt in range(8):
        state = _state(poke_engine, battle, snapshot, "", None, salt)
        active = state.side_two.pokemon[0]
        assert active.id == "rayquaza"
        assert active.level == 65
        stones = [mon for mon in state.side_two.pokemon if mon.hp > 0 and _is_mega_stone(mon.item)]
        assert stones == []


def test_unrevealed_pad_can_hold_the_team_mega_stone() -> None:
    import poke_engine

    from geonbubot.engine.native import _is_mega_species, _is_mega_stone, _mega_keys

    snapshot = load_sets()
    battle = _battle()
    battle.active_pokemon = battle.team["b"]
    battle.battle_tag = "pad-mega"
    found = False
    for salt in range(12):
        state = _state(poke_engine, battle, snapshot, "", None, salt)
        pads = [
            mon
            for mon in state.side_two.pokemon
            if mon.hp > 0 and mon.id != "golem" and _mega_keys(snapshot, mon.id)
        ]
        stones = [mon for mon in state.side_two.pokemon if mon.hp > 0 and _is_mega_stone(mon.item)]
        assert all(not _is_mega_species(mon.id) for mon in state.side_two.pokemon if mon.hp > 0)
        assert len(stones) <= 1
        if pads:
            assert len(stones) == 1
            found = True
            break
    assert found


def _live_battle(ours: object, theirs: object) -> SimpleNamespace:
    return SimpleNamespace(
        active_pokemon=ours,
        opponent_active_pokemon=theirs,
        team={"a": ours},
        opponent_team={"c": theirs},
        side_conditions={},
        opponent_side_conditions={},
        weather=None,
        fields={},
        turn=5,
        player_role="p1",
        replay_log="",
        force_switch=False,
        trapped=False,
        battle_tag="live-forme",
    )


def _ours_blissey() -> object:
    from poke_env.battle.pokemon import Pokemon

    mon = Pokemon(6, species="blissey")
    mon._current_hp = 300
    mon._max_hp = 300
    mon.stats = {"hp": 300, "atk": 50, "def": 50, "spa": 80, "spd": 140, "spe": 60}
    mon.item = "leftovers"
    return mon


def test_revealed_setup_does_not_create_a_choice_lock() -> None:
    """Local turn 7. Beartic used Swords Dance and then KO'd with Superpower."""
    import poke_engine

    from geonbubot.engine.native import _world_plans

    active = _mon("beartic", 85, ("ice", "typeless"), ("swordsdance",))
    active.level = 94
    active.item = "unknown_item"
    active.last_move = active.moves["swordsdance"]
    active.last_move.current_pp = 31
    active.boosts = {"atk": 2}
    ours = _mon("hitmonchan", 100, ("fighting", "typeless"), ("drainpunch", "machpunch"))
    battle = _live_battle(ours, active)
    bench = _mon("golurk", 49, ("ground", "ghost"), ("stealthrock",))
    bench.level = 82
    bench.item = ""
    battle.opponent_team["bench"] = bench
    snapshot = load_sets()
    plans = _world_plans(battle, snapshot, 12, "choiceband", joint_sets=True)
    assert len(plans) == 12
    for role, _, salt, sampled in plans:
        state = _state(poke_engine, battle, snapshot, "choiceband", role, salt, sampled=sampled)
        bear, golem = state.side_two.pokemon[:2]
        assert bear.item == "lifeorb"
        moves = {m.id: m for m in bear.moves}
        assert moves["swordsdance"].pp == 31
        assert not moves["superpower"].disabled
        assert golem.item == "none"
        assert "stealthrock" in {m.id for m in golem.moves}
        assert "rockpolish" not in {m.id for m in golem.moves}


def test_opponent_mega_keeps_the_mega_forme_in_engine_state() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    gengar = Pokemon(6, species="gengar")
    gengar.item = "unknown_item"
    gengar.mega_evolve("Gengarite")
    assert gengar.species == "gengar"
    state = _state(poke_engine, _live_battle(_ours_blissey(), gengar), load_sets(), "", None)
    mapped = state.side_two.pokemon[0]
    assert mapped.id == "gengarmega"
    assert mapped.mega_evolved is True
    assert mapped.ability == "shadowtag"
    from geonbubot.engine.native import _weight_kg

    assert mapped.weight_kg == pytest.approx(_weight_kg("gengarmega"))

    charizard = Pokemon(6, species="charizard")
    charizard.item = "unknown_item"
    charizard.mega_evolve("Charizardite X")
    assert charizard.species == "charizard"
    state = _state(poke_engine, _live_battle(_ours_blissey(), charizard), load_sets(), "", None)
    mapped = state.side_two.pokemon[0]
    assert mapped.id == "charizardmegax"
    assert mapped.mega_evolved is True
    assert mapped.types[0] == "fire"
    assert mapped.types[1] == "dragon"
    assert mapped.base_types[0] == "fire"
    assert mapped.base_types[1] == "dragon"
    assert mapped.ability == "toughclaws"


def test_bench_pokemon_does_not_inherit_the_active_mega_forme() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    gengar = Pokemon(6, species="gengar")
    gengar.item = "unknown_item"
    gengar.mega_evolve("Gengarite")
    golem = Pokemon(6, species="golem")
    golem.item = "unknown_item"
    battle = _live_battle(_ours_blissey(), gengar)
    battle.opponent_team = {"c": gengar, "d": golem}
    battle.replay_log = "|-mega|p2a: Gengar|Gengarite\n|detailschange|p2a: Gengar|Gengar-Mega"
    state = _state(poke_engine, battle, load_sets(), "", None)
    ids = [mon.id for mon in state.side_two.pokemon if mon.hp > 0]
    assert "gengarmega" in ids
    assert "golem" in ids
    assert ids.count("gengarmega") == 1


def test_later_active_does_not_keep_a_previous_mega_forme() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    golem = Pokemon(6, species="golem")
    golem.item = "unknown_item"
    battle = _live_battle(_ours_blissey(), golem)
    battle.replay_log = "\n".join(
        [
            "|-mega|p2a: Gengar|Gengarite",
            "|detailschange|p2a: Gengar|Gengar-Mega",
            "|switch|p2a: Golem|Golem, L80",
        ]
    )
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "golem"
    assert state.side_two.pokemon[0].mega_evolved is False


def test_aegislash_returns_in_shield_forme_after_a_side_mega() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    aegislash = Pokemon(6, species="aegislash")
    aegislash.item = "unknown_item"
    battle = _live_battle(_ours_blissey(), aegislash)
    battle.replay_log = "\n".join(
        [
            "|switch|p2a: Gengar|Gengar, L80",
            "|-mega|p2a: Gengar|Gengar|Gengarite",
            "|detailschange|p2a: Gengar|Gengar-Mega, L80",
            "|switch|p2a: Aegislash|Aegislash, L80",
            "|detailschange|p2a: Aegislash|Aegislash-Blade, L80",
            "|switch|p2a: Gengar|Gengar-Mega, L80",
            "|switch|p2a: Aegislash|Aegislash, L80",
        ]
    )
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "aegislash"


def test_returning_mega_keeps_its_mega_forme_after_a_later_blade_change() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    from geonbubot.engine.native import _forme_from_log

    gengar = Pokemon(6, species="gengar")
    gengar.item = "unknown_item"
    gengar.mega_evolve("Gengarite")
    battle = _live_battle(_ours_blissey(), gengar)
    battle.replay_log = "\n".join(
        [
            "|switch|p2a: Gengar|Gengar, L80",
            "|-mega|p2a: Gengar|Gengar|Gengarite",
            "|detailschange|p2a: Gengar|Gengar-Mega, L80",
            "|switch|p2a: Aegislash|Aegislash, L80",
            "|detailschange|p2a: Aegislash|Aegislash-Blade, L80",
            "|switch|p2a: Gengar|Gengar-Mega, L80",
        ]
    )
    assert _forme_from_log(gengar, battle) == "gengarmega"
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "gengarmega"
    assert state.side_two.pokemon[0].mega_evolved is True


def test_blade_forme_clears_when_aegislash_switches_out_after_a_mega() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    aegislash = Pokemon(6, species="aegislash")
    aegislash.item = "unknown_item"
    battle = _live_battle(_ours_blissey(), aegislash)
    battle.replay_log = "\n".join(
        [
            "|switch|p2a: Gengar|Gengar, L80",
            "|-mega|p2a: Gengar|Gengar|Gengarite",
            "|detailschange|p2a: Gengar|Gengar-Mega, L80",
            "|switch|p2a: Aegislash|Aegislash, L80",
            "|detailschange|p2a: Aegislash|Aegislash-Blade, L80",
            "|switch|p2a: Golem|Golem, L80",
            "|switch|p2a: Aegislash|Aegislash, L80",
        ]
    )
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "aegislash"


def test_zen_forme_clears_when_darmanitan_switches_out_and_back() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    darmanitan = Pokemon(6, species="darmanitan")
    darmanitan.item = "unknown_item"
    battle = _live_battle(_ours_blissey(), darmanitan)
    battle.replay_log = "\n".join(
        [
            "|switch|p2a: Darmanitan|Darmanitan, L80",
            "|-formechange|p2a: Darmanitan|Darmanitan-Zen, L80",
            "|switch|p2a: Golem|Golem, L80",
            "|switch|p2a: Darmanitan|Darmanitan, L80",
        ]
    )
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "darmanitan"


def test_forme_switch_without_a_mega_returns_the_base_forme() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    aegislash = Pokemon(6, species="aegislash")
    aegislash.item = "unknown_item"
    battle = _live_battle(_ours_blissey(), aegislash)
    battle.replay_log = "\n".join(
        [
            "|switch|p2a: Aegislash|Aegislash, L80",
            "|detailschange|p2a: Aegislash|Aegislash-Blade, L80",
            "|switch|p2a: Golem|Golem, L80",
            "|switch|p2a: Aegislash|Aegislash, L80",
        ]
    )
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "aegislash"


def test_opponent_battle_formes_use_the_live_forme_id() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    cases = (
        ("aegislash", "Aegislash-Blade", "aegislashblade"),
        ("darmanitan", "Darmanitan-Zen", "darmanitanzen"),
        ("meloetta", "Meloetta-Pirouette", "meloettapirouette"),
        ("cherrim", "Cherrim-Sunshine", "cherrimsunshine"),
    )
    for species, forme, engine_id in cases:
        mon = Pokemon(6, species=species)
        mon.item = "unknown_item"
        mon.forme_change(forme)
        assert mon.species == species
        battle = _live_battle(_ours_blissey(), mon)
        battle.replay_log = f"|detailschange|p2a: {species}|{forme}"
        state = _state(poke_engine, battle, load_sets(), "", None)
        mapped = state.side_two.pokemon[0]
        assert mapped.id == engine_id, (species, mapped.id)


def test_transformed_ditto_copies_stats_moves_types_ability_and_boosts() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    ours = Pokemon(6, species="charizard")
    ours._current_hp = 250
    ours._max_hp = 250
    ours.stats = {"hp": 250, "atk": 180, "def": 160, "spa": 220, "spd": 170, "spe": 200}
    ours.item = "charizarditex"
    ours.ability = "blaze"
    ours._add_move("flamethrower")
    ours._add_move("airslash")
    ours._add_move("dragonpulse")
    ours._add_move("roost")
    ours.boosts["spa"] = 2
    ditto = Pokemon(6, species="ditto")
    ditto._add_move("transform")
    ditto.transform(ours)
    ditto._current_hp = 80
    ditto._max_hp = 100
    assert ditto.species == "ditto"
    assert ditto.item == "unknown_item"
    assert ditto.transformed is True
    state = _state(poke_engine, _live_battle(ours, ditto), load_sets(), "", None)
    mapped = state.side_two.pokemon[0]
    moves = [move.id for move in mapped.moves if move.id != "none"]
    assert mapped.id != "ditto"
    assert mapped.types[0] == "fire"
    assert mapped.types[1] == "flying"
    assert mapped.ability == "blaze"
    assert mapped.attack == 180
    assert mapped.special_attack == 220
    assert mapped.speed == 200
    assert mapped.maxhp != 250
    assert "flamethrower" in moves
    assert "transform" not in moves
    assert state.side_two.special_attack_boost == 2
    assert mapped.item == "choicescarf"
    assert mapped.item not in {"leftovers", "charizarditex"}


def test_transformed_ditto_keeps_its_own_item_when_copying_mega_charizard() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    ours = Pokemon(6, species="charizard")
    ours._current_hp = 250
    ours._max_hp = 250
    ours.stats = {"hp": 250, "atk": 220, "def": 200, "spa": 250, "spd": 180, "spe": 210}
    ours.item = "charizarditex"
    ours.ability = "toughclaws"
    ours.mega_evolve("Charizardite X")
    ours._add_move("flareblitz")
    ours._add_move("dragonclaw")
    ditto = Pokemon(6, species="ditto")
    ditto._add_move("transform")
    ditto.transform(ours)
    ditto._current_hp = 80
    ditto._max_hp = 100
    assert ditto.item == "unknown_item"
    state = _state(poke_engine, _live_battle(ours, ditto), load_sets(), "", None)
    mapped = state.side_two.pokemon[0]
    assert mapped.id != "ditto"
    assert mapped.item == "choicescarf"
    assert mapped.item != "charizarditex"


def test_forme_log_cache_keeps_only_the_last_eight_battles() -> None:
    from geonbubot.engine import native

    native._FORME_LOGS.clear()
    battles = [
        SimpleNamespace(replay_log=f"|switch|p2a: Gengar|Gengar, L80\n|turn|{index}")
        for index in range(9)
    ]
    for battle in battles:
        native._forme_log(battle)
    assert len(native._FORME_LOGS) == 8
    assert id(battles[0]) not in native._FORME_LOGS
    assert id(battles[-1]) in native._FORME_LOGS
    native.forget_forme_log(battles[-1])
    assert id(battles[-1]) not in native._FORME_LOGS
    assert len(native._FORME_LOGS) == 7


def test_replace_maps_the_revealed_zoroark_after_illusion_breaks() -> None:
    import poke_engine
    from poke_env.battle.pokemon import Pokemon

    from geonbubot.engine.native import live_species

    # The battle object can still show the disguise on the turn Illusion breaks.
    disguise = Pokemon(6, species="gengar")
    disguise.item = "unknown_item"
    disguise.mega_evolve("Gengarite")
    battle = _live_battle(_ours_blissey(), disguise)
    battle.replay_log = "\n".join(
        [
            "|switch|p2a: Gengar|Gengar, L80",
            "|-mega|p2a: Gengar|Gengar|Gengarite",
            "|detailschange|p2a: Gengar|Gengar-Mega, L80",
            "|replace|p2a: Zoroark|Zoroark, L84",
        ]
    )
    assert live_species(disguise, battle) == "zoroark"
    state = _state(poke_engine, battle, load_sets(), "", None)
    assert state.side_two.pokemon[0].id == "zoroark"
    assert state.side_two.pokemon[0].mega_evolved is False

    zoroark = Pokemon(6, species="zoroark")
    zoroark.item = "unknown_item"
    revealed = _live_battle(_ours_blissey(), zoroark)
    revealed.replay_log = battle.replay_log
    assert live_species(zoroark, revealed) == "zoroark"


def test_pad_does_not_repeat_a_base_species_forme() -> None:
    import poke_engine

    from geonbubot.engine.native import _base_species, _pad_unrevealed

    battle = _battle()
    battle.battle_tag = "pad-base-formes"
    members: list[object] = []
    revealed = {"rotomwash", "landorus"}
    _pad_unrevealed(poke_engine, load_sets(), battle, members, revealed, 0)
    ids = [str(getattr(mon, "id", "")) for mon in members]
    assert "rotomheat" not in ids
    assert "rotomwash" not in ids
    assert "landorustherian" not in ids
    bases = [_base_species(name) for name in revealed]
    assert len(bases) == len(set(bases))


def test_unseen_team_conditions_on_a_revealed_stone_holder() -> None:
    import poke_engine

    from geonbubot.engine.native import _base_species, _is_mega_stone, _world_plans, engine_move_id

    snapshot = load_sets()
    battle = _battle()
    foe = battle.opponent_active_pokemon
    foe.species, foe.level, foe.item, foe.moves = "manectric", 78, "unknown_item", {}
    battle.opponent_team["old"] = _mon("rotomwash", 0, ("water", "electric"), ("hydropump",))
    plans = _world_plans(battle, snapshot, 3, "", joint_sets=True)
    for role, _, salt, sampled in plans:
        side = _state(
            poke_engine, battle, snapshot, "", role, salt, sampled=sampled, sample_teams=True
        ).side_two
        members = side.pokemon
        assert members[0].id == "manectric" and members[0].item == "manectite"
        assert members[1].hp == 0
        assert len({_base_species(m.id) for m in members}) == 6
        for bench in members[2:]:
            assert bench.hp > 0 and not bench.mega_evolved and not _is_mega_stone(bench.item)
            assert "electric" not in bench.types
            assert any(
                (s.item or "none") == bench.item
                and s.ability == bench.ability
                and {engine_move_id(x) for x in s.moves}
                == {m.id for m in bench.moves if m.id != "none"}
                for s in snapshot.full[bench.id]
            )


def test_sampled_visits_select_policy_but_preserve_value_records() -> None:
    from geonbubot.engine.native import mcts_pick

    a, b = ("tackle", False), ("blissey", False)

    class Pool:
        def search(self, blobs: list[str], ms: int):
            assert len(blobs) == 2
            return [
                ({a: 0.8, b: 0.3}, {}, {a: 10, b: 90}, {}),
                ({a: 0.7, b: 0.4}, {}, {a: 2, b: 8}, {}),
            ]

    battle = _battle()
    battle.active_pokemon.current_hp = 100
    battle.active_pokemon.fainted = False
    snapshot = load_sets()
    battle.opponent_active_pokemon.level = snapshot.full["golem"][0].level
    record = []
    visits = []
    assert mcts_pick(battle, snapshot, 3000, worlds=2, pool=Pool(), sample_teams=True) == a
    assert (
        mcts_pick(
            battle,
            snapshot,
            3000,
            worlds=2,
            pool=Pool(),
            sampled_visits=True,
            record=record,
            visits_record=visits,
        )
        == b
    )
    assert record[0][a] == pytest.approx(0.75)
    assert visits == [{a: 12, b: 98}]
