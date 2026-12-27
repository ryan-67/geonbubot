"""Replay-log clocks parsed once per turn."""

from __future__ import annotations

import logging
from types import SimpleNamespace

from poke_env.battle import Battle

from geonbubot.engine.native import _parse_turn


def _parse_messages(messages: list[list[str]]) -> Battle:
    battle = Battle("battle-gen6randombattle-parse", "probe", logging.getLogger("parse"), gen=6)
    for message in messages:
        battle.parse_message(message)
    battle.replay_log = battle._build_replay_log()
    battle.player_role = "p1"
    return battle


_OPEN = [
    ["", "player", "p1", "probe", "", ""],
    ["", "player", "p2", "opp", "", ""],
    ["", "switch", "p1a: Vaporeon", "Vaporeon, L80, F", "300/300"],
    ["", "switch", "p2a: Espeon", "Espeon, L80, F", "250/250"],
    ["", "turn", "1"],
]


def _after(*rows: list[str]) -> list[list[str]]:
    return [*_OPEN, *rows]


def test_wish_pending_survives_the_next_request() -> None:
    battle = _parse_messages(
        _after(
            ["", "move", "p1a: Vaporeon", "Wish"],
            ["", "-start", "p1a: Vaporeon", "move: Wish"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "220/300"],
            ["", "turn", "2"],
        )
    )
    parsed = _parse_turn(battle)
    assert parsed.our.wish_pending is True
    assert parsed.our.wish_user == "vaporeon"
    assert parsed.opp.wish_pending is False


def test_wish_clears_after_the_heal() -> None:
    battle = _parse_messages(
        _after(
            ["", "move", "p1a: Vaporeon", "Wish"],
            ["", "-start", "p1a: Vaporeon", "move: Wish"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "220/300"],
            ["", "turn", "2"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "140/300"],
            ["", "-heal", "p1a: Vaporeon", "290/300", "[from] move: Wish"],
            ["", "turn", "3"],
        )
    )
    parsed = _parse_turn(battle)
    assert parsed.our.wish_pending is False


def test_future_sight_turns_follow_the_target_counter() -> None:
    first = _parse_messages(
        _after(
            ["", "move", "p2a: Espeon", "Future Sight"],
            ["", "-start", "p1a: Vaporeon", "Future Sight"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "180/250"],
            ["", "turn", "2"],
        )
    )
    parsed = _parse_turn(first)
    assert parsed.opp.future_sight_turns == 2
    assert parsed.opp.future_sight_user == "espeon"
    assert parsed.our.future_sight_turns == 0

    second = _parse_messages(
        _after(
            ["", "move", "p2a: Espeon", "Future Sight"],
            ["", "-start", "p1a: Vaporeon", "Future Sight"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "180/250"],
            ["", "turn", "2"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "110/250"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "220/300"],
            ["", "turn", "3"],
        )
    )
    later = _parse_turn(second)
    assert later.opp.future_sight_turns == 1


def test_yawn_and_taunt_durations_from_the_request() -> None:
    yawn = _parse_messages(
        _after(
            ["", "move", "p2a: Espeon", "Yawn"],
            ["", "-start", "p1a: Vaporeon", "move: Yawn"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "180/250"],
            ["", "turn", "2"],
        )
    )
    parsed = _parse_turn(yawn)
    assert parsed.our.yawn is True

    taunt = _parse_messages(
        _after(
            ["", "move", "p2a: Espeon", "Taunt"],
            ["", "-start", "p1a: Vaporeon", "move: Taunt"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "180/250"],
            ["", "turn", "2"],
        )
    )
    locked = _parse_turn(taunt)
    assert locked.our.taunt_duration == 0


def test_disable_records_the_named_move() -> None:
    battle = _parse_messages(
        _after(
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "180/250"],
            ["", "move", "p2a: Espeon", "Disable"],
            ["", "-start", "p1a: Vaporeon", "Disable", "Scald"],
            ["", "turn", "2"],
        )
    )
    parsed = _parse_turn(battle)
    assert parsed.our.disable is True
    assert parsed.our.disable_move == "scald"


def test_substitute_hit_is_kept_until_the_doll_breaks() -> None:
    battle = _parse_messages(
        _after(
            ["", "move", "p1a: Vaporeon", "Substitute"],
            ["", "-start", "p1a: Vaporeon", "Substitute"],
            ["", "-damage", "p1a: Vaporeon", "225/300"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-activate", "p1a: Vaporeon", "Substitute"],
            ["", "turn", "2"],
        )
    )
    parsed = _parse_turn(battle)
    assert parsed.our.substitute_hit is True


def test_rest_sleep_is_tracked_for_the_active_slot() -> None:
    battle = _parse_messages(
        [
            ["", "player", "p1", "probe", "", ""],
            ["", "player", "p2", "opp", "", ""],
            ["", "switch", "p1a: Snorlax", "Snorlax, L80, F", "200/400"],
            ["", "switch", "p2a: Breloom", "Breloom, L80, F", "250/250"],
            ["", "turn", "1"],
            ["", "move", "p1a: Snorlax", "Rest"],
            ["", "-status", "p1a: Snorlax", "slp", "[from] move: Rest"],
            ["", "-heal", "p1a: Snorlax", "400/400 slp", "[from] move: Rest"],
            ["", "move", "p2a: Breloom", "Mach Punch"],
            ["", "-damage", "p1a: Snorlax", "340/400 slp"],
            ["", "turn", "2"],
        ]
    )
    parsed = _parse_turn(battle)
    assert parsed.our.rest_sleep is True
    assert parsed.our_last_move == "rest"


def test_future_sight_clears_on_end_and_expires_after_three_turns() -> None:
    landed = _parse_messages(
        _after(
            ["", "move", "p2a: Espeon", "Future Sight"],
            ["", "-start", "p1a: Vaporeon", "move: Future Sight"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "180/250"],
            ["", "turn", "2"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "110/250"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "220/300"],
            ["", "turn", "3"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "-damage", "p2a: Espeon", "40/250"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "140/300"],
            ["", "-end", "p1a: Vaporeon", "move: Future Sight"],
            ["", "-damage", "p1a: Vaporeon", "40/300"],
            ["", "turn", "4"],
        )
    )
    cleared = _parse_turn(landed)
    assert cleared.opp.future_sight_turns == 0

    stale = SimpleNamespace(
        player_role="p1",
        turn=5,
        weather=None,
        replay_log="\n".join(
            [
                "|turn|1",
                "|move|p2a: Espeon|Future Sight",
                "|turn|5",
            ]
        ),
        active_pokemon=SimpleNamespace(effects={}, species="vaporeon"),
        opponent_active_pokemon=SimpleNamespace(effects={}, species="espeon"),
    )
    expired = _parse_turn(stale)
    assert expired.opp.future_sight_turns == 0


def test_wish_fails_and_expires_without_a_heal() -> None:
    failed = _parse_messages(
        _after(
            ["", "move", "p1a: Vaporeon", "Wish"],
            ["", "-fail", "p1a: Vaporeon"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "-damage", "p1a: Vaporeon", "220/300"],
            ["", "turn", "2"],
        )
    )
    assert _parse_turn(failed).our.wish_pending is False

    expired = _parse_messages(
        _after(
            ["", "move", "p1a: Vaporeon", "Wish"],
            ["", "-start", "p1a: Vaporeon", "move: Wish"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "turn", "2"],
            ["", "move", "p1a: Vaporeon", "Scald"],
            ["", "move", "p2a: Espeon", "Psychic"],
            ["", "turn", "3"],
        )
    )
    assert _parse_turn(expired).our.wish_pending is False


def test_rest_sleep_tracks_species_not_the_active_slot() -> None:
    battle = _parse_messages(
        [
            ["", "player", "p1", "probe", "", ""],
            ["", "player", "p2", "opp", "", ""],
            ["", "switch", "p1a: Snorlax", "Snorlax, L80, F", "200/400"],
            ["", "switch", "p2a: Breloom", "Breloom, L80, F", "250/250"],
            ["", "turn", "1"],
            ["", "move", "p2a: Breloom", "Spore"],
            ["", "-status", "p1a: Snorlax", "slp"],
            ["", "turn", "2"],
            ["", "switch", "p1a: Blissey", "Blissey, L80, F", "400/400"],
            ["", "move", "p2a: Breloom", "Mach Punch"],
            ["", "-damage", "p1a: Blissey", "360/400"],
            ["", "turn", "3"],
            ["", "move", "p1a: Blissey", "Rest"],
            ["", "-fail", "p1a: Blissey"],
            ["", "turn", "4"],
            ["", "move", "p1a: Blissey", "Rest"],
            ["", "-status", "p1a: Blissey", "slp", "[from] move: Rest"],
            ["", "-heal", "p1a: Blissey", "400/400 slp", "[from] move: Rest"],
            ["", "turn", "5"],
            ["", "switch", "p1a: Snorlax", "Snorlax, L80, F", "340/400 slp"],
            ["", "turn", "6"],
        ]
    )
    parsed = _parse_turn(battle)
    assert "snorlax" not in parsed.our.rest_sleep_species
    assert "blissey" in parsed.our.rest_sleep_species
    assert parsed.our.rest_sleep is False

    cured = _parse_messages(
        [
            ["", "player", "p1", "probe", "", ""],
            ["", "player", "p2", "opp", "", ""],
            ["", "switch", "p1a: Blissey", "Blissey, L80, F", "200/400"],
            ["", "switch", "p2a: Breloom", "Breloom, L80, F", "250/250"],
            ["", "turn", "1"],
            ["", "move", "p1a: Blissey", "Rest"],
            ["", "-status", "p1a: Blissey", "slp", "[from] move: Rest"],
            ["", "-heal", "p1a: Blissey", "400/400 slp", "[from] move: Rest"],
            ["", "turn", "2"],
            ["", "-curestatus", "p1a: Blissey", "slp", "[msg]"],
            ["", "turn", "3"],
        ]
    )
    assert "blissey" not in _parse_turn(cured).our.rest_sleep_species


def test_parse_turn_still_reads_last_move_after_a_switch() -> None:
    battle = SimpleNamespace(
        player_role="p1",
        turn=2,
        weather=None,
        replay_log="\n".join(
            [
                "|move|p2a: Golem|Earthquake",
                "|switch|p2a: Blissey|Blissey, L80, F|100/100",
            ]
        ),
        active_pokemon=SimpleNamespace(effects={}, species="charizard"),
        opponent_active_pokemon=SimpleNamespace(effects={}, species="blissey"),
    )
    parsed = _parse_turn(battle)
    assert parsed.opp_last_move == ""
