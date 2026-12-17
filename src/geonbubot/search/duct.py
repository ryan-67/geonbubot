"""One-ply simultaneous-move search over the public action list.

Each of our actions is scored against the opponent's likely moves from the
sampled role. A loaded policy-value net adds a prior and a win estimate.
Anything that raises falls back to the highest base-power move so a battle
never crashes inside search.

When a gen6 poke-engine build is importable and the time budget allows it,
the same actions are re-ranked by a short engine search. The engine is
optional: the one-ply score still returns an action without it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from geonbubot.belief.observe import SLEEP_MOVES, book_value
from geonbubot.models.features import (
    ActionOption,
    PublicState,
    action_vector,
    type_effectiveness,
)
from geonbubot.models.net import LoadedNet, score_actions


@dataclass(frozen=True)
class SearchChoice:
    """The chosen candidate and how it was chosen."""

    index: int
    source: str
    scores: tuple[float, ...]
    depth: int = 1


def search(
    state: PublicState,
    actions: Sequence[ActionOption],
    *,
    opponent_moves: Sequence[ActionOption] = (),
    opponent_switches: Sequence[ActionOption] = (),
    our_types: tuple[str, ...] = (),
    net: LoadedNet | None = None,
    search_ms: int = 0,
) -> SearchChoice:
    """Pick an action index. ``search_ms`` is accepted for the engine hook.

    The one-ply matrix does not need the clock. A positive budget asks the
    optional engine hook, which no-ops until poke-engine is installed.
    """
    if not actions:
        raise ValueError("search requires at least one action")
    engine = _engine_choice(
        state, actions, opponent_moves, opponent_switches, our_types, net, search_ms
    )
    if engine is not None:
        return engine
    scores = _apply_book(state, actions, _one_ply(state, actions, opponent_moves, our_types))
    source = "one-ply"
    if net is not None:
        scores, source = _blend_net(state, actions, our_types, scores, net)
    best = max(range(len(scores)), key=lambda index: (scores[index], -index))
    return SearchChoice(index=best, source=source, scores=tuple(scores), depth=1)


def _one_ply(
    state: PublicState,
    actions: Sequence[ActionOption],
    opponent_moves: Sequence[ActionOption],
    our_types: tuple[str, ...],
) -> list[float]:
    threats = list(opponent_moves) or [
        ActionOption(
            kind="move",
            name="tackle",
            base_power=40.0,
            move_type="NORMAL",
            stab=False,
            switch_hp=0.0,
            defender_types=(),
        )
    ]
    scores: list[float] = []
    for action in actions:
        if action.kind != "move":
            scores.append(25.0 * action.switch_hp)
            continue
        attack = _attack_score(action, action.defender_types)
        incoming = [_attack_score(threat, our_types) for threat in threats]
        pressure = sum(incoming) / len(incoming)
        scores.append(attack - 0.35 * pressure)
    return scores


def _attack_score(action: ActionOption, defender_types: tuple[str, ...]) -> float:
    if action.base_power <= 0:
        return 20.0
    matchup = type_effectiveness(action.move_type, defender_types)
    stab = 1.5 if action.stab else 1.0
    return action.base_power * matchup * stab


def _blend_net(
    state: PublicState,
    actions: Sequence[ActionOption],
    our_types: tuple[str, ...],
    scores: list[float],
    net: LoadedNet,
    *,
    scale: float = 15.0,
) -> tuple[list[float], str]:
    from geonbubot.models.features import state_vector

    vectors = [action_vector(action, our_types=our_types) for action in actions]
    try:
        net_scores, win_p = score_actions(net, state_vector(state), vectors)
    except (RuntimeError, ValueError):
        return scores, "one-ply"
    if len(net_scores) != len(scores):
        return scores, "one-ply"
    blended = [
        base + scale * net_score + scale * win_p
        for base, net_score in zip(scores, net_scores, strict=True)
    ]
    return blended, "net"


def _apply_book(
    state: PublicState,
    actions: Sequence[ActionOption],
    scores: list[float],
) -> list[float]:
    """Sleep clause and spent PP. Toxic clocks are added once, not per move."""
    adjusted: list[float] = []
    for action, score in zip(actions, scores, strict=True):
        if state.opp_sleep_clause and action.kind == "move" and action.name in SLEEP_MOVES:
            score -= 5.0
        score -= 0.02 * action.pp_spent
        adjusted.append(score)
    bump = book_value(our_toxic=state.our_toxic, opp_toxic=state.opp_toxic)
    return [score + bump for score in adjusted]


def _engine_choice(
    state: PublicState,
    actions: Sequence[ActionOption],
    opponent_moves: Sequence[ActionOption],
    opponent_switches: Sequence[ActionOption],
    our_types: tuple[str, ...],
    net: LoadedNet | None,
    search_ms: int,
) -> SearchChoice | None:
    moves = [action for action in actions if action.kind == "move"]
    if search_ms <= 0 or not moves:
        return None
    # poke-engine stores four moves. Search the strongest four and keep the
    # one-ply score for anything past that.
    ranked = sorted(moves, key=lambda action: action.base_power, reverse=True)[:4]
    switches = [action for action in actions if action.kind == "switch"][:5]
    try:
        from geonbubot.engine.multiplys import search_moves
    except ImportError:
        return None
    found = search_moves(
        state,
        ranked,
        opponent_moves,
        search_ms,
        net,
        our_types,
        switches,
        opponent_switches,
    )
    if found is None or found.depth < 1:
        return None
    floor = min(found.scores) - 0.05
    scores = []
    for action in actions:
        bonus = 0.2 * action.switch_hp if action.kind != "move" else 0.0
        scores.append(floor + bonus)
    by_name = {action.name: score for action, score in zip(ranked, found.scores, strict=True)}
    by_switch = {species: score for species, score in found.switches}
    for index, action in enumerate(actions):
        if action.kind == "move" and action.name in by_name:
            scores[index] = by_name[action.name]
        elif action.kind == "switch" and action.name in by_switch:
            scores[index] = by_switch[action.name]
    if net is not None:
        scores, _source = _blend_net(state, actions, our_types, scores, net, scale=0.25)
    scores = _apply_book(state, actions, scores)
    best = max(range(len(scores)), key=lambda index: (scores[index], -index))
    return SearchChoice(
        index=best,
        source=f"engine-depth-{found.depth}",
        scores=tuple(scores),
        depth=found.depth,
    )
