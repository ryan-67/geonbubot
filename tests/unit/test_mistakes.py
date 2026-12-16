"""Loss tags from a log. Names do not appear in the tags."""

from __future__ import annotations

from geonbubot.eval.mistakes import tag_log

_LOG = "\n".join(
    [
        "|player|p1|alpha",
        "|player|p2|beta",
        "|move|p1a: Alpha|Stealth Rock|p2a: Beta",
        "|move|p1a: Alpha|Swords Dance|p2a: Beta",
        "|win|alpha",
    ]
)


def test_tags_name_the_pattern_and_not_the_player() -> None:
    tags = tag_log(_LOG)
    assert "lost-to-hazards" in tags
    assert "lost-to-setup" in tags
    assert all("alpha" not in tag and "beta" not in tag for tag in tags)
