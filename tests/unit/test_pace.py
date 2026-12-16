"""Move pacing stays off unless a caller asks for it."""

from __future__ import annotations

from geonbubot.agent.player import think_delay


def test_eval_pace_is_instant() -> None:
    assert think_delay(1, 0.0) == 0.0
    assert think_delay(12, -1.0) == 0.0


def test_paced_delay_stays_inside_the_band() -> None:
    delays = [think_delay(turn, 1.5) for turn in range(1, 11)]
    assert min(delays) == 1.5 * 0.6
    assert max(delays) == 1.5 * 1.0
