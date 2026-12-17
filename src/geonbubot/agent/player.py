"""Learning player. Search chooses, and Max Damage is the safety net.

``choose_move`` catches every error. A battle does not end because the belief
model, the net, or poke-engine raised.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from threading import Lock

from poke_env.battle import AbstractBattle
from poke_env.player import BattleOrder, Player

from geonbubot.agent.baselines import select_max_damage_move
from geonbubot.belief.posterior import Evidence, normalize_name, update_posterior
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.models.features import (
    ActionOption,
    PublicState,
    move_option,
)
from geonbubot.models.net import LoadedNet
from geonbubot.search.duct import search
from geonbubot.search.worlds import sample_worlds

_BOOST_KEYS = ("atk", "def", "spa", "spd", "spe")


class GeonbuPlayer(Player):
    """Belief, one-ply search, and an optional policy-value net."""

    def __init__(
        self,
        *args: object,
        snapshot: RandbatsSnapshot | None = None,
        net: LoadedNet | None = None,
        search_ms: int = 3000,
        pace_s: float = 0.0,
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.snapshot = snapshot if snapshot is not None else load_sets()
        self.net = net
        self.search_ms = search_ms
        self.pace_s = pace_s
        self.traces: list[tuple[PublicState, tuple[ActionOption, ...], int, tuple[float, ...]]] = []
        self._choice_lock = Lock()
        self._last_key: tuple[object, ...] | None = None
        self._last_order: BattleOrder | None = None

    async def choose_move(self, battle: AbstractBattle) -> BattleOrder:
        # Search runs off the event loop. A second request for the same
        # turn reuses the order instead of searching again. Eval leaves
        # pace_s at 0. Play and ladder wait so the click is not instant.
        delay = think_delay(int(getattr(battle, "turn", 1) or 1), self.pace_s)
        if delay > 0:
            await asyncio.sleep(delay)
        try:
            return await asyncio.to_thread(self._choose_cached, battle)
        except Exception:
            return self._fallback(battle)

    def _choose_cached(self, battle: AbstractBattle) -> BattleOrder:
        key = _request_key(battle)
        with self._choice_lock:
            if key == self._last_key and self._last_order is not None:
                return self._last_order
            order = self._choose(battle)
            self._last_key = key
            self._last_order = order
            return order

    def _choose(self, battle: AbstractBattle) -> BattleOrder:
        actions = _actions(battle)
        if not actions:
            return self.choose_random_move(battle)
        state = _public_state(battle, self.snapshot)
        threats = _threats(battle, self.snapshot)
        our_types = _type_names(getattr(battle, "active_pokemon", None))
        choice = search(
            state,
            actions,
            opponent_moves=threats,
            our_types=our_types,
            net=self.net,
            search_ms=self.search_ms,
        )
        self.traces.append((state, tuple(actions), choice.index, choice.scores))
        return _order_for(self, battle, actions[choice.index])

    def _fallback(self, battle: AbstractBattle) -> BattleOrder:
        moves = list(battle.available_moves)
        if moves:
            return self.create_order(select_max_damage_move(moves))
        return self.choose_random_move(battle)


def think_delay(turn: int, pace_s: float) -> float:
    """Seconds to wait before a move. Zero when pacing is off.

    The wait stays between 0.6 and 1.0 times ``pace_s`` and depends only on
    the turn number, so a test can predict it. The player never sends chat.
    """
    if pace_s <= 0:
        return 0.0
    return pace_s * (0.6 + (turn % 5) * 0.1)


def _request_key(battle: AbstractBattle) -> tuple[object, ...]:
    moves = tuple(getattr(move, "id", "") for move in battle.available_moves)
    switches = tuple(
        normalize_name(getattr(pokemon, "species", "")) for pokemon in battle.available_switches
    )
    return (getattr(battle, "battle_tag", ""), int(battle.turn), moves, switches)


def _order_for(player: GeonbuPlayer, battle: AbstractBattle, action: ActionOption) -> BattleOrder:
    if action.kind == "move":
        for move in battle.available_moves:
            if normalize_name(move.id) == action.name:
                return player.create_order(move)
    for pokemon in battle.available_switches:
        if normalize_name(getattr(pokemon, "species", "")) == action.name:
            return player.create_order(pokemon)
    return player._fallback(battle)


def _actions(battle: AbstractBattle) -> list[ActionOption]:
    defender = _type_names(getattr(battle, "opponent_active_pokemon", None))
    our_types = {name.upper() for name in _type_names(getattr(battle, "active_pokemon", None))}
    options: list[ActionOption] = []
    for move in battle.available_moves:
        base = move_option(move.id, defender)
        stab = bool(base.move_type) and base.move_type.upper() in our_types
        options.append(
            ActionOption(
                kind="move",
                name=base.name,
                base_power=base.base_power,
                move_type=base.move_type,
                stab=stab,
                switch_hp=0.0,
                defender_types=defender,
            )
        )
    for pokemon in battle.available_switches:
        fraction = float(getattr(pokemon, "current_hp_fraction", 0.0) or 0.0)
        known = getattr(pokemon, "moves", {}) or {}
        move_names = tuple(normalize_name(getattr(move, "id", move)) for move in known)[:4]
        options.append(
            ActionOption(
                kind="switch",
                name=normalize_name(getattr(pokemon, "species", "")),
                base_power=0.0,
                move_type="",
                stab=False,
                switch_hp=fraction,
                switch_types=_type_names(pokemon),
                switch_moves=move_names,
                switch_speed=_speed(pokemon),
            )
        )
    return options


def _public_state(battle: AbstractBattle, snapshot: RandbatsSnapshot) -> PublicState:
    ours = getattr(battle, "active_pokemon", None)
    theirs = getattr(battle, "opponent_active_pokemon", None)
    belief_top, roles_alive = _belief(theirs, snapshot)
    return PublicState(
        our_hp=_hp(ours),
        opp_hp=_hp(theirs),
        turn=int(getattr(battle, "turn", 1) or 1),
        our_remaining=_remaining(getattr(battle, "team", {})),
        opp_remaining=_remaining(getattr(battle, "opponent_team", {})),
        our_boosts=_boosts(ours),
        opp_boosts=_boosts(theirs),
        our_status=_status(ours),
        opp_status=_status(theirs),
        our_rocks=_rocks(getattr(battle, "side_conditions", None)),
        opp_rocks=_rocks(getattr(battle, "opponent_side_conditions", None)),
        our_spikes=_spikes(getattr(battle, "side_conditions", None)),
        opp_spikes=_spikes(getattr(battle, "opponent_side_conditions", None)),
        weather=str(getattr(battle, "weather", "") or ""),
        our_species=normalize_name(getattr(ours, "species", "") or ""),
        opp_species=normalize_name(getattr(theirs, "species", "") or ""),
        our_speed=_speed(ours),
        opp_speed=_speed(theirs),
        belief_top=belief_top,
        roles_alive=roles_alive,
        opp_item=_likely_item(theirs, snapshot),
    )


def _likely_item(pokemon: object, snapshot: RandbatsSnapshot) -> str:
    """Revealed item, otherwise the heaviest item on the top remaining role."""
    revealed = getattr(pokemon, "item", None)
    if revealed not in (None, "", "unknown_item"):
        return normalize_name(str(getattr(revealed, "name", revealed)))
    species = str(getattr(pokemon, "species", "") or "")
    if not species:
        return ""
    revealed_moves = frozenset(normalize_name(move) for move in getattr(pokemon, "moves", {}))
    posterior = update_posterior(species, Evidence(moves=revealed_moves), snapshot)
    best = max(posterior.roles, key=lambda role: role.posterior, default=None)
    if best is None:
        return ""
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != normalize_name(species):
            continue
        for role_stats in species_stats.roles:
            if role_stats.role != best.role or not role_stats.items:
                continue
            top = max(role_stats.items, key=lambda option: option.weight)
            return normalize_name(top.name)
    return ""


def _belief(pokemon: object, snapshot: RandbatsSnapshot) -> tuple[float, float]:
    species = str(getattr(pokemon, "species", "") or "")
    if not species:
        return 1.0, 1.0
    revealed = frozenset(normalize_name(move) for move in getattr(pokemon, "moves", {}))
    posterior = update_posterior(species, Evidence(moves=revealed), snapshot)
    alive = [role for role in posterior.roles if role.posterior > 0]
    top = max((role.posterior for role in alive), default=1.0)
    return top, float(len(alive) or 1)


def _threats(battle: AbstractBattle, snapshot: RandbatsSnapshot) -> list[ActionOption]:
    active = getattr(battle, "opponent_active_pokemon", None)
    species = str(getattr(active, "species", "") or "")
    if not species:
        return []
    revealed = [normalize_name(move) for move in getattr(active, "moves", {})]
    evidence = Evidence(moves=frozenset(revealed))
    posterior = update_posterior(species, evidence, snapshot)
    worlds = sample_worlds((posterior,), n=1, rng=None)
    role = worlds[0].role_for(posterior.species)
    defender = _type_names(getattr(battle, "active_pokemon", None))
    threats: list[ActionOption] = []
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != normalize_name(species):
            continue
        for role_stats in species_stats.roles:
            if role is not None and role_stats.role != role:
                continue
            threats.extend(move_option(option.name, defender) for option in role_stats.moves[:4])
    return threats


def _type_names(pokemon: object) -> tuple[str, ...]:
    raw = getattr(pokemon, "types", ()) or ()
    names: list[str] = []
    for item in raw:
        if item is None:
            continue
        names.append(str(getattr(item, "name", item)))
    return tuple(names)


def _speed(pokemon: object) -> float:
    stats = getattr(pokemon, "stats", None) or {}
    if isinstance(stats, dict):
        return float(stats.get("spe", 0) or 0)
    return float(getattr(stats, "spe", 0) or 0)


def _hp(pokemon: object) -> float:
    value = getattr(pokemon, "current_hp_fraction", None)
    if value is None:
        return 1.0
    return float(value)


def _boosts(pokemon: object) -> tuple[float, float, float, float, float]:
    raw = getattr(pokemon, "boosts", {}) or {}
    values = tuple(float(raw.get(key, 0.0)) for key in _BOOST_KEYS)
    return (values[0], values[1], values[2], values[3], values[4])


def _status(pokemon: object) -> str:
    status = getattr(pokemon, "status", None)
    if status is None:
        return ""
    return str(getattr(status, "name", status))


def _remaining(team: object) -> int:
    if not isinstance(team, dict):
        return 6
    alive = 0
    for pokemon in team.values():
        if not getattr(pokemon, "fainted", False):
            alive += 1
    return alive or 1


def _rocks(conditions: object) -> bool:
    return "stealth" in _condition_text(conditions)


def _spikes(conditions: object) -> int:
    return 1 if "spikes" in _condition_text(conditions) else 0


def _condition_text(conditions: object) -> str:
    if conditions is None:
        return ""
    if isinstance(conditions, Mapping | list | tuple | set):
        keys = list(conditions)
    else:
        return str(conditions).lower()
    return " ".join(str(key).lower() for key in keys)
