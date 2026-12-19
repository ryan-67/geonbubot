"""Action categories and a tiny holdout fit."""

from __future__ import annotations

from geonbubot.train.learn import OpponentRow, category_of, train_opponent


def test_category_of_separates_setup_heal_hazard_and_switches() -> None:
    assert category_of("Swords Dance", revealed=False, switched=False) == "setup"
    assert category_of("Roost", revealed=False, switched=False) == "heal"
    assert category_of("Stealth Rock", revealed=False, switched=False) == "hazard"
    assert category_of("Earthquake", revealed=False, switched=False) == "attack"
    assert category_of("", revealed=True, switched=True) == "switch_revealed"
    assert category_of("", revealed=False, switched=True) == "switch_unrevealed"


def test_opponent_holdout_reports_accuracy() -> None:
    rows = [
        OpponentRow(f"g{index}", "pikachu", tuple([0.1] * 46), 0 if index % 2 == 0 else 3)
        for index in range(20)
    ]
    _model, metrics = train_opponent(rows, epochs=1)
    assert metrics.rows == 20
    assert metrics.holdout_rows > 0
    assert 0.0 <= metrics.holdout_accuracy <= 1.0
    assert 0.0 <= metrics.baseline_accuracy <= 1.0
