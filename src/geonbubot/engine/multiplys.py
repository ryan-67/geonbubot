"""Multi-turn expectiminimax on poke-engine.

Each ply is one simultaneous turn: our move against an average over the
opponent's moves, with damage rolls weighted by their instruction
percentages. Iterative deepening stops before a ply that will not finish
inside the time budget. The leaf is the value net when one is loaded, plus
the HP difference from the engine state.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from geonbubot.engine.bridge import engine_available
from geonbubot.models.features import (
    ActionOption,
    PublicState,
    action_vector,
    move_option,
    state_vector,
)
from geonbubot.models.net import LoadedNet, score_actions


class _Budget(Exception):
    """The next ply will not finish before the deadline."""


@dataclass(frozen=True)
class MultiPlyResult:
    """Scores aligned with the move list, and how many turns were completed."""

    scores: tuple[float, ...]
    depth: int


def search_moves(
    state: PublicState,
    moves: Sequence[ActionOption],
    opponent_moves: Sequence[ActionOption],
    search_ms: int,
    net: LoadedNet | None,
    our_types: tuple[str, ...],
) -> MultiPlyResult | None:
    """Search deeper than one ply. None when the engine cannot run."""
    if not engine_available() or search_ms <= 0 or not moves:
        return None
    import poke_engine

    our_ids = [move.name for move in moves if move.kind == "move"][:4]
    opp_ids = [move.name for move in opponent_moves if move.kind == "move"][:4] or ["tackle"]
    if not our_ids:
        return None
    try:
        engine_state = _engine_state(poke_engine, state, our_ids, opp_ids, our_types, moves)
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    deadline = time.perf_counter() + search_ms / 1000.0
    completed: list[float] | None = None
    depth_done = 0
    last_cost = 0.0
    for depth in range(1, 5):
        remaining = deadline - time.perf_counter()
        if depth > 1 and last_cost > 0 and last_cost * _branch(our_ids, opp_ids) > remaining:
            break
        started = time.perf_counter()
        try:
            scores = _root_scores(
                poke_engine,
                engine_state,
                our_ids,
                opp_ids,
                depth,
                deadline,
                net,
                state,
                _opp_weights(state.opp_species, opp_ids),
            )
        except _Budget:
            break
        except (TypeError, ValueError, RuntimeError, AttributeError):
            break
        completed = scores
        depth_done = depth
        last_cost = time.perf_counter() - started
    if completed is None or depth_done < 1:
        return None
    return MultiPlyResult(scores=tuple(completed), depth=depth_done)


def _branch(our_ids: list[str], opp_ids: list[str]) -> int:
    return max(len(our_ids), 1) * max(len(opp_ids), 1)


def _root_scores(
    poke_engine: object,
    engine_state: object,
    our_ids: list[str],
    opp_ids: list[str],
    depth: int,
    deadline: float,
    net: LoadedNet | None,
    public: PublicState,
    opp_weights: list[float],
) -> list[float]:
    scores: list[float] = []
    for our in our_ids:
        scores.append(
            _weighted_opp(
                poke_engine,
                engine_state,
                our,
                opp_ids,
                opp_weights,
                our_ids,
                depth,
                deadline,
                net,
                public,
            )
        )
    return scores


def _weighted_opp(
    poke_engine: object,
    engine_state: object,
    our: str,
    opp_ids: list[str],
    opp_weights: list[float],
    our_ids: list[str],
    depth: int,
    deadline: float,
    net: LoadedNet | None,
    public: PublicState,
) -> float:
    total = 0.0
    mass = 0.0
    for opp, weight in zip(opp_ids, opp_weights, strict=True):
        total += weight * _pair_value(
            poke_engine, engine_state, our, opp, our_ids, opp_ids, depth, deadline, net, public
        )
        mass += weight
    if mass <= 0:
        return 0.0
    return total / mass


def _pair_value(
    poke_engine: object,
    engine_state: object,
    our: str,
    opp: str,
    our_ids: list[str],
    opp_ids: list[str],
    depth: int,
    deadline: float,
    net: LoadedNet | None,
    public: PublicState,
) -> float:
    if time.perf_counter() > deadline:
        raise _Budget
    groups = poke_engine.generate_instructions(engine_state, our, opp)  # type: ignore[attr-defined]
    if not groups:
        return _leaf(engine_state, net, public)
    weighted = 0.0
    mass = 0.0
    for group in groups:
        nxt = engine_state.apply_instructions(group)  # type: ignore[attr-defined]
        if depth <= 1:
            value = _leaf(nxt, net, public)
        else:
            value = _turn_value(
                poke_engine,
                nxt,
                our_ids,
                opp_ids,
                depth - 1,
                deadline,
                net,
                public,
            )
        percent = float(group.percentage)
        weighted += percent * value
        mass += percent
    if mass <= 0:
        return _leaf(engine_state, net, public)
    return weighted / mass


def _turn_value(
    poke_engine: object,
    engine_state: object,
    our_ids: list[str],
    opp_ids: list[str],
    depth: int,
    deadline: float,
    net: LoadedNet | None,
    public: PublicState,
) -> float:
    weights = _opp_weights(public.opp_species, opp_ids)
    best = -10.0
    for our in our_ids:
        best = max(
            best,
            _weighted_opp(
                poke_engine,
                engine_state,
                our,
                opp_ids,
                weights,
                our_ids,
                depth,
                deadline,
                net,
                public,
            ),
        )
    return best


def _opp_weights(species: str, opp_ids: list[str]) -> list[float]:
    model = _cached_model()
    if model is None:
        return [1.0] * len(opp_ids)
    return [float(model.weight(species, move)) for move in opp_ids]  # type: ignore[attr-defined]


_MODEL: object | None = None
_MODEL_TRIED = False


def _cached_model() -> object | None:
    global _MODEL, _MODEL_TRIED
    if _MODEL_TRIED:
        return _MODEL
    _MODEL_TRIED = True
    path: Path | None = None
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "data" / "opponent" / "gen6randombattle.json"
        if candidate.is_file():
            path = candidate
            break
    if path is None:
        return None
    try:
        from geonbubot.belief.opponent import load_model

        _MODEL = load_model(path)
    except (OSError, ValueError):
        _MODEL = None
    return _MODEL


def _leaf(engine_state: object, net: LoadedNet | None, public: PublicState) -> float:
    heuristic = _hp_delta(engine_state)
    if net is None:
        return heuristic
    try:
        us = engine_state.side_one.pokemon[0]  # type: ignore[attr-defined]
        them = engine_state.side_two.pokemon[0]  # type: ignore[attr-defined]
        leaf_state = PublicState(
            our_hp=_ratio(us.hp, us.maxhp),
            opp_hp=_ratio(them.hp, them.maxhp),
            turn=min(public.turn + 1, 40),
            our_remaining=public.our_remaining,
            opp_remaining=public.opp_remaining,
            our_boosts=public.our_boosts,
            opp_boosts=public.opp_boosts,
            our_status=public.our_status,
            opp_status=public.opp_status,
            our_rocks=public.our_rocks,
            opp_rocks=public.opp_rocks,
            our_spikes=public.our_spikes,
            opp_spikes=public.opp_spikes,
            weather=public.weather,
            our_species=str(us.id),
            opp_species=str(them.id),
            our_speed=float(us.speed),
            opp_speed=float(them.speed),
            belief_top=public.belief_top,
            roles_alive=public.roles_alive,
        )
        dummy = move_option("tackle", ())
        _scores, win_p = score_actions(net, state_vector(leaf_state), [action_vector(dummy)])
    except (RuntimeError, ValueError, AttributeError, TypeError):
        return heuristic
    return heuristic + (win_p - 0.5)


def _hp_delta(engine_state: object) -> float:
    us = engine_state.side_one.pokemon[0]  # type: ignore[attr-defined]
    them = engine_state.side_two.pokemon[0]  # type: ignore[attr-defined]
    return _ratio(us.hp, us.maxhp) - _ratio(them.hp, them.maxhp)


def _ratio(current: float, maximum: float) -> float:
    if maximum <= 0:
        return 0.0
    return max(0.0, min(float(current) / float(maximum), 1.0))


def _engine_state(
    poke_engine: object,
    state: PublicState,
    our_ids: list[str],
    opp_ids: list[str],
    our_types: tuple[str, ...],
    moves: Sequence[ActionOption],
) -> object:
    defender = moves[0].defender_types if moves else ()
    return poke_engine.State(  # type: ignore[attr-defined]
        side_one=poke_engine.Side(  # type: ignore[attr-defined]
            pokemon=[
                _pokemon(
                    poke_engine,
                    state.our_species or "pikachu",
                    our_types,
                    our_ids,
                    hp_ratio=state.our_hp,
                    speed=state.our_speed,
                )
            ]
        ),
        side_two=poke_engine.Side(  # type: ignore[attr-defined]
            pokemon=[
                _pokemon(
                    poke_engine,
                    state.opp_species or "geodude",
                    defender,
                    opp_ids,
                    hp_ratio=state.opp_hp,
                    speed=state.opp_speed,
                )
            ]
        ),
    )


def _pokemon(
    poke_engine: object,
    species: str,
    types: tuple[str, ...],
    moves: list[str],
    *,
    hp_ratio: float,
    speed: float,
) -> object:
    pair = _type_pair(types)
    maxhp = 100
    hp = max(1, min(maxhp, round(hp_ratio * maxhp)))
    return poke_engine.Pokemon(  # type: ignore[attr-defined]
        id=_species_id(species),
        level=80,
        types=pair,
        base_types=pair,
        hp=hp,
        maxhp=maxhp,
        ability="none",
        item="leftovers",
        nature="serious",
        speed=max(1, int(speed) if speed else 150),
        moves=[poke_engine.Move(id=move, pp=16) for move in moves[:4]],  # type: ignore[attr-defined]
    )


def _species_id(species: str) -> str:
    cleaned = "".join(char for char in species.casefold() if char.isalnum())
    return cleaned or "pikachu"


def _type_pair(types: tuple[str, ...]) -> tuple[str, str]:
    names = [name.casefold() for name in types if name]
    if not names:
        return ("normal", "typeless")
    if len(names) == 1:
        return (names[0], "typeless")
    return (names[0], names[1])
