"""Set inference over gen6 random-battle sets.

The prior is the pinned randbats role distribution. The posterior over
(role, ability, item, moves) is enumerated, then filtered by revealed
information and damage-roll consistency.
"""

from geonbubot.belief.posterior import update_posterior
from geonbubot.belief.prior import load_prior

__all__ = ["load_prior", "update_posterior"]
