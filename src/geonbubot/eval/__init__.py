"""Arena, baselines, Elo with confidence intervals, and reports.

S1's baselines live in ``geonbubot.agent`` and are exercised by the smoke
battle. The multi-game arena, heuristic baseline, and external Foul Play
adapter (separate process, never vendored) land in S4.
"""

from geonbubot.eval.arena import run_match
from geonbubot.eval.elo import bradley_terry

__all__ = ["bradley_terry", "run_match"]
