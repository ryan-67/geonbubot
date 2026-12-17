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

from geonbubot.belief.observe import book_value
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
    """Scores aligned with the move list, and how many turns were completed.

    ``switches`` is ``(species id, score)`` for bench Pokémon that were
    searched as a switch on the same scale as ``scores``.
    """

    scores: tuple[float, ...]
    depth: int
    switches: tuple[tuple[str, float], ...] = ()


def search_moves(
    state: PublicState,
    moves: Sequence[ActionOption],
    opponent_moves: Sequence[ActionOption],
    search_ms: int,
    net: LoadedNet | None,
    our_types: tuple[str, ...],
    switches: Sequence[ActionOption] = (),
    opponent_switches: Sequence[ActionOption] = (),
) -> MultiPlyResult | None:
    """Search deeper than one ply. None when the engine cannot run."""
    if not engine_available() or search_ms <= 0 or not moves:
        return None
    import poke_engine

    our_ids = [move.name for move in moves if move.kind == "move"][:4]
    opp_moves = [move.name for move in opponent_moves if move.kind == "move"][:4] or ["tackle"]
    opp_switch_ids = [_species_id(action.name) for action in opponent_switches[:2]]
    opp_ids = opp_moves + [name for name in opp_switch_ids if name not in opp_moves]
    if not our_ids:
        return None
    try:
        engine_state = _engine_state(
            poke_engine,
            state,
            our_ids,
            opp_moves,
            our_types,
            moves,
            switches,
            opponent_switches[:2],
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    deadline = time.perf_counter() + search_ms / 1000.0
    completed: list[float] | None = None
    completed_switches: list[tuple[str, float]] = []
    depth_done = 0
    last_cost = 0.0
    branch = _branch(our_ids, opp_ids) + len(switches)
    for depth in range(1, 5):
        remaining = deadline - time.perf_counter()
        if depth > 1 and last_cost > 0 and last_cost * branch > remaining:
            break
        started = time.perf_counter()
        try:
            scores, switch_scores = _root_scores(
                poke_engine,
                engine_state,
                our_ids,
                opp_ids,
                depth,
                deadline,
                net,
                state,
                _action_weights(state.opp_species, opp_ids),
                switches,
            )
        except _Budget:
            break
        except (TypeError, ValueError, RuntimeError, AttributeError):
            break
        completed = scores
        completed_switches = switch_scores
        depth_done = depth
        last_cost = time.perf_counter() - started
    if completed is None or depth_done < 1:
        return None
    return MultiPlyResult(
        scores=tuple(completed),
        depth=depth_done,
        switches=tuple(completed_switches),
    )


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
    switches: Sequence[ActionOption],
) -> tuple[list[float], list[tuple[str, float]]]:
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
    switch_scores: list[tuple[str, float]] = []
    for action in switches:
        species = _species_id(action.name)
        switch_scores.append(
            (
                species,
                _weighted_opp(
                    poke_engine,
                    engine_state,
                    species,
                    opp_ids,
                    opp_weights,
                    our_ids,
                    depth,
                    deadline,
                    net,
                    public,
                ),
            )
        )
    return scores, switch_scores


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
    our_side = engine_state.side_one  # type: ignore[attr-defined]
    their_side = engine_state.side_two  # type: ignore[attr-defined]
    our_moves = _slot_moves(_active(our_side)) or our_ids
    opponent = _active(their_side)
    opp_moves = _slot_moves(opponent) or opp_ids
    weights = _opp_weights(str(getattr(opponent, "id", public.opp_species)), opp_moves)
    best = -10.0
    for our in our_moves:
        best = max(
            best,
            _weighted_opp(
                poke_engine,
                engine_state,
                our,
                opp_moves,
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
    return _action_weights(species, opp_ids)


def _action_weights(species: str, actions: list[str]) -> list[float]:
    """Move counts from the replay table. A missing switch gets a share of the mean."""
    model = _cached_model()
    if model is None:
        return [1.0] * len(actions)
    raw = [float(model.weight(species, action)) for action in actions]  # type: ignore[attr-defined]
    known = [weight for weight in raw if weight > 0.25]
    floor = (sum(known) / len(known) * 0.3) if known else 1.0
    return [weight if weight > 0.25 else floor for weight in raw]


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
    heuristic = _hp_delta(engine_state) + book_value(
        our_toxic=public.our_toxic, opp_toxic=public.opp_toxic
    )
    if net is None:
        return heuristic
    try:
        our_side = engine_state.side_one  # type: ignore[attr-defined]
        their_side = engine_state.side_two  # type: ignore[attr-defined]
        us = _active(our_side)
        them = _active(their_side)
        leaf_state = PublicState(
            our_hp=_ratio(getattr(us, "hp", 0), getattr(us, "maxhp", 1)),
            opp_hp=_ratio(getattr(them, "hp", 0), getattr(them, "maxhp", 1)),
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
            our_species=str(getattr(us, "id", "")),
            opp_species=str(getattr(them, "id", "")),
            our_speed=float(getattr(us, "speed", 0) or 0),
            opp_speed=float(getattr(them, "speed", 0) or 0),
            belief_top=public.belief_top,
            roles_alive=public.roles_alive,
            opp_item=public.opp_item,
            weather_turns=public.weather_turns,
            our_toxic=public.our_toxic,
            opp_toxic=public.opp_toxic,
            opp_sleep_clause=public.opp_sleep_clause,
        )
        dummy = move_option("tackle", ())
        _scores, win_p = score_actions(net, state_vector(leaf_state), [action_vector(dummy)])
    except (RuntimeError, ValueError, AttributeError, TypeError):
        return heuristic
    return heuristic + (win_p - 0.5)


def _hp_delta(engine_state: object) -> float:
    ours = _party_hp(engine_state.side_one)  # type: ignore[attr-defined]
    theirs = _party_hp(engine_state.side_two)  # type: ignore[attr-defined]
    return ours - theirs


def _party_hp(side: object) -> float:
    total = 0.0
    for mon in side.pokemon:  # type: ignore[attr-defined]
        ident = str(getattr(mon, "id", "") or "").upper()
        if ident in {"", "NONE"} or float(getattr(mon, "maxhp", 0) or 0) <= 0:
            continue
        total += _ratio(mon.hp, mon.maxhp)
    return total


def _active(side: object) -> object:
    party = side.pokemon  # type: ignore[attr-defined]
    index = int(getattr(side, "active_index", 0) or 0)
    if index < 0 or index >= len(party):
        return party[0]
    return party[index]


def _slot_moves(pokemon: object) -> list[str]:
    ids: list[str] = []
    for move in getattr(pokemon, "moves", ()) or ():
        ident = str(getattr(move, "id", "") or "").lower()
        if ident and ident != "none":
            ids.append(ident)
        if len(ids) == 4:
            break
    return ids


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
    switches: Sequence[ActionOption] = (),
    opponent_switches: Sequence[ActionOption] = (),
) -> object:
    defender = moves[0].defender_types if moves else ()
    ours = [
        _pokemon(
            poke_engine,
            state.our_species or "pikachu",
            our_types,
            our_ids,
            hp_ratio=state.our_hp,
            speed=state.our_speed,
            status=state.our_status,
        )
    ]
    for action in switches[:5]:
        ours.append(
            _pokemon(
                poke_engine,
                action.name,
                action.switch_types,
                list(action.switch_moves) or ["tackle"],
                hp_ratio=action.switch_hp or 1.0,
                speed=action.switch_speed,
            )
        )
    theirs = [
        _pokemon(
            poke_engine,
            state.opp_species or "geodude",
            defender,
            opp_ids,
            hp_ratio=state.opp_hp,
            speed=state.opp_speed,
            status=state.opp_status,
            item=state.opp_item or "leftovers",
        )
    ]
    for action in opponent_switches[:2]:
        theirs.append(
            _pokemon(
                poke_engine,
                action.name,
                action.switch_types,
                list(action.switch_moves) or ["tackle"],
                hp_ratio=action.switch_hp or 1.0,
                speed=action.switch_speed,
            )
        )
    engine_state = poke_engine.State(  # type: ignore[attr-defined]
        side_one=_side(poke_engine, ours, state.our_boosts, state.our_rocks, state.our_spikes),
        side_two=_side(poke_engine, theirs, state.opp_boosts, state.opp_rocks, state.opp_spikes),
    )
    weather = _weather_id(state.weather)
    if weather:
        engine_state.weather = weather
    return engine_state


def _weather_id(weather: str) -> str:
    key = "".join(char for char in weather.casefold() if char.isalnum())
    return {
        "sun": "SUN",
        "sunnyday": "SUN",
        "rain": "RAIN",
        "raindance": "RAIN",
        "sand": "SAND",
        "sandstorm": "SAND",
        "hail": "HAIL",
    }.get(key, "")


def _side(
    poke_engine: object,
    pokemon: list[object],
    boosts: tuple[float, float, float, float, float],
    rocks: bool,
    spikes: int,
) -> object:
    attack, defense, special_attack, special_defense, speed = boosts
    return poke_engine.Side(  # type: ignore[attr-defined]
        pokemon=pokemon,
        attack_boost=int(attack),
        defense_boost=int(defense),
        special_attack_boost=int(special_attack),
        special_defense_boost=int(special_defense),
        speed_boost=int(speed),
        side_conditions=poke_engine.SideConditions(  # type: ignore[attr-defined]
            stealth_rock=1 if rocks else 0,
            spikes=max(0, min(3, int(spikes))),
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
    status: str = "",
    item: str = "leftovers",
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
        item=_item_id(item),
        nature="serious",
        speed=max(1, int(speed) if speed else 150),
        status=_status_id(status),
        moves=[poke_engine.Move(id=move, pp=16) for move in moves[:4]],  # type: ignore[attr-defined]
    )


def _item_id(item: str) -> str:
    cleaned = "".join(char for char in item.casefold() if char.isalnum())
    return cleaned or "leftovers"


def _status_id(status: str) -> str:
    key = "".join(char for char in status.casefold() if char.isalnum())
    return {
        "brn": "BURN",
        "burn": "BURN",
        "par": "PARALYZE",
        "paralyze": "PARALYZE",
        "paralysis": "PARALYZE",
        "psn": "POISON",
        "poison": "POISON",
        "tox": "TOXIC",
        "toxic": "TOXIC",
        "slp": "SLEEP",
        "sleep": "SLEEP",
        "frz": "FREEZE",
        "freeze": "FREEZE",
    }.get(key, "NONE")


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
