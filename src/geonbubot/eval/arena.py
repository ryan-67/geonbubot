"""Local arena.

Games run on the dockerized Showdown server, sides alternate, and seeds are
recorded so a match can resume. Output is JSONL plus an Elo table.
"""

from __future__ import annotations


def run_match() -> None:
    """Play a fixed number of games between two agents on the local server.

    Raises:
        NotImplementedError: The arena lands in S4.
    """
    raise NotImplementedError("The arena runner lands in S4.")
