"""Public Mega, Illusion, and unseen-PP corrections."""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from poke_env.battle import Battle, Move

from geonbubot.belief.illusion import original_items, repair_illusion
from geonbubot.data.sets import RandbatsSnapshot, load_sets, normalize_name
from geonbubot.engine.native import _completed_moves, _world_plans


@pytest.fixture(scope="module")
def snapshot() -> RandbatsSnapshot:
    return load_sets()


def _mon(species: str, level: int, item: str = "unknown_item", *moves: str) -> SimpleNamespace:
    return SimpleNamespace(
        species=species,
        name=species,
        level=level,
        item=item,
        ability="unknown_ability",
        fainted=False,
        transformed=False,
        moves={name: SimpleNamespace(id=name, current_pp=7) for name in moves},
    )


def _plans(snapshot: RandbatsSnapshot, *mons: object) -> list[dict[int, object]]:
    battle = SimpleNamespace(
        battle_tag="case",
        player_role="p1",
        replay_log="",
        opponent_active_pokemon=mons[0],
        opponent_team=dict(enumerate(mons)),
    )
    return [
        sampled
        for _, _, _, sampled in _world_plans(
            battle, snapshot, 12, "", joint_sets=True, identity_evidence=True
        )
    ]


def test_same_level_mewtwo_keeps_both_stones(snapshot: RandbatsSnapshot) -> None:
    mewtwo = _mon("mewtwo", 69)
    rows = [plan[id(mewtwo)] for plan in _plans(snapshot, mewtwo)]
    assert {row.item for row in rows} == {"mewtwonitex", "mewtwonitey"}
    assert any("calmmind" in row.moves for row in rows)
    mewtwo.moves["calmmind"] = SimpleNamespace(id="calmmind", current_pp=16)
    assert all(plan[id(mewtwo)].item == "mewtwonitey" for plan in _plans(snapshot, mewtwo))


def test_gengar_keeps_the_mega_set_until_a_stone_is_spent(snapshot: RandbatsSnapshot) -> None:
    gengar = _mon("gengar", 77)
    rows = [plan[id(gengar)] for plan in _plans(snapshot, gengar)]
    assert any("destinybond" in row.moves for row in rows)
    assert any(row.item != "gengarite" for row in rows)
    holder = _mon("manectric", 78)
    holder.fainted = True
    holder.species = "manectricmega"
    assert all(plan[id(gengar)].item != "gengarite" for plan in _plans(snapshot, gengar, holder))


def test_two_ambiguous_holders_share_one_mega(snapshot: RandbatsSnapshot) -> None:
    gengar, audino = _mon("gengar", 77), _mon("audino", 92)
    plans = _plans(snapshot, gengar, audino)
    assert all(
        sum(row.item in {"gengarite", "audinite"} for row in plan.values()) <= 1 for plan in plans
    )
    assert any(plan[id(gengar)].item == "gengarite" for plan in plans)
    assert any(plan[id(audino)].item == "audinite" for plan in plans)


def test_illusion_moves_stay_with_zoroark(snapshot: RandbatsSnapshot) -> None:
    events = [
        "|switch|p2a: Tropius|Tropius, L94|100/100",
        "|move|p2a: Tropius|Leech Seed|p1a: Medicham",
        "|switch|p2a: Spinda|Spinda, L97|100/100",
        "|switch|p2a: Tropius|Tropius, L94|100/100",
        "|move|p2a: Tropius|Dark Pulse|p1a: Medicham",
        "|-damage|p2a: Tropius|90/100|[from] item: Life Orb",
    ]
    battle = Battle("", "", logging.getLogger(__name__), gen=6)
    battle.player_role = "p1"
    battle.parse_message(["", "switch", "p1a: Medicham", "Medicham, L78", "100/100"])
    for event in events:
        battle.parse_message(event.split("|"))
    repaired = repair_illusion(battle, snapshot, battle._build_replay_log())
    assert battle.opponent_active_pokemon.species == "tropius"
    assert repaired.opponent_active_pokemon.species == "zoroark"
    assert set(repaired.opponent_active_pokemon.moves) == {"darkpulse"}
    assert repaired.opponent_active_pokemon.item == "lifeorb"
    for event in ("|replace|p2a: Zoroark|Zoroark, L81", "|switch|p2a: Tropius|Tropius, L94|81/100"):
        battle.parse_message(event.split("|"))
    repaired = repair_illusion(battle, snapshot, battle._build_replay_log())
    assert set(repaired.opponent_active_pokemon.moves) == {"leechseed"}
    assert "darkpulse" in battle.opponent_active_pokemon.moves


def test_called_moves_and_ordinary_healing_are_not_illusion(snapshot: RandbatsSnapshot) -> None:
    battle = SimpleNamespace(player_role="p1")
    log = "\n".join(
        [
            "|switch|p2a: Liepard|Liepard, L85|66/100",
            "|move|p2a: Liepard|Dark Pulse|p1a: Arcanine|[from] move: Copycat",
            "|switch|p2a: Spinda|Spinda, L97|100/100",
            "|switch|p2a: Liepard|Liepard, L85|100/100",
        ]
    )
    assert repair_illusion(battle, snapshot, log) is battle


def test_trick_keeps_the_original_item_as_evidence(snapshot: RandbatsSnapshot) -> None:
    battle = SimpleNamespace(player_role="p1")
    log = "\n".join(
        [
            "|switch|p1a: Mantine|Mantine, L90|100/100",
            "|switch|p2a: Wigglytuff|Wigglytuff, L93|45/100 brn",
            "|switch|p2a: Bellossom|Bellossom, L96|100/100",
            "|switch|p2a: Wigglytuff|Wigglytuff, L93|100/100",
            "|move|p2a: Wigglytuff|Trick|p1a: Mantine",
            "|-item|p1a: Mantine|Choice Specs|[from] move: Trick",
            "|-item|p2a: Wigglytuff|Leftovers|[from] move: Trick",
        ]
    )
    view = repair_illusion(battle, snapshot, log)
    zoroark = view.opponent_active_pokemon
    assert zoroark.species == "zoroark"
    assert original_items(view.replay_log, "p1") == {"zoroark": "choicespecs"}
    assert zoroark.item == "leftovers"


def test_unseen_moves_keep_their_starting_pp(snapshot: RandbatsSnapshot) -> None:
    foe = _mon("shedinja", 95, "unknown_item", "swordsdance")
    moves = dict(_completed_moves(foe, snapshot.full["shedinja"][0]))
    assert moves["shadowsneak"] == 48
    assert moves["swordsdance"] == 7


def test_every_snapshot_move_has_positive_starting_pp(snapshot: RandbatsSnapshot) -> None:
    from geonbubot.engine.native import _initial_pp

    names = {move for entry in snapshot.sets for role in entry.roles for move in role.moves}
    names.update(move for rows in snapshot.full.values() for row in rows for move in row.moves)
    assert names
    for name in sorted(names):
        move_id = normalize_name(name)
        pp = _initial_pp(move_id)
        assert pp == Move(move_id, gen=6).max_pp
        assert isinstance(pp, int) and pp > 0


def test_unknown_move_id_keeps_the_old_pp_fallback() -> None:
    from geonbubot.engine.native import _initial_pp

    assert _initial_pp("notamove") == 16
