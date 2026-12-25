"""Protect replay helpers that do not need a live battle."""

from __future__ import annotations

from geonbubot.eval.protect_replay import (
    ProtectReplay,
    is_protect_action,
    protect_action_id,
    summarize,
)


def _row(
    *,
    live_choice: str,
    argmax: str,
    margin: float,
    worlds_prefer_protect: int,
) -> ProtectReplay:
    return ProtectReplay(
        battle="a",
        turn=3,
        won=False,
        our_species="gliscor",
        opp_species="weavile",
        our_hp=1.0,
        protect_counter=1,
        engine_protect=1,
        live_choice=live_choice,
        argmax=argmax,
        protect_score=0.03,
        second="earthquake",
        second_score=0.02,
        margin=margin,
        worlds_prefer_protect=worlds_prefer_protect,
        worlds=12,
        world_protect_scores=(0.03,),
        opponent_best="iceshard",
    )


def test_protect_action_id_parses_protect_like_orders() -> None:
    assert protect_action_id("/choose move protect") == "protect"
    assert protect_action_id("/choose move Protect") == "protect"
    assert protect_action_id("/choose move detect") == "detect"
    assert protect_action_id("/choose move kingsshield") == "kingsshield"
    assert protect_action_id("/choose move King's Shield") == "kingsshield"
    assert protect_action_id("/choose move spikyshield") == "spikyshield"
    assert protect_action_id("/choose move Spiky Shield") == "spikyshield"
    assert protect_action_id("/choose move earthquake") is None
    assert protect_action_id("/choose switch Gliscor") is None
    assert is_protect_action("/choose move detect")
    assert is_protect_action("/choose move kingsshield")
    assert is_protect_action("/choose move spikyshield")
    assert not is_protect_action("/choose move earthquake")
    assert not is_protect_action("/choose switch Gliscor")


def test_summarize_counts_argmax_against_live_choice() -> None:
    rows = [
        _row(live_choice="protect", argmax="protect", margin=0.01, worlds_prefer_protect=10),
        _row(live_choice="protect", argmax="powerwhip", margin=-0.10, worlds_prefer_protect=3),
        _row(live_choice="detect", argmax="detect", margin=0.02, worlds_prefer_protect=8),
        _row(live_choice="kingsshield", argmax="kingsshield", margin=0.04, worlds_prefer_protect=9),
        _row(live_choice="spikyshield", argmax="earthquake", margin=-0.05, worlds_prefer_protect=2),
    ]
    summary = summarize(rows)
    assert summary["clicks"] == 5
    assert summary["still_argmax"] == 3
    assert summary["argmax_rate"] == 0.6
    assert summary["mean_margin"] == sum(row.margin or 0.0 for row in rows) / 5
    assert summary["mean_worlds_prefer_protect"] == (10 + 3 + 8 + 9 + 2) / 5


def test_summarize_does_not_treat_protect_as_argmax_for_other_live_choices() -> None:
    rows = [
        _row(live_choice="detect", argmax="protect", margin=-0.01, worlds_prefer_protect=0),
        _row(live_choice="kingsshield", argmax="protect", margin=-0.02, worlds_prefer_protect=0),
        _row(live_choice="spikyshield", argmax="spikyshield", margin=0.03, worlds_prefer_protect=7),
    ]
    summary = summarize(rows)
    assert summary["still_argmax"] == 1
    assert summary["argmax_rate"] == 1 / 3
