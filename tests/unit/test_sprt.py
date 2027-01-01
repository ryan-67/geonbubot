"""SPRT bounds and stopping decisions."""

from __future__ import annotations

import math

from geonbubot.eval.sprt import (
    ALPHA,
    BETA,
    FIXED_GAMES,
    GAME_CAP,
    P0,
    P1,
    fixed_arm_games,
    log_likelihood_ratio,
    sprt_bounds,
    sprt_decision,
)


def test_official_bounds_match_the_error_rates() -> None:
    lower, upper = sprt_bounds(alpha=ALPHA, beta=BETA)
    assert math.isclose(upper, math.log((1.0 - BETA) / ALPHA))
    assert math.isclose(lower, math.log(BETA / (1.0 - ALPHA)))
    assert upper > 0.0 > lower


def test_no_games_continues() -> None:
    state = sprt_decision(0, 0)
    assert state.decision == "continue"
    assert state.llr == 0.0


def test_a_long_win_streak_accepts_the_higher_rate() -> None:
    wins = 0
    state = sprt_decision(0, 0)
    while state.decision == "continue":
        wins += 1
        state = sprt_decision(wins, wins)
    assert state.decision == "accept"
    assert state.games < GAME_CAP
    assert state.llr >= sprt_bounds()[1]


def test_a_long_loss_streak_rejects_the_higher_rate() -> None:
    games = 0
    state = sprt_decision(0, 0)
    while state.decision == "continue":
        games += 1
        state = sprt_decision(0, games)
    assert state.decision == "reject"
    assert state.llr <= sprt_bounds()[0]


def test_an_even_record_stops_at_the_cap_without_accepting() -> None:
    state = sprt_decision(GAME_CAP // 2, GAME_CAP)
    assert state.decision == "cap"
    assert state.llr < sprt_bounds()[1]
    assert state.llr > sprt_bounds()[0]


def test_likelihood_uses_the_stated_rates() -> None:
    assert P0 == 0.50
    assert P1 == 0.56
    one_win = log_likelihood_ratio(1, 1)
    assert math.isclose(one_win, math.log(P1 / P0))


def test_fixed_mode_is_two_hundred_games_per_arm() -> None:
    assert fixed_arm_games("fixed") == FIXED_GAMES == 200
