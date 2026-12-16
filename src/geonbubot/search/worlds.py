"""World sampling for determinization.

A world is one concrete assignment of the opponent's hidden sets, drawn from
the current posterior. Search treats each world as a perfect-information game.
"""

from __future__ import annotations


def sample_worlds() -> None:
    """Draw opponent worlds from the belief posterior.

    Raises:
        NotImplementedError: World sampling lands with search in S8.
    """
    raise NotImplementedError("World sampling lands in S8.")
