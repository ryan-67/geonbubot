"""Turn observations that narrow a set or advance the battle book.

These functions take plain values. The player reads them off a Showdown
battle and the search reads the book. Nothing here chooses a move.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from geonbubot.belief.book import BattleBook
from geonbubot.belief.damage import consistent_items
from geonbubot.belief.posterior import normalize_name

SLEEP_MOVES = frozenset(
    {
        "spore",
        "sleeppowder",
        "hypnosis",
        "darkvoid",
        "grasswhistle",
        "sing",
        "lovelykiss",
        "lovelysing",
        "relicsong",
    }
)


@dataclass(frozen=True)
class HpMark:
    """HP of one Pokémon at the previous decision."""

    species: str
    hp: int
    max_hp: int


@dataclass
class BattleMemory:
    """Book and item belief for one battle. Keyed by the battle tag."""

    book: BattleBook = field(default_factory=BattleBook)
    mark: HpMark | None = None
    opp_species: str = ""
    implied_item: str = ""
    implied_by_species: dict[str, str] = field(default_factory=dict)


def remember_implied_item(memory: BattleMemory, species: str, item: str) -> None:
    """Store an item hint for one opponent species and the current active."""
    memory.implied_item = item
    ident = normalize_name(species)
    if ident and item:
        memory.implied_by_species[ident] = item


def switch_implied_item(memory: BattleMemory, species: str) -> None:
    """Load the item hint for the opponent who is active now.

    A hint from the previous active, such as Porygon2 Eviolite or a Choice
    Scarf speed read, must not follow the next Pokemon onto the field.
    """
    ident = normalize_name(species)
    if not ident or ident == memory.opp_species:
        return
    memory.implied_item = memory.implied_by_species.get(ident, "")


def observed_fraction(before: HpMark, after_hp: int) -> float | None:
    """Damage dealt, as a fraction of max HP. None when HP did not fall."""
    if before.max_hp <= 0 or after_hp < 0 or after_hp >= before.hp:
        return None
    return (before.hp - after_hp) / before.max_hp


def scarf_from_order(
    *,
    our_speed: float,
    opp_speed: float,
    opponent_moved_first: bool,
    our_paralyzed: bool,
) -> bool:
    """True when they moved first despite a lower stored Speed."""
    if not opponent_moved_first or our_paralyzed:
        return False
    return our_speed > opp_speed > 0


def narrow_items(
    *,
    move: str,
    attacker: str,
    defender: str,
    attacker_types: tuple[str, str],
    defender_types: tuple[str, str],
    observed: float,
    items: tuple[str, ...],
) -> tuple[str, ...]:
    """Items still consistent with one observed damage fraction."""
    return consistent_items(
        move=move,
        attacker=attacker,
        defender=defender,
        attacker_types=attacker_types,
        defender_types=defender_types,
        observed_fraction=observed,
        items=items,
    )


def last_move_by(log: str, side: str) -> str:
    """Last move id used by ``side`` (``p1`` or ``p2``). Empty when absent."""
    found = ""
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) > 3 and parts[1] == "move" and parts[2].startswith(side):
            found = normalize_name(parts[3])
    return found


def last_move_this_turn(log: str, side: str) -> str:
    """Move the current slot used on the last completed turn.

    ``last_move_by`` keeps a previous attack after a switch or a turn with
    no move. Damage inference needs the Pokémon that actually attacked.
    """
    completed = ""
    current = ""
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) > 2 and parts[1] == "turn":
            completed = current
            current = ""
            continue
        if len(parts) > 2 and parts[1] in {"switch", "drag"} and parts[2].startswith(side):
            current = ""
            continue
        if len(parts) > 3 and parts[1] == "move" and parts[2].startswith(side):
            if any(part.startswith("[from]") for part in parts[4:]):
                continue
            current = normalize_name(parts[3])
    return current or completed


def mover_order(log: str) -> tuple[str, ...]:
    """Who moved, in order, during the last turn of ``log``."""
    order: list[str] = []
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) > 2 and parts[1] == "turn":
            order = []
        elif len(parts) > 2 and parts[1] == "move" and len(parts[2]) >= 2:
            order.append(parts[2][:2])
    return tuple(order)


def sync_book(
    book: BattleBook,
    *,
    turn: int,
    weather: str,
    weather_turns: int,
    our_species: str,
    opp_species: str,
    our_asleep: bool,
    their_asleep: bool,
    our_toxic: int,
    opp_toxic: int,
    pp_spent: dict[str, dict[str, int]],
) -> None:
    """Copy public clocks into ``book`` once per turn."""
    if book.synced_turn == turn:
        return
    book.synced_turn = turn
    book.weather = normalize_name(weather)
    book.weather_turns = max(0, weather_turns)
    book.our_asleep = our_asleep
    book.their_asleep = their_asleep
    if our_species and our_toxic > 0:
        book.toxic_turns[normalize_name(our_species)] = our_toxic
    if opp_species and opp_toxic > 0:
        book.toxic_turns[normalize_name(opp_species)] = opp_toxic
    for species, moves in pp_spent.items():
        slot = book.pp_used.setdefault(normalize_name(species), {})
        for move, spent in moves.items():
            move_id = normalize_name(move)
            slot[move_id] = max(slot.get(move_id, 0), int(spent))


def book_value(*, our_toxic: int, opp_toxic: int) -> float:
    """Leaf adjustment. Their Toxic clock helps us. Ours hurts."""
    return 0.03 * opp_toxic - 0.03 * our_toxic
