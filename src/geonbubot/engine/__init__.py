"""Optional gen6 poke-engine bridge.

The published wheel builds generation 4 by default, so gen6 support is a
source build. Search still returns an action when the import fails.
"""

from geonbubot.engine.bridge import engine_available

__all__ = ["engine_available"]
