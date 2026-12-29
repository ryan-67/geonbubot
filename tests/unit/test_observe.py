"""Damage fractions, speed order, and the battle book. No Showdown server."""

from __future__ import annotations

from geonbubot.belief.book import BattleBook
from geonbubot.belief.observe import (
    BattleMemory,
    HpMark,
    book_value,
    last_move_by,
    mover_order,
    observed_fraction,
    remember_implied_item,
    scarf_from_order,
    switch_implied_item,
    sync_book,
)
from geonbubot.models.features import ActionOption, blank_state
from geonbubot.search.duct import search


def test_damage_fraction_ignores_a_heal() -> None:
    mark = HpMark(species="snorlax", hp=80, max_hp=100)
    assert observed_fraction(mark, 55) == 0.25
    assert observed_fraction(mark, 80) is None
    assert observed_fraction(mark, 90) is None


def test_implied_item_does_not_follow_the_next_opponent() -> None:
    memory = BattleMemory(opp_species="porygon2")
    remember_implied_item(memory, "porygon2", "eviolite")
    switch_implied_item(memory, "simisear")
    assert memory.implied_item == ""
    memory.opp_species = "simisear"
    switch_implied_item(memory, "porygon2")
    assert memory.implied_item == "eviolite"


def test_scarf_when_the_slower_side_moved_first() -> None:
    assert scarf_from_order(
        our_speed=200, opp_speed=140, opponent_moved_first=True, our_paralyzed=False
    )
    assert (
        scarf_from_order(
            our_speed=100, opp_speed=140, opponent_moved_first=True, our_paralyzed=False
        )
        is False
    )
    assert (
        scarf_from_order(
            our_speed=200, opp_speed=140, opponent_moved_first=True, our_paralyzed=True
        )
        is False
    )


def test_current_turn_move_ignores_an_older_attack_after_a_switch() -> None:
    from geonbubot.belief.observe import last_move_this_turn

    log = "\n".join(
        [
            "|turn|4",
            "|move|p2a: Gengar|Shadow Ball|p1a: Snorlax",
            "|turn|5",
            "|switch|p2a: Blissey|Blissey, L80, F|100/100",
            "|move|p1a: Snorlax|Body Slam|p2a: Blissey",
            "|turn|6",
        ]
    )
    assert last_move_by(log, "p2") == "shadowball"
    assert last_move_this_turn(log, "p2") == ""
    stayed = "\n".join(
        [
            "|turn|4",
            "|move|p2a: Gengar|Shadow Ball|p1a: Snorlax",
            "|turn|5",
            "|move|p2a: Gengar|Thunderbolt|p1a: Snorlax",
            "|turn|6",
        ]
    )
    assert last_move_this_turn(stayed, "p2") == "thunderbolt"


def test_empty_item_is_not_replaced_by_the_set_item() -> None:
    from types import SimpleNamespace

    from geonbubot.agent.player import _likely_item
    from geonbubot.data.sets import load_sets

    snapshot = load_sets()
    knocked = SimpleNamespace(species="golem", item="", moves={})
    unknown = SimpleNamespace(species="golem", item="unknown_item", moves={})
    held = SimpleNamespace(species="golem", item="custapberry", moves={})
    assert _likely_item(knocked, snapshot) == ""
    assert _likely_item(held, snapshot) == "custapberry"
    assert _likely_item(unknown, snapshot) != ""


def test_log_helpers_read_the_last_turn() -> None:
    log = "\n".join(
        [
            "|turn|1",
            "|move|p2a: Golem|Earthquake|p1a: Snorlax",
            "|move|p1a: Snorlax|Body Slam|p2a: Golem",
            "|turn|2",
            "|move|p1a: Snorlax|Rest|p1a: Snorlax",
        ]
    )
    assert last_move_by(log, "p2") == "earthquake"
    assert mover_order(log) == ("p1",)


def test_book_sync_is_once_per_turn() -> None:
    book = BattleBook()
    sync_book(
        book,
        turn=3,
        weather="RainDance",
        weather_turns=2,
        our_species="snorlax",
        opp_species="golem",
        our_asleep=False,
        their_asleep=True,
        our_toxic=0,
        opp_toxic=4,
        pp_spent={"Snorlax": {"rest": 1}},
    )
    sync_book(
        book,
        turn=3,
        weather="none",
        weather_turns=0,
        our_species="snorlax",
        opp_species="golem",
        our_asleep=False,
        their_asleep=False,
        our_toxic=0,
        opp_toxic=1,
        pp_spent={"Snorlax": {"rest": 9}},
    )
    assert book.weather == "raindance"
    assert book.weather_turns == 2
    assert book.toxic_turns["golem"] == 4
    assert book.pp_spent("snorlax", "rest") == 1
    assert book.sleep_clause_blocks(target_is_ours=False)


def test_their_toxic_raises_the_leaf() -> None:
    assert book_value(our_toxic=0, opp_toxic=4) == 0.12
    assert book_value(our_toxic=2, opp_toxic=0) == -0.06


def test_sleep_clause_ranks_spore_below_a_real_move() -> None:
    from dataclasses import replace

    state = replace(blank_state(), opp_sleep_clause=True)
    spore = ActionOption(
        kind="move", name="spore", base_power=0.0, move_type="", stab=False, switch_hp=0.0
    )
    tackle = ActionOption(
        kind="move",
        name="tackle",
        base_power=40.0,
        move_type="NORMAL",
        stab=False,
        switch_hp=0.0,
    )
    blocked = search(state, [spore, tackle], search_ms=0)
    open_choice = search(replace(state, opp_sleep_clause=False), [spore, tackle], search_ms=0)
    assert blocked.index == 1
    assert blocked.scores[0] < open_choice.scores[0]
