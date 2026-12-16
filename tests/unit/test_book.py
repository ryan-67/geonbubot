"""PP, Toxic, and sleep clause. No network and no engine."""

from __future__ import annotations

from geonbubot.belief.book import BattleBook


def test_pp_counts_uses() -> None:
    book = BattleBook()
    book.note_move("Pikachu", "Thunderbolt")
    book.note_move("pikachu", "thunderbolt")
    assert book.pp_spent("Pikachu", "Thunderbolt") == 2
    assert book.pp_spent("Pikachu", "Quick Attack") == 0


def test_weather_and_sleep_clause() -> None:
    book = BattleBook()
    book.note_turn(weather="RainDance", our_asleep=False, their_asleep=True)
    book.note_turn(weather="raindance", our_asleep=False, their_asleep=True)
    assert book.weather == "raindance"
    assert book.weather_turns == 2
    assert book.sleep_clause_blocks(target_is_ours=False)
    assert book.sleep_clause_blocks(target_is_ours=True) is False


def test_toxic_counter_advances() -> None:
    book = BattleBook()
    book.note_toxic("Blissey")
    book.note_toxic("blissey")
    assert book.toxic_turns["blissey"] == 2
