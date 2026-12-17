"""Per-battle bookkeeping that is not a strategy rule.

PP, status turn counts, and sleep clause. The search and the value
features read this. Nothing here chooses a move.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from geonbubot.belief.posterior import normalize_name


@dataclass
class BattleBook:
    """Public facts accumulated since team preview."""

    pp_used: dict[str, dict[str, int]] = field(default_factory=dict)
    toxic_turns: dict[str, int] = field(default_factory=dict)
    weather: str = ""
    weather_turns: int = 0
    screen_turns: dict[str, int] = field(default_factory=dict)
    our_asleep: bool = False
    their_asleep: bool = False
    synced_turn: int = -1

    def note_move(self, species: str, move: str) -> None:
        """Count one use of ``move`` by ``species``."""
        species_id = normalize_name(species)
        move_id = normalize_name(move)
        if not species_id or not move_id:
            return
        slot = self.pp_used.setdefault(species_id, {})
        slot[move_id] = slot.get(move_id, 0) + 1

    def pp_spent(self, species: str, move: str) -> int:
        """How many times this species has used this move."""
        slot = self.pp_used.get(normalize_name(species), {})
        return slot.get(normalize_name(move), 0)

    def note_turn(self, *, weather: str, our_asleep: bool, their_asleep: bool) -> None:
        """Advance end-of-turn clocks. Sleep clause is the pair of flags."""
        weather_id = normalize_name(weather)
        if weather_id and weather_id == self.weather:
            self.weather_turns += 1
        else:
            self.weather = weather_id
            self.weather_turns = 1 if weather_id else 0
        self.our_asleep = our_asleep
        self.their_asleep = their_asleep

    def note_toxic(self, species: str) -> None:
        """Start or advance a Toxic counter for ``species``."""
        species_id = normalize_name(species)
        self.toxic_turns[species_id] = self.toxic_turns.get(species_id, 0) + 1

    def sleep_clause_blocks(self, *, target_is_ours: bool) -> bool:
        """True when that side already has a sleeping Pokémon."""
        if target_is_ours:
            return self.our_asleep
        return self.their_asleep
