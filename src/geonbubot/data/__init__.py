"""Randbats sets, replay fetch, and the dataset schema.

Replays are partial observations. For random battles the replay input log
contains the team seed, so an offline re-simulation can recover both sides.
That re-simulation is a later session. The pinned set snapshot is committed.
Raw replays are cached locally and are not redistributed. Derived records
hash usernames.
"""

from geonbubot.data.probe import probe_replays
from geonbubot.data.replays import fetch_replays, hash_username
from geonbubot.data.sets import fetch_sets, load_sets

__all__ = [
    "fetch_replays",
    "fetch_sets",
    "hash_username",
    "load_sets",
    "probe_replays",
]
