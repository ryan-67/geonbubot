"""Randbats set prior.

A pinned snapshot of the gen6randombattle role distribution, with occurrence
weights, is the prior. The snapshot itself is fetched in S2.
"""

from __future__ import annotations


def load_prior() -> None:
    """Load the versioned gen6 random-battle set prior.

    Raises:
        NotImplementedError: Set ingest lands in S2.
    """
    raise NotImplementedError("The randbats set prior lands in S2.")
