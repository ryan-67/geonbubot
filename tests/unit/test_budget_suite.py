"""Budget-suite sampling, replay boundaries, and majority vote."""

from __future__ import annotations

import importlib.metadata
import json
from pathlib import Path

import pytest

from geonbubot.eval.budget_suite import (
    PINNED_POKE_ENGINE,
    load_suite,
    majority_move,
    poke_engine_version,
    position_fingerprint,
    rebuild_position,
    retained_oracle_rows,
    sample_positions,
    visit_lead,
    write_jsonl_atomic,
)

SUITE = Path(__file__).resolve().parents[2] / "data" / "suite" / "positions.jsonl"


def test_loading_the_suite_keeps_legacy_player_hashes() -> None:
    rows = load_suite(SUITE)
    assert rows
    assert all(row.get("scrubbed") is True and row.get("scrubber") == 0 for row in rows)
    first = next(row for row in rows if row["id"] == "p000")
    assert "|player|p1|b39469d99b54|2|" in str(first["protocol"])
    from geonbubot.data.records import scrub_record

    loaded = scrub_record(first)
    assert loaded["protocol"] == first["protocol"]
    assert "|player|p1|b39469d99b54|2|" in str(loaded["protocol"])


def test_majority_move_keeps_the_first_vote_on_a_tie() -> None:
    assert majority_move(["roost", "recover", "roost"]) == "roost"
    assert majority_move(["recover", "roost"]) == "recover"
    assert majority_move(["", ""]) == ""


def test_sample_positions_is_seeded_and_keeps_wins_and_losses() -> None:
    records = [
        {
            "battle": "win",
            "won": True,
            "side": "p1",
            "protocol": "|turn|1",
            "decisions": [{"turn": 1, "action": "/choose move tackle", "request": {"side": {}}}],
        },
        {
            "battle": "loss",
            "won": False,
            "side": "p1",
            "protocol": "|turn|1",
            "decisions": [
                {"turn": 1, "action": "/choose move growl", "request": {"side": {}}},
                {"turn": 2, "action": "/choose move tackle", "request": {"side": {}}},
            ],
        },
    ]
    first = sample_positions(records, size=2, seed=7)
    second = sample_positions(records, size=2, seed=7)
    assert [row["id"] for row in first] == ["p000", "p001"]
    assert [row["action"] for row in first] == [row["action"] for row in second]
    assert {row["won"] for row in sample_positions(records, size=3, seed=1)} == {True, False}


def test_visit_lead_is_the_top_share() -> None:
    assert visit_lead({}) == 0.0
    assert visit_lead({("roost", False): 3, ("recover", False): 1}) == 0.75


def test_rebuild_keeps_the_recorded_battle_tag() -> None:
    row = next(item for item in load_suite(SUITE) if item["id"] == "p020")
    battle = rebuild_position(row)
    assert row["battle"] == "battle-gen6randombattle-455"
    assert battle.battle_tag == row["battle"]


def test_forced_switch_replay_keeps_events_before_the_replacement() -> None:
    rows = {item["id"]: item for item in load_suite(SUITE)}
    pivot = rebuild_position(rows["p020"])
    assert pivot.opponent_active_pokemon is not None
    assert pivot.opponent_active_pokemon.species == "latiosmega"
    assert "|switch|p2a: Latios|Latios-Mega, L77, M|69/100|[from] Volt Switch" in pivot.replay_log
    assert "|switch|p1a: Genesect|Genesect, L72|92/221" not in pivot.replay_log

    recoil = rebuild_position(rows["p083"])
    assert recoil.opponent_active_pokemon is not None
    assert "|faint|p2a: Darkrai" in recoil.replay_log
    assert "|switch|p1a: Electivire|Electivire, L84, M|263/263" not in recoil.replay_log


def test_double_faint_replay_hides_both_replacements() -> None:
    rows = {item["id"]: item for item in load_suite(SUITE)}
    for ident, faint, hidden in (
        ("p083", "|faint|p2a: Darkrai", "|switch|p2a: Accelgor|"),
        ("p086", "|faint|p2a: Mewtwo", "|switch|p2a: Pangoro|"),
    ):
        battle = rebuild_position(rows[ident])
        assert faint in battle.replay_log
        assert hidden not in battle.replay_log
        assert battle.opponent_active_pokemon is not None
        assert battle.opponent_active_pokemon.fainted


def test_mid_turn_eject_and_volt_switch_stay_in_the_replay() -> None:
    rows = {item["id"]: item for item in load_suite(SUITE)}
    pivot = rebuild_position(rows["p020"])
    assert "|switch|p2a: Latios|Latios-Mega, L77, M|69/100|[from] Volt Switch" in pivot.replay_log

    row = dict(rows["p020"])
    lines = str(row["protocol"]).splitlines()
    inserted = "|switch|p2a: Raichu|Raichu, L87, M|40/100|[from] item: Eject Button"
    faint_at = lines.index("|faint|p1a: Throh")
    lines.insert(faint_at + 1, inserted)
    row["protocol"] = "\n".join(lines)
    battle = rebuild_position(row)
    assert inserted in battle.replay_log
    assert "|switch|p1a: Genesect|Genesect, L72|92/221" not in battle.replay_log


def test_limit_does_not_drop_other_current_oracle_rows() -> None:
    suite = load_suite(SUITE)
    oracle = []
    path = SUITE.parent / "oracle-joint.jsonl"
    for line in path.read_text().splitlines():
        if line.strip():
            oracle.append(json.loads(line))
    kept = retained_oracle_rows(suite, oracle, joint_sets=True)
    kept_ids = {row["id"] for row in kept}
    assert "p000" in kept_ids
    assert "p001" in kept_ids
    assert len(kept) > 1
    # A one-position recompute must still retain the other current rows.
    assert kept_ids <= {row["id"] for row in suite}


def test_stale_oracle_fingerprint_is_not_current() -> None:
    row = next(item for item in load_suite(SUITE) if item["id"] == "p083")
    current = position_fingerprint(row, joint_sets=True)
    stale = {"id": "p083", "oracle": "electivire", "fingerprint": "before-replay-fix"}
    assert stale["fingerprint"] != current
    assert position_fingerprint(row, joint_sets=False) != current


def test_missing_poke_engine_metadata_uses_the_pinned_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def missing(name: str) -> str:
        raise importlib.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(importlib.metadata, "version", missing)
    assert poke_engine_version() == PINNED_POKE_ENGINE
    row = next(item for item in load_suite(SUITE) if item["id"] == "p000")
    stored = None
    for line in (SUITE.parent / "oracle-joint.jsonl").read_text().splitlines():
        item = json.loads(line)
        if item.get("id") == "p000":
            stored = item.get("fingerprint")
            break
    assert stored == position_fingerprint(row, joint_sets=True)


def test_changing_the_engine_version_changes_the_fingerprint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    row = next(item for item in load_suite(SUITE) if item["id"] == "p000")
    current = position_fingerprint(row, joint_sets=True)
    monkeypatch.setattr(
        "geonbubot.eval.budget_suite.poke_engine_version",
        lambda: "0.0.0",
    )
    assert position_fingerprint(row, joint_sets=True) != current


def test_changing_the_replay_cutoff_changes_the_fingerprint() -> None:
    row = dict(next(item for item in load_suite(SUITE) if item["id"] == "p000"))
    current = position_fingerprint(row, joint_sets=True)
    lines = str(row["protocol"]).splitlines()
    turn_line = f"|turn|{row['turn']}"
    cut = lines.index(turn_line)
    row["protocol"] = "\n".join(lines[:cut])
    assert position_fingerprint(row, joint_sets=True) != current


def _pivot_request(ident: str, details: str, move: str) -> dict[str, object]:
    return {
        "forceSwitch": [True],
        "side": {
            "pokemon": [
                {
                    "ident": ident,
                    "details": details,
                    "condition": "180/281",
                    "active": True,
                    "stats": {
                        "atk": 200,
                        "def": 180,
                        "spa": 120,
                        "spd": 160,
                        "spe": 140,
                    },
                    "moves": [move],
                    "baseAbility": "technician",
                    "item": "lifeorb",
                    "pokeball": "pokeball",
                    "ability": "technician",
                }
            ]
        },
    }


def test_pivot_force_switch_stops_before_our_replacement() -> None:
    uturn = "|switch|p1a: Gengar|Gengar, L77, M|219/219|[from] U-turn"
    opponent = "|switch|p2a: Swanna|Swanna, L85, F|100/100|[from] Volt Switch"
    row = {
        "id": "pivot",
        "battle": "battle-gen6randombattle-pivot",
        "side": "p1",
        "turn": 4,
        "protocol": "\n".join(
            [
                "|player|p1|replay|",
                "|player|p2|foe|",
                "|switch|p1a: Scizor|Scizor, L84, M|100/100",
                "|switch|p2a: Latios|Latios, L77, M|100/100",
                "|turn|4",
                "|move|p2a: Latios|Volt Switch|p1a: Scizor",
                opponent,
                "|move|p1a: Scizor|U-turn|p2a: Swanna",
                uturn,
                "|turn|5",
            ]
        ),
        "request": _pivot_request("p1: Scizor", "Scizor, L84, M", "uturn"),
    }
    battle = rebuild_position(row)
    assert opponent in battle.replay_log
    assert "|move|p1a: Scizor|U-turn|p2a: Swanna" in battle.replay_log
    assert uturn not in battle.replay_log
    assert "|turn|5" not in battle.replay_log

    baton = "|switch|p1a: Gengar|Gengar, L77, M|219/219|[from] Baton Pass"
    pass_row = dict(row)
    pass_row["protocol"] = str(row["protocol"]).replace(
        "|move|p1a: Scizor|U-turn|p2a: Swanna\n" + uturn,
        "|move|p1a: Scizor|Baton Pass|p1a: Scizor\n" + baton,
    )
    pass_row["request"] = _pivot_request("p1: Scizor", "Scizor, L84, M", "batonpass")
    passed = rebuild_position(pass_row)
    assert opponent in passed.replay_log
    assert baton not in passed.replay_log


def test_voluntary_switch_and_eject_button_stay_before_a_pivot_replacement() -> None:
    voluntary = "|switch|p1a: Scizor|Scizor, L84, M|100/100"
    eject = "|switch|p1a: Gengar|Gengar, L77, M|219/219|[from] item: Eject Button"
    replacement = "|switch|p1a: Steelix|Steelix, L79, M|200/200|[from] U-turn"
    row = {
        "id": "pivot-eject",
        "battle": "battle-gen6randombattle-pivot-eject",
        "side": "p1",
        "turn": 4,
        "protocol": "\n".join(
            [
                "|player|p1|replay|",
                "|player|p2|foe|",
                "|switch|p1a: Walrein|Walrein, L88, M|100/100",
                "|switch|p2a: Latios|Latios, L77, M|100/100",
                "|turn|4",
                voluntary,
                "|move|p2a: Latios|Thunderbolt|p1a: Scizor",
                eject,
                "|move|p1a: Gengar|U-turn|p2a: Latios",
                replacement,
                "|turn|5",
            ]
        ),
        "request": _pivot_request("p1: Gengar", "Gengar, L77, M", "uturn"),
    }
    battle = rebuild_position(row)
    assert voluntary in battle.replay_log
    assert eject in battle.replay_log
    assert "|move|p1a: Gengar|U-turn|p2a: Latios" in battle.replay_log
    assert replacement not in battle.replay_log


def test_eject_button_decision_stops_before_our_replacement() -> None:
    trigger = "|-enditem|p1a: Gengar|Eject Button"
    replacement = "|switch|p1a: Steelix|Steelix, L79, M|200/200|[from] item: Eject Button"
    drag = "|drag|p2a: Swanna|Swanna, L85, F|100/100"
    row = {
        "id": "eject-decision",
        "battle": "battle-gen6randombattle-eject",
        "side": "p1",
        "turn": 4,
        "protocol": "\n".join(
            [
                "|player|p1|replay|",
                "|player|p2|foe|",
                "|switch|p1a: Gengar|Gengar, L77, M|219/219",
                "|switch|p2a: Latios|Latios, L77, M|100/100",
                "|turn|4",
                "|move|p2a: Latios|Thunderbolt|p1a: Gengar",
                trigger,
                drag,
                replacement,
                "|turn|5",
            ]
        ),
        "request": _pivot_request("p1: Gengar", "Gengar, L77, M", "thunderbolt"),
    }
    battle = rebuild_position(row)
    assert trigger in battle.replay_log
    assert drag in battle.replay_log
    assert replacement not in battle.replay_log
    assert "|turn|5" not in battle.replay_log

    voluntary = "|switch|p2a: Sableye|Sableye, L81, F|100/100"
    side_row = dict(row)
    side_row["side"] = "p2"
    side_row["protocol"] = "\n".join(
        [
            "|player|p1|replay|",
            "|player|p2|foe|",
            "|switch|p1a: Latios|Latios, L77, M|100/100",
            "|switch|p2a: Gengar|Gengar, L77, M|219/219",
            "|turn|4",
            voluntary,
            "|move|p1a: Latios|Thunderbolt|p2a: Sableye",
            "|-enditem|p2a: Sableye|Eject Button",
            "|switch|p2a: Steelix|Steelix, L79, M|200/200|[from] item: Eject Button",
            "|turn|5",
        ]
    )
    side_row["request"] = _pivot_request("p2: Sableye", "Sableye, L81, F", "thunderbolt")
    sided = rebuild_position(side_row)
    assert voluntary in sided.replay_log
    assert "|-enditem|p2a: Sableye|Eject Button" in sided.replay_log
    assert (
        "|switch|p2a: Steelix|Steelix, L79, M|200/200|[from] item: Eject Button"
        not in sided.replay_log
    )


def test_oracle_write_replaces_the_file_atomically(tmp_path: Path) -> None:
    path = tmp_path / "oracle.jsonl"
    path.write_text('{"id": "old"}\n', encoding="utf-8")
    write_jsonl_atomic(path, [{"id": "new", "oracle": "roost"}])
    assert path.read_text(encoding="utf-8") == '{"id": "new", "oracle": "roost"}\n'
    leftovers = [item.name for item in tmp_path.iterdir() if item.name != "oracle.jsonl"]
    assert leftovers == []
