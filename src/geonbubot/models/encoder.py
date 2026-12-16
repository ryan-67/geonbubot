"""Entity-token encoder for public battle state and belief features.

Twelve Pokémon tokens plus one field token. Embeddings cover species, moves,
items, and abilities. The target size is about 1-5 million parameters so a
forward pass stays under a few milliseconds on CPU.
"""

from __future__ import annotations


def encode() -> None:
    """Encode a public battle observation into a vector.

    Raises:
        NotImplementedError: The encoder lands with behavior cloning in S6.
    """
    raise NotImplementedError("The feature encoder lands in S6.")
