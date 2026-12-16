"""Opponent move frequencies. The table has no player names."""

from __future__ import annotations

from geonbubot.belief.opponent import model_from_pairs


def test_common_move_outranks_a_rare_one() -> None:
    model = model_from_pairs(
        [("Pikachu", "Thunderbolt")] * 5 + [("Pikachu", "Surf")] + [("Gyarados", "Waterfall")]
    )
    assert model.weight("pikachu", "thunderbolt") > model.weight("pikachu", "surf")
    assert model.top("Pikachu", n=1) == ("thunderbolt",)


def test_unknown_species_is_uniform() -> None:
    model = model_from_pairs([("Pikachu", "Thunderbolt")])
    assert model.weight("Missingno", "Tackle") == 1.0
