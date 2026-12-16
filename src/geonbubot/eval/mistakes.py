"""Tag a finished log. Tags never include player names.

The tags are coarse. They exist so a self-play cycle can say what a loss
looked like, not so the bot follows a rule named after the tag.
"""

from __future__ import annotations


def tag_log(log: str) -> tuple[str, ...]:
    """Return sorted tags for one battle log."""
    if "|win|" not in log:
        return ()
    winner = _winning_side(log)
    if winner is None:
        return ()
    loser = "p2" if winner == "p1" else "p1"
    tags: set[str] = set()
    hazards = ("stealthrock", "spikes", "stickyweb", "toxicspikes")
    removal = (*hazards, "defog", "rapidspin")
    setup = ("swordsdance", "dragondance", "calmmind", "quiverdance", "shellsmash")
    if _side_used(log, winner, hazards) and not _side_used(log, loser, removal):
        tags.add("lost-to-hazards")
    if _side_used(log, winner, setup):
        tags.add("lost-to-setup")
    if _side_used(log, winner, ("thunderwave", "willowisp", "toxic", "spore")):
        tags.add("lost-to-status")
    return tuple(sorted(tags))


def _winning_side(log: str) -> str | None:
    names: dict[str, str] = {}
    winner_name = ""
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) > 3 and parts[1] == "player" and parts[2] in {"p1", "p2"}:
            names[parts[3]] = parts[2]
        elif len(parts) > 2 and parts[1] == "win":
            winner_name = parts[2]
    return names.get(winner_name)


def _side_used(log: str, side: str, moves: tuple[str, ...]) -> bool:
    wanted = set(moves)
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) > 3 and parts[1] == "move" and parts[2].startswith(side):
            ident = "".join(char for char in parts[3].casefold() if char.isalnum())
            if ident in wanted:
                return True
    return False
