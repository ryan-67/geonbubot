"""Belief particles carried from one turn to the next.

A particle is one sampled assignment of opponent sets. A later observation
drops a particle when a revealed move or item cannot belong to that set.
"""

from __future__ import annotations

from collections.abc import Mapping

from geonbubot.belief.posterior import normalize_name
from geonbubot.data.sets import FullSet

Particle = tuple[float, dict[str, FullSet]]


def species_key(pokemon: object) -> str:
    return normalize_name(str(getattr(pokemon, "species", "") or getattr(pokemon, "id", "") or ""))


def particle_consistent(sampled: Mapping[str, FullSet], battle: object) -> bool:
    """False when a revealed move, item, or ability contradicts the sampled set."""
    team = getattr(battle, "opponent_team", {}) or {}
    members = list(team.values()) if isinstance(team, dict) else []
    active = getattr(battle, "opponent_active_pokemon", None)
    if active is not None and active not in members:
        members.append(active)
    for mon in members:
        if mon is None or getattr(mon, "fainted", False):
            continue
        drawn = sampled.get(species_key(mon))
        if drawn is None:
            continue
        revealed = {
            normalize_name(str(getattr(move, "id", "") or ""))
            for move in (getattr(mon, "moves", {}) or {}).values()
        }
        revealed.discard("")
        allowed = {normalize_name(move) for move in drawn.moves}
        if revealed - allowed and not _hidden_power_ok(revealed, allowed):
            return False
        item = normalize_name(str(getattr(mon, "item", "") or ""))
        if (
            item
            and item not in {"unknownitem", "unknown_item"}
            and drawn.item
            and item != drawn.item
        ):
            return False
    return True


def drop_inconsistent(particles: list[Particle], battle: object) -> list[Particle]:
    kept = [
        (weight, sampled) for weight, sampled in particles if particle_consistent(sampled, battle)
    ]
    return _renormalize(kept)


def reweight_observed(
    particles: list[Particle], observed: str, likelihood: Mapping[int, float]
) -> list[Particle]:
    """Multiply each particle by the prior probability of the observed action."""
    if not observed:
        return _renormalize(particles)
    updated = []
    for index, (weight, sampled) in enumerate(particles):
        updated.append((weight * max(0.0, float(likelihood.get(index, 0.0))), sampled))
    return _renormalize(updated)


def _hidden_power_ok(revealed: set[str], allowed: set[str]) -> bool:
    typed = {move for move in revealed if move.startswith("hiddenpower")}
    if not typed:
        return False
    rest = revealed - typed
    return rest <= allowed and any(move.startswith("hiddenpower") for move in allowed)


def _renormalize(particles: list[Particle]) -> list[Particle]:
    total = sum(weight for weight, _sampled in particles if weight > 0)
    if total <= 0:
        return []
    return [(weight / total, sampled) for weight, sampled in particles if weight > 0]
