"""Search-backed action selection.

The player loop will own the move clock, call the belief model, and ask search
for an action. S1 baselines do not use it.
"""

from __future__ import annotations


def choose_action() -> None:
    """Select an action under the configured search budget.

    Raises:
        NotImplementedError: The agent loop lands with the 1-ply value agent.
    """
    raise NotImplementedError("The agent loop lands in S7.")
