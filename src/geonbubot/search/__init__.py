"""Imperfect-information search.

Determinized worlds are sampled from the belief. Each world is searched with
decoupled UCT (DUCT) because both players move at once. The forward model is
poke-engine, an MIT dependency, and is not linked in S1.
"""

from geonbubot.search.duct import search
from geonbubot.search.worlds import sample_worlds

__all__ = ["sample_worlds", "search"]
