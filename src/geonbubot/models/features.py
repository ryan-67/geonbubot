"""Public-information features shared by training and search.

The vectors are small on purpose: a CPU net has to score every legal action
in a few milliseconds. Species identity is a stable hash bucket, not a
one-hot over the whole dex.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from poke_env.battle import Move, PokemonType
from poke_env.data import GenData

from geonbubot.belief.posterior import normalize_name
from geonbubot.formats import BATTLE_FORMAT

_GEN = 6
_CHART = GenData.from_gen(_GEN).type_chart
_STATUSES = ("", "brn", "par", "psn", "tox", "slp", "frz")
_WEATHERS = ("", "sunnyday", "raindance", "sandstorm", "hail")
_BOOSTS = ("atk", "def", "spa", "spd", "spe")
_BUCKETS = 8

STATE_DIM = 2 + 1 + 2 + len(_BOOSTS) * 2 + 2 + 4 + len(_WEATHERS) + _BUCKETS * 2 + 4
_ACTION_BUCKETS = 4
ACTION_DIM = 6 + _ACTION_BUCKETS


@dataclass(frozen=True)
class PublicState:
    """What one player can see, with no names and no hidden sets."""

    our_hp: float
    opp_hp: float
    turn: int
    our_remaining: int
    opp_remaining: int
    our_boosts: tuple[float, float, float, float, float]
    opp_boosts: tuple[float, float, float, float, float]
    our_status: str
    opp_status: str
    our_rocks: bool
    opp_rocks: bool
    our_spikes: int
    opp_spikes: int
    weather: str
    our_species: str
    opp_species: str
    our_speed: float = 0.0
    opp_speed: float = 0.0
    belief_top: float = 1.0
    roles_alive: float = 1.0
    opp_item: str = ""
    weather_turns: int = 0
    our_toxic: int = 0
    opp_toxic: int = 0
    opp_sleep_clause: bool = False


@dataclass(frozen=True)
class ActionOption:
    """One legal move or switch."""

    kind: str
    name: str
    base_power: float
    move_type: str
    stab: bool
    switch_hp: float
    defender_types: tuple[str, ...] = ()
    switch_types: tuple[str, ...] = ()
    switch_moves: tuple[str, ...] = ()
    switch_speed: float = 0.0
    pp_spent: int = 0


def blank_state() -> PublicState:
    """A turn-1 state used for shape checks."""
    zeros = (0.0, 0.0, 0.0, 0.0, 0.0)
    return PublicState(
        our_hp=1.0,
        opp_hp=1.0,
        turn=1,
        our_remaining=6,
        opp_remaining=6,
        our_boosts=zeros,
        opp_boosts=zeros,
        our_status="",
        opp_status="",
        our_rocks=False,
        opp_rocks=False,
        our_spikes=0,
        opp_spikes=0,
        weather="",
        our_species="pikachu",
        opp_species="gyarados",
    )


def state_vector(state: PublicState) -> list[float]:
    """Fixed-length state features."""
    vector = [
        _clip01(state.our_hp),
        _clip01(state.opp_hp),
        min(state.turn, 40) / 40.0,
        min(state.our_remaining, 6) / 6.0,
        min(state.opp_remaining, 6) / 6.0,
        *(_clip_boost(value) for value in state.our_boosts),
        *(_clip_boost(value) for value in state.opp_boosts),
        _status_code(state.our_status),
        _status_code(state.opp_status),
        1.0 if state.our_rocks else 0.0,
        1.0 if state.opp_rocks else 0.0,
        min(state.our_spikes, 3) / 3.0,
        min(state.opp_spikes, 3) / 3.0,
    ]
    weather = normalize_name(state.weather)
    vector.extend(1.0 if weather == name else 0.0 for name in _WEATHERS)
    vector.extend(_buckets(state.our_species))
    vector.extend(_buckets(state.opp_species))
    vector.append(min(max(state.our_speed, 0.0), 500.0) / 500.0)
    vector.append(min(max(state.opp_speed, 0.0), 500.0) / 500.0)
    vector.append(_clip01(state.belief_top))
    vector.append(min(max(state.roles_alive, 0.0), 4.0) / 4.0)
    if len(vector) != STATE_DIM:
        raise RuntimeError(f"state vector is {len(vector)}, expected {STATE_DIM}")
    return vector


def action_vector(action: ActionOption, *, our_types: tuple[str, ...] = ()) -> list[float]:
    """Fixed-length action features, including a rough type matchup."""
    is_move = 1.0 if action.kind == "move" else 0.0
    effectiveness = 1.0
    if action.kind == "move" and action.move_type:
        effectiveness = type_effectiveness(action.move_type, action.defender_types)
    vector = [
        is_move,
        min(action.base_power, 250.0) / 250.0,
        effectiveness / 4.0,
        0.0 if action.kind == "move" else 1.0,
        _clip01(action.switch_hp),
        1.0 if action.stab or _stab(action.move_type, our_types) else 0.0,
        *_action_buckets(action.name),
    ]
    if len(vector) != ACTION_DIM:
        raise RuntimeError(f"action vector is {len(vector)}, expected {ACTION_DIM}")
    return vector


def move_option(name: str, defender_types: tuple[str, ...]) -> ActionOption:
    """Build a move option from a Showdown move name or id."""
    power, move_type = _move_stats(name)
    return ActionOption(
        kind="move",
        name=normalize_name(name),
        base_power=power,
        move_type=move_type,
        stab=False,
        switch_hp=0.0,
        defender_types=defender_types,
    )


def type_effectiveness(attack_type: str, defender_types: tuple[str, ...]) -> float:
    """Gen 6 damage multiplier of one attacking type into the defender's types."""
    try:
        attacker = PokemonType[attack_type.upper()]
    except KeyError:
        return 1.0
    multiplier = 1.0
    for defender in defender_types:
        try:
            defending = PokemonType[defender.upper()]
        except KeyError:
            continue
        multiplier *= float(attacker.damage_multiplier(defending, type_chart=_CHART))
    return multiplier


def _move_stats(name: str) -> tuple[float, str]:
    ident = normalize_name(name)
    if not ident:
        return 0.0, ""
    try:
        move = Move(ident, gen=_GEN)
    except (ValueError, KeyError):
        return 0.0, ""
    move_type = move.type.name if move.type is not None else ""
    return float(move.base_power), move_type


def _stab(move_type: str, our_types: tuple[str, ...]) -> bool:
    if not move_type:
        return False
    return move_type.upper() in {typing.upper() for typing in our_types}


def _buckets(species: str) -> list[float]:
    return _hash_buckets(species, _BUCKETS)


def _action_buckets(name: str) -> list[float]:
    return _hash_buckets(name, _ACTION_BUCKETS)


def _hash_buckets(name: str, count: int) -> list[float]:
    vector = [0.0] * count
    if not name:
        return vector
    digest = hashlib.sha256(normalize_name(name).encode()).digest()
    vector[digest[0] % count] = 1.0
    return vector


def _status_code(status: str) -> float:
    key = normalize_name(status)
    try:
        return _STATUSES.index(key) / max(len(_STATUSES) - 1, 1)
    except ValueError:
        return 0.0


def _clip01(value: float) -> float:
    return min(max(value, 0.0), 1.0)


def _clip_boost(value: float) -> float:
    return min(max(value, -6.0), 6.0) / 6.0


def format_id() -> str:
    """Battle format these features were sized for."""
    return BATTLE_FORMAT
