"""Fidelity checks for the optional gen6 poke-engine build."""

from __future__ import annotations

import pytest

from geonbubot.engine.bridge import engine_available, scripted_damage
from geonbubot.models.features import ActionOption, blank_state, move_option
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


def test_search_switches_into_an_immunity() -> None:
    from dataclasses import replace

    state = replace(
        blank_state(),
        our_hp=0.8,
        opp_hp=1.0,
        our_species="blissey",
        opp_species="golem",
        our_speed=40,
        opp_speed=200,
    )
    stay = move_option("softboiled", ("rock", "ground"))
    switch = ActionOption(
        kind="switch",
        name="charizard",
        base_power=0.0,
        move_type="",
        stab=False,
        switch_hp=1.0,
        switch_types=("fire", "flying"),
        switch_moves=("flamethrower", "roost"),
        switch_speed=200.0,
    )
    choice = search(
        state,
        [stay, switch],
        opponent_moves=(move_option("earthquake", ("normal",)),),
        our_types=("normal",),
        search_ms=1500,
    )
    assert choice.source.startswith("engine-depth-")
    assert choice.index == 1


def test_opponent_switch_into_a_flying_type_lowers_earthquake() -> None:
    from dataclasses import replace

    state = replace(
        blank_state(),
        our_species="golem",
        opp_species="snorlax",
        our_speed=120,
        opp_speed=40,
    )
    earthquake = move_option("earthquake", ("normal",))
    flying = ActionOption(
        kind="switch",
        name="charizard",
        base_power=0.0,
        move_type="",
        stab=False,
        switch_hp=1.0,
        switch_types=("fire", "flying"),
        switch_moves=("flamethrower", "roost"),
        switch_speed=200.0,
    )
    threat = (move_option("bodyslam", ("rock", "ground")),)

    def score(switches: tuple[ActionOption, ...]) -> float:
        choice = search(
            state,
            [earthquake],
            opponent_moves=threat,
            opponent_switches=switches,
            our_types=("rock", "ground"),
            search_ms=900,
        )
        assert choice.source.startswith("engine-depth-")
        return choice.scores[0]

    assert score((flying,)) < score(())


def test_choice_band_makes_staying_in_worse() -> None:
    from dataclasses import replace

    base = replace(
        blank_state(),
        our_hp=1.0,
        opp_hp=1.0,
        our_species="snorlax",
        opp_species="golem",
        our_speed=40,
        opp_speed=200,
    )
    stay = move_option("swordsdance", ("rock", "ground"))
    threat = (move_option("tackle", ("normal",)),)

    def score(item: str) -> float:
        choice = search(
            replace(base, opp_item=item),
            [stay],
            opponent_moves=threat,
            our_types=("normal",),
            search_ms=800,
        )
        assert choice.source.startswith("engine-depth-")
        return choice.scores[0]

    assert score("choiceband") < score("leftovers")


def test_status_names_do_not_crash_the_engine() -> None:
    from dataclasses import replace

    state = replace(
        blank_state(),
        our_status="psn",
        opp_status="brn",
        our_species="charizard",
        opp_species="blastoise",
    )
    choice = search(
        state,
        [move_option("flamethrower", ("water",))],
        opponent_moves=(move_option("scald", ("fire", "flying")),),
        our_types=("fire", "flying"),
        search_ms=400,
    )
    assert choice.source.startswith("engine-depth-")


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


def _plain(ident: str, moves: tuple[str, ...], **kwargs: object) -> object:
    import poke_engine

    types = kwargs.pop("types", ("normal", "typeless"))
    return poke_engine.Pokemon(
        id=ident,
        level=80,
        types=types,
        base_types=types,
        hp=int(kwargs.pop("hp", 200)),
        maxhp=int(kwargs.pop("maxhp", 200)),
        ability="none",
        item="none",
        nature="serious",
        attack=int(kwargs.pop("attack", 100)),
        defense=100,
        special_attack=int(kwargs.pop("special_attack", 100)),
        special_defense=100,
        speed=int(kwargs.pop("speed", 100)),
        status=str(kwargs.pop("status", "none")),
        sleep_turns=int(kwargs.pop("sleep_turns", 0)),
        rest_turns=int(kwargs.pop("rest_turns", 0)),
        moves=[poke_engine.Move(id=move, pp=16) for move in moves],
    )


def test_gen6_engine_honors_wish_future_sight_and_yawn() -> None:
    import poke_engine

    healer = _plain("chansey", ("tackle", "softboiled", "wish", "protect"), hp=100, maxhp=200)
    wall = _plain("blissey", ("tackle", "softboiled", "wish", "protect"))
    wished = poke_engine.State(
        side_one=poke_engine.Side(pokemon=[healer], wish=(1, 80)),
        side_two=poke_engine.Side(pokemon=[wall]),
    )
    healed = wished.apply_instructions(
        poke_engine.generate_instructions(wished, "tackle", "tackle")[0]
    )
    bare = poke_engine.State(
        side_one=poke_engine.Side(pokemon=[healer]),
        side_two=poke_engine.Side(pokemon=[wall]),
    )
    unhealed = bare.apply_instructions(
        poke_engine.generate_instructions(bare, "tackle", "tackle")[0]
    )
    assert healed.side_one.pokemon[0].hp > unhealed.side_one.pokemon[0].hp

    seer = _plain(
        "espeon",
        ("futuresight", "psychic", "calmmind", "protect"),
        types=("psychic", "typeless"),
        special_attack=180,
    )
    target = _plain("snorlax", ("tackle", "bodyslam", "rest", "protect"), hp=300, maxhp=300)
    pending = poke_engine.State(
        side_one=poke_engine.Side(pokemon=[seer], future_sight=(1, "0")),
        side_two=poke_engine.Side(pokemon=[target]),
    )
    hit = pending.apply_instructions(
        poke_engine.generate_instructions(pending, "calmmind", "tackle")[0]
    )
    assert hit.side_two.pokemon[0].hp < 300

    yawned = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[healer],
            volatile_statuses={"yawn"},
            volatile_status_durations=poke_engine.VolatileStatusDurations(yawn=1),
        ),
        side_two=poke_engine.Side(pokemon=[wall]),
    )
    slept = yawned.apply_instructions(
        poke_engine.generate_instructions(yawned, "tackle", "tackle")[0]
    )
    assert "sleep" in str(slept.side_one.pokemon[0].status).lower()


def test_gen6_engine_honors_taunt_duration_substitute_hp_and_clocks() -> None:
    import poke_engine

    mon = _plain("umbreon", ("recover", "tackle", "wish", "protect"))
    foe = _plain("snorlax", ("tackle", "bodyslam", "rest", "protect"))
    taunted = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[mon],
            volatile_statuses={"taunt"},
            volatile_status_durations=poke_engine.VolatileStatusDurations(taunt=0),
        ),
        side_two=poke_engine.Side(pokemon=[foe]),
    )
    choices = {row.move_choice for row in poke_engine.mcts(taunted, 40, 0, 1).s1}
    assert "recover" not in choices
    assert "tackle" in choices

    sub = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[
                _plain(
                    "gliscor",
                    ("earthquake", "protect", "toxic", "substitute"),
                    hp=200,
                    maxhp=280,
                    types=("ground", "flying"),
                )
            ],
            volatile_statuses={"substitute"},
            substitute_health=70,
        ),
        side_two=poke_engine.Side(
            pokemon=[
                _plain(
                    "weavile",
                    ("iceshard", "knockoff", "nightslash", "protect"),
                    attack=180,
                    speed=180,
                    types=("dark", "ice"),
                )
            ]
        ),
    )
    blocked = sub.apply_instructions(
        poke_engine.generate_instructions(sub, "earthquake", "iceshard")[0]
    )
    assert blocked.side_one.pokemon[0].hp == 200

    toxic = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[
                _plain(
                    "snorlax",
                    ("bodyslam", "earthquake", "rest", "protect"),
                    hp=320,
                    maxhp=320,
                    status="toxic",
                )
            ],
            side_conditions=poke_engine.SideConditions(toxic_count=2),
        ),
        side_two=poke_engine.Side(pokemon=[foe]),
    )
    after = toxic.apply_instructions(
        poke_engine.generate_instructions(toxic, "bodyslam", "tackle")[0]
    )
    fresh = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[
                _plain(
                    "snorlax",
                    ("bodyslam", "earthquake", "rest", "protect"),
                    hp=320,
                    maxhp=320,
                    status="toxic",
                )
            ],
            side_conditions=poke_engine.SideConditions(toxic_count=0),
        ),
        side_two=poke_engine.Side(pokemon=[foe]),
    )
    light = fresh.apply_instructions(
        poke_engine.generate_instructions(fresh, "bodyslam", "tackle")[0]
    )
    assert after.side_one.pokemon[0].hp < light.side_one.pokemon[0].hp

    rested = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[
                _plain(
                    "snorlax",
                    ("bodyslam", "earthquake", "rest", "sleeptalk"),
                    status="sleep",
                    rest_turns=1,
                )
            ]
        ),
        side_two=poke_engine.Side(pokemon=[foe]),
    )
    woke = rested.apply_instructions(
        poke_engine.generate_instructions(rested, "bodyslam", "tackle")[0]
    )
    assert "sleep" not in str(woke.side_one.pokemon[0].status).lower()


def test_disable_and_torment_volatiles_are_not_enforced() -> None:
    import poke_engine

    moves = [
        poke_engine.Move(id=move, pp=16)
        for move in ("shadowball", "sludgebomb", "thunderbolt", "protect")
    ]
    attacker = poke_engine.Pokemon(
        id="gengar",
        level=80,
        types=("ghost", "poison"),
        base_types=("ghost", "poison"),
        hp=200,
        maxhp=200,
        ability="none",
        item="none",
        nature="serious",
        special_attack=180,
        speed=150,
        moves=moves,
    )
    foe = _plain("snorlax", ("tackle", "bodyslam", "rest", "protect"))
    disabled = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[attacker],
            volatile_statuses={"disable"},
            last_used_move="move:0",
        ),
        side_two=poke_engine.Side(pokemon=[foe]),
    )
    choices = {row.move_choice for row in poke_engine.mcts(disabled, 40, 0, 1).s1}
    assert "shadowball" in choices
    flagged = poke_engine.Pokemon(
        id="gengar",
        level=80,
        types=("ghost", "poison"),
        base_types=("ghost", "poison"),
        hp=200,
        maxhp=200,
        ability="none",
        item="none",
        nature="serious",
        special_attack=180,
        speed=150,
        moves=[
            poke_engine.Move(id=move, pp=16, disabled=move == "shadowball")
            for move in ("shadowball", "sludgebomb", "thunderbolt", "protect")
        ],
    )
    locked = poke_engine.State(
        side_one=poke_engine.Side(pokemon=[flagged], last_used_move="move:0"),
        side_two=poke_engine.Side(pokemon=[foe]),
    )
    locked_choices = {row.move_choice for row in poke_engine.mcts(locked, 40, 0, 1).s1}
    assert "shadowball" not in locked_choices


def test_rest_sleep_sends_rest_turns_without_sleep_turns() -> None:
    import poke_engine

    from geonbubot.data.sets import load_sets
    from geonbubot.engine.native import _state

    battle = _rest_battle()
    state = _state(poke_engine, battle, load_sets(), "", None)
    mon = state.side_one.pokemon[0]
    assert str(mon.status).lower() == "sleep"
    assert mon.rest_turns == 3
    assert mon.sleep_turns == 0
    woke_path = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[
                _plain(
                    "snorlax",
                    ("bodyslam", "earthquake", "rest", "sleeptalk"),
                    status="sleep",
                    rest_turns=1,
                    sleep_turns=0,
                )
            ]
        ),
        side_two=poke_engine.Side(
            pokemon=[_plain("chansey", ("tackle", "softboiled", "wish", "protect"))]
        ),
    )
    woke = woke_path.apply_instructions(
        poke_engine.generate_instructions(woke_path, "bodyslam", "tackle")[0]
    )
    assert "sleep" not in str(woke.side_one.pokemon[0].status).lower()


def _rest_battle() -> object:
    from types import SimpleNamespace

    snorlax = SimpleNamespace(
        species="snorlax",
        current_hp=340,
        max_hp=400,
        current_hp_fraction=0.85,
        fainted=False,
        level=80,
        types=("normal", "typeless"),
        item=None,
        ability=None,
        status="slp",
        status_counter=0,
        boosts={},
        stats={"hp": 400, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
        moves={"bodyslam": SimpleNamespace(id="bodyslam", current_pp=16)},
        last_move=SimpleNamespace(id="rest"),
        protect_counter=0,
        effects={},
    )
    breloom = SimpleNamespace(
        species="breloom",
        current_hp=250,
        max_hp=250,
        current_hp_fraction=1.0,
        fainted=False,
        level=80,
        types=("grass", "fighting"),
        item=None,
        ability=None,
        status=None,
        boosts={},
        stats={"hp": 250, "atk": 100, "def": 100, "spa": 100, "spd": 100, "spe": 100},
        moves={"machpunch": SimpleNamespace(id="machpunch", current_pp=16)},
        last_move=None,
        protect_counter=0,
        effects={},
    )
    return SimpleNamespace(
        active_pokemon=snorlax,
        opponent_active_pokemon=breloom,
        team={"a": snorlax},
        opponent_team={"b": breloom},
        side_conditions={},
        opponent_side_conditions={},
        weather=None,
        fields={},
        turn=2,
        player_role="p1",
        replay_log="\n".join(
            [
                "|switch|p1a: Snorlax|Snorlax, L80, F|200/400",
                "|switch|p2a: Breloom|Breloom, L80, F|250/250",
                "|turn|1",
                "|move|p1a: Snorlax|Rest",
                "|-status|p1a: Snorlax|slp|[from] move: Rest",
                "|-heal|p1a: Snorlax|400/400 slp|[from] move: Rest",
                "|turn|2",
            ]
        ),
    )
