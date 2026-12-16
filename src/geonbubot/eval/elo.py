"""Win-rate intervals for arena reports.

Elo is reported as a simple difference from 1000 based on the win rate, plus
a Wilson interval on the win rate itself. Ties count as not-a-win so the
interval is conservative.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class RateInterval:
    """A win rate and its 95% Wilson interval."""

    wins: int
    games: int
    win_rate: float
    low: float
    high: float

    @property
    def elo(self) -> float:
        """Logistic Elo relative to a 1000-rated opponent. 0.5 maps to 1000."""
        rate = min(max(self.win_rate, 1e-4), 1 - 1e-4)
        return 1000.0 + 400.0 * math.log10(rate / (1.0 - rate))


def wilson_interval(wins: int, games: int, *, z: float = 1.96) -> RateInterval:
    """95% Wilson interval for ``wins`` successes in ``games`` trials."""
    if games < 0 or wins < 0 or wins > games:
        raise ValueError("wins and games must satisfy 0 <= wins <= games")
    if games == 0:
        return RateInterval(wins=0, games=0, win_rate=0.0, low=0.0, high=0.0)
    proportion = wins / games
    z2 = z * z
    denominator = 1.0 + z2 / games
    center = (proportion + z2 / (2.0 * games)) / denominator
    margin = z * math.sqrt(proportion * (1.0 - proportion) / games + z2 / (4.0 * games * games))
    margin /= denominator
    return RateInterval(
        wins=wins,
        games=games,
        win_rate=proportion,
        low=max(0.0, center - margin),
        high=min(1.0, center + margin),
    )


def bradley_terry(wins: int, games: int) -> RateInterval:
    """Win-rate interval used by the arena table."""
    return wilson_interval(wins, games)
