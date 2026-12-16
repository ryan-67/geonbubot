"""Set inference over gen6 random-battle sets.

The prior is the pinned randbats role distribution. ``update_posterior``
enumerates that distribution and conditions it on revealed moves, ability,
item, and an item implied by damage or residual effects.
"""

from geonbubot.belief.posterior import Evidence, SpeciesPosterior, update_posterior
from geonbubot.belief.prior import load_prior

__all__ = ["Evidence", "SpeciesPosterior", "load_prior", "update_posterior"]
