"""Training records hash names and keep the request."""

from __future__ import annotations

from pathlib import Path

from geonbubot.data.records import hash_name, record_id, scrub_protocol, scrub_request, write_record
from geonbubot.eval.elo import wilson_interval
from geonbubot.train.league import should_promote


def test_protocol_hashes_player_names() -> None:
    log = "|player|p1|Alice|1|\n|player|p2|Bob|2|\n|win|Alice\n"
    scrubbed = scrub_protocol(log)
    assert "Alice" not in scrubbed
    assert "Bob" not in scrubbed
    assert hash_name("Alice") in scrubbed


def test_request_drops_the_side_name() -> None:
    cleaned = scrub_request({"side": {"name": "Alice", "id": "p1", "pokemon": []}})
    assert "name" not in cleaned["side"]
    assert cleaned["side"]["pokemon"] == []


def test_record_file_uses_a_hash(tmp_path: Path) -> None:
    path = write_record(
        tmp_path, {"battle": "battle-gen6randombattle-1", "won": True, "side": "p1"}
    )
    assert path.name == f"{record_id('battle-gen6randombattle-1')}-p1.json"
    assert "battle-gen6randombattle-1" not in path.name


def test_both_sides_keep_their_own_record(tmp_path: Path) -> None:
    first = write_record(
        tmp_path, {"battle": "battle-gen6randombattle-1", "won": True, "side": "p1"}
    )
    second = write_record(
        tmp_path, {"battle": "battle-gen6randombattle-1", "won": False, "side": "p2"}
    )
    assert first != second
    assert first.is_file() and second.is_file()


def test_promotion_needs_head_to_head_and_foul_play() -> None:
    strong = wilson_interval(70, 100)
    weak = wilson_interval(40, 100)
    hold = wilson_interval(41, 100)
    assert should_promote(strong, hold, hold)
    assert not should_promote(weak, hold, hold)
    assert not should_promote(strong, None, hold)
