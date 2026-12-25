"""Protect replay helpers that do not need a live battle."""

from __future__ import annotations

from geonbubot.eval.protect_replay import ProtectReplay, is_protect_action, summarize


def test_protect_action_detects_choose_orders() -> None:
    assert is_protect_action("/choose move protect")
    assert is_protect_action("/choose move Protect")
    assert is_protect_action("/choose move detect")
    assert is_protect_action("/choose move kingsshield")
    assert not is_protect_action("/choose move earthquake")
    assert not is_protect_action("/choose switch Gliscor")


def test_summarize_counts_argmax_and_margin() -> None:
    rows = [
        ProtectReplay(
            battle="a",
            turn=3,
            won=False,
            our_species="gliscor",
            opp_species="weavile",
            our_hp=1.0,
            protect_counter=1,
            engine_protect=1,
            live_choice="protect",
            argmax="protect",
            protect_score=0.03,
            second="earthquake",
            second_score=0.02,
            margin=0.01,
            worlds_prefer_protect=10,
            worlds=12,
            world_protect_scores=(0.03,),
            opponent_best="iceshard",
        ),
        ProtectReplay(
            battle="b",
            turn=4,
            won=False,
            our_species="ferrothorn",
            opp_species="alakazam",
            our_hp=0.4,
            protect_counter=0,
            engine_protect=0,
            live_choice="protect",
            argmax="powerwhip",
            protect_score=0.10,
            second="powerwhip",
            second_score=0.20,
            margin=-0.10,
            worlds_prefer_protect=3,
            worlds=12,
            world_protect_scores=(0.10,),
            opponent_best="psychic",
        ),
    ]
    summary = summarize(rows)
    assert summary["clicks"] == 2
    assert summary["still_argmax"] == 1
    assert summary["argmax_rate"] == 0.5
    assert summary["mean_margin"] == (0.01 + -0.10) / 2
    assert summary["mean_worlds_prefer_protect"] == 6.5
