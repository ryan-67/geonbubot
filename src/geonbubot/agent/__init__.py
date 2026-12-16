"""Player loop, time management, and action selection.

S1 ships two baselines. The search-backed agent loop arrives with the value net.
"""

from geonbubot.agent.baselines import MaxDamagePlayer, RandomLegalPlayer

__all__ = ["MaxDamagePlayer", "RandomLegalPlayer"]
