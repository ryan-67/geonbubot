"""Typed models for the gen6 random-battle set distribution.

Source data is the hourly randbats JSON (species, level, roles, moves,
abilities, items, EVs) plus occurrence weights. A snapshot is pinned in-repo
once ingest exists.
"""

from __future__ import annotations


def load_sets() -> None:
    """Load the pinned gen6randombattle set snapshot.

    Raises:
        NotImplementedError: Set ingest lands in S2.
    """
    raise NotImplementedError("Randbats set ingest lands in S2.")
