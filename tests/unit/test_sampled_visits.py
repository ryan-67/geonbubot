"""Probability mass belongs to each sampled world, independent of search speed."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from geonbubot.data.sets import load_sets
from geonbubot.engine.native import _complete_samples, weighted_visit_shares

A = ("earthquake", False)
B = ("earthquake", True)
C = ("blissey", False)


def test_share_policy_normalizes_before_mixing() -> None:
    # The cheap world gives A 9000 visits. The likely world still favors B.
    policy = weighted_visit_shares([(0.2, {A: 9000, B: 1000}), (0.8, {B: 8, C: 2})])
    assert policy == pytest.approx({A: 0.18, B: 0.66, C: 0.16})
    assert policy == weighted_visit_shares([(0.2, {A: 9, B: 1}), (0.8, {B: 8, C: 2})])


def test_missing_actions_get_zero_and_empty_searches_get_no_mass() -> None:
    policy = weighted_visit_shares([(0.25, {A: 5}), (0.25, {C: 1}), (0.5, {}), (0, {C: 9})])
    assert policy == {A: 0.5, C: 0.5}
    assert weighted_visit_shares([(1, {}), (1, {B: 0})]) == {}


def test_only_complete_samples_are_eligible() -> None:
    snapshot = load_sets()
    active = SimpleNamespace()
    reserve = SimpleNamespace()
    battle = SimpleNamespace(
        opponent_active_pokemon=active, opponent_team={"a": active, "b": reserve}
    )
    plan = {id(active): snapshot.full["beartic"][0]}
    assert not _complete_samples(battle, snapshot, plan)
    reserve.fainted = True
    assert _complete_samples(battle, snapshot, plan)
    assert not _complete_samples(battle, replace(snapshot, full={}), plan)
