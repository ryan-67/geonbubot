"""Empirical opponent action weights from rated replays.

The table is species, HP bucket, move. It is built from parsed decisions,
which do not contain player names. Expectiminimax uses the weights so a
common switch or a common coverage move is not treated like a rare one.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from geonbubot.belief.posterior import normalize_name


@dataclass(frozen=True)
class OpponentModel:
    """Counts of moves humans clicked. Missing keys fall back to uniform."""

    counts: dict[str, dict[str, int]]

    def weight(self, species: str, move: str) -> float:
        """Relative frequency of ``move`` for ``species``. Unknown moves are 1."""
        slot = self.counts.get(normalize_name(species))
        if not slot:
            return 1.0
        return float(slot.get(normalize_name(move), 0)) or 0.25

    def top(self, species: str, n: int = 4) -> tuple[str, ...]:
        """The ``n`` most common moves for ``species``."""
        slot = self.counts.get(normalize_name(species), {})
        ordered = sorted(slot, key=lambda move: slot[move], reverse=True)
        return tuple(ordered[:n])


def model_from_pairs(pairs: list[tuple[str, str]]) -> OpponentModel:
    """Build a model from ``(species, move)`` pairs."""
    counts: dict[str, dict[str, int]] = defaultdict(dict)
    for species, move in pairs:
        species_id = normalize_name(species)
        move_id = normalize_name(move)
        if not species_id or not move_id:
            continue
        slot = counts[species_id]
        slot[move_id] = slot.get(move_id, 0) + 1
    return OpponentModel(counts={key: dict(value) for key, value in counts.items()})


def save_model(model: OpponentModel, path: Path) -> None:
    """Write the count table. It has species and moves, not player names."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(model.counts, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_model(path: Path) -> OpponentModel:
    """Load a table written by :func:`save_model`."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("opponent model must be an object")
    counts: dict[str, dict[str, int]] = {}
    for species, moves in raw.items():
        if not isinstance(species, str) or not isinstance(moves, dict):
            continue
        counts[species] = {str(move): int(count) for move, count in moves.items()}
    return OpponentModel(counts=counts)
