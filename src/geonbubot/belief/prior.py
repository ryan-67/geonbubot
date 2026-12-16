"""Randbats set prior.

The prior is the pinned gen6randombattle role distribution, including the
occurrence weights in the stats file. Conditioning that prior on battle
evidence is S3.
"""

from __future__ import annotations

from pathlib import Path

from geonbubot.data.sets import RandbatsSnapshot, load_sets


def load_prior(path: Path | None = None) -> RandbatsSnapshot:
    """Load the versioned gen6 random-battle set prior."""
    return load_sets(path)
