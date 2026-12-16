"""Narrow an item list with one observed damage fraction.

poke-engine groups rolls, so this is a consistency check, not a proof of
the exact roll. An item survives when the engine's damage fraction is
within ``tolerance`` of what we observed. If the engine is not installed,
every candidate survives and the caller keeps the old posterior.
"""

from __future__ import annotations

from geonbubot.belief.posterior import normalize_name
from geonbubot.engine.bridge import engine_available


def consistent_items(
    *,
    move: str,
    attacker: str,
    defender: str,
    attacker_types: tuple[str, str],
    defender_types: tuple[str, str],
    observed_fraction: float,
    items: tuple[str, ...],
    tolerance: float = 0.08,
) -> tuple[str, ...]:
    """Return the subset of ``items`` that can produce ``observed_fraction``.

    ``observed_fraction`` is damage dealt divided by the defender's max HP.
    An empty ``items`` list is unchanged. When nothing survives, the input
    list is returned so a bad observation cannot wipe the posterior.
    """
    if not items or not engine_available():
        return items
    import poke_engine

    kept: list[str] = []
    for item in items:
        fraction = _fraction(
            poke_engine,
            move=move,
            attacker=attacker,
            defender=defender,
            attacker_types=attacker_types,
            defender_types=defender_types,
            item=item,
        )
        if fraction is None:
            kept.append(item)
            continue
        if abs(fraction - observed_fraction) <= tolerance:
            kept.append(item)
    return tuple(kept) if kept else items


def _fraction(
    poke_engine: object,
    *,
    move: str,
    attacker: str,
    defender: str,
    attacker_types: tuple[str, str],
    defender_types: tuple[str, str],
    item: str,
) -> float | None:
    try:
        state = poke_engine.State(  # type: ignore[attr-defined]
            side_one=poke_engine.Side(  # type: ignore[attr-defined]
                pokemon=[
                    _mon(poke_engine, attacker, attacker_types, [normalize_name(move)], item)
                ]
            ),
            side_two=poke_engine.Side(  # type: ignore[attr-defined]
                pokemon=[_mon(poke_engine, defender, defender_types, ["tackle"], "none")]
            ),
        )
        groups = poke_engine.generate_instructions(  # type: ignore[attr-defined]
            state, normalize_name(move), "tackle"
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    if not groups:
        return None
    weighted = 0.0
    mass = 0.0
    for group in groups:
        dealt = 0.0
        for instruction in group.instruction_list:
            text = str(instruction)
            if "Damage SideTwo" not in text:
                continue
            tail = text.split(":")[-1].strip()
            try:
                dealt = float(tail)
            except ValueError:
                continue
        percent = float(group.percentage)
        weighted += percent * dealt
        mass += percent
    if mass <= 0:
        return None
    # The scripted defender is given 100 HP, so damage is already a fraction.
    return (weighted / mass) / 100.0


def _mon(
    poke_engine: object,
    species: str,
    types: tuple[str, str],
    moves: list[str],
    item: str,
) -> object:
    return poke_engine.Pokemon(  # type: ignore[attr-defined]
        id="".join(char for char in species.casefold() if char.isalnum()) or "pikachu",
        level=80,
        types=types,
        base_types=types,
        hp=100,
        maxhp=100,
        ability="none",
        item=normalize_name(item) or "none",
        nature="serious",
        special_attack=220,
        moves=[poke_engine.Move(id=move, pp=16) for move in moves],  # type: ignore[attr-defined]
    )
