"""Learning player. Search chooses, and Max Damage is the safety net.

``choose_move`` catches every error. A battle does not end because the belief
model, the net, or poke-engine raised.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Mapping
from pathlib import Path
from threading import Lock
from typing import cast

import torch
from poke_env.battle import AbstractBattle
from poke_env.player import BattleOrder, Player

from geonbubot.agent.baselines import select_max_damage_move
from geonbubot.belief.observe import (
    BattleMemory,
    HpMark,
    last_move_this_turn,
    mover_order,
    narrow_items,
    observed_fraction,
    remember_implied_item,
    scarf_from_order,
    switch_implied_item,
    sync_book,
)
from geonbubot.belief.posterior import Evidence, normalize_name, update_posterior
from geonbubot.data.records import scrub_protocol, scrub_request, write_record
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.engine.bridge import engine_available
from geonbubot.engine.native import WorldPool, forget_forme_log, live_species, mcts_pick
from geonbubot.engine.tactics import tactic_choice
from geonbubot.models.features import (
    ActionOption,
    PublicState,
    action_vector,
    move_option,
    state_vector,
    type_effectiveness,
)
from geonbubot.models.net import LoadedNet, score_actions
from geonbubot.search.duct import search
from geonbubot.search.worlds import sample_worlds
from geonbubot.train.learn import CategoryNet, ScoreNet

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
        record_dir: Path | None = Path("data/games"),
        pool_workers: int | None = None,
        joint_sets: bool = True,
        sample_teams: bool = False,
        identity_evidence: bool = False,
        **kwargs: object,
    ) -> None:
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self.snapshot = snapshot if snapshot is not None else load_sets()
        self.net = net
        self.search_ms = search_ms
        self.pace_s = pace_s
        self.worlds = (
            WorldPool(workers=pool_workers) if engine_available() and search_ms > 0 else None
        )
        self.policy_weight = 0.0
        self.world_ms = 800
        self.search_worlds = 4
        self.hidden_teams = False
        self.identity_evidence = identity_evidence
        self.joint_sets = joint_sets or sample_teams or identity_evidence
        self.sample_teams = sample_teams
        self.switch_prior = False
        self.early_hazard = False
        self.hazard_stay = False
        self.safe_switch = False
        self.status_clocks = True
        self.traces: list[tuple[PublicState, tuple[ActionOption, ...], int, tuple[float, ...]]] = []
        self._choice_lock = Lock()
        self._last_key: tuple[object, ...] | None = None
        self._last_order: BattleOrder | None = None
        self._memories: dict[str, BattleMemory] = {}
        self.record_dir = record_dir
        self._pending: dict[str, list[dict[str, object]]] = {}
        self.value_weight = 0.0
        self.learn = False
        self.learn_setup = False
        self.learn_value = False
        self.record_opponent = ""
        self._opponent_net: object | None = None
        self._value_net: object | None = None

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
        memory = self._memory_for(battle)
        _observe(battle, memory, self.snapshot)
        actions = _actions(battle, memory)
        if not actions:
            return self.choose_random_move(battle)
        # MCTS on a state with computed stats. Tactics only if that returns
        # nothing, which is the drop-out path.
        record: list[dict[tuple[str, bool], float]] = []
        visits: list[dict[tuple[str, bool], int]] = []
        opponent_scores: list[dict[tuple[str, bool], float]] = []
        prior = (
            _net_prior(self, battle, actions, memory)
            if self.net is not None and self.policy_weight > 0
            else None
        )
        picked = mcts_pick(
            battle,
            self.snapshot,
            self.search_ms,
            memory.implied_item,
            worlds=self.search_worlds,
            pool=self.worlds,
            prior=prior,
            prior_weight=self.policy_weight,
            record=record,
            world_ms=self.world_ms,
            hidden_teams=self.hidden_teams,
            joint_sets=self.joint_sets,
            sample_teams=self.sample_teams,
            identity_evidence=self.identity_evidence,
            switch_prior=self.switch_prior,
            visits_record=visits,
            setup_weight=0.0,
            opponent_record=opponent_scores,
            status_clocks=self.status_clocks,
        )
        if record:
            _trace_mcts(self, battle, actions, record[0], memory)
        if picked is not None and self.learn_setup and record and opponent_scores:
            picked = _setup_disagreement(
                self, battle, memory, picked, record[0], opponent_scores[0]
            )
        if picked is not None and self.early_hazard and record:
            picked = _prefer_hazard(battle, picked, record[0])
        if picked is not None and self.hazard_stay and record:
            picked = _stay_under_hazards(battle, picked, record[0])
        if picked is not None and self.safe_switch and record:
            picked = _safer_switch(battle, picked, record[0])
        if picked is not None and (self.learn or self.learn_value) and record:
            picked = _value_correction(self, battle, memory, picked, record[0])
        if picked is not None:
            order = _order_for_pick(self, battle, picked[0], picked[1])
            if order is not None:
                memory_state = _public_state(battle, self.snapshot, self._memory_for(battle))
                self._note_decision(battle, order, record, visits, memory_state, opponent_scores)
                return order
        tactic = tactic_choice(battle)
        if tactic is not None:
            order = _order_for_pick(self, battle, tactic[1], False)
            if order is not None:
                return order
        state = _public_state(battle, self.snapshot, memory)
        threats = _threats(battle, self.snapshot, memory.implied_item)
        our_types = _type_names(getattr(battle, "active_pokemon", None))
        choice = search(
            state,
            actions,
            opponent_moves=threats,
            opponent_switches=_opponent_switches(battle, self.snapshot),
            our_types=our_types,
            net=self.net,
            search_ms=self.search_ms,
        )
        self.traces.append((state, tuple(actions), choice.index, choice.scores))
        order = _order_for(self, battle, actions[choice.index])
        self._note_decision(battle, order, record, visits, state, opponent_scores)
        return order

    def _note_decision(
        self,
        battle: AbstractBattle,
        order: BattleOrder,
        scores: list[dict[tuple[str, bool], float]],
        visits: list[dict[tuple[str, bool], int]],
        state: PublicState | None = None,
        opponent_scores: list[dict[tuple[str, bool], float]] | None = None,
    ) -> None:
        if self.record_dir is None:
            return
        tag = str(getattr(battle, "battle_tag", "") or "")
        request = getattr(battle, "last_request", {}) or {}
        plain = _plain_scores(scores[0]) if scores else {}
        row: dict[str, object] = {
            "turn": int(getattr(battle, "turn", 0) or 0),
            "request": scrub_request(request) if isinstance(request, dict) else {},
            "action": str(getattr(order, "message", "") or ""),
            "scores": plain,
            "visits": _plain_visits(visits[0]) if visits else {},
            "search_score": max(plain.values()) if plain else None,
            "features": state_vector(state) if state is not None else [],
            "opponent_scores": _plain_scores(opponent_scores[0]) if opponent_scores else {},
        }
        self._pending.setdefault(tag, []).append(row)

    def _battle_finished_callback(self, battle: AbstractBattle) -> None:
        forget_forme_log(battle)
        if self.record_dir is None:
            return
        tag = str(getattr(battle, "battle_tag", "") or "")
        decisions = self._pending.pop(tag, [])
        protocol = ""
        builder = getattr(battle, "_build_replay_html", None)
        if callable(builder):
            html = str(builder())
            start = html.find("|player|")
            end = html.find("</script>", start)
            if start >= 0 and end > start:
                protocol = scrub_protocol(html[start:end])
        won = getattr(battle, "won", None)
        write_record(
            self.record_dir,
            {
                "battle": tag,
                "won": won,
                "opponent": self.record_opponent,
                "side": str(getattr(battle, "player_role", "") or ""),
                "decisions": decisions,
                "protocol": protocol,
            },
        )

    def _setup_probability(self, battle: AbstractBattle, memory: BattleMemory) -> float:
        loaded = self._load_opponent()
        if loaded is None:
            return 0.0
        model = cast(CategoryNet, loaded)
        state = _public_state(battle, self.snapshot, memory)
        features = torch.tensor([state_vector(state)], dtype=torch.float32)
        with torch.no_grad():
            probs = torch.softmax(model(features), dim=1)[0]
        return float(probs[3].item())

    def _load_opponent(self) -> object | None:
        if self._opponent_net is None:
            path = Path("data/learn/opponent.pt")
            if not path.is_file():
                return None
            model = CategoryNet()
            model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
            model.eval()
            self._opponent_net = model
        return self._opponent_net

    def _memory_for(self, battle: AbstractBattle) -> BattleMemory:
        tag = str(getattr(battle, "battle_tag", "") or id(battle))
        return self._memories.setdefault(tag, BattleMemory())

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


def _order_for_pick(
    player: GeonbuPlayer, battle: AbstractBattle, name: str, mega: bool
) -> BattleOrder | None:
    """Turn an MCTS id into a legal order. None if the id is not legal."""
    wanted = _showdown_move_id(name)
    for move in battle.available_moves:
        if normalize_name(move.id) == wanted:
            can_mega = bool(getattr(battle, "can_mega_evolve", False))
            return player.create_order(move, mega=mega and can_mega)
    for pokemon in battle.available_switches:
        if _switch_matches(pokemon, name):
            return player.create_order(pokemon)
    return None


def _switch_matches(pokemon: object, name: str) -> bool:
    """Match a poke-engine switch id to a Showdown bench Pokémon."""
    species = normalize_name(getattr(pokemon, "species", "") or "")
    base = normalize_name(getattr(pokemon, "base_species", "") or species)
    wanted = normalize_name(name)
    return _forme_key(wanted) in {_forme_key(species), _forme_key(base)}


def _forme_key(ident: str) -> str:
    if ident.endswith("megax"):
        return ident[: -len("megax")]
    if ident.endswith("megay"):
        return ident[: -len("megay")]
    if ident.endswith("mega") and ident != "yanmega":
        return ident[: -len("mega")]
    for suffix in ("blade", "zen", "pirouette", "sunshine"):
        if ident.endswith(suffix) and ident != suffix:
            return ident[: -len(suffix)]
    return ident


def _showdown_move_id(name: str) -> str:
    """Map poke-engine Hidden Power ids back onto the Showdown request id."""
    ident = normalize_name(name)
    if ident.startswith("hiddenpower") and ident[-1:].isdigit():
        return ident.rstrip("0123456789")
    return ident


def _order_for(player: GeonbuPlayer, battle: AbstractBattle, action: ActionOption) -> BattleOrder:
    if action.kind == "move":
        for move in battle.available_moves:
            if normalize_name(move.id) == action.name:
                return player.create_order(move)
    for pokemon in battle.available_switches:
        if normalize_name(getattr(pokemon, "species", "")) == action.name:
            return player.create_order(pokemon)
    return player._fallback(battle)


def _observe(battle: AbstractBattle, memory: BattleMemory, snapshot: RandbatsSnapshot) -> None:
    """Update the book and the item belief from what this request reveals."""
    ours = getattr(battle, "active_pokemon", None)
    theirs = getattr(battle, "opponent_active_pokemon", None)
    our_species = live_species(ours, battle) if ours is not None else ""
    opp_species = live_species(theirs, battle) if theirs is not None else ""
    switch_implied_item(memory, opp_species)
    turn = int(getattr(battle, "turn", 1) or 1)
    weather_name, weather_turns = _weather_clock(battle)
    sync_book(
        memory.book,
        turn=turn,
        weather=weather_name,
        weather_turns=weather_turns,
        our_species=our_species,
        opp_species=opp_species,
        our_asleep=_side_asleep(getattr(battle, "team", {})),
        their_asleep=_side_asleep(getattr(battle, "opponent_team", {})),
        our_toxic=_toxic_counter(ours),
        opp_toxic=_toxic_counter(theirs),
        pp_spent=_pp_table(battle),
    )
    _note_damage(battle, memory, snapshot, our_species, opp_species)
    _note_speed(battle, memory, ours, theirs)
    memory.opp_species = opp_species
    memory.mark = HpMark(
        species=our_species,
        hp=_hp_points(ours),
        max_hp=_max_hp(ours),
    )


def _note_damage(
    battle: AbstractBattle,
    memory: BattleMemory,
    snapshot: RandbatsSnapshot,
    our_species: str,
    opp_species: str,
) -> None:
    mark = memory.mark
    if mark is None or mark.species != our_species or memory.opp_species != opp_species:
        return
    fraction = observed_fraction(mark, _hp_points(getattr(battle, "active_pokemon", None)))
    if fraction is None:
        return
    our_side = str(getattr(battle, "player_role", "") or "")
    opp_side = "p2" if our_side == "p1" else "p1" if our_side == "p2" else ""
    move = last_move_this_turn(_replay_log(battle), opp_side) if opp_side else ""
    if not move:
        return
    theirs = getattr(battle, "opponent_active_pokemon", None)
    ours = getattr(battle, "active_pokemon", None)
    items = _candidate_items(opp_species, snapshot, memory.implied_item)
    kept = narrow_items(
        move=move,
        attacker=opp_species,
        defender=our_species,
        attacker_types=_type_pair(theirs),
        defender_types=_type_pair(ours),
        observed=fraction,
        items=items,
    )
    if len(kept) == 1:
        remember_implied_item(memory, opp_species, kept[0])


def _note_speed(
    battle: AbstractBattle,
    memory: BattleMemory,
    ours: object,
    theirs: object,
) -> None:
    order = mover_order(_replay_log(battle))
    our_side = str(getattr(battle, "player_role", "") or "")
    if len(order) < 2 or not our_side:
        return
    if scarf_from_order(
        our_speed=_speed(ours),
        opp_speed=_speed(theirs),
        opponent_moved_first=order[0] != our_side,
        our_paralyzed=_status(ours) in {"par", "paralyze"},
    ):
        remember_implied_item(
            memory, live_species(theirs, battle) if theirs is not None else "", "choicescarf"
        )


def _replay_log(battle: AbstractBattle) -> str:
    builder = getattr(battle, "_build_replay_log", None)
    if not callable(builder):
        return ""
    try:
        text = builder()
    except Exception:
        return ""
    return text if isinstance(text, str) else ""


def _candidate_items(species: str, snapshot: RandbatsSnapshot, implied: str) -> tuple[str, ...]:
    found: list[str] = []
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != normalize_name(species):
            continue
        for role_stats in species_stats.roles:
            for option in role_stats.items:
                name = normalize_name(option.name)
                if name and name not in found:
                    found.append(name)
    return tuple(found[:8])


def _net_prior(
    player: GeonbuPlayer,
    battle: AbstractBattle,
    actions: list[ActionOption],
    memory: BattleMemory,
) -> dict[tuple[str, bool], float]:
    """Softmax of the learned policy over the legal actions."""
    if player.net is None or not actions:
        return {}
    state = _public_state(battle, player.snapshot, memory)
    our_types = _type_names(getattr(battle, "active_pokemon", None))
    vectors = [action_vector(action, our_types=our_types) for action in actions]
    scores, _win = score_actions(player.net, state_vector(state), vectors)
    move_scores = [
        score for action, score in zip(actions, scores, strict=True) if action.kind == "move"
    ]
    if not move_scores:
        return {}
    peak = max(move_scores)
    weights = [math.exp(score - peak) for score in move_scores]
    scale = sum(weights) or 1.0
    prior: dict[tuple[str, bool], float] = {}
    cursor = 0
    for action in actions:
        # The replay fit labels moves, not switches. A switch score is noise.
        if action.kind != "move":
            continue
        prior[(normalize_name(action.name), False)] = weights[cursor] / scale
        cursor += 1
    return prior


_SETUP_MOVES = {
    "swordsdance",
    "dragondance",
    "nastyplot",
    "calmmind",
    "quiverdance",
    "shellsmash",
    "bulkup",
    "coil",
    "agility",
    "rockpolish",
    "tailglow",
    "bellydrum",
    "shiftgear",
    "honeclaws",
    "workup",
    "growth",
}
_PASSIVE_MOVES = _SETUP_MOVES | {
    "recover",
    "roost",
    "softboiled",
    "slackoff",
    "synthesis",
    "moonlight",
    "morningsun",
    "wish",
    "rest",
    "protect",
    "healorder",
    "milkdrink",
}


_HAZARD_MOVES = {"stealthrock", "spikes", "toxicspikes", "stickyweb"}


def _prefer_hazard(
    battle: AbstractBattle,
    picked: tuple[str, bool],
    scores: dict[tuple[str, bool], float],
) -> tuple[str, bool]:
    """Take a hazard that search scored within 0.03 of the best action.

    On champion Foul Play records, a hazard was in the score map and not
    yet set on 193 decisions. It was chosen 5 times, and 108 of those
    hazards were within 0.03 of the best score.
    """
    conditions = getattr(battle, "opponent_side_conditions", None)
    text = _condition_text(conditions)
    if "stealth" in text or "spikes" in text or "sticky" in text:
        return picked
    if not scores:
        return picked
    best = max(scores.values())
    hazards = [
        key for key, value in scores.items() if key[0] in _HAZARD_MOVES and best - value <= 0.03
    ]
    if not hazards:
        return picked
    return max(hazards, key=lambda key: scores[key])


def _stay_under_hazards(
    battle: AbstractBattle,
    picked: tuple[str, bool],
    scores: dict[tuple[str, bool], float],
) -> tuple[str, bool]:
    """Stay and attack when an early switch only barely beats the attack.

    After the opponent set hazards, switches were 459 of 1487 decisions
    in losses and 176 of 891 in wins. 412 of 595 scored switches under
    those hazards had another line within 0.05.
    """
    turn = int(getattr(battle, "turn", 1) or 1)
    if turn > 6:
        return picked
    text = _condition_text(getattr(battle, "side_conditions", None))
    if not any(name in text for name in ("stealth", "spikes", "sticky")):
        return picked
    bench = {
        normalize_name(getattr(pokemon, "species", "") or "")
        for pokemon in getattr(battle, "available_switches", []) or []
    }
    if picked[0] not in bench:
        return picked
    switch_score = scores.get(picked)
    if switch_score is None:
        return picked
    stays = [key for key in scores if key[0] not in bench]
    if not stays:
        return picked
    best = max(stays, key=lambda key: scores[key])
    if switch_score - scores[best] <= 0.05:
        return best
    return picked


def _safer_switch(
    battle: AbstractBattle,
    picked: tuple[str, bool],
    scores: dict[tuple[str, bool], float],
) -> tuple[str, bool]:
    """When hazards are up, take a close switch that enters for less damage."""
    text = _condition_text(getattr(battle, "side_conditions", None))
    if not any(name in text for name in ("stealth", "spikes", "sticky")):
        return picked
    bench = {
        normalize_name(getattr(pokemon, "species", "") or ""): pokemon
        for pokemon in getattr(battle, "available_switches", []) or []
    }
    if picked[0] not in bench:
        return picked
    switch_scores = [scores[key] for key in scores if key[0] in bench and key in scores]
    if not switch_scores:
        return picked
    best_score = max(switch_scores)
    close = [key for key in scores if key[0] in bench and best_score - scores[key] <= 0.05]
    if len(close) < 2:
        return picked
    return min(
        close,
        key=lambda key: (_entry_cost(bench[key[0]], text), -scores[key]),
    )


def _entry_cost(pokemon: object, text: str) -> float:
    types = tuple(name.upper() for name in _type_names(pokemon))
    flying = "FLYING" in types
    ability = normalize_name(str(getattr(pokemon, "ability", "") or ""))
    grounded = not flying and ability != "levitate"
    cost = 0.0
    if "stealth" in text:
        cost += type_effectiveness("ROCK", types)
    if grounded and "spikes" in text:
        cost += 1.0
    if grounded and "sticky" in text:
        cost += 0.5
    return cost


def _setup_disagreement(
    player: GeonbuPlayer,
    battle: AbstractBattle,
    memory: BattleMemory,
    picked: tuple[str, bool],
    scores: dict[tuple[str, bool], float],
    opponent: dict[tuple[str, bool], float],
) -> tuple[str, bool]:
    """Penalize a passive pick only when search missed a likely setup."""
    if not opponent or picked[0] not in _PASSIVE_MOVES:
        return picked
    search_top = max(opponent, key=lambda key: opponent[key])
    if search_top[0] in _SETUP_MOVES:
        return picked
    probability = player._setup_probability(battle, memory)
    if probability < 0.20:
        return picked
    adjusted = {
        key: value - 0.05 * probability if key[0] in _PASSIVE_MOVES else value
        for key, value in scores.items()
    }
    return max(adjusted, key=lambda key: adjusted[key])


def _value_correction(
    player: GeonbuPlayer,
    battle: AbstractBattle,
    memory: BattleMemory,
    picked: tuple[str, bool],
    scores: dict[tuple[str, bool], float],
) -> tuple[str, bool]:
    """Among close root scores, keep the action with the higher value estimate."""
    if len(scores) < 2:
        return picked
    ranked = sorted(scores, key=lambda key: scores[key], reverse=True)
    best_score = scores[ranked[0]]
    close = [key for key in ranked if best_score - scores[key] <= 0.03]
    if len(close) < 2:
        return picked
    loaded = _load_value(player)
    if loaded is None:
        return picked
    model = cast(ScoreNet, loaded)
    state = _public_state(battle, player.snapshot, memory)
    features = state_vector(state)
    best = picked
    best_value = float("-inf")
    for key in close:
        row = torch.tensor([[*features, scores[key]]], dtype=torch.float32)
        with torch.no_grad():
            value = float(torch.sigmoid(model(row))[0].item())
        if value > best_value:
            best = key
            best_value = value
    return best


def _load_value(player: GeonbuPlayer) -> object | None:
    if player._value_net is None:
        path = Path("data/learn/value.pt")
        if not path.is_file():
            return None
        model = ScoreNet()
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        model.eval()
        player._value_net = model
    return player._value_net


def _plain_scores(scores: dict[tuple[str, bool], float]) -> dict[str, float]:
    return {f"{name}:{'mega' if mega else 'move'}": score for (name, mega), score in scores.items()}


def _plain_visits(visits: dict[tuple[str, bool], int]) -> dict[str, int]:
    return {f"{name}:{'mega' if mega else 'move'}": count for (name, mega), count in visits.items()}


def _trace_mcts(
    player: GeonbuPlayer,
    battle: AbstractBattle,
    actions: list[ActionOption],
    totals: dict[tuple[str, bool], float],
    memory: BattleMemory,
) -> None:
    """Store the MCTS averages lined up with the legal actions."""
    if not actions:
        return
    aligned = [totals.get((normalize_name(action.name), False), 0.0) for action in actions]
    label = max(range(len(aligned)), key=aligned.__getitem__)
    state = _public_state(battle, player.snapshot, memory)
    player.traces.append((state, tuple(actions), label, tuple(aligned)))


def _actions(battle: AbstractBattle, memory: BattleMemory | None = None) -> list[ActionOption]:
    defender = _type_names(getattr(battle, "opponent_active_pokemon", None))
    our_types = {name.upper() for name in _type_names(getattr(battle, "active_pokemon", None))}
    options: list[ActionOption] = []
    for move in battle.available_moves:
        base = move_option(move.id, defender)
        stab = bool(base.move_type) and base.move_type.upper() in our_types
        spent = 0
        if memory is not None:
            spent = memory.book.pp_spent(
                normalize_name(
                    getattr(getattr(battle, "active_pokemon", None), "species", "") or ""
                ),
                base.name,
            )
        options.append(
            ActionOption(
                kind="move",
                name=base.name,
                base_power=base.base_power,
                move_type=base.move_type,
                stab=stab,
                switch_hp=0.0,
                defender_types=defender,
                pp_spent=spent,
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


def _public_state(
    battle: AbstractBattle,
    snapshot: RandbatsSnapshot,
    memory: BattleMemory | None = None,
) -> PublicState:
    ours = getattr(battle, "active_pokemon", None)
    theirs = getattr(battle, "opponent_active_pokemon", None)
    belief_top, roles_alive = _belief(theirs, snapshot, memory.implied_item if memory else "")
    book = memory.book if memory is not None else None
    our_species = live_species(ours, battle) if ours is not None else ""
    opp_species = live_species(theirs, battle) if theirs is not None else ""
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
        our_species=our_species,
        opp_species=opp_species,
        our_speed=_speed(ours),
        opp_speed=_speed(theirs),
        belief_top=belief_top,
        roles_alive=roles_alive,
        opp_item=_likely_item(theirs, snapshot, memory.implied_item if memory else ""),
        weather_turns=book.weather_turns if book is not None else 0,
        our_toxic=book.toxic_turns.get(our_species, 0) if book is not None else 0,
        opp_toxic=book.toxic_turns.get(opp_species, 0) if book is not None else 0,
        opp_sleep_clause=book.their_asleep if book is not None else False,
    )


def _likely_item(pokemon: object, snapshot: RandbatsSnapshot, implied: str = "") -> str:
    """Revealed item, a narrowed item, or the heaviest item on the top role."""
    revealed = getattr(pokemon, "item", None)
    # None and "" are Knock Off or a consumed item. unknown_item is still hidden.
    if revealed is None or revealed == "":
        return ""
    if revealed not in {"unknown_item", "unknownitem"}:
        return normalize_name(str(getattr(revealed, "name", revealed)))
    # Transform copies stats and moves, not the held item.
    if pokemon is not None and bool(getattr(pokemon, "transformed", False)):
        species = str(getattr(pokemon, "species", "") or "")
    else:
        species = live_species(pokemon) if pokemon is not None else ""
    if implied and implied in _candidate_items(species, snapshot, ""):
        return implied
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


def _belief(pokemon: object, snapshot: RandbatsSnapshot, implied: str = "") -> tuple[float, float]:
    species = str(getattr(pokemon, "species", "") or "")
    if not species:
        return 1.0, 1.0
    revealed = frozenset(normalize_name(move) for move in getattr(pokemon, "moves", {}))
    evidence = Evidence(moves=revealed, implied_item=implied or None)
    posterior = update_posterior(species, evidence, snapshot)
    alive = [role for role in posterior.roles if role.posterior > 0]
    top = max((role.posterior for role in alive), default=1.0)
    return top, float(len(alive) or 1)


def _threats(
    battle: AbstractBattle,
    snapshot: RandbatsSnapshot,
    implied: str = "",
) -> list[ActionOption]:
    active = getattr(battle, "opponent_active_pokemon", None)
    species = str(getattr(active, "species", "") or "")
    if not species:
        return []
    revealed = [normalize_name(move) for move in getattr(active, "moves", {})]
    evidence = Evidence(moves=frozenset(revealed), implied_item=implied or None)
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


def _opponent_switches(battle: AbstractBattle, snapshot: RandbatsSnapshot) -> list[ActionOption]:
    """Up to two revealed, unfainted bench Pokémon the opponent can send in."""
    active = normalize_name(
        getattr(getattr(battle, "opponent_active_pokemon", None), "species", "") or ""
    )
    team = getattr(battle, "opponent_team", {}) or {}
    if not isinstance(team, dict):
        return []
    options: list[ActionOption] = []
    for pokemon in team.values():
        if getattr(pokemon, "fainted", False):
            continue
        name = normalize_name(getattr(pokemon, "species", "") or "")
        if not name or name == active:
            continue
        known = tuple(
            normalize_name(getattr(move, "id", move))
            for move in getattr(pokemon, "moves", {}) or {}
        )
        moves = known[:4] or _role_moves(snapshot, name)
        options.append(
            ActionOption(
                kind="switch",
                name=name,
                base_power=0.0,
                move_type="",
                stab=False,
                switch_hp=_hp(pokemon),
                switch_types=_type_names(pokemon),
                switch_moves=moves,
                switch_speed=_speed(pokemon),
            )
        )
    options.sort(key=lambda action: action.switch_hp, reverse=True)
    return options[:2]


def _role_moves(snapshot: RandbatsSnapshot, species: str) -> tuple[str, ...]:
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != species:
            continue
        if not species_stats.roles:
            return ("tackle",)
        role = max(species_stats.roles, key=lambda item: item.weight)
        names = tuple(normalize_name(option.name) for option in role.moves[:4])
        return names or ("tackle",)
    return ("tackle",)


def _weather_clock(battle: AbstractBattle) -> tuple[str, int]:
    raw = getattr(battle, "weather", None)
    if not raw:
        return "", 0
    if isinstance(raw, dict) and raw:
        weather = next(iter(raw))
        started = int(raw[weather] or 0)
        turn = int(getattr(battle, "turn", 1) or 1)
        name = str(getattr(weather, "name", weather))
        return name, max(1, turn - started + 1)
    return str(getattr(raw, "name", raw)), 1


def _side_asleep(team: object) -> bool:
    if not isinstance(team, dict):
        return False
    return any(_status(pokemon) in {"slp", "sleep"} for pokemon in team.values())


def _toxic_counter(pokemon: object) -> int:
    if _status(pokemon) not in {"tox", "toxic"}:
        return 0
    counter = getattr(pokemon, "status_counter", None)
    if counter is None:
        counter = getattr(pokemon, "_status_counter", 0)
    try:
        return max(1, int(counter or 1))
    except (TypeError, ValueError):
        return 1


def _pp_table(battle: AbstractBattle) -> dict[str, dict[str, int]]:
    table: dict[str, dict[str, int]] = {}
    for team in (getattr(battle, "team", {}), getattr(battle, "opponent_team", {})):
        if not isinstance(team, dict):
            continue
        for pokemon in team.values():
            species = normalize_name(getattr(pokemon, "species", "") or "")
            if not species:
                continue
            moves = getattr(pokemon, "moves", {}) or {}
            for move in moves.values() if isinstance(moves, dict) else moves:
                spent = _pp_spent(move)
                if spent <= 0:
                    continue
                table.setdefault(species, {})[normalize_name(getattr(move, "id", ""))] = spent
    return table


def _pp_spent(move: object) -> int:
    current = getattr(move, "current_pp", None)
    maximum = getattr(move, "max_pp", None)
    if current is None or maximum is None:
        return 0
    try:
        return max(0, int(maximum) - int(current))
    except (TypeError, ValueError):
        return 0


def _hp_points(pokemon: object) -> int:
    value = getattr(pokemon, "current_hp", None)
    if value is None:
        return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def _max_hp(pokemon: object) -> int:
    value = getattr(pokemon, "max_hp", None)
    try:
        return max(1, int(value or 1))
    except (TypeError, ValueError):
        return 1


def _type_pair(pokemon: object) -> tuple[str, str]:
    names = [name.casefold() for name in _type_names(pokemon)]
    if not names:
        return ("normal", "typeless")
    if len(names) == 1:
        return (names[0], "typeless")
    return (names[0], names[1])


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
