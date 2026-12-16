"""Legal-move baselines used by the smoke battle and, later, the arena.

RandomLegalPlayer samples a legal move uniformly and switches only when no move
is available. MaxDamagePlayer plays the highest base-power legal move. Neither
baseline models hidden information.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Protocol, TypeVar

from poke_env.battle import AbstractBattle
from poke_env.player import BattleOrder, Player


class RatedMove(Protocol):
    """The slice of a Showdown move these baselines read."""

    @property
    def id(self) -> str: ...

    @property
    def base_power(self) -> float: ...


M = TypeVar("M", bound=RatedMove)


def select_max_damage_move(moves: Sequence[M]) -> M:
    """Return the move with the highest base power.

    Ties break on move id so the choice is deterministic.
    """
    if not moves:
        raise ValueError("select_max_damage_move requires at least one move")
    return max(moves, key=lambda move: (float(move.base_power), move.id))


def select_random_move(moves: Sequence[M], rng: random.Random | None = None) -> M:
    """Return one move uniformly at random."""
    if not moves:
        raise ValueError("select_random_move requires at least one move")
    chooser = rng if rng is not None else random
    return chooser.choice(list(moves))


class RandomLegalPlayer(Player):
    """Choose a uniformly random legal move, or a random switch when forced."""

    def choose_move(self, battle: AbstractBattle) -> BattleOrder:
        moves = list(battle.available_moves)
        if moves:
            return self.create_order(select_random_move(moves))
        return self.choose_random_move(battle)


class MaxDamagePlayer(Player):
    """Choose the highest-base-power legal move, or a random switch when forced."""

    def choose_move(self, battle: AbstractBattle) -> BattleOrder:
        moves = list(battle.available_moves)
        if moves:
            return self.create_order(select_max_damage_move(moves))
        return self.choose_random_move(battle)
