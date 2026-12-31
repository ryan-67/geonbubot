"""Complete set conditioning uses generator counts, never action frequencies."""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from geonbubot.belief.complete import sample_sets
from geonbubot.belief.posterior import Evidence
from geonbubot.data.sets import FullSet, RandbatsSnapshot, load_sets
from geonbubot.engine.native import _completed_moves, _world_plans


@pytest.fixture(scope="module")
def snapshot() -> RandbatsSnapshot:
    return load_sets()


def test_systematic_draws_are_reproducible_and_proportional() -> None:
    a = FullSet(90, "leftovers", "levitate", ("toxic",), "A", 3)
    b = replace(a, item="lifeorb", role="B", count=1)
    for seed in ("one", "two", "three"):
        draws = sample_sets((a, b), Evidence(), level=90, worlds=12, seed=seed)
        assert draws == sample_sets((a, b), Evidence(), level=90, worlds=12, seed=seed)
        assert draws.count(a) == 9
        assert draws.count(b) == 3
    assert sample_sets((a, b), Evidence(), level=89, worlds=12, seed="one") == []


def test_condition_slots_together(snapshot: RandbatsSnapshot) -> None:
    def sample(evidence: Evidence) -> list[FullSet]:
        return sample_sets(snapshot.full["beartic"], evidence, level=94, worlds=12, seed="test")

    assert {s.item for s in sample(Evidence())} == {"lifeorb", "choiceband"}
    band = sample(Evidence(item="Choice Band", implied_item="Life Orb"))
    assert len(band) == 12
    assert all("swordsdance" not in s.moves and s.item == "choiceband" for s in band)
    setup = sample(Evidence(moves=frozenset({"Swords Dance"}), implied_item="Choice Band"))
    assert len(setup) == 12
    assert all(s.item == "lifeorb" and "superpower" in s.moves for s in setup)
    assert sample(Evidence(ability="Ice Body")) == []
    assert sample(Evidence(moves=frozenset({"Surf"}))) == []


def test_hidden_power_and_spent_slots(snapshot: RandbatsSnapshot) -> None:
    bank = snapshot.full["manectricmega"]
    for move in ("hiddenpower", "hiddenpowerice60"):
        evidence = Evidence(moves=frozenset({move, "thunderbolt"}))
        s = sample_sets(bank, evidence, level=78, worlds=1, seed="test")[0]
        mon = SimpleNamespace(
            moves=[
                SimpleNamespace(id=move, current_pp=2),
                SimpleNamespace(id="thunderbolt", current_pp=0),
            ]
        )
        moves = dict(_completed_moves(mon, s))
        assert moves["hiddenpowerice60"] == 2
        assert "thunderbolt" not in moves
        assert len(moves) == 3


def test_plan_preserves_role_fallback_and_skips_transform(snapshot: RandbatsSnapshot) -> None:
    active = SimpleNamespace(species="entei", item="unknown_item", level=77, moves={})
    battle = SimpleNamespace(opponent_active_pokemon=active, opponent_team={"active": active})
    old = _world_plans(battle, snapshot, 12, "", joint_sets=False)
    assert _world_plans(battle, replace(snapshot, full={}), 12, "", joint_sets=True) == old
    plans = _world_plans(battle, snapshot, 12, "", joint_sets=True)
    assert len(plans) == 12
    assert all(weight == 1 / 12 and id(active) in draws for _, weight, _, draws in plans)
    active.transformed = True
    assert all(not draws for *_, draws in _world_plans(battle, snapshot, 12, "", joint_sets=True))


def test_missing_full_sets_fall_back_to_roles(snapshot: RandbatsSnapshot) -> None:
    active = SimpleNamespace(species="entei", item="unknown_item", level=77, moves={})
    battle = SimpleNamespace(opponent_active_pokemon=active, opponent_team={"active": active})
    fallback = _world_plans(battle, replace(snapshot, full={}), 12, "", joint_sets=True)
    roles = _world_plans(battle, snapshot, 12, "", joint_sets=False)
    assert fallback == roles
    assert all(not draws for *_, draws in fallback)


def test_fainted_opponents_are_not_sampled(snapshot: RandbatsSnapshot) -> None:
    active = SimpleNamespace(
        species="entei", item="unknown_item", level=77, moves={}, fainted=False, transformed=False
    )
    fainted = SimpleNamespace(
        species="raikou", item="unknown_item", level=77, moves={}, fainted=True, transformed=False
    )
    battle = SimpleNamespace(
        opponent_active_pokemon=active,
        opponent_team={"active": active, "bench": fainted},
        battle_tag="fainted-skip",
    )
    plans = _world_plans(battle, snapshot, 12, "", joint_sets=True)
    assert plans
    assert all(id(active) in draws and id(fainted) not in draws for *_, draws in plans)


def test_turn_in_the_sample_seed_changes_the_draw(snapshot: RandbatsSnapshot) -> None:
    active = SimpleNamespace(species="entei", item="unknown_item", level=77, moves={})
    battle = SimpleNamespace(
        opponent_active_pokemon=active,
        opponent_team={"active": active},
        battle_tag="seed-turn",
        turn=3,
    )
    first = _world_plans(battle, snapshot, 12, "", joint_sets=True, seed_turn=True)
    battle.turn = 4
    second = _world_plans(battle, snapshot, 12, "", joint_sets=True, seed_turn=True)
    same = _world_plans(battle, snapshot, 12, "", joint_sets=True, seed_turn=False)
    battle.turn = 3
    again = _world_plans(battle, snapshot, 12, "", joint_sets=True, seed_turn=False)
    assert first != second
    assert same == again
