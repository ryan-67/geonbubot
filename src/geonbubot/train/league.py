"""Checkpoint league used to decide whether a new net is kept."""

from __future__ import annotations


def update() -> None:
    """Evaluate a candidate checkpoint against frozen opponents.

    Raises:
        NotImplementedError: The league lands in S10.
    """
    raise NotImplementedError("The checkpoint league lands in S10.")
