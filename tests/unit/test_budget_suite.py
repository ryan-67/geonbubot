"""Budget-suite sampling and majority vote."""

from __future__ import annotations

from geonbubot.eval.budget_suite import majority_move, sample_positions, visit_lead


def test_majority_move_keeps_the_first_vote_on_a_tie() -> None:
    assert majority_move(["roost", "recover", "roost"]) == "roost"
    assert majority_move(["recover", "roost"]) == "recover"
    assert majority_move(["", ""]) == ""


def test_sample_positions_is_seeded_and_keeps_wins_and_losses() -> None:
    records = [
        {
            "battle": "win",
            "won": True,
            "side": "p1",
            "protocol": "|turn|1",
            "decisions": [{"turn": 1, "action": "/choose move tackle", "request": {"side": {}}}],
        },
        {
            "battle": "loss",
            "won": False,
            "side": "p1",
            "protocol": "|turn|1",
            "decisions": [
                {"turn": 1, "action": "/choose move growl", "request": {"side": {}}},
                {"turn": 2, "action": "/choose move tackle", "request": {"side": {}}},
            ],
        },
    ]
    first = sample_positions(records, size=2, seed=7)
    second = sample_positions(records, size=2, seed=7)
    assert [row["id"] for row in first] == ["p000", "p001"]
    assert [row["action"] for row in first] == [row["action"] for row in second]
    assert {row["won"] for row in sample_positions(records, size=3, seed=1)} == {True, False}


def test_visit_lead_is_the_top_share() -> None:
    assert visit_lead({}) == 0.0
    assert visit_lead({("roost", False): 3, ("recover", False): 1}) == 0.75
