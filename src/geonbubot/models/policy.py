"""Behavior-cloned policy prior.

Trained on decisions from rated human replays, using only information that
player could have seen. Search uses the prior as a PUCT bias.
"""

from __future__ import annotations


def policy_logits() -> None:
    """Score legal actions under the behavior-cloned policy.

    Raises:
        NotImplementedError: Behavior cloning lands in S6.
    """
    raise NotImplementedError("The policy net lands in S6.")
