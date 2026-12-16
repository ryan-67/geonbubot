"""Public-ladder session.

One battle at a time, human-like pacing, reconnect with backoff, and a local
log of results. Tests and CI must not construct a session against the public
server. Ladder play is out of scope until the local gates are met.
"""

from geonbubot.ladder.session import play_ladder

__all__ = ["play_ladder"]
