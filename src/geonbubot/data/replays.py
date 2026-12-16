"""Public replay fetcher.

Pages come from the replay search API, with a cache, a resume cursor, and a
rate limit of at most a couple of requests per second. Raw replays are not
redistributed. Derived features hash usernames.
"""

from __future__ import annotations


def fetch_replays() -> None:
    """Download public gen6randombattle replays into the local cache.

    Raises:
        NotImplementedError: The fetcher lands in S2.
    """
    raise NotImplementedError("Replay fetch lands in S2.")
