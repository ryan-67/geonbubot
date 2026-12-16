"""Ladder session driver.

Credentials, when a later session needs them, come from SHOWDOWN_USERNAME and
SHOWDOWN_PASSWORD. They are never logged and never hard-coded.
"""

from __future__ import annotations


def play_ladder() -> None:
    """Queue rated gen6randombattle games on the public ladder.

    Raises:
        NotImplementedError: The ladder harness lands in S12.
    """
    raise NotImplementedError("Ladder play lands in S12. Refusing to queue games.")
