"""Enumerative posterior over an opponent's set.

The set space per species is small (a few roles, items, and move subsets), so
the posterior is exact. Evidence is moves used, revealed abilities and items,
observed speed, Mega Evolution, and damage rolls.
"""

from __future__ import annotations


def update_posterior() -> None:
    """Condition the set posterior on public battle evidence.

    Raises:
        NotImplementedError: The posterior lands in S3.
    """
    raise NotImplementedError("Belief updates land in S3.")
