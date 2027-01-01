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
    league_promoted,
    log_likelihood_ratio,
    simulate_sprt,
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


def test_a_record_inside_the_bounds_stops_at_the_cap_without_accepting() -> None:
    # An even record at this cap has already crossed the reject bound.
    wins = 472
    state = sprt_decision(wins, GAME_CAP)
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


def test_a_400_game_cap_misses_the_realized_error_rates() -> None:
    null = simulate_sprt(0.50, cap=400, trials=4000, seed=7)
    alt = simulate_sprt(0.56, cap=400, trials=4000, seed=8)
    assert null.accept < 0.05
    assert 1.0 - alt.accept > 0.10
    assert null.capped > 0.20


def test_the_chosen_cap_meets_the_realized_error_rates() -> None:
    assert GAME_CAP == 890
    null = simulate_sprt(P0, cap=GAME_CAP, trials=8000, seed=7)
    alt = simulate_sprt(P1, cap=GAME_CAP, trials=8000, seed=8)
    assert null.accept <= 0.05
    assert 1.0 - alt.accept <= 0.10


def test_promotion_requires_an_sprt_accept() -> None:
    assert league_promoted(mode="sprt", decision="accept", head_to_head_high=0.80)
    assert not league_promoted(mode="sprt", decision="reject", head_to_head_high=0.80)
    assert not league_promoted(mode="sprt", decision="cap", head_to_head_high=0.80)
    assert not league_promoted(mode="fixed", decision="accept", head_to_head_high=0.80)
    assert not league_promoted(mode="sprt", decision="accept", head_to_head_high=0.49)
