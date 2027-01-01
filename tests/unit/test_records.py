"""Training records hash names and keep the request."""

from __future__ import annotations

from pathlib import Path

import pytest

from geonbubot.data.records import (
    hash_name,
    record_id,
    scrub_protocol,
    scrub_record,
    scrub_request,
    write_record,
)
from geonbubot.eval.elo import wilson_interval
from geonbubot.train.league import should_promote


def test_protocol_hashes_player_names() -> None:
    log = "|player|p1|Alice|1|\n|player|p2|Bob|2|\n|win|Alice\n"
    scrubbed = scrub_protocol(log)
    assert "Alice" not in scrubbed
    assert "Bob" not in scrubbed
    assert hash_name("Alice") in scrubbed
    sided = scrub_protocol("|-sidestart|p2: gcl77c874|move: Sticky Web")
    assert "gcl77c874" not in sided
    assert hash_name("gcl77c874") in sided


def test_pokemon_idents_are_not_hashed() -> None:
    details = "|detailschange|p1: Steelix|Steelix-Mega, L84, M"
    cure = "|-curestatus|p1: Sableye|par"
    assert scrub_protocol(details) == details
    assert scrub_protocol(cure) == cure


def test_account_names_do_not_survive_player_or_win_lines() -> None:
    log = "|player|p1|Alice|1|\n|win|Alice\n|j| Alice\n|c|+Alice|hello Alice"
    scrubbed = scrub_protocol(log)
    assert "Alice" not in scrubbed
    assert scrubbed.splitlines()[0] == f"|player|p1|{hash_name('Alice')}|1|"
    assert scrubbed.splitlines()[1] == f"|win|{hash_name('Alice')}"
    assert scrubbed.splitlines()[2] == f"|j|{hash_name('Alice')}"
    assert hash_name("Alice") in scrubbed.splitlines()[3]


def test_timer_raw_nick_and_title_lines_hash_account_names() -> None:
    log = "\n".join(
        [
            "|player|p1|Alice|1|",
            "|inactive|Battle timer is ON. (requested by Alice)",
            "|inactive|Alice has 150 seconds left.",
            "|inactiveoff|Alice turned the timer off.",
            "|raw|Alice's rating: 1500",
            "|n|Alice",
            "|N|Alice",
            "|title|Alice vs. Bob",
            "|chat|Alice|hi Alice",
        ]
    )
    scrubbed = scrub_protocol(log)
    assert "Alice" not in scrubbed
    assert hash_name("Alice") in scrubbed
    details = "|detailschange|p1: Steelix|Steelix-Mega, L84, M"
    assert scrub_protocol(details) == details


def test_rank_symbols_hash_like_the_bare_name() -> None:
    for symbol in "~★*☆‽":
        assert hash_name(f"{symbol}Alice") == hash_name("Alice")
        scrubbed = scrub_protocol(f"|player|p1|Alice|1|\n|j|{symbol}Alice")
        assert scrubbed.splitlines()[1] == f"|j|{hash_name('Alice')}"


def test_replace_names_hashes_whole_words_in_chat_raw_and_title() -> None:
    ice = scrub_protocol("|player|p1|Ice|1|\n|c|x|Ice Beam")
    assert ice.splitlines()[1] == f"|c|{hash_name('x')}|{hash_name('Ice')} Beam"
    raw = scrub_protocol("|player|p1|Alice|1|\n|raw|Alice Smith's rating")
    assert "Alice" not in raw
    assert hash_name("Alice") in raw.splitlines()[1]
    chat = scrub_protocol("|player|p1|Alice|1|\n|player|p2|Bob|2|\n|c|Bob|Alice Wins")
    assert chat.splitlines()[2] == f"|c|{hash_name('Bob')}|{hash_name('Alice')} Wins"
    title = scrub_protocol("|player|p1|Alice|1|\n|player|p2|Bob|2|\n|title|Alice Vs Bob")
    assert title.splitlines()[2] == f"|title|{hash_name('Alice')} Vs {hash_name('Bob')}"
    alakazam = scrub_protocol("|player|p1|Al|1|\n|c|x|Alakazam")
    assert alakazam.splitlines()[1] == f"|c|{hash_name('x')}|Alakazam"


def test_rename_line_hashes_both_name_fields() -> None:
    scrubbed = scrub_protocol("|name|Alice|bob")
    assert scrubbed == f"|name|{hash_name('Alice')}|{hash_name('bob')}"
    assert "Alice" not in scrubbed
    assert "bob" not in scrubbed


def test_scrubber_does_not_rehash_an_existing_hash() -> None:
    record = {
        "battle": "battle-gen6randombattle-1",
        "side": "p1",
        "protocol": "|player|p1|Alice|1|\n|win|Alice\n|j|Alice",
    }
    once = scrub_record(record)
    assert scrub_record(once) == once
    assert once["scrubbed"] is True


def test_hex_username_is_hashed_on_account_lines() -> None:
    name = "12ab34cd56ef"
    log = "\n".join(
        [
            f"|player|p1|{name}|1|",
            f"|win|{name}",
            f"|j|{name}",
            f"|-sidestart|p1: {name}|move: Stealth Rock",
            f"|c|{name}|hi",
            f"|title|{name} vs Bob",
            f"|inactive|{name} has 150 seconds left.",
            f"|name|{name}|oldid",
        ]
    )
    scrubbed = scrub_protocol(log)
    assert name not in scrubbed
    hashed = hash_name(name)
    assert scrubbed.splitlines()[0] == f"|player|p1|{hashed}|1|"
    assert scrubbed.splitlines()[1] == f"|win|{hashed}"
    assert scrubbed.splitlines()[2] == f"|j|{hashed}"
    assert f"p1: {hashed}" in scrubbed
    assert scrubbed.splitlines()[4].startswith(f"|c|{hashed}|")
    assert hashed in scrubbed.splitlines()[5]
    assert hashed in scrubbed.splitlines()[6]
    assert scrubbed.splitlines()[7] == f"|name|{hashed}|{hash_name('oldid')}"


def test_display_names_with_spaces_and_punctuation_are_hashed_in_text() -> None:
    spaced = scrub_protocol(
        "|player|p1|Alice Smith|1|\n|player|p2|Bob|2|\n"
        "|c|x|hi Alice Smith\n|title|Alice Smith vs. Bob\n"
        "|raw|Alice Smith's rating"
    )
    assert "Alice Smith" not in spaced
    assert hash_name("Alice Smith") in spaced
    punctuated = scrub_protocol("|player|p1|A.B-C|1|\n|c|x|gg A.B-C\n|title|A.B-C vs Bob")
    assert "A.B-C" not in punctuated
    assert hash_name("A.B-C") in punctuated


def test_nick_lines_hash_the_old_userid() -> None:
    scrubbed = scrub_protocol("|n| Alice|alicesmith\n|N|Alice|alicesmith")
    assert scrubbed.splitlines()[0] == f"|n|{hash_name('Alice')}|{hash_name('alicesmith')}"
    assert scrubbed.splitlines()[1] == f"|N|{hash_name('Alice')}|{hash_name('alicesmith')}"
    assert "alicesmith" not in scrubbed


def test_display_name_userid_and_staff_suffix_share_a_hash() -> None:
    assert hash_name("Alice") == hash_name("alice") == hash_name("Alice@!")
    assert hash_name("+Alice") == hash_name("Alice")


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


def test_league_cannot_promote_without_an_sprt_accept(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from geonbubot.eval.sprt import SprtState
    from geonbubot.train import league

    def fake_fit(**_kwargs: object) -> league.LeagueFit:
        return league.LeagueFit(0, 0, 0, 0)

    def fake_foul_play(**_kwargs: object) -> tuple[int, int, SprtState]:
        # A Wilson gate would promote this record. The SPRT has not accepted.
        return 70, 100, SprtState(games=100, wins=70, llr=1.0, decision="continue")

    async def fake_local(*_args: object, **_kwargs: object) -> tuple[int, int]:
        return 8, 8

    monkeypatch.setattr(league, "fit_league", fake_fit)
    monkeypatch.setattr(league, "_play_foul_play", fake_foul_play)
    monkeypatch.setattr(league, "_play_local", fake_local)
    monkeypatch.setattr(league, "require_local_websocket", lambda _url: None)
    reports = league.run_league(
        iterations=1,
        games=4,
        compare_games=8,
        websocket_url="ws://127.0.0.1:8000/showdown/websocket",
        replay_dir=tmp_path,
        game_dir=tmp_path,
        foul_play_logs=tmp_path,
        dest=tmp_path,
        foul_play_dir=tmp_path,
        foul_play_python=tmp_path / "python",
    )
    assert reports[0].promoted is False
    assert reports[0].sprt_decision == "continue"


def test_league_does_not_promote_a_clear_champion_loss(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from geonbubot.eval.sprt import SprtState
    from geonbubot.train import league

    def fake_fit(**_kwargs: object) -> league.LeagueFit:
        return league.LeagueFit(0, 0, 0, 0)

    def fake_foul_play(**_kwargs: object) -> tuple[int, int, SprtState]:
        return 520, 890, SprtState(games=890, wins=520, llr=3.0, decision="accept")

    async def fake_local(*_args: object, **kwargs: object) -> tuple[int, int]:
        if kwargs.get("opponent") == "champion":
            return 0, 8
        return 8, 8

    monkeypatch.setattr(league, "fit_league", fake_fit)
    monkeypatch.setattr(league, "_play_foul_play", fake_foul_play)
    monkeypatch.setattr(league, "_play_local", fake_local)
    monkeypatch.setattr(league, "require_local_websocket", lambda _url: None)
    reports = league.run_league(
        iterations=1,
        games=4,
        compare_games=8,
        websocket_url="ws://127.0.0.1:8000/showdown/websocket",
        replay_dir=tmp_path,
        game_dir=tmp_path,
        foul_play_logs=tmp_path,
        dest=tmp_path,
        foul_play_dir=tmp_path,
        foul_play_python=tmp_path / "python",
    )
    assert reports[0].sprt_decision == "accept"
    assert reports[0].promoted is False
