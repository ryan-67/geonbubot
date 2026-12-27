"""Protect replay helpers that do not need a live battle."""

from __future__ import annotations

from geonbubot.eval.protect_replay import (
    ProtectReplay,
    best_status_or_setup,
    counterfactual_flipped,
    curated_protect_positions,
    gate_opponent_root,
    is_protect_action,
    opponent_line_kind,
    protect_action_id,
    summarize,
    top_visit_line,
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
    assert protect_action_id("/choose move protect mega") == "protect"
    assert protect_action_id("/choose move Protect mega") == "protect"
    assert protect_action_id("/choose move protectmega") == "protect"
    assert protect_action_id("/choose move detect mega") == "detect"
    assert protect_action_id("protect mega") == "protect"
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


def test_opponent_line_kind_separates_damage_status_setup_and_switch() -> None:
    assert opponent_line_kind("iceshard") == "damaging"
    assert opponent_line_kind("Ice Shard") == "damaging"
    assert opponent_line_kind("thunderbolt") == "damaging"
    assert opponent_line_kind("uturn") == "damaging"
    assert opponent_line_kind("hiddenpowerice60") == "damaging"
    assert opponent_line_kind("toxic") == "status"
    assert opponent_line_kind("stealthrock") == "status"
    assert opponent_line_kind("substitute") == "status"
    assert opponent_line_kind("switcheroo") == "status"
    assert opponent_line_kind("swordsdance") == "setup"
    assert opponent_line_kind("calmmind") == "setup"
    assert opponent_line_kind("switch weavile") == "switch"
    assert opponent_line_kind("weavile") == "switch"
    assert opponent_line_kind("none") == "other"


def test_top_visit_line_reports_share_total_and_kind() -> None:
    line = top_visit_line(
        {
            ("iceshard", False): 70,
            ("swordsdance", False): 20,
            ("weavile", False): 10,
        }
    )
    assert line.move == "iceshard"
    assert line.visits == 70
    assert line.total_visits == 100
    assert line.visit_share == 0.7
    assert line.kind == "damaging"

    setup = top_visit_line({("calmmind", False): 9, ("thunderbolt", False): 1})
    assert setup.kind == "setup"
    assert setup.visit_share == 0.9

    empty = top_visit_line({})
    assert empty.move == ""
    assert empty.total_visits == 0
    assert empty.kind == "other"


def test_best_status_or_setup_prefers_visits_then_average() -> None:
    picked = best_status_or_setup(
        {("iceshard", False): 80, ("toxic", False): 5, ("swordsdance", False): 12},
        {("toxic", False): 0.9, ("swordsdance", False): 0.1},
    )
    assert picked == ("swordsdance", "setup")
    assert best_status_or_setup({("iceshard", False): 10, ("knockoff", False): 4}) is None


def test_counterfactual_reporting_and_gate() -> None:
    assert counterfactual_flipped(0.01, 0.02)
    assert not counterfactual_flipped(0.03, 0.02)
    assert not counterfactual_flipped(None, 0.02)
    rows = [
        {
            "protect_is_argmax": True,
            "damaging_root": True,
            "counterfactual": {"flipped": True},
        },
        {
            "protect_is_argmax": True,
            "damaging_root": True,
            "counterfactual": {"flipped": True},
        },
        {
            "protect_is_argmax": True,
            "damaging_root": True,
            "counterfactual": {"flipped": True},
        },
        {
            "protect_is_argmax": True,
            "damaging_root": False,
            "counterfactual": {"flipped": False},
        },
        {
            "protect_is_argmax": False,
            "damaging_root": True,
            "counterfactual": {"flipped": True},
        },
    ]
    gate = gate_opponent_root(rows)
    assert gate["eligible"] == 4
    assert gate["damaging_root"] == 3
    assert gate["flipped"] == 3
    assert gate["damaging_rate"] == 0.75
    assert gate["flip_rate"] == 0.75
    assert gate["damaging_gate"] == "FAIL"
    assert gate["flip_gate"] == "FAIL"
    assert gate["passed"] is False

    passing = [
        {
            "protect_is_argmax": True,
            "damaging_root": True,
            "counterfactual": {"flipped": True},
        }
        for _ in range(4)
    ]
    passed = gate_opponent_root(passing)
    assert passed["damaging_gate"] == "PASS"
    assert passed["flip_gate"] == "PASS"
    assert passed["passed"] is True


def test_curated_positions_use_species_base_stats() -> None:
    rows = curated_protect_positions()
    gliscor = rows[0]["battle"].active_pokemon
    weavile = rows[0]["battle"].opponent_active_pokemon
    vaporeon = rows[3]["battle"].active_pokemon
    raikou = rows[3]["battle"].opponent_active_pokemon
    assert gliscor.base_stats == {
        "hp": 75,
        "atk": 95,
        "def": 125,
        "spa": 45,
        "spd": 75,
        "spe": 95,
    }
    assert weavile.base_stats["spe"] == 125
    assert vaporeon.base_stats["hp"] == 130
    assert raikou.base_stats["spa"] == 115
    assert gliscor.base_stats != weavile.base_stats
