"""Turn a public replay log into training rows.

Rows keep species, moves, and the winner's side. They do not keep player
names. The candidate moves are the species' pinned randbats movepool, so the
label is which of those moves the player actually used.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from geonbubot.belief.posterior import Evidence, normalize_name, update_posterior
from geonbubot.data.sets import RandbatsSnapshot, load_sets
from geonbubot.models.features import (
    ACTION_DIM,
    STATE_DIM,
    PublicState,
    action_vector,
    move_option,
    state_vector,
)


@dataclass(frozen=True)
class DecisionRow:
    """One public decision and whether that side eventually won."""

    state: tuple[float, ...]
    actions: tuple[tuple[float, ...], ...]
    label: int
    won: bool
    distribution: tuple[float, ...] | None = None

    def __post_init__(self) -> None:
        if len(self.state) != STATE_DIM:
            raise ValueError("decision state has the wrong length")
        if not self.actions or self.label < 0 or self.label >= len(self.actions):
            raise ValueError("decision label is outside the candidate list")
        if any(len(action) != ACTION_DIM for action in self.actions):
            raise ValueError("decision action has the wrong length")


def rows_from_replay(payload: dict[str, object], snapshot: RandbatsSnapshot) -> list[DecisionRow]:
    """Parse one replay object. Returns an empty list when the log is unusable."""
    log = payload.get("log")
    if not isinstance(log, str) or not log:
        return []
    pools = _movepools(snapshot)
    return _parse_log(log, pools, snapshot)


def rows_from_cache(cache_dir: Path, snapshot: RandbatsSnapshot | None = None) -> list[DecisionRow]:
    """Read gitignored raw replays and return decision rows. Names are dropped."""
    pinned = snapshot if snapshot is not None else load_sets()
    rows: list[DecisionRow] = []
    raw_dir = cache_dir / "raw"
    if not raw_dir.is_dir():
        return rows
    for path in sorted(raw_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        payload.pop("password", None)
        rows.extend(rows_from_replay(payload, pinned))
    return rows


def _movepools(snapshot: RandbatsSnapshot) -> dict[str, tuple[str, ...]]:
    pools: dict[str, tuple[str, ...]] = {}
    for species in snapshot.stats:
        moves: list[str] = []
        for role in species.roles:
            for option in role.moves:
                ident = normalize_name(option.name)
                if ident not in moves:
                    moves.append(ident)
        pools[normalize_name(species.species)] = tuple(moves)
    return pools


def _parse_log(
    log: str,
    pools: dict[str, tuple[str, ...]],
    snapshot: RandbatsSnapshot,
) -> list[DecisionRow]:
    active: dict[str, str] = {}
    hp: dict[str, float] = {"p1": 1.0, "p2": 1.0}
    remaining = {"p1": 6, "p2": 6}
    boosts: dict[str, list[float]] = {"p1": [0.0] * 5, "p2": [0.0] * 5}
    rocks = {"p1": False, "p2": False}
    ailments: dict[str, dict[str, str]] = {"p1": {}, "p2": {}}
    spikes = {"p1": 0, "p2": 0}
    turn = 1
    weather = ""
    revealed: dict[str, set[str]] = {"p1": set(), "p2": set()}
    pending: list[tuple[str, str, PublicState]] = []
    winner: str | None = None
    for raw_line in log.splitlines():
        if not raw_line.startswith("|"):
            continue
        parts = raw_line.split("|")
        kind = parts[1] if len(parts) > 1 else ""
        if kind == "turn" and len(parts) > 2 and parts[2].isdigit():
            turn = int(parts[2])
        elif kind in {"switch", "drag"} and len(parts) > 3:
            side, species = _pokemon_slot(parts[2], parts[3])
            if side is None or species is None:
                continue
            active[side] = normalize_name(species)
            fraction = _hp_fraction(parts[4] if len(parts) > 4 else "")
            if fraction is not None:
                hp[side] = fraction
            boosts[side] = [0.0] * 5
        elif kind == "move" and len(parts) > 3:
            side = _side(parts[2])
            if side is None or side not in active:
                continue
            move = normalize_name(parts[3])
            other = "p2" if side == "p1" else "p1"
            if other not in active:
                continue
            state = _public_state(
                side,
                other,
                active,
                hp,
                remaining,
                boosts,
                rocks,
                spikes,
                turn,
                weather,
                belief=_belief(snapshot, active.get(other, ""), revealed[other]),
                our_status=ailments[side].get(active[side], ""),
                opp_status=ailments[other].get(active.get(other, ""), ""),
            )
            pending.append((side, move, state))
            revealed[side].add(move)
        elif kind == "-damage" and len(parts) > 3:
            side = _side(parts[2])
            fraction = _hp_fraction(parts[3])
            if side is not None and fraction is not None:
                hp[side] = fraction
        elif kind == "-sidestart" and len(parts) > 3:
            side = _side(parts[2])
            condition = normalize_name(parts[3])
            if side is not None and "stealthrock" in condition:
                rocks[side] = True
            if side is not None and "spikes" in condition:
                spikes[side] = min(3, spikes[side] + 1)
        elif kind == "-weather" and len(parts) > 2:
            weather = normalize_name(parts[2])
        elif kind in {"-boost", "-unboost"} and len(parts) > 4:
            side = _side(parts[2])
            stat = normalize_name(parts[3])
            if side is not None and stat in {"atk", "def", "spa", "spd", "spe"}:
                try:
                    amount = int(parts[4])
                except ValueError:
                    amount = 0
                if kind == "-unboost":
                    amount = -amount
                index = ("atk", "def", "spa", "spd", "spe").index(stat)
                boosts[side][index] = max(-6.0, min(6.0, boosts[side][index] + amount))
        elif kind == "-clearboost":
            side = _side(parts[2]) if len(parts) > 2 else None
            if side is not None:
                boosts[side] = [0.0] * 5
        elif kind == "-status" and len(parts) > 3:
            side = _side(parts[2])
            species_name = active.get(side or "")
            if side is not None and species_name:
                ailments[side][species_name] = normalize_name(parts[3])
        elif kind == "-curestatus":
            side = _side(parts[2]) if len(parts) > 2 else None
            species_name = active.get(side or "")
            if side is not None and species_name:
                ailments[side][species_name] = ""
        elif kind == "faint" and len(parts) > 2:
            side = _side(parts[2])
            if side is not None:
                remaining[side] = max(0, remaining[side] - 1)
                hp[side] = 0.0
        elif kind == "win" and len(parts) > 2:
            winner = parts[2]
    if winner is None:
        return []
    # The win line names a player. Map it back through the log's player rows
    # only long enough to know which side won, then drop the name.
    side_names = _player_sides(log)
    winning_side = side_names.get(winner)
    rows: list[DecisionRow] = []
    for side, move, state in pending:
        candidates = _candidates(state, pools, move)
        if move not in candidates:
            continue
        label = candidates.index(move)
        options = tuple(move_option(name, _defender_types(state)) for name in candidates)
        actions = tuple(tuple(action_vector(option)) for option in options)
        rows.append(
            DecisionRow(
                state=tuple(state_vector(state)),
                actions=actions,
                label=label,
                won=winning_side == side,
            )
        )
    return rows


def _candidates(state: PublicState, pools: dict[str, tuple[str, ...]], chosen: str) -> list[str]:
    pool = list(pools.get(normalize_name(state.our_species), ()))
    if chosen not in pool:
        pool.append(chosen)
    return pool[:12]


def _defender_types(state: PublicState) -> tuple[str, ...]:
    del state
    return ()


def _public_state(
    side: str,
    other: str,
    active: dict[str, str],
    hp: dict[str, float],
    remaining: dict[str, int],
    boosts: dict[str, list[float]],
    rocks: dict[str, bool],
    spikes: dict[str, int],
    turn: int,
    weather: str,
    belief: tuple[float, float] = (1.0, 1.0),
    our_status: str = "",
    opp_status: str = "",
) -> PublicState:
    return PublicState(
        our_hp=hp[side],
        opp_hp=hp[other],
        turn=turn,
        our_remaining=remaining[side],
        opp_remaining=remaining[other],
        our_boosts=_boost_tuple(boosts[side]),
        opp_boosts=_boost_tuple(boosts[other]),
        our_status=our_status,
        opp_status=opp_status,
        our_rocks=rocks[side],
        opp_rocks=rocks[other],
        our_spikes=spikes[side],
        opp_spikes=spikes[other],
        weather=weather,
        our_species=active[side],
        opp_species=active[other],
        belief_top=belief[0],
        roles_alive=belief[1],
    )


def _belief(snapshot: RandbatsSnapshot, species: str, moves: set[str]) -> tuple[float, float]:
    if not species:
        return 1.0, 1.0
    posterior = update_posterior(species, Evidence(moves=frozenset(moves)), snapshot)
    alive = [role for role in posterior.roles if role.posterior > 0]
    top = max((role.posterior for role in alive), default=1.0)
    return top, float(len(alive) or 1)


def _boost_tuple(values: list[float]) -> tuple[float, float, float, float, float]:
    padded = (values + [0.0] * 5)[:5]
    return (padded[0], padded[1], padded[2], padded[3], padded[4])


def _player_sides(log: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for raw_line in log.splitlines():
        parts = raw_line.split("|")
        if len(parts) > 3 and parts[1] == "player" and parts[2] in {"p1", "p2"}:
            mapping[parts[3]] = parts[2]
    return mapping


def _pokemon_slot(actor: str, details: str) -> tuple[str | None, str | None]:
    side = _side(actor)
    species = details.split(",")[0].strip()
    if side is None or not species:
        return None, None
    return side, species


def _side(position: str) -> str | None:
    if position.startswith("p1"):
        return "p1"
    if position.startswith("p2"):
        return "p2"
    return None


def _hp_fraction(text: str) -> float | None:
    token = text.split()[0] if text else ""
    if "/" not in token:
        return None
    left, right = token.split("/", 1)
    try:
        current = float(left)
        maximum = float(right)
    except ValueError:
        return None
    if maximum <= 0:
        return None
    return min(max(current / maximum, 0.0), 1.0)
