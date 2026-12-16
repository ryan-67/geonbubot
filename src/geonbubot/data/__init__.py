"""Randbats sets, replay fetch, and the dataset schema.

Replays are partial observations. For random battles the replay input log
contains the team seed, so an offline re-simulation can recover both sides.
Fetching and the go/no-go on that re-simulation are later sessions. Nothing
large is committed under ``data/``.
"""

from geonbubot.data.replays import fetch_replays
from geonbubot.data.sets import load_sets

__all__ = ["fetch_replays", "load_sets"]
