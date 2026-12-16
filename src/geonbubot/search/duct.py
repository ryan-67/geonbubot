"""Decoupled UCT over sampled worlds.

Root-parallel searches aggregate visit counts. Policy priors and value leaves
replace a hand-written evaluation once the nets exist. The move budget is a
few seconds and the search is anytime.
"""

from __future__ import annotations


def search() -> None:
    """Run a time-bounded DUCT search and return an action distribution.

    Raises:
        NotImplementedError: Search lands in S8, after the 1-ply agent.
    """
    raise NotImplementedError("DUCT search lands in S8.")
