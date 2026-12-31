"""Budget-suite sampling, replay boundaries, and majority vote."""

from __future__ import annotations

from pathlib import Path

from geonbubot.eval.budget_suite import (
    load_suite,
    majority_move,
    position_fingerprint,
    rebuild_position,
    retained_oracle_rows,
    sample_positions,
    visit_lead,
)

SUITE = Path(__file__).resolve().parents[2] / "data" / "suite" / "positions.jsonl"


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
            oracle.append(__import__("json").loads(line))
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
