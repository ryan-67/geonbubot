"""Build a poke-engine state and ask it for a short search.

Known gaps, measured when the gen6 build is present, live in
``docs/engine-fidelity.md``. Mega Evolution, Z-moves (not in this format),
and a lot of residual effects are outside what this adapter sends.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from geonbubot.models.features import ActionOption, PublicState


def engine_available() -> bool:
    """True when the gen6 poke-engine extension imports."""
    try:
        import poke_engine  # noqa: F401
    except ImportError:
        return False
    return True


def engine_action_bonus(
    state: PublicState,
    actions: Sequence[ActionOption],
    search_ms: int,
) -> list[float] | None:
    """Return a bonus per action, or None when the engine cannot run."""
    if not engine_available() or search_ms <= 0 or not actions:
        return None
    try:
        import poke_engine
    except ImportError:
        return None
    try:
        engine_state = _state(poke_engine, state, actions)
        result = poke_engine.monte_carlo_tree_search(
            engine_state,
            duration_ms=max(search_ms, 50),
            iterations=0,
            threads=1,
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    bonuses = [0.0] * len(actions)
    by_name = {action.name: index for index, action in enumerate(actions) if action.kind == "move"}
    for row in result.side_one:
        index = by_name.get(_clean(row.move_choice))
        if index is None:
            continue
        visits = max(int(row.visits), 1)
        bonuses[index] = float(row.total_score) / visits
    return bonuses


def scripted_damage(
    move_id: str,
    attacker: str,
    attacker_type: str,
    defender: str,
    defender_type: str,
) -> float | None:
    """Share of outcomes that damage the defender. None if the engine is absent."""
    if not engine_available():
        return None
    import poke_engine

    state = poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[_mon(poke_engine, attacker, (attacker_type, "typeless"), [move_id])]
        ),
        side_two=poke_engine.Side(
            pokemon=[_mon(poke_engine, defender, (defender_type, "typeless"), ["tackle"])]
        ),
    )
    try:
        instructions = poke_engine.generate_instructions(state, move_id, "tackle")
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    if not instructions:
        return 0.0
    # Instruction objects expose percentage and a printable instruction list.
    weighted = 0.0
    for group in instructions:
        text = " ".join(str(item) for item in group.instruction_list)
        percent = float(group.percentage) / 100.0
        if "Damage SideTwo" in text or "damage sidetwo" in text.lower():
            weighted += percent
    return weighted


def _state(poke_engine: Any, state: PublicState, actions: Sequence[ActionOption]) -> Any:
    our_moves = [action.name for action in actions if action.kind == "move"] or ["tackle"]
    our_types = ("normal", "typeless")
    opp_types = ("normal", "typeless")
    return poke_engine.State(
        side_one=poke_engine.Side(
            pokemon=[
                _mon(
                    poke_engine,
                    state.our_species or "pikachu",
                    our_types,
                    our_moves,
                    hp=int(state.our_hp * 100),
                )
            ]
        ),
        side_two=poke_engine.Side(
            pokemon=[
                _mon(
                    poke_engine,
                    state.opp_species or "gyarados",
                    opp_types,
                    ["tackle"],
                    hp=int(state.opp_hp * 100),
                )
            ]
        ),
    )


def _mon(
    poke_engine: Any,
    species: str,
    types: tuple[str, str],
    moves: list[str],
    hp: int = 100,
) -> Any:
    ident = species or "pikachu"
    return poke_engine.Pokemon(
        id=ident,
        level=80,
        types=types,
        base_types=types,
        hp=hp,
        maxhp=100,
        ability="none",
        item="none",
        nature="serious",
        moves=[poke_engine.Move(id=move, pp=16) for move in moves[:4]],
    )


def _clean(choice: str) -> str:
    text = choice.strip().lower()
    if text.startswith("move:"):
        text = text.split(":", 1)[1]
    return "".join(char for char in text if char.isalnum())
