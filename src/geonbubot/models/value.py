"""Win-probability value network.

A teacher sees the true hidden sets from re-simulated replays. A student sees
only public information plus belief features. The student is what plays.
"""

from __future__ import annotations


def win_probability() -> None:
    """Predict P(win) for the side to move.

    Raises:
        NotImplementedError: The value net lands in S7.
    """
    raise NotImplementedError("The value net lands in S7.")
