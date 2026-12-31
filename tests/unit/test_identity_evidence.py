"""Public-identity regressions from the first complete-set screen."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from poke_env.battle import Battle

from geonbubot.belief.illusion import original_items, repair_illusion
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.engine.native import _completed_moves, _world_plans
from geonbubot.engine.stats import gen6_stat


@pytest.fixture(scope="module")
def snapshot() -> RandbatsSnapshot:
    return load_sets()


def _mon(species: str, level: int, item: str = "unknown_item", *moves: str):
    return SimpleNamespace(
        species=species,
        level=level,
        item=item,
        moves={name: SimpleNamespace(id=name, current_pp=7) for name in moves},
    )


def _plans(snapshot: RandbatsSnapshot, *mons: object):
    battle = SimpleNamespace(
        battle_tag="case", opponent_active_pokemon=mons[0], opponent_team=dict(enumerate(mons))
    )
    return [
        s
        for _, _, _, s in _world_plans(
            battle, snapshot, 12, "", joint_sets=True, identity_evidence=True
        )
    ]


def test_same_level_mewtwo_and_gengar(snapshot: RandbatsSnapshot) -> None:
    # Game 10 turn 7. Calm Mind on Mega Y was invisible under an X-only prior.
    m = _mon("mewtwo", 69)
    rows = [p[id(m)] for p in _plans(snapshot, m)]
    assert {r.item for r in rows} == {"mewtwonitex", "mewtwonitey"}
    assert any("calmmind" in r.moves for r in rows)
    m.moves["calmmind"] = SimpleNamespace(id="calmmind")
    assert all(p[id(m)].item == "mewtwonitey" for p in _plans(snapshot, m))
    # Game 62 turn 4. Gengar's level also admits the non-Mega pool.
    g = _mon("gengar", 77)
    rows = [p[id(g)] for p in _plans(snapshot, g)]
    assert any("destinybond" in r.moves for r in rows)
    assert any(r.item != "gengarite" for r in rows)
    assert all(p[id(g)].item != "gengarite" for p in _plans(snapshot, g, m))


def test_multiple_ambiguous_holders_share_one_mega(snapshot: RandbatsSnapshot) -> None:
    g, a = _mon("gengar", 77), _mon("audino", 92)
    plans = _plans(snapshot, g, a)
    assert all(sum(r.item in {"gengarite", "audinite"} for r in p.values()) <= 1 for p in plans)
    assert any(p[id(g)].item == "gengarite" for p in plans)
    assert any(p[id(a)].item == "audinite" for p in plans)
    holder = _mon("manectric", 78)
    holder.fainted = True
    assert all(p[id(g)].item != "gengarite" for p in _plans(snapshot, g, holder))


def test_illusion_recovers_moves_item_and_actual_species(snapshot: RandbatsSnapshot) -> None:
    import logging

    # Game 31 turns 18-22. The real Tropius had shown Leech Seed.
    events = [
        "|switch|p2a: Tropius|Tropius, L94|100/100",
        "|move|p2a: Tropius|Leech Seed|p1a: Medicham",
        "|switch|p2a: Spinda|Spinda, L97|100/100",
        "|switch|p2a: Tropius|Tropius, L94|100/100",
        "|move|p2a: Tropius|Dark Pulse|p1a: Medicham",
        "|-damage|p2a: Tropius|90/100|[from] item: Life Orb",
    ]
    b = Battle("", "", logging.getLogger(__name__), gen=6)
    b.player_role = "p1"
    b.parse_message(["", "switch", "p1a: Medicham", "Medicham, L78", "100/100"])
    for e in events:
        b.parse_message(e.split("|"))
    repaired = repair_illusion(b, snapshot, b._build_replay_log())
    assert b.opponent_active_pokemon.species == "tropius"
    assert repaired.opponent_active_pokemon.species == "zoroark"
    assert set(repaired.opponent_active_pokemon.moves) == {"darkpulse"}
    assert repaired.opponent_active_pokemon.item == "lifeorb"
    for e in ["|replace|p2a: Zoroark|Zoroark, L81", "|switch|p2a: Tropius|Tropius, L94|81/100"]:
        b.parse_message(e.split("|"))
    repaired = repair_illusion(b, snapshot, b._build_replay_log())
    assert set(repaired.opponent_active_pokemon.moves) == {"leechseed"}
    assert repaired.opponent_active_pokemon.item == "unknown_item"
    assert "darkpulse" in b.opponent_active_pokemon.moves


def test_no_false_illusion_on_called_moves_or_normal_bench_healing(
    snapshot: RandbatsSnapshot,
) -> None:
    b = SimpleNamespace(player_role="p1")
    log = "\n".join(
        [
            "|switch|p2a: Liepard|Liepard, L85|66/100",
            "|move|p2a: Liepard|Dark Pulse|p1a: Arcanine|[from] move: Copycat",
            "|switch|p2a: Spinda|Spinda, L97|100/100",
            "|switch|p2a: Liepard|Liepard, L85|100/100",
        ]
    )
    assert repair_illusion(b, snapshot, log) is b


def test_wigglytuff_hp_and_trick_reveal(snapshot: RandbatsSnapshot) -> None:
    # Game 32. The switch-in already contradicts the apparent holder's HP.
    b = SimpleNamespace(player_role="p1")
    log = "\n".join(
        [
            "|switch|p1a: Mantine|Mantine, L90|100/100",
            "|switch|p2a: Wigglytuff|Wigglytuff, L93|45/100 brn",
            "|switch|p2a: Bellossom|Bellossom, L96|100/100",
            "|switch|p2a: Wigglytuff|Wigglytuff, L93|100/100",
        ]
    )
    assert repair_illusion(b, snapshot, log).opponent_active_pokemon.species == "zoroark"
    log += (
        "\n|move|p2a: Wigglytuff|Trick|p1a: Mantine"
        "\n|-item|p1a: Mantine|Choice Specs|[from] move: Trick"
        "\n|-item|p2a: Wigglytuff|Leftovers|[from] move: Trick"
    )
    view = repair_illusion(b, snapshot, log)
    z = view.opponent_active_pokemon
    assert original_items(view.replay_log, "p1") == {"zoroark": "choicespecs"}
    assert z.item == "leftovers"
    plans = _world_plans(view, snapshot, 12, "", joint_sets=True, identity_evidence=True)
    assert all(s[id(z)].item == "choicespecs" for _, _, _, s in plans)


def test_shedinja_and_unseen_pp(snapshot: RandbatsSnapshot) -> None:
    # Game 83 turn 27. The old mapper produced 155 HP and 16 Shadow Sneak PP.
    assert gen6_stat(1, 95, 31, 85, hp=True) == 1
    assert gen6_stat(1, 95, 31, 85, hp=False) > 1
    foe = _mon("shedinja", 95, "unknown_item", "swordsdance")
    moves = dict(_completed_moves(foe, snapshot.full["shedinja"][0]))
    assert moves["shadowsneak"] == 48 and moves["swordsdance"] == 7
