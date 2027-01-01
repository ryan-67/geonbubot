"""Separate moves and items observed under a Gen 6 Illusion.

poke-env keeps observations on the displayed Pokémon when Illusion breaks.
Repair the public switch-in interval on a temporary replay. Never mutate the
client's battle, its request, or the rest of the player's decision path.
"""

from __future__ import annotations

import logging
from typing import Any

from poke_env.battle import Battle

from geonbubot.data.sets import RandbatsSnapshot, normalize_name


class _View:
    def __init__(self, battle: object, repaired: Battle, log: str) -> None:
        self._battle = battle
        self.opponent_team = repaired.opponent_team
        self.opponent_active_pokemon = repaired.opponent_active_pokemon
        self.replay_log = log

    def __getattr__(self, key: str) -> Any:
        return getattr(self._battle, key)


def _percent(condition: str) -> int | None:
    hp, _, maximum = condition.partition(" ")[0].partition("/")
    return int(hp) if hp.isdecimal() and maximum == "100" else None


def _possible_mask(
    snapshot: RandbatsSnapshot, species: str, moves: set[str], recovered: bool
) -> bool:
    """Require a possible Zoroark set and incompatible moves or bench healing."""
    if (not moves and not recovered) or species in {"zoroark", "ditto", "smeargle"}:
        return False
    if not any(moves <= set(s.moves) for s in snapshot.full.get("zoroark", ())):
        return False
    forms = {species, species + "mega", species + "megax", species + "megay"}
    possible = {
        normalize_name(move)
        for entry in snapshot.sets
        if normalize_name(entry.species) in forms
        for role in entry.roles
        for move in role.moves
    }
    return bool(possible and (recovered or moves - possible))


def repair_illusion(battle: object, snapshot: RandbatsSnapshot, log: str) -> object:
    """Reassign the current visit only after public evidence makes it identifiable."""
    role = getattr(battle, "player_role", None)
    options = snapshot.full.get("zoroark")
    if not options or role not in {"p1", "p2"} or not log:
        return battle
    foe = "p2" if role == "p1" else "p1"
    events = [
        line.split("|")
        for line in log.splitlines()
        if line.startswith(
            (
                "|switch|",
                "|drag|",
                "|replace|",
                "|move|",
                "|-",
                "|turn|",
                "|faint|",
                "|cant|",
                "|upkeep",
                "|detailschange|",
            )
        )
    ]
    starts = [
        i
        for i, e in enumerate(events)
        if len(e) > 4 and e[1] in {"switch", "drag"} and e[2].startswith(foe)
    ]
    masks: dict[str, str] = {}
    bench: dict[str, int] = {}
    fainted = False
    for j, start in enumerate(starts):
        visit = events[start : starts[j + 1] if j + 1 < len(starts) else len(events)]
        switch = visit[0]
        name, details = switch[2:4]
        species = normalize_name(details.split(",")[0])
        reveal = next(
            (
                e
                for e in visit
                if len(e) > 3
                and e[1] == "replace"
                and e[2].startswith(foe)
                and normalize_name(e[3].split(",")[0]) == "zoroark"
            ),
            None,
        )
        if species == "zoroark":
            fainted |= any(e[1] == "faint" and e[2] == name for e in visit)
            continue
        if not reveal:
            moves = {
                normalize_name(e[3])
                for e in visit
                if len(e) > 3
                and e[1] == "move"
                and e[2] == name
                and not any(arg.startswith("[from]") for arg in e[4:])
            }
            # The switch line precedes entry healing. Even Regenerator
            # can add at most ceil(100/3) displayed points off the field.
            hp = _percent(switch[4])
            recovered = hp is not None and name in bench and hp - bench[name] > 34
            if fainted or not _possible_mask(snapshot, species, moves, recovered):
                for event in visit:
                    if (
                        len(event) > 3
                        and event[2] == name
                        and event[1] in {"-heal", "-damage", "-sethp"}
                    ):
                        hp = _percent(event[3])
                if hp is not None:
                    bench[name] = hp
                continue
        masks[name] = details
        actual = reveal[2] if reveal else f"{foe}a: Zoroark"
        switch[3] = reveal[3] if reveal else f"Zoroark, L{options[0].level}"
        for e in visit:
            if e is reveal:
                # The corrected switch already introduced the true Pokémon.
                e.clear()
                continue
            for k in range(2, len(e)):
                if e[k] == name or e[k] == "[of] " + name:
                    e[k] = e[k].removesuffix(name) + actual
            if e[1] == "faint" and e[2] == actual:
                fainted = True
    if not masks:
        return battle
    replay = Battle("", "", logging.getLogger(__name__), gen=6)
    replay.player_role = role
    try:
        for e in events:
            if e:
                replay.parse_message(e)
        # Illusion also reveals the existence of its model on the bench.
        for name, details in masks.items():
            mask = replay.get_pokemon(name, details=details)
            if not mask.max_hp and not mask.fainted:
                mask.set_hp_status("100/100")
        if len(replay.opponent_team) > 6:
            return battle
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError):
        # Partial logs may lack an earlier switch. Keep the live information.
        return battle
    return _View(battle, replay, replay._build_replay_log())


def original_items(log: str, role: str) -> dict[str, str]:
    """Keep the first known item when it leaves its holder, including a trade."""
    foe = "p2" if role == "p1" else "p1"
    result: dict[str, str] = {}
    opponent = ""
    for line in log.splitlines():
        p = line.split("|")
        if len(p) < 4:
            continue
        name = normalize_name(p[2].partition(": ")[2])
        if p[2].startswith(foe):
            if p[1] in {"switch", "drag", "replace"}:
                opponent = name
            elif p[1] == "-enditem":
                result.setdefault(name, normalize_name(p[3]))
        elif (
            p[1] == "-item"
            and p[2].startswith(role)
            and opponent
            and any(token in p[4:] for token in ("[from] move: Trick", "[from] move: Switcheroo"))
        ):
            result.setdefault(opponent, normalize_name(p[3]))
    return result
