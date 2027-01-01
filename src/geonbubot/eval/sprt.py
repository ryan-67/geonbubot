"""Sequential probability ratio test for a promotion match.

The official promotion rule tests a challenger's win rate against Foul
Play. ``H0`` is ``p = 0.50``. ``H1`` is ``p = 0.56``. The likelihood
bounds use ``alpha = beta = 0.05``. A 400-game cap does not realize
those rates, so the cap is the smallest simulated limit with true
``alpha <= 0.05`` and ``beta <= 0.10``. A match stops when the
log-likelihood ratio crosses a bound, or when it reaches that cap.
Hitting the cap does not promote.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Literal

P0 = 0.50
P1 = 0.56
ALPHA = 0.05
BETA = 0.05
# Smallest cap, in steps of 10 from 400, whose 20,000-trial simulation
# kept accept rate at p=0.50 at or below 0.05 and miss rate at p=0.56
# at or below 0.10. A 400-game cap does not.
GAME_CAP = 890
FIXED_GAMES = 200
REALIZED_ALPHA = 0.05
REALIZED_BETA = 0.10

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
    """Games per arm for the fixed screen. This mode does not promote."""
    if mode != "fixed":
        raise ValueError("fixed_arm_games is only defined for the fixed mode")
    return FIXED_GAMES


@dataclass(frozen=True)
class SprtSimulation:
    """Accept, reject, and cap rates from repeated sequential matches."""

    p: float
    cap: int
    trials: int
    accept: float
    reject: float
    capped: float
    mean_games: float


def simulate_sprt(
    p: float,
    *,
    cap: int,
    trials: int = 20000,
    seed: int = 1,
) -> SprtSimulation:
    """Play ``trials`` Bernoulli matches at win rate ``p`` and apply the SPRT."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must be between 0 and 1")
    if cap < 1 or trials < 1:
        raise ValueError("cap and trials must be at least 1")
    rng = random.Random(seed)
    win_step = math.log(P1 / P0)
    loss_step = math.log((1.0 - P1) / (1.0 - P0))
    lower, upper = sprt_bounds()
    accepted = rejected = capped = 0
    games_total = 0
    for _trial in range(trials):
        llr = 0.0
        decision = "cap"
        played = cap
        for game in range(1, cap + 1):
            llr += win_step if rng.random() < p else loss_step
            if llr >= upper:
                decision = "accept"
                played = game
                break
            if llr <= lower:
                decision = "reject"
                played = game
                break
        games_total += played
        if decision == "accept":
            accepted += 1
        elif decision == "reject":
            rejected += 1
        else:
            capped += 1
    return SprtSimulation(
        p=p,
        cap=cap,
        trials=trials,
        accept=accepted / trials,
        reject=rejected / trials,
        capped=capped / trials,
        mean_games=games_total / trials,
    )


def smallest_cap(
    *,
    start: int = 400,
    stop: int = 2000,
    step: int = 50,
    trials: int = 20000,
    seed: int = 1,
) -> int:
    """Smallest cap whose simulated alpha and beta meet the realized limits."""
    for cap in range(start, stop + 1, step):
        null = simulate_sprt(P0, cap=cap, trials=trials, seed=seed)
        alt = simulate_sprt(P1, cap=cap, trials=trials, seed=seed + 1)
        realized_beta = 1.0 - alt.accept
        if null.accept <= REALIZED_ALPHA and realized_beta <= REALIZED_BETA:
            return cap
    raise RuntimeError("no cap in range met the realized error rates")


def league_promoted(
    *,
    mode: str,
    decision: str | None,
    head_to_head_high: float | None = None,
) -> bool:
    """Promote only on an SPRT accept that did not clearly lose to the champion.

    A clear head-to-head loss is a Wilson upper bound below 0.50. The
    Foul Play SPRT accept is still required.
    """
    if mode != "sprt" or decision != "accept":
        return False
    if head_to_head_high is None:
        return False
    return head_to_head_high >= 0.50
