"""Sequential probability ratio test for a promotion match.

The official promotion rule tests a challenger's win rate against Foul
Play. ``H0`` is ``p = 0.50``. ``H1`` is ``p = 0.56``. Both error rates
are 0.05. A match stops when the log-likelihood ratio crosses a bound,
or when it reaches the game cap.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

P0 = 0.50
P1 = 0.56
ALPHA = 0.05
BETA = 0.05
GAME_CAP = 400
FIXED_GAMES = 200

Decision = Literal["accept", "reject", "continue", "cap"]


@dataclass(frozen=True)
class SprtState:
    """One look at a sequential match."""

    games: int
    wins: int
    llr: float
    decision: Decision


def sprt_bounds(*, alpha: float = ALPHA, beta: float = BETA) -> tuple[float, float]:
    """Return ``(lower, upper)`` log-likelihood bounds."""
    if not 0.0 < alpha < 1.0 or not 0.0 < beta < 1.0:
        raise ValueError("alpha and beta must be between 0 and 1")
    lower = math.log(beta / (1.0 - alpha))
    upper = math.log((1.0 - beta) / alpha)
    return lower, upper


def log_likelihood_ratio(
    wins: int,
    games: int,
    *,
    p0: float = P0,
    p1: float = P1,
) -> float:
    """Bernoulli log-likelihood ratio of ``p1`` against ``p0``."""
    if games < 0 or wins < 0 or wins > games:
        raise ValueError("wins must be between 0 and games")
    if not 0.0 < p0 < 1.0 or not 0.0 < p1 < 1.0:
        raise ValueError("p0 and p1 must be between 0 and 1")
    if games == 0:
        return 0.0
    losses = games - wins
    return wins * math.log(p1 / p0) + losses * math.log((1.0 - p1) / (1.0 - p0))


def sprt_decision(
    wins: int,
    games: int,
    *,
    p0: float = P0,
    p1: float = P1,
    alpha: float = ALPHA,
    beta: float = BETA,
    cap: int = GAME_CAP,
) -> SprtState:
    """Accept ``H1``, reject ``H1``, continue, or stop at the cap."""
    if cap < 1:
        raise ValueError("cap must be at least 1")
    llr = log_likelihood_ratio(wins, games, p0=p0, p1=p1)
    lower, upper = sprt_bounds(alpha=alpha, beta=beta)
    if llr >= upper:
        decision: Decision = "accept"
    elif llr <= lower:
        decision = "reject"
    elif games >= cap:
        decision = "cap"
    else:
        decision = "continue"
    return SprtState(games=games, wins=wins, llr=llr, decision=decision)


def fixed_arm_games(mode: str) -> int:
    """Games per arm for the fixed promotion mode."""
    if mode != "fixed":
        raise ValueError("fixed_arm_games is only defined for the fixed mode")
    return FIXED_GAMES
