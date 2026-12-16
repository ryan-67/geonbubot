"""Selection rules for the S1 baselines. No server required."""

from __future__ import annotations

import random

import pytest
from hypothesis import given
from hypothesis import strategies as st

from geonbubot.agent.baselines import select_max_damage_move, select_random_move


class _Move:
    def __init__(self, move_id: str, base_power: float) -> None:
        self._id = move_id
        self._base_power = base_power

    @property
    def id(self) -> str:
        return self._id

    @property
    def base_power(self) -> float:
        return self._base_power


def test_max_damage_picks_highest_base_power() -> None:
    moves = [_Move("tackle", 40), _Move("earthquake", 100), _Move("growl", 0)]
    assert select_max_damage_move(moves).id == "earthquake"


def test_max_damage_tie_breaks_on_id() -> None:
    moves = [_Move("a", 80), _Move("c", 80), _Move("b", 80)]
    assert select_max_damage_move(moves).id == "c"


def test_max_damage_rejects_an_empty_pool() -> None:
    with pytest.raises(ValueError, match="at least one"):
        select_max_damage_move([])


def test_random_move_uses_the_injected_rng() -> None:
    moves = [_Move("one", 40), _Move("two", 60), _Move("three", 80)]
    chosen = select_random_move(moves, random.Random(0))
    assert chosen.id == select_random_move(moves, random.Random(0)).id
    assert chosen in moves


@given(powers=st.lists(st.integers(min_value=0, max_value=250), min_size=1, max_size=8))
def test_max_damage_is_maximal(powers: list[int]) -> None:
    moves = [_Move(str(index), power) for index, power in enumerate(powers)]
    chosen = select_max_damage_move(moves)
    assert chosen.base_power == max(powers)
