"""Structural properties of complete-team samples and conditional frequencies."""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import replace

import pytest

from geonbubot.belief.teams import Member, Team, complete_team, traits
from geonbubot.data.sets import RandbatsSnapshot, load_sets


@pytest.fixture(scope="module")
def snapshot() -> RandbatsSnapshot:
    return load_sets()


def mon(key: str, *moves: str, level: int = 80, ability: str = "") -> Member:
    return Member(key, level, ability, frozenset(moves))


@pytest.mark.parametrize(
    ("existing", "blocked"),
    [
        (["rotomwash"], "rotomheat"),
        (["rayquazamega"], "latiasmega"),
        (["yanmega", "volcarona"], "scizor"),  # third Bug
        (["dragonite"], "flygon"),  # two quadruple Ice weaknesses
        (["ninetales", "golem", "electrode"], "magmar"),  # four Ground weaknesses
        (["chansey"], "blissey"),
        (["carbink"], "meowstic"),
        (["ariados"], "smeargle"),
        (["parasect"], "charizardmegay"),
        (["hippowdon"], "shedinja"),
    ],
)
def test_composition(existing: list[str], blocked: str) -> None:
    assert not Team([mon(key) for key in existing]).accepts(mon(blocked))


def test_move_roles_and_max_level() -> None:
    side = Team([mon("starmie", "rapidspin", level=100), mon("skarmory", "spikes", "stealthrock")])
    assert not side.accepts(mon("crobat", "defog"))
    assert not side.accepts(mon("regirock", "stealthrock"))
    assert not side.accepts(mon("delibird", level=100))
    assert side.accepts(mon("garbodor", "spikes"))
    side.add(mon("garbodor", "spikes"))
    assert not side.accepts(mon("cacturne", "spikes"))
    assert not Team([mon("vileplume", "aromatherapy")]).accepts(mon("miltank", "healbell"))
    assert Team([mon("yanmega")]).accepts(mon("gengarmega"))


def test_seeds_sets_and_revealed_members(snapshot: RandbatsSnapshot) -> None:
    known = [mon("gengarmega", "shadowball"), mon("lanturn", "healbell")]

    def sample(seed: int):
        return complete_team(snapshot, known, 4, random.Random(seed))

    assert sample(7) == sample(7)
    assert sample(7) != sample(8)
    for seed in range(50):
        draws = sample(seed)
        assert len(draws) == 4
        assert len({traits(d.key).base for d in draws}) == 4
        assert draws[-1].completion.ability != "illusion"
        for draw in draws:
            assert not traits(draw.key).mega
            assert traits(draw.key).base not in {"gengar", "lanturn"}
            assert not set(draw.completion.moves) & {"aromatherapy", "healbell"}
            assert draw.completion in snapshot.full[draw.key]


def test_base_set_implies_another_mega(snapshot: RandbatsSnapshot) -> None:
    # Ordinary level 71 excludes both Mega Mewtwo sets at level 69.
    known = [mon("mewtwo", level=71)]
    for seed in range(10):
        (draw,) = complete_team(snapshot, known, 1, random.Random(seed))
        assert traits(draw.key).mega and traits(draw.key).base != "mewtwo"


def test_both_species_and_complete_rows_use_counts(snapshot: RandbatsSnapshot) -> None:
    a, b = snapshot.full["beartic"][:2]
    c = snapshot.full["dodrio"][0]
    small = replace(
        snapshot,
        full={
            "beartic": (replace(a, count=6), replace(b, count=2)),
            "dodrio": (replace(c, count=2),),
        },
    )
    rng = random.Random(142)
    outcomes = Counter(complete_team(small, [], 1, rng)[0] for _ in range(500))
    by_set = {x.completion.moves: n for x, n in outcomes.items()}
    assert 255 < by_set[a.moves] < 345
    assert 65 < by_set[b.moves] < 135
    assert 65 < by_set[c.moves] < 135
    assert complete_team(replace(snapshot, full={}), [], 1, rng) == []
    with pytest.raises(ValueError, match="No complete set"):
        complete_team(small, [mon("beartic"), mon("dodrio")], 1, rng)
