"""Native poke-engine MCTS.

The Python expectiminimax calls ``generate_instructions`` a few hundred
times and spends the rest of the budget in the interpreter. ``mcts`` runs
the tree in Rust. This module only builds the state and reads the visit
averages.
"""

from __future__ import annotations

import atexit
import json
import multiprocessing
import random
from collections import Counter, OrderedDict
from collections.abc import Mapping
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any

from geonbubot.belief.complete import allocate_mega, matching_forms, sample_sets
from geonbubot.belief.illusion import original_items, repair_illusion
from geonbubot.belief.posterior import Evidence, normalize_name, update_posterior
from geonbubot.data.sets import FullSet, RandbatsSnapshot, pinned_snapshot_dir
from geonbubot.engine.bridge import engine_available
from geonbubot.engine.stats import compute_stats, finalize_attack, role_spreads

_STATUS = {
    "brn": "BURN",
    "burn": "BURN",
    "par": "PARALYZE",
    "paralyze": "PARALYZE",
    "psn": "POISON",
    "poison": "POISON",
    "tox": "TOXIC",
    "toxic": "TOXIC",
    "slp": "SLEEP",
    "sleep": "SLEEP",
    "frz": "FREEZE",
    "freeze": "FREEZE",
}


@dataclass(frozen=True)
class _Nums:
    level: int
    hp: int
    atk: int
    defn: int
    spa: int
    spd: int
    spe: int


@dataclass(frozen=True)
class _SideClock:
    """One side's delayed effects and lock clocks for this request."""

    wish_pending: bool
    wish_user: str
    future_sight_turns: int
    future_sight_user: str
    yawn: bool
    taunt_duration: int
    encore_duration: int
    disable: bool
    disable_move: str
    torment: bool
    substitute_hit: bool
    rest_sleep: bool
    rest_sleep_species: frozenset[str]


@dataclass(frozen=True)
class _TurnParse:
    """Replay facts that do not change across belief worlds."""

    weather_start: int
    weather_ability: bool
    our_last_move: str
    opp_last_move: str
    has_replay_log: bool
    our_must_recharge: bool
    opp_must_recharge: bool
    our_truant_loaf: bool
    opp_truant_loaf: bool
    our: _SideClock
    opp: _SideClock


# A setup move outside a role's four most common moves was invisible until
# the opponent had already used it. One slot is kept for it.
_SETUP_MOVES = frozenset(
    {
        "agility",
        "bulkup",
        "calmmind",
        "coil",
        "dragondance",
        "growth",
        "honeclaws",
        "nastyplot",
        "quiverdance",
        "rockpolish",
        "shellsmash",
        "shiftgear",
        "swordsdance",
        "tailglow",
        "workup",
    }
)


_WEATHER = {
    "sun": "SUN",
    "sunnyday": "SUN",
    "rain": "RAIN",
    "raindance": "RAIN",
    "sand": "SAND",
    "sandstorm": "SAND",
    "hail": "HAIL",
}


def best_average(rows: list[object]) -> object | None:
    """The row with the highest total/visits. Ties go to more visits."""

    def key(row: object) -> tuple[float, int]:
        visits = int(getattr(row, "visits", 0) or 0)
        total = float(getattr(row, "total_score", 0.0) or 0.0)
        average = total / visits if visits else -1.0e9
        return (average, visits)

    if not rows:
        return None
    return max(rows, key=key)


def split_choice(choice: str) -> tuple[str, bool]:
    """``flamethrower-mega`` is the move plus the mega flag.

    A switch comes back as ``switch blissey``.
    """
    text = choice.strip().lower()
    if text.startswith("switch "):
        return normalize_name(text[len("switch ") :]), False
    if text.endswith("-mega"):
        return normalize_name(text[: -len("-mega")]), True
    return normalize_name(text), False


def _engine_choice(choice: str) -> tuple[str, bool]:
    """Map poke-engine's ``No Move`` pass onto a stable id."""
    if choice.strip().lower() in {"no move", "none"}:
        return ("none", False)
    return split_choice(choice)


def _forced_pass_pick(battle: object, picked: tuple[str, bool]) -> tuple[str, bool]:
    """Turn a forced engine pass into the recharge Showdown is offering."""
    if picked[0] != "none":
        return picked
    raw = getattr(battle, "available_moves", None) or []
    ids = [normalize_name(str(getattr(move, "id", "") or "")) for move in raw]
    if "recharge" in ids:
        return ("recharge", False)
    if len(ids) == 1 and ids[0]:
        return (ids[0], False)
    return picked


class WorldPool:
    """Persistent worker processes. Each one owns a poke-engine module.

    The pool is created on the main thread. Search strings cross the process
    boundary, so the GIL in the parent does not serialize the trees.
    """

    def __init__(self, workers: int | None = None) -> None:
        count = workers if workers is not None else min(4, multiprocessing.cpu_count() or 1)
        self.workers = max(1, count)
        context = multiprocessing.get_context("spawn")
        self._executor = ProcessPoolExecutor(
            max_workers=self.workers,
            mp_context=context,
            initializer=_init_worker,
        )
        atexit.register(self.close)

    def search(
        self, blobs: list[str], duration_ms: int
    ) -> list[
        tuple[
            dict[tuple[str, bool], float],
            dict[tuple[str, bool], float],
            dict[tuple[str, bool], int],
            dict[tuple[str, bool], int],
        ]
    ]:
        """Run one MCTS per blob. A failed world contributes empty score maps."""
        if not blobs:
            return []
        futures = [self._executor.submit(_search_blob, blob, int(duration_ms)) for blob in blobs]
        # A queued world waits behind earlier waves. The timeout has to cover
        # that wait, or a 4 s world on a full pool is dropped as a failure.
        waves = max(1, (len(blobs) + self.workers - 1) // self.workers)
        timeout = max(8.0, waves * (max(1, int(duration_ms)) / 1000.0) + 4.0)
        return [_scores_from(future, timeout=timeout) for future in futures]

    def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)


def mcts_pick(
    battle: object,
    snapshot: RandbatsSnapshot,
    search_ms: int,
    implied_item: str = "",
    worlds: int = 4,
    pool: WorldPool | None = None,
    prior: dict[tuple[str, bool], float] | None = None,
    prior_weight: float = 0.0,
    record: list[dict[tuple[str, bool], float]] | None = None,
    world_ms: int = 400,
    hidden_teams: bool = False,
    switch_prior: bool = False,
    visits_record: list[dict[tuple[str, bool], int]] | None = None,
    setup_weight: float = 0.0,
    opponent_record: list[dict[tuple[str, bool], float]] | None = None,
    status_clocks: bool = True,
    joint_sets: bool = False,
    seed_turn: bool = False,
    visit_share: bool = False,
    identity_evidence: bool = False,
    action_belief: bool = False,
) -> tuple[str, bool] | None:
    """Search several belief worlds and return ``(id, mega)``.

    None only when every world fails. A forced switch still returns the
    bench species id. With a :class:`WorldPool` the search uses up to 12
    worlds at once.
    """
    if not engine_available() or search_ms <= 0:
        return None
    import poke_engine

    if identity_evidence:
        battle = repair_illusion(battle, snapshot, _replay_text(battle))
    target = 1 if search_ms < 1000 else worlds
    plans = _world_plans(
        battle,
        snapshot,
        target,
        implied_item,
        joint_sets=joint_sets,
        seed_turn=seed_turn,
        identity_evidence=identity_evidence,
    )
    if action_belief:
        plans = _reuse_particles(battle, plans, target)
    each = (
        max(50, world_ms)
        if pool is not None and search_ms >= 1000
        else max(150, min(320, search_ms))
    )
    jobs: list[tuple[object, float]] = []
    parsed = _parse_turn(battle)
    kept_particles: list[tuple[float, dict[int, FullSet]]] = []
    for role, weight, salt, sampled in plans:
        try:
            state = _state(
                poke_engine,
                battle,
                snapshot,
                implied_item,
                role,
                salt,
                plausible=hidden_teams,
                status_clocks=status_clocks,
                parsed=parsed,
                sampled=sampled,
            )
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue
        if action_belief:
            weight = _belief_weight(state, weight, parsed.opp_last_move)
            kept_particles.append((weight, sampled))
        jobs.append((state, weight))
    if action_belief and jobs:
        jobs = _normalize_jobs(jobs)
        _remember_particles(battle, kept_particles)
    if switch_prior and jobs:
        _apply_switch_prior(jobs, battle)
    if not jobs:
        return None
    totals: dict[tuple[str, bool], float] = {}
    theirs: dict[tuple[str, bool], float] = {}
    visit_totals: dict[tuple[str, bool], int] = {}
    share_totals: dict[tuple[str, bool], float] = {}
    mass = 0.0
    if pool is not None and len(jobs) > 1:
        blobs: list[str] = []
        weights: list[float] = []
        for state, weight in jobs:
            try:
                blobs.append(str(state.to_string()))  # type: ignore[attr-defined]
            except (TypeError, ValueError, RuntimeError, AttributeError):
                continue
            weights.append(weight)
        pairs = pool.search(blobs, each)
        for (scores, opponent, visits, _opp_visits), weight in zip(pairs, weights, strict=True):
            mass, totals, theirs = _accumulate(mass, totals, theirs, scores, opponent, weight)
            for key, count in visits.items():
                visit_totals[key] = visit_totals.get(key, 0) + count
                share_totals[key] = share_totals.get(key, 0.0) + weight * count
    else:
        for state, weight in jobs:
            scores, opponent, visits, _opp_visits = _search_one(poke_engine, state, each)
            mass, totals, theirs = _accumulate(mass, totals, theirs, scores, opponent, weight)
            for key, count in visits.items():
                visit_totals[key] = visit_totals.get(key, 0) + count
                share_totals[key] = share_totals.get(key, 0.0) + weight * count
    if mass <= 0 or not totals:
        return None
    if record is not None:
        record.append(dict(totals))
    if visits_record is not None:
        visits_record.append(dict(visit_totals))
    if opponent_record is not None:
        opponent_record.append(dict(theirs))
    totals = _penalize_passive(totals, theirs)
    if setup_weight > 0:
        totals = {
            key: value - 0.05 * setup_weight if key[0] in _PASSIVE else value
            for key, value in totals.items()
        }
    if prior and 0.0 < prior_weight < 1.0:
        picked = _blend(totals, prior, prior_weight)
    elif visit_share and share_totals:
        picked = max(share_totals, key=lambda key: share_totals[key])
    else:
        picked = max(totals, key=lambda key: totals[key])
    return _forced_pass_pick(battle, picked)


def _accumulate(
    mass: float,
    totals: dict[tuple[str, bool], float],
    theirs: dict[tuple[str, bool], float],
    scores: dict[tuple[str, bool], float],
    opponent: dict[tuple[str, bool], float],
    weight: float,
) -> tuple[float, dict[tuple[str, bool], float], dict[tuple[str, bool], float]]:
    if not scores:
        return mass, totals, theirs
    mass += weight
    for key, average in scores.items():
        totals[key] = totals.get(key, 0.0) + weight * average
    for key, average in opponent.items():
        theirs[key] = theirs.get(key, 0.0) + weight * average
    return mass, totals, theirs


# Heals and our own setup. Used only when the opponent's best root line is
# itself a setup move. The engine's boost term does not shrink with HP, so a
# Calm Mind can outrank the attack that would have stopped theirs.
_PASSIVE = _SETUP_MOVES | {
    "healorder",
    "milkdrink",
    "moonlight",
    "morningsun",
    "protect",
    "recover",
    "rest",
    "roost",
    "shoreup",
    "slackoff",
    "softboiled",
    "strengthsap",
    "synthesis",
    "wish",
}


def _penalize_passive(
    ours: dict[tuple[str, bool], float],
    theirs: dict[tuple[str, bool], float],
    amount: float = 0.05,
) -> dict[tuple[str, bool], float]:
    """Drop heals and setup when the search's best opponent line is setup."""
    if not theirs:
        return ours
    best = max(theirs, key=lambda key: theirs[key])
    if best[0] not in _SETUP_MOVES:
        return ours
    return {key: value - amount if key[0] in _PASSIVE else value for key, value in ours.items()}


def _blend(
    totals: dict[tuple[str, bool], float],
    prior: dict[tuple[str, bool], float],
    weight: float,
) -> tuple[str, bool]:
    """Mix MCTS averages with a policy distribution over the same choices."""
    keys = list(totals)
    search = _softmax_list([totals[key] for key in keys])
    raw = [max(0.0, prior.get(key, 0.0)) for key in keys]
    scale = sum(raw) or 1.0
    mixed = [
        (1.0 - weight) * left + weight * (right / scale)
        for left, right in zip(search, raw, strict=True)
    ]
    return keys[max(range(len(keys)), key=mixed.__getitem__)]


def _softmax_list(values: list[float]) -> list[float]:
    if not values:
        return []
    peak = max(values)
    weights = [pow(2.718281828, value - peak) for value in values]
    scale = sum(weights) or 1.0
    return [item / scale for item in weights]


def _expand_worlds(
    roles: list[tuple[str | None, float]], worlds: int
) -> list[tuple[str | None, float, int]]:
    """Repeat roles until there are ``worlds`` slots, splitting each weight."""
    if not roles:
        return [(None, 1.0, 0)]
    count = max(1, worlds)
    raw = [roles[index % len(roles)] for index in range(count)]
    copies: dict[str | None, int] = {}
    for role, _weight in raw:
        copies[role] = copies.get(role, 0) + 1
    return [(role, weight / copies[role], index) for index, (role, weight) in enumerate(raw)]


_PARTICLES: dict[str, list[tuple[float, dict[int, FullSet]]]] = {}


def _belief_weight(state: object, weight: float, observed: str) -> float:
    """Scale a world by the prior probability of the opponent's last action."""
    from geonbubot.belief.actions import opponent_action_prior

    if not observed:
        return weight
    prior = opponent_action_prior(state)
    likelihood = prior.get((observed, False), 0.0) + prior.get((observed, True), 0.0)
    return weight * max(likelihood, 0.02)


def _normalize_jobs(jobs: list[tuple[object, float]]) -> list[tuple[object, float]]:
    total = sum(weight for _state, weight in jobs)
    if total <= 0:
        return jobs
    return [(state, weight / total) for state, weight in jobs]


def _reuse_particles(
    battle: object,
    fresh: list[tuple[str | None, float, int, dict[int, FullSet]]],
    worlds: int,
) -> list[tuple[str | None, float, int, dict[int, FullSet]]]:
    """Keep last turn's consistent samples and fill any gap from a fresh draw."""
    carried = carried_particles(battle)
    if not carried:
        return fresh
    plans: list[tuple[str | None, float, int, dict[int, FullSet]]] = [
        (None, weight, salt, sampled) for salt, (weight, sampled) in enumerate(carried[:worlds])
    ]
    for role, weight, salt, sampled in fresh:
        if len(plans) >= worlds:
            break
        plans.append((role, weight, salt + len(carried), sampled))
    total = sum(weight for _role, weight, _salt, _sampled in plans)
    if total <= 0:
        return fresh
    return [(role, weight / total, salt, sampled) for role, weight, salt, sampled in plans]


def _remember_particles(battle: object, particles: list[tuple[float, dict[int, FullSet]]]) -> None:
    tag = str(getattr(battle, "battle_tag", "") or "")
    if tag:
        _PARTICLES[tag] = particles


def carried_particles(battle: object) -> list[tuple[float, dict[int, FullSet]]]:
    """Particles kept from the previous turn, after dropping contradicted worlds."""
    from geonbubot.belief.particles import particle_consistent, species_key

    tag = str(getattr(battle, "battle_tag", "") or "")
    stored = _PARTICLES.get(tag, [])
    if not stored:
        return []
    team = getattr(battle, "opponent_team", {}) or {}
    live = {id(mon): species_key(mon) for mon in team.values()} if isinstance(team, dict) else {}
    active = getattr(battle, "opponent_active_pokemon", None)
    if active is not None:
        live[id(active)] = species_key(active)
    kept: list[tuple[float, dict[int, FullSet]]] = []
    for weight, sampled in stored:
        if any(key not in live for key in sampled):
            continue
        by_species = {live[key]: drawn for key, drawn in sampled.items()}
        if particle_consistent(by_species, battle):
            kept.append((weight, sampled))
    total = sum(weight for weight, _sampled in kept)
    if total <= 0:
        return []
    return [(weight / total, sampled) for weight, sampled in kept]


def _sample_seed(battle: object, key: str, seed_turn: bool) -> str:
    """Seed for one evidence state. The measured live seed omits the turn."""
    tag = str(getattr(battle, "battle_tag", "") or "")
    if seed_turn:
        turn = int(getattr(battle, "turn", 0) or 0)
        return f"{tag}:{key}:{turn}"
    return f"{tag}:{key}"


def _world_plans(
    battle: object,
    snapshot: RandbatsSnapshot,
    worlds: int,
    implied_item: str,
    *,
    joint_sets: bool,
    seed_turn: bool = False,
    identity_evidence: bool = False,
) -> list[tuple[str | None, float, int, dict[int, FullSet]]]:
    """Draw once per revealed opponent, keyed by object for this decision only."""
    active = getattr(battle, "opponent_active_pokemon", None)
    samples: dict[int, list[FullSet]] = {}
    if (joint_sets or identity_evidence) and snapshot.full:
        team = getattr(battle, "opponent_team", {}) or {}
        mega_open = _mega_open(team, active)
        members = [active, *(mon for mon in team.values() if mon is not active)]
        uncertain: dict[int, list[FullSet]] = {}
        items = (
            original_items(_replay_text(battle), str(getattr(battle, "player_role", "") or ""))
            if identity_evidence
            else {}
        )
        reserved = not mega_open
        for mon in members:
            if mon is None or getattr(mon, "transformed", False):
                continue
            hint = implied_item if mon is active else ""
            live = live_species(mon, battle)
            mega = _is_mega_species(live)
            key = (
                live
                if mega
                else belief_set_key(snapshot, mon, implied_item=hint, mega_open=mega_open)
            )
            if getattr(mon, "fainted", False):
                reserved |= _is_mega_species(key)
                continue
            # The generator records the pre-Mega ability. The simulator must
            # keep the actual current ability, including temporary changes.
            ability = getattr(mon, "ability", None)
            if mega or getattr(mon, "temporary_ability", None) or ability == "unknown_ability":
                ability = None
            evidence = Evidence(
                moves=frozenset(str(getattr(m, "id", "")) for m in _move_values(mon)),
                item=items.get(
                    normalize_name(str(getattr(mon, "name", "") or "")),
                    _revealed_item_name(mon),
                ),
                ability=ability,
                implied_item=hint
                if getattr(mon, "item", None) in {"unknown_item", "unknownitem"}
                else "",
            )
            level = _positive(getattr(mon, "level", 0), 0)
            options = snapshot.full.get(key, ())
            if (
                identity_evidence
                and not mega
                and any(live + suffix in snapshot.full for suffix in ("mega", "megax", "megay"))
            ):
                forms = matching_forms(snapshot, live, level, evidence)
                if forms:
                    kinds = {forme.species.endswith(("mega", "megax", "megay")) for forme in forms}
                    if len(kinds) > 1:
                        uncertain[id(mon)] = forms
                        continue
                    options = tuple(forms)
                    reserved |= True in kinds
            draws = sample_sets(
                options,
                evidence,
                level=level,
                worlds=worlds,
                seed=_sample_seed(battle, key, seed_turn),
            )
            if draws:
                samples[id(mon)] = draws
        if uncertain:
            samples.update(
                allocate_mega(
                    uncertain,
                    reserved=reserved,
                    worlds=worlds,
                    seed=str(getattr(battle, "battle_tag", "") or ""),
                )
            )
    # The complete draws already encode the active set probabilities. Only
    # use the role weights when the active falls back to the old model.
    roles: list[tuple[str | None, float]] = (
        [(None, 1.0)] if id(active) in samples else _role_weights(battle, snapshot, worlds)
    )
    return [
        (role, weight, salt, {key: draws[salt] for key, draws in samples.items()})
        for role, weight, salt in _expand_worlds(roles, worlds)
    ]


_ENGINE: object | None = None


def _init_worker() -> None:
    global _ENGINE
    import poke_engine

    _ENGINE = poke_engine


def _search_blob(
    blob: str, duration_ms: int
) -> tuple[
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], int],
    dict[tuple[str, bool], int],
]:
    engine = _ENGINE
    if engine is None:
        _init_worker()
        engine = _ENGINE
    if engine is None:
        return {}, {}, {}, {}
    try:
        state = engine.State.from_string(blob)  # type: ignore[attr-defined]
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return {}, {}, {}, {}
    return _search_one(engine, state, duration_ms)


def _search_one(
    poke_engine: object, state: object, duration_ms: int
) -> tuple[
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], int],
    dict[tuple[str, bool], int],
]:
    try:
        result = poke_engine.mcts(state, int(duration_ms), 0, 1)  # type: ignore[attr-defined]
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        # A Rust panic is a BaseException. Letting it escape hangs the battle.
        return {}, {}, {}, {}
    rows = getattr(result, "s1", [])
    opp_rows = getattr(result, "s2", [])
    return (
        _read_side(rows),
        _read_side(opp_rows),
        _read_visits(rows),
        _read_visits(opp_rows),
    )


def _read_side(rows: object) -> dict[tuple[str, bool], float]:
    scores: dict[tuple[str, bool], float] = {}
    if not isinstance(rows, list):
        return scores
    for row in rows:
        visits = int(getattr(row, "visits", 0) or 0)
        if visits <= 0:
            continue
        total = float(getattr(row, "total_score", 0.0) or 0.0)
        choice = str(getattr(row, "move_choice", "") or "")
        if not choice:
            continue
        scores[_engine_choice(choice)] = total / visits
    return scores


def _read_visits(rows: object) -> dict[tuple[str, bool], int]:
    visits_by_move: dict[tuple[str, bool], int] = {}
    if not isinstance(rows, list):
        return visits_by_move
    for row in rows:
        visits = int(getattr(row, "visits", 0) or 0)
        if visits <= 0:
            continue
        choice = str(getattr(row, "move_choice", "") or "")
        if not choice:
            continue
        key = _engine_choice(choice)
        visits_by_move[key] = visits_by_move.get(key, 0) + visits
    return visits_by_move


def _scores_from(
    future: object, timeout: float | None = None
) -> tuple[
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], float],
    dict[tuple[str, bool], int],
    dict[tuple[str, bool], int],
]:
    try:
        scores = future.result(timeout=timeout)  # type: ignore[attr-defined]
    except (KeyboardInterrupt, SystemExit):
        raise
    except BaseException:
        return {}, {}, {}, {}
    if (
        isinstance(scores, tuple)
        and len(scores) == 4
        and isinstance(scores[0], dict)
        and isinstance(scores[1], dict)
        and isinstance(scores[2], dict)
        and isinstance(scores[3], dict)
    ):
        return scores
    return {}, {}, {}, {}


def _role_weights(
    battle: object, snapshot: RandbatsSnapshot, worlds: int
) -> list[tuple[str | None, float]]:
    """The heaviest roles for the active opponent, renormalized."""
    active = getattr(battle, "opponent_active_pokemon", None)
    mega_open = _mega_open(getattr(battle, "opponent_team", {}), active)
    if active is None:
        species = ""
    else:
        live = live_species(active, battle)
        if _is_mega_species(live) or bool(getattr(active, "transformed", False)):
            species = set_species(snapshot, live)
        else:
            species = belief_set_key(snapshot, active, mega_open=mega_open)
    if not species:
        return [(None, 1.0)]
    revealed = tuple(normalize_name(getattr(move, "id", "")) for move in _move_values(active))
    posterior = update_posterior(species, Evidence(moves=frozenset(revealed)), snapshot)
    ranked = sorted(posterior.roles, key=lambda role: role.posterior, reverse=True)
    ranked = [role for role in ranked if role.posterior > 0][: max(1, worlds)]
    if not ranked:
        return [(None, 1.0)]
    total = sum(role.posterior for role in ranked)
    return [(role.role, role.posterior / total) for role in ranked]


def _state(
    poke_engine: object,
    battle: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
    role: str | None = None,
    salt: int = 0,
    plausible: bool = False,
    status_clocks: bool = True,
    parsed: _TurnParse | None = None,
    sampled: Mapping[int, FullSet] | None = None,
) -> object:
    if parsed is None:
        parsed = _parse_turn(battle)
    ours = getattr(battle, "active_pokemon", None)
    theirs = getattr(battle, "opponent_active_pokemon", None)
    side_one = _party(
        poke_engine,
        battle,
        getattr(battle, "team", {}),
        ours,
        snapshot,
        "",
        None,
        pad=False,
        salt=salt,
        status_clocks=status_clocks,
        parsed=parsed,
    )
    side_two = _party(
        poke_engine,
        battle,
        getattr(battle, "opponent_team", {}),
        theirs,
        snapshot,
        implied_item,
        role,
        pad=True,
        salt=salt,
        plausible=plausible,
        status_clocks=status_clocks,
        parsed=parsed,
        sampled=sampled,
    )
    if not side_one or not side_two:
        raise ValueError("mcts needs both sides")
    trick, trick_turns = _trick_room(battle)
    weather, weather_turns = _weather(battle, parsed)
    state = poke_engine.State(  # type: ignore[attr-defined]
        side_one=_side(
            poke_engine,
            side_one,
            ours,
            getattr(battle, "side_conditions", None),
            battle,
            ours_side=True,
            status_clocks=status_clocks,
            parsed=parsed,
        ),
        side_two=_side(
            poke_engine,
            side_two,
            theirs,
            getattr(battle, "opponent_side_conditions", None),
            battle,
            ours_side=False,
            status_clocks=status_clocks,
            parsed=parsed,
        ),
        weather=weather,
        weather_turns_remaining=weather_turns,
        trick_room=trick,
        trick_room_turns_remaining=trick_turns,
    )
    return state


def _party(
    poke_engine: object,
    battle: object,
    team: object,
    active: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
    role: str | None,
    *,
    pad: bool,
    salt: int,
    plausible: bool = False,
    status_clocks: bool = True,
    parsed: _TurnParse | None = None,
    sampled: Mapping[int, FullSet] | None = None,
) -> list[object]:
    """Party members, active first. Fainted members stay so a used Mega
    still blocks a second Mega Evolution.

    Missing opponent slots are fainted inside poke-engine, and a fainted
    slot is not a Pokémon. Knocking out the one revealed mon would then
    win the search. Unrevealed slots are filled to six alive.
    """
    members: list[object] = []
    revealed: set[str] = set()
    mega_open = _mega_open(team, active)
    if active is not None:
        live = live_species(active, battle)
        revealed.add(set_species(snapshot, live))
        revealed.add(_base_species(live))
        members.append(
            _pokemon(
                poke_engine,
                active,
                snapshot,
                implied_item,
                role,
                allow_fainted=True,
                fill=pad,
                legal={"struggle"} if not pad and _only_struggle(battle) else None,
                status_clocks=status_clocks,
                rest_sleep=_mon_rest_sleep(active, parsed, pad=pad),
                completion=sampled.get(id(active)) if sampled else None,
                mega_open=mega_open,
                battle=battle,
            )
        )
    if isinstance(team, dict):
        for pokemon in team.values():
            live = live_species(pokemon, battle)
            revealed.add(set_species(snapshot, live))
            revealed.add(_base_species(live))
            if pokemon is active:
                continue
            if _is_mega_species(live) or bool(getattr(pokemon, "transformed", False)):
                set_key = set_species(snapshot, live)
            else:
                set_key = belief_set_key(snapshot, pokemon, mega_open=mega_open)
            members.append(
                _pokemon(
                    poke_engine,
                    pokemon,
                    snapshot,
                    "",
                    _heaviest_role(snapshot, set_key),
                    allow_fainted=True,
                    fill=pad,
                    legal=None,
                    status_clocks=status_clocks,
                    rest_sleep=_bench_rest_sleep(pokemon, parsed, pad=pad),
                    completion=sampled.get(id(pokemon)) if sampled else None,
                    mega_open=mega_open,
                    battle=battle,
                )
            )
    if pad:
        _pad_unrevealed(poke_engine, snapshot, battle, members, revealed, salt, plausible=plausible)
    if members:
        clock = None
        if parsed is not None:
            clock = parsed.opp if pad else parsed.our
        members[0] = _lock_active_moves(
            poke_engine, members[0], active, battle, parsed, clock, pad=pad
        )
    return members[:6]


def _pokemon(
    poke_engine: object,
    pokemon: object,
    snapshot: RandbatsSnapshot,
    implied_item: str,
    role: str | None,
    *,
    allow_fainted: bool,
    fill: bool,
    legal: set[str] | None,
    status_clocks: bool = True,
    rest_sleep: bool = False,
    mega_open: bool = True,
    battle: object | None = None,
    completion: FullSet | None = None,
) -> object:
    live = live_species(pokemon, battle)
    species = set_species(snapshot, live)
    transformed = bool(getattr(pokemon, "transformed", False))
    if transformed or _is_mega_species(live):
        set_key = species
    else:
        set_key = belief_set_key(snapshot, pokemon, implied_item=implied_item, mega_open=mega_open)
    if completion is not None:
        role = completion.role
        if completion.species:
            set_key = completion.species
        moves = _completed_moves(pokemon, completion)
    else:
        moves = _moves(pokemon, snapshot, set_key, role, fill=fill and not transformed, legal=legal)
    if transformed and not moves:
        moves = _copied_moves(pokemon, battle, snapshot, live)
    move_ids = [move for move, _pp in moves]
    if transformed:
        numbers = _transformed_numbers(pokemon, battle, snapshot, live, set_key, role, move_ids)
    else:
        numbers = _numbers(pokemon, snapshot, set_key, role, move_ids, live=live)
    rest_turns = _rest_turns(pokemon, rest_sleep=rest_sleep) if status_clocks else 0
    fraction = float(getattr(pokemon, "current_hp_fraction", 1.0) or 0.0)
    if getattr(pokemon, "fainted", False):
        fraction = 0.0
    hp = (
        0
        if allow_fainted and fraction <= 0 and getattr(pokemon, "fainted", False)
        else max(0, min(numbers.hp, round(fraction * numbers.hp)))
    )
    if hp == 0 and not (allow_fainted and getattr(pokemon, "fainted", False)):
        hp = max(1, numbers.hp)
    item = _item(
        pokemon,
        implied_item,
        snapshot,
        _item_species(pokemon, snapshot, set_key, transformed=transformed),
        role,
    )
    ability = _ability(pokemon, snapshot, live if transformed else set_key, role)
    if completion is not None:
        if getattr(pokemon, "item", None) in {"unknown_item", "unknownitem"}:
            item = completion.item or "none"
        if getattr(pokemon, "ability", None) in {None, "", "unknown_ability"}:
            ability = completion.ability
    return poke_engine.Pokemon(  # type: ignore[attr-defined]
        id=live,
        level=numbers.level,
        types=_types(pokemon),
        base_types=_base_types(pokemon, live),
        hp=hp,
        maxhp=max(1, numbers.hp),
        ability=ability,
        item=item,
        nature="serious",
        attack=numbers.atk,
        defense=numbers.defn,
        special_attack=numbers.spa,
        special_defense=numbers.spd,
        speed=numbers.spe,
        status=_status(pokemon),
        sleep_turns=(0 if rest_turns > 0 else (_sleep_turns(pokemon) if status_clocks else 0)),
        rest_turns=rest_turns,
        mega_evolved=_is_mega_species(live),
        weight_kg=_weight_kg(live),
        moves=[
            poke_engine.Move(id=move, pp=pp)  # type: ignore[attr-defined]
            for move, pp in moves
        ],
    )


def _numbers(
    pokemon: object,
    snapshot: RandbatsSnapshot,
    species: str,
    role: str | None,
    moves: list[str],
    live: str | None = None,
) -> _Nums:
    stats = getattr(pokemon, "stats", None) or {}
    battle_level = _positive(getattr(pokemon, "level", 0), 0)
    if isinstance(stats, Mapping) and stats.get("hp") and battle_level:
        return _Nums(
            level=battle_level,
            hp=int(stats["hp"]),
            atk=_positive(stats.get("atk"), 1),
            defn=_positive(stats.get("def"), 1),
            spa=_positive(stats.get("spa"), 1),
            spd=_positive(stats.get("spd"), 1),
            spe=_positive(stats.get("spe"), 1),
        )
    bases = getattr(pokemon, "base_stats", None) or {}
    base_map = {
        key: int(bases[key]) for key in ("hp", "atk", "def", "spa", "spd", "spe") if key in bases
    }
    if len(base_map) < 6:
        pokedex_bases = _pokedex_bases(live or species)
        if pokedex_bases is not None:
            base_map = pokedex_bases
        else:
            base_map = {"hp": 80, "atk": 80, "def": 80, "spa": 80, "spd": 80, "spe": 80}
    set_level, evs, ivs = role_spreads(snapshot, species, role, tuple(moves))
    evs, ivs = finalize_attack(evs, ivs, tuple(moves))
    # Gen 6 randbats writes the mega forme's level onto a stone holder before
    # it evolves. Lopunny is L75, not the L87 listed on the pre-mega set.
    level = battle_level or set_level
    computed = compute_stats(base_map, level=level, evs=evs, ivs=ivs)
    return _Nums(
        level=level,
        hp=computed.hp,
        atk=computed.atk,
        defn=computed.defn,
        spa=computed.spa,
        spd=computed.spd,
        spe=computed.spe,
    )


def _side(
    poke_engine: object,
    pokemon: list[object],
    active: object,
    conditions: object,
    battle: object,
    *,
    ours_side: bool,
    status_clocks: bool = True,
    parsed: _TurnParse | None = None,
) -> object:
    rocks, spikes, web, toxic_spikes = _hazards(conditions)
    boosts = _boosts(active)
    volatiles = _volatiles(active)
    clock = None
    if parsed is not None:
        clock = parsed.our if ours_side else parsed.opp
        if clock.yawn:
            volatiles.add("yawn")
        if clock.taunt_duration >= 0 and _has_effect(active, "taunt"):
            volatiles.add("taunt")
        if clock.encore_duration >= 0 and _has_effect(active, "encore"):
            volatiles.add("encore")
    # poke-env 0.17.0 sets must_recharge on |-mustrecharge| and does not
    # clear it on |cant| recharge. The next request still has the flag.
    volatiles.discard("mustrecharge")
    if _must_recharge_now(active, battle, ours_side=ours_side, parsed=parsed):
        volatiles.add("mustrecharge")
    locked = _locked_move(active, pokemon, battle, ours_side=ours_side, parsed=parsed)
    # Encore with no locked move panics the engine.
    if "encore" in volatiles and locked is None:
        volatiles.discard("encore")
    maxhp = int(getattr(pokemon[0], "maxhp", 0) or 0) if pokemon else 0
    turn = _battle_turn(battle)
    clay = _side_has_item(battle, ours_side=ours_side, item="lightclay")
    protect = _protect_count(active)
    if _truant_loafing(active, pokemon, battle, ours_side=ours_side, parsed=parsed):
        volatiles.add("truant")
    wish = _wish_pair(clock, pokemon)
    future_sight = _future_sight_pair(clock, pokemon)
    sub_hp = 0
    if "substitute" in volatiles:
        sub_hp = max(1, maxhp // 10) if clock is not None and clock.substitute_hit else maxhp // 4
    durations = poke_engine.VolatileStatusDurations(  # type: ignore[attr-defined]
        encore=0 if clock is None else max(0, clock.encore_duration),
        taunt=0 if clock is None else max(0, clock.taunt_duration),
        yawn=1 if clock is not None and clock.yawn else 0,
        lockedmove=1 if "lockedmove" in volatiles else 0,
    )
    force_switch = bool(ours_side and getattr(battle, "force_switch", False))
    if pokemon and int(getattr(pokemon[0], "hp", 0) or 0) <= 0:
        force_switch = True
    last_move = _last_move_id(active, battle, ours_side=ours_side, parsed=parsed)
    return poke_engine.Side(  # type: ignore[attr-defined]
        pokemon=pokemon,
        force_switch=force_switch,
        force_trapped=bool(ours_side and getattr(battle, "trapped", False)),
        baton_passing=force_switch and last_move == "batonpass",
        last_used_move=locked or "move:none",
        attack_boost=boosts[0],
        defense_boost=boosts[1],
        special_attack_boost=boosts[2],
        special_defense_boost=boosts[3],
        speed_boost=boosts[4],
        accuracy_boost=boosts[5],
        evasion_boost=boosts[6],
        volatile_statuses=volatiles,
        volatile_status_durations=durations,
        wish=wish,
        future_sight=future_sight,
        substitute_health=sub_hp,
        side_conditions=poke_engine.SideConditions(  # type: ignore[attr-defined]
            stealth_rock=rocks,
            spikes=spikes,
            sticky_web=web,
            toxic_spikes=toxic_spikes,
            toxic_count=_toxic_count(active) if status_clocks else 0,
            protect=protect,
            reflect=_flag(conditions, "reflect", turn, duration=5, extended=8 if clay else 0),
            light_screen=_flag(
                conditions, "lightscreen", turn, duration=5, extended=8 if clay else 0
            ),
            tailwind=_flag(conditions, "tailwind", turn, duration=4),
        ),
    )


def _only_struggle(battle: object) -> bool:
    """True when Showdown's request offers only Struggle."""
    raw = getattr(battle, "available_moves", None) or []
    ids = [normalize_name(str(getattr(move, "id", "") or "")) for move in raw]
    return ids == ["struggle"]


def _move_values(pokemon: object) -> list[object]:
    raw = getattr(pokemon, "moves", {}) or {}
    if isinstance(raw, dict):
        return list(raw.values())
    return list(raw)


def _completed_moves(pokemon: object, completion: FullSet) -> list[tuple[str, int]]:
    """Keep observed PP, even when a revealed move is exhausted."""
    known = {engine_move_id(getattr(m, "id", "")): m for m in _move_values(pokemon)}
    moves = []
    for name in completion.moves:
        ident = engine_move_id(name)
        move = known.get(ident)
        if move is None and name.startswith("hiddenpower"):
            move = known.get("hiddenpower")
        if not _spent(move):
            moves.append((ident, _pp(move) if move is not None else _initial_pp(name)))
    return moves or [("struggle", 1)]


def _moves(
    pokemon: object,
    snapshot: RandbatsSnapshot,
    species: str,
    role: str | None,
    *,
    fill: bool,
    legal: set[str] | None,
) -> list[tuple[str, int]]:
    found: list[tuple[str, int]] = []
    seen: set[str] = set()
    for move in _move_values(pokemon):
        if _spent(move):
            continue
        ident = engine_move_id(getattr(move, "id", "") or "")
        if not ident or ident in seen:
            continue
        if legal is not None and ident not in legal:
            continue
        seen.add(ident)
        found.append((ident, _pp(move)))
        if len(found) == 4:
            return found
    if legal is not None and not found:
        return [(move, 16) for move in list(legal)[:4]] or [("struggle", 1)]
    if fill:
        for extra in _fill_order(_role_move_names(snapshot, species, role)):
            if extra in seen:
                continue
            seen.add(extra)
            found.append((extra, 16))
            if len(found) == 4:
                break
    return found or [("tackle", 16)]


def _role_move_names(snapshot: RandbatsSnapshot, species: str, role: str | None) -> list[str]:
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != species or not species_stats.roles:
            continue
        chosen = None
        for item in species_stats.roles:
            if role is not None and item.role == role:
                chosen = item
                break
        if chosen is None:
            chosen = max(species_stats.roles, key=lambda item: item.weight)
        ordered = sorted(chosen.moves, key=lambda option: option.weight, reverse=True)
        names = [engine_move_id(option.name) for option in ordered if option.name]
        return names or ["tackle"]
    return ["tackle"]


def _heaviest_role(snapshot: RandbatsSnapshot, species: str) -> str | None:
    for species_stats in snapshot.stats:
        if normalize_name(species_stats.species) != species or not species_stats.roles:
            continue
        return max(species_stats.roles, key=lambda item: item.weight).role
    return None


def _apply_switch_prior(jobs: list[tuple[object, float]], battle: object) -> None:
    """Turn a corpus share of worlds into 'they already switched'.

    The share is how often rated players voluntarily switched, split by
    which side's types hit harder. It is a mixture weight, not a move ban.
    """
    our_types = _poke_types(getattr(battle, "active_pokemon", None))
    opp_types = _poke_types(getattr(battle, "opponent_active_pokemon", None))
    rate = _switch_rate(our_types, opp_types)
    count = round(rate * len(jobs))
    if count <= 0:
        return
    start = len(jobs) - count
    for index in range(start, len(jobs)):
        state, weight = jobs[index]
        jobs[index] = (_switched_state(state, our_types), weight)


def _switched_state(state: object, our_types: tuple[str, ...]) -> object:
    """A copy where the bench mon that hits us hardest is active.

    Boosts do not carry across the switch. Hazards on the side do.
    The engine state is not mutable, so this builds a new one.
    """
    import poke_engine

    side = getattr(state, "side_two", None)
    if side is None:
        return state
    mons = list(getattr(side, "pokemon", []) or [])
    if len(mons) < 2:
        return state
    best_at = 0
    best = -1.0
    for index, mon in enumerate(mons[1:], start=1):
        if int(getattr(mon, "hp", 0) or 0) <= 0:
            continue
        score = _best_offense(_mon_types(mon), our_types)
        if score > best:
            best = score
            best_at = index
    if best_at <= 0:
        return state
    ordered = [mons[best_at], *[mon for i, mon in enumerate(mons) if i != best_at]]
    try:
        replacement = poke_engine.Side(
            pokemon=ordered,
            side_conditions=getattr(side, "side_conditions", None),
            wish=getattr(side, "wish", (0, 0)),
            future_sight=getattr(side, "future_sight", (0, "0")),
        )
        return poke_engine.State(
            side_one=state.side_one,  # type: ignore[attr-defined]
            side_two=replacement,
            weather=getattr(state, "weather", "NONE"),
            weather_turns_remaining=int(getattr(state, "weather_turns_remaining", 0) or 0),
            trick_room=bool(getattr(state, "trick_room", False)),
            trick_room_turns_remaining=int(getattr(state, "trick_room_turns_remaining", 0) or 0),
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return state


def _switch_rate(our_types: tuple[str, ...], opp_types: tuple[str, ...]) -> float:
    """P(opponent switches). Buckets are from their point of view."""
    raw = _hidden_prior().get("switch")
    rows = raw if isinstance(raw, dict) else {}
    ours = _best_offense(our_types, opp_types)
    theirs = _best_offense(opp_types, our_types)
    if ours > theirs:
        bucket = "disadvantage"
    elif theirs > ours:
        bucket = "advantage"
    else:
        bucket = "even"
    row = rows.get(bucket)
    if not isinstance(row, dict):
        return 0.0
    switched = float(row.get("switch", 0) or 0)
    stayed = float(row.get("stay", 0) or 0)
    total = switched + stayed
    if total <= 0:
        return 0.0
    return switched / total


def _sample_hidden(
    snapshot: RandbatsSnapshot,
    revealed: set[str],
    need: int,
    rng: random.Random,
) -> list[str]:
    """Frequency-weighted species that still fit a gen 6 random team.

    One per base species, one mega, and at most two of a type. The type
    cap is dropped if the pool cannot fill the remaining slots.
    """
    raw_freq = _hidden_prior().get("species")
    freq = raw_freq if isinstance(raw_freq, dict) else {}
    taken_bases = {_base_species(species) for species in revealed}
    mega = any(_is_mega_species(species) for species in revealed)
    type_count: Counter[str] = Counter()
    for species in revealed:
        type_count.update(_species_types(species))
    pool = [
        (species, int(weight))
        for species, weight in freq.items()
        if int(weight) > 0
        and species not in revealed
        and not _is_mega_species(species)
        and _base_species(species) not in taken_bases
        and _pokedex_bases(species) is not None
    ]
    picked: list[str] = []
    relaxed = False
    guard = 0
    while len(picked) < need and pool and guard < 800:
        guard += 1
        species = _weighted_pick(rng, pool)
        if mega and _is_mega_species(species):
            pool = [(name, weight) for name, weight in pool if name != species]
            continue
        types = _species_types(species)
        if not relaxed and any(type_count[typ] >= 2 for typ in types):
            if guard > 400:
                relaxed = True
            else:
                continue
        picked.append(species)
        taken_bases.add(_base_species(species))
        if _is_mega_species(species):
            mega = True
        type_count.update(types)
        pool = [
            (name, weight)
            for name, weight in pool
            if name != species and _base_species(name) not in taken_bases
        ]
    return picked


def _weighted_pick(rng: random.Random, pool: list[tuple[str, int]]) -> str:
    total = sum(weight for _name, weight in pool)
    draw = rng.randrange(max(1, total))
    acc = 0
    for species, weight in pool:
        acc += weight
        if draw < acc:
            return species
    return pool[-1][0]


def _pad_candidate(species: str, revealed: set[str]) -> bool:
    """Unrevealed fill uses pre-mega species. Mega formes are not bench mons."""
    if not species or _is_mega_species(species) or species in revealed:
        return False
    taken = {_base_species(name) for name in revealed}
    return _base_species(species) not in taken


def _is_mega_stone(item: object) -> bool:
    """True for a Gen 6 Mega Stone. Eviolite is not a Mega Stone."""
    ident = normalize_name(str(item or ""))
    return bool(ident) and ident != "eviolite" and ident.endswith(("ite", "itex", "itey"))


def _is_mega_species(species: str) -> bool:
    """True for a Mega forme. Yanmega and Meganium are ordinary species."""
    ident = normalize_name(species)
    if not ident or ident in {"yanmega", "meganium"}:
        return False
    entry = _pokedex().get(ident)
    if isinstance(entry, Mapping):
        forme = str(entry.get("forme", "") or "")
        if forme in {"Mega", "Mega-X", "Mega-Y"}:
            return True
    return ident.endswith(("mega", "megax", "megay"))


def _team_has_mega(
    members: list[object],
    revealed: set[str],
    snapshot: RandbatsSnapshot | None = None,
) -> bool:
    if any(_is_mega_species(name) for name in revealed):
        return True
    for mon in members:
        if bool(getattr(mon, "mega_evolved", False)):
            return True
        if _is_mega_stone(getattr(mon, "item", "")):
            return True
        if snapshot is not None and _member_claims_mega_set(snapshot, mon):
            return True
    return False


def _member_claims_mega_set(snapshot: RandbatsSnapshot, mon: object) -> bool:
    """True for a stone-free mega set, such as Rayquaza with Dragon Ascent.

    The engine id stays ``rayquaza`` and the item is Choice Band or Life Orb,
    so a stone check alone misses the team's one mega.
    """
    species = normalize_name(str(getattr(mon, "id", "") or ""))
    if not species:
        return False
    moves = {
        engine_move_id(str(getattr(move, "id", "") or ""))
        for move in getattr(mon, "moves", []) or []
    }
    if "dragonascent" in moves:
        return True
    level = _positive(getattr(mon, "level", 0), 0)
    if not level:
        return False
    base = _base_species(species)
    matched = [key for key in _mega_keys(snapshot, base) if _set_level(snapshot, key) == level]
    return bool(matched) and level != _set_level(snapshot, base)


def _base_species(species: str) -> str:
    entry = _pokedex().get(species)
    if isinstance(entry, Mapping):
        base = normalize_name(str(entry.get("baseSpecies", "")))
        if base:
            return base
    if _is_mega_species(species):
        if species.endswith("megax"):
            return species[: -len("megax")]
        if species.endswith("megay"):
            return species[: -len("megay")]
        if species.endswith("mega"):
            return species[: -len("mega")]
    return species


def _species_types(species: str) -> tuple[str, ...]:
    return tuple(typ.upper() for typ in _pokedex_types(species))


def _poke_types(pokemon: object) -> tuple[str, ...]:
    raw = getattr(pokemon, "types", ()) or ()
    names = [str(getattr(item, "name", item)).upper() for item in raw if item is not None]
    if not names:
        return ("NORMAL",)
    return tuple(names[:2])


def _mon_types(mon: object) -> tuple[str, ...]:
    raw = getattr(mon, "types", ()) or ()
    names = [str(item).upper() for item in raw if item]
    return tuple(names[:2]) or ("NORMAL",)


def _best_offense(atk_types: tuple[str, ...], def_types: tuple[str, ...]) -> float:
    chart = _type_chart()
    best = 0.0
    for attack in atk_types:
        mult = 1.0
        for defend in def_types:
            row = chart.get(defend, {})
            mult *= float(row.get(attack, 1))
        best = max(best, mult)
    return best


_HIDDEN: dict[str, Any] | None = None
_CHART: dict[str, dict[str, float]] | None = None


def _hidden_prior() -> dict[str, Any]:
    """Species counts and switch counts from 2400 rated replays."""
    global _HIDDEN
    if _HIDDEN is not None:
        return _HIDDEN
    path = pinned_snapshot_dir() / "hidden-prior.json"
    payload = json.loads(path.read_text()) if path.is_file() else {}
    _HIDDEN = payload if isinstance(payload, dict) else {}
    return _HIDDEN


def _type_chart() -> dict[str, dict[str, float]]:
    global _CHART
    if _CHART is not None:
        return _CHART
    from poke_env.data import GenData

    raw = GenData.from_gen(6).type_chart
    chart: dict[str, dict[str, float]] = {}
    for attack, row in raw.items():
        if isinstance(row, dict):
            chart[str(attack)] = {str(defend): float(value) for defend, value in row.items()}
    _CHART = chart
    return chart


def _pad_unrevealed(
    poke_engine: object,
    snapshot: RandbatsSnapshot,
    battle: object,
    members: list[object],
    revealed: set[str],
    salt: int,
    plausible: bool = False,
) -> None:
    need = 6 - len(members)
    if need <= 0:
        return
    known = set(revealed)
    seed = f"{getattr(battle, 'battle_tag', '') or 'battle'}:{salt}"
    rng = random.Random(seed)
    if plausible:
        for species in _sample_hidden(snapshot, revealed, need, rng):
            if need <= 0:
                break
            built = _from_species(poke_engine, snapshot, species)
            if built is None:
                continue
            members.append(built)
            revealed.add(species)
            need -= 1
    if need > 0:
        pool = [
            normalize_name(species_set.species)
            for species_set in snapshot.sets
            if _pad_candidate(normalize_name(species_set.species), revealed)
        ]
        rng.shuffle(pool)
        mega_used = _team_has_mega(members, revealed, snapshot)
        taken_bases = {_base_species(name) for name in revealed}
        for species in pool:
            if need <= 0:
                break
            base = _base_species(species)
            if base in taken_bases:
                continue
            built = _from_species(poke_engine, snapshot, species)
            if built is None:
                continue
            stone = _is_mega_stone(getattr(built, "item", ""))
            if stone and mega_used:
                continue
            members.append(built)
            revealed.add(species)
            taken_bases.add(base)
            if stone:
                mega_used = True
            need -= 1
    _assign_pad_mega(poke_engine, snapshot, members, known, salt)


def _assign_pad_mega(
    poke_engine: object,
    snapshot: RandbatsSnapshot,
    members: list[object],
    known: set[str],
    salt: int,
) -> None:
    """Give one unrevealed pad the mega set when this side has not shown a mega.

    The generator prefers a mega forme until the team already has one. A pad
    that keeps the base set never threatens Mega Evolution.
    """
    if _team_has_mega(members, known, snapshot):
        return
    choices: list[tuple[int, str, list[str]]] = []
    for index, mon in enumerate(members):
        ident = normalize_name(str(getattr(mon, "id", "") or ""))
        if not ident or ident in known or _is_mega_species(ident):
            continue
        keys = _mega_keys(snapshot, ident)
        if keys:
            choices.append((index, ident, keys))
    if not choices:
        return
    index, ident, keys = choices[salt % len(choices)]
    built = _from_species(poke_engine, snapshot, ident, set_key=keys[salt % len(keys)])
    if built is not None:
        members[index] = built


def _from_species(
    poke_engine: object,
    snapshot: RandbatsSnapshot,
    species: str,
    set_key: str | None = None,
) -> object | None:
    bases = _pokedex_bases(species)
    if bases is None:
        return None
    lookup = set_key or species
    role = _heaviest_role(snapshot, lookup)
    moves = [(name, 16) for name in _role_move_names(snapshot, lookup, role)[:4]] or [
        ("tackle", 16)
    ]
    level, evs, ivs = role_spreads(snapshot, lookup, role, tuple(name for name, _pp in moves))
    evs, ivs = finalize_attack(evs, ivs, tuple(name for name, _pp in moves))
    computed = compute_stats(bases, level=level, evs=evs, ivs=ivs)
    types = _pokedex_types(species)
    try:
        built: object = poke_engine.Pokemon(  # type: ignore[attr-defined]
            id=species,
            level=level,
            types=types,
            base_types=types,
            hp=computed.hp,
            maxhp=max(1, computed.hp),
            ability=_ability(None, snapshot, lookup, role),
            item=_item(None, "", snapshot, lookup, role),
            nature="serious",
            attack=computed.atk,
            defense=computed.defn,
            special_attack=computed.spa,
            special_defense=computed.spd,
            speed=computed.spe,
            status="NONE",
            mega_evolved=_is_mega_species(species),
            weight_kg=_weight_kg(species),
            moves=[
                poke_engine.Move(id=name, pp=pp)  # type: ignore[attr-defined]
                for name, pp in moves
            ],
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return None
    return built


_POKEDEX: dict[str, object] | None = None


def _pokedex() -> dict[str, object]:
    global _POKEDEX
    if _POKEDEX is None:
        from poke_env.data import GenData

        _POKEDEX = GenData.from_gen(6).pokedex
    return _POKEDEX


def _pokedex_bases(species: str) -> dict[str, int] | None:
    entry = _pokedex().get(species)
    if not isinstance(entry, Mapping):
        return None
    raw = entry.get("baseStats")
    if not isinstance(raw, Mapping):
        return None
    keys = ("hp", "atk", "def", "spa", "spd", "spe")
    if any(key not in raw for key in keys):
        return None
    bases: dict[str, int] = {}
    for key in keys:
        value = raw[key]
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        bases[key] = value
    return bases


def _weight_kg(species: str) -> float:
    """Pokedex weight. A missing weight stays at 1 kg so ratios stay finite."""
    entry = _pokedex().get(species)
    raw = entry.get("weightkg") if isinstance(entry, Mapping) else None
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw <= 0:
        return 1.0
    return float(raw)


def _pokedex_types(species: str) -> tuple[str, str]:
    entry = _pokedex().get(species)
    raw = entry.get("types") if isinstance(entry, Mapping) else None
    names = [str(item).casefold() for item in raw] if isinstance(raw, list) else []
    if not names:
        return ("normal", "typeless")
    if len(names) == 1:
        return (names[0], "typeless")
    return (names[0], names[1])


def _legal_items(snapshot: RandbatsSnapshot, species: str, role: str | None) -> set[str]:
    """Items the pinned set allows for this species, optionally one role."""
    found: set[str] = set()
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != species:
            continue
        for name in species_set.items:
            ident = normalize_name(name)
            if ident:
                found.add(ident)
        for role_set in species_set.roles:
            if role is not None and role_set.role != role:
                continue
            for name in role_set.items:
                ident = normalize_name(name)
                if ident:
                    found.add(ident)
        break
    return found


def _item(
    pokemon: object | None,
    implied: str,
    snapshot: RandbatsSnapshot,
    species: str,
    role: str | None,
) -> str:
    # None is Knock Off before the next request. Live Showdown then writes
    # ``item: ""`` on our request, and a consumed Herb, Sash, Gem, or Berry
    # is the same empty string. unknown_item is still hidden.
    if pokemon is not None:
        revealed = getattr(pokemon, "item", None)
        if revealed is None or revealed == "":
            return "none"
        if revealed not in {"unknown_item", "unknownitem"}:
            return normalize_name(str(getattr(revealed, "name", revealed))) or "none"
    implied_id = normalize_name(implied) if implied else ""
    if implied_id and implied_id in _legal_items(snapshot, species, role):
        return implied_id
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != species:
            continue
        for role_set in species_set.roles:
            if role is not None and role_set.role != role:
                continue
            if role_set.items:
                return normalize_name(role_set.items[0]) or "none"
        if species_set.items:
            return normalize_name(species_set.items[0]) or "none"
    return "none"


def _ability(
    pokemon: object | None, snapshot: RandbatsSnapshot, species: str, role: str | None
) -> str:
    revealed = getattr(pokemon, "ability", None) if pokemon is not None else None
    if revealed not in (None, "", "unknown_ability"):
        return normalize_name(str(getattr(revealed, "name", revealed))) or "none"
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != species:
            continue
        for role_set in species_set.roles:
            if role is not None and role_set.role != role:
                continue
            if role_set.abilities:
                return normalize_name(role_set.abilities[0]) or "none"
        if species_set.abilities:
            return normalize_name(species_set.abilities[0]) or "none"
    return "none"


def _status(pokemon: object) -> str:
    status = getattr(pokemon, "status", None)
    if status is None:
        return "NONE"
    key = normalize_name(str(getattr(status, "name", status)))
    return _STATUS.get(key, "NONE")


def _status_counter(pokemon: object) -> int:
    raw = getattr(pokemon, "status_counter", None)
    if raw is None:
        raw = getattr(pokemon, "_status_counter", 0)
    try:
        return max(0, int(raw or 0))
    except (TypeError, ValueError):
        return 0


def _sleep_turns(pokemon: object) -> int:
    """poke-engine sleep clock. 0 means the mon just fell asleep."""
    if _status(pokemon) != "SLEEP":
        return 0
    # poke-engine wakes at 3. A clock of 4 panics MCTS with NonFinite.
    return min(3, _status_counter(pokemon))


def _rest_turns(pokemon: object, *, rest_sleep: bool = False) -> int:
    """poke-engine Rest clock. 3 on the request after Rest, then 2, then 1."""
    if _status(pokemon) != "SLEEP":
        return 0
    last = getattr(pokemon, "last_move", None)
    if not rest_sleep and normalize_name(getattr(last, "id", "") or "") != "rest":
        return 0
    # Rest sets rest_turns to 3. Each sleep attempt decrements it, and 1 wakes.
    return max(1, min(3, 3 - _status_counter(pokemon)))


def _toxic_count(pokemon: object) -> int:
    """Side toxic clock. Showdown resets it when the active switches."""
    if pokemon is None or _status(pokemon) != "TOXIC":
        return 0
    return min(15, _status_counter(pokemon))


def _types(pokemon: object) -> tuple[str, str]:
    raw = getattr(pokemon, "types", ()) or ()
    names = [str(getattr(item, "name", item)).casefold() for item in raw if item is not None]
    if not names:
        return ("normal", "typeless")
    if len(names) == 1:
        return (names[0], "typeless")
    return (names[0], names[1])


def _base_types(pokemon: object, species: str) -> tuple[str, str]:
    """Original types. poke-engine restores these after Protean or Color Change.

    poke-env's ``base_types`` follows a temporary typechange, so the pinned
    species entry is the stable source.
    """
    entry = _pokedex().get(species)
    raw = entry.get("types") if isinstance(entry, Mapping) else None
    if isinstance(raw, list) and raw:
        return _pokedex_types(species)
    return _types(pokemon)


def belief_set_key(
    snapshot: RandbatsSnapshot,
    pokemon: object,
    *,
    implied_item: str = "",
    mega_open: bool = True,
) -> str:
    """Pinned set for a battle Pokémon.

    The generator writes a mega forme onto the team sheet as the base species
    plus a stone, often at the mega forme's lower level. Search has to look up
    that mega set or it models Choice Specs Manectric instead of Manectite.
    The engine id stays the battle species so Mega Evolution can still happen.
    """
    if pokemon is None:
        return "pikachu"
    battle_id = set_species(snapshot, getattr(pokemon, "species", "") or "pikachu")
    if _is_mega_species(battle_id):
        return battle_id
    revealed_item = _revealed_item_name(pokemon) or implied_item
    stone_key = _mega_key_for_stone(snapshot, battle_id, revealed_item)
    if stone_key:
        return stone_key
    moves = {engine_move_id(str(getattr(move, "id", move) or "")) for move in _move_values(pokemon)}
    if "dragonascent" in moves:
        mega = _mega_keys(snapshot, battle_id)
        if mega:
            return mega[0]
    level = _positive(getattr(pokemon, "level", 0), 0)
    if level:
        matched = [
            key for key in _mega_keys(snapshot, battle_id) if _set_level(snapshot, key) == level
        ]
        base_level = _set_level(snapshot, battle_id)
        if matched and level != base_level:
            return _pick_mega_key(snapshot, matched, moves)
    if (
        mega_open
        and _mega_keys(snapshot, battle_id)
        and _only_mega_moves(snapshot, battle_id, moves)
    ):
        return _pick_mega_key(snapshot, _mega_keys(snapshot, battle_id), moves)
    return battle_id


def _mega_open(team: object, active: object) -> bool:
    """True while this side has not shown a Mega Evolution or a mega stone."""
    seen: list[object] = []
    if active is not None:
        seen.append(active)
    if isinstance(team, dict):
        seen.extend(team.values())
    for pokemon in seen:
        species = normalize_name(str(getattr(pokemon, "species", "") or ""))
        if _is_mega_species(species):
            return False
        item = _revealed_item_name(pokemon)
        if item and _is_mega_stone(item):
            return False
        moves = {
            engine_move_id(str(getattr(move, "id", move) or "")) for move in _move_values(pokemon)
        }
        if "dragonascent" in moves:
            return False
        level = _positive(getattr(pokemon, "level", 0), 0)
        if species == "rayquaza" and level == 65:
            return False
    return True


def _revealed_item_name(pokemon: object) -> str:
    revealed = getattr(pokemon, "item", None)
    if revealed in (None, "", "unknown_item", "unknownitem"):
        return ""
    return normalize_name(str(getattr(revealed, "name", revealed)))


def _mega_keys(snapshot: RandbatsSnapshot, base: str) -> list[str]:
    keys: list[str] = []
    for species_set in snapshot.sets:
        ident = normalize_name(species_set.species)
        if ident == base or not _is_mega_species(ident):
            continue
        if _base_species(ident) == base:
            keys.append(ident)
    return keys


def _mega_key_for_stone(snapshot: RandbatsSnapshot, base: str, item: str) -> str:
    if not item or not _is_mega_stone(item):
        return ""
    wanted = normalize_name(item)
    for key in _mega_keys(snapshot, base):
        for species_set in snapshot.sets:
            if normalize_name(species_set.species) != key:
                continue
            items = {normalize_name(name) for name in species_set.items}
            for role in species_set.roles:
                items.update(normalize_name(name) for name in role.items)
            if wanted in items:
                return key
    return ""


def _set_level(snapshot: RandbatsSnapshot, species: str) -> int:
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) == species:
            return int(species_set.level or 0)
    return 0


def _role_move_pool(snapshot: RandbatsSnapshot, species: str) -> set[str]:
    pool: set[str] = set()
    for species_set in snapshot.sets:
        if normalize_name(species_set.species) != species:
            continue
        for role in species_set.roles:
            pool.update(engine_move_id(name) for name in role.moves)
    return pool


def _moves_fit_mega(snapshot: RandbatsSnapshot, keys: list[str], moves: set[str]) -> bool:
    if not moves:
        return True
    return any(moves <= _role_move_pool(snapshot, key) | {"struggle", "recharge"} for key in keys)


def _only_mega_moves(snapshot: RandbatsSnapshot, base: str, moves: set[str]) -> bool:
    if not moves:
        return False
    base_pool = _role_move_pool(snapshot, base)
    return any(move not in base_pool and move not in {"struggle", "recharge"} for move in moves)


def _pick_mega_key(snapshot: RandbatsSnapshot, keys: list[str], moves: set[str]) -> str:
    if len(keys) == 1:
        return keys[0]
    ranked = sorted(
        keys,
        key=lambda key: len(moves & _role_move_pool(snapshot, key)),
        reverse=True,
    )
    return ranked[0]


_BASE_KEYS = ("hp", "atk", "def", "spa", "spd", "spe")


def _item_species(
    pokemon: object, snapshot: RandbatsSnapshot, copied: str, *, transformed: bool
) -> str:
    """Held-item lookup stays on Ditto. Transform does not copy the item."""
    if transformed:
        return set_species(snapshot, getattr(pokemon, "species", "") or "ditto")
    return copied


def live_species(pokemon: object, battle: object | None = None) -> str:
    """Current forme id. poke-env keeps ``species`` on the pre-forme name.

    Mega Evolution, Aegislash Blade, Darmanitan Zen, Meloetta Pirouette, and
    Cherrim Sunshine update the battle without rewriting ``pokemon.species``.
    Cherrim Sunshine keeps the same stats and typing, so the replay log or
    sun is the signal. Transform copies another Pokémon onto Ditto.
    """
    ident = normalize_name(str(getattr(pokemon, "species", "") or "")) or "pikachu"
    # Illusion keeps the disguise on the battle object until |replace|.
    # After the break, the log names the real Pokemon even if species lags.
    revealed = _revealed_species(pokemon, battle)
    if revealed:
        ident = revealed
    if bool(getattr(pokemon, "transformed", False)):
        copied = _species_matching_battle_stats(pokemon)
        if copied:
            return copied
    # The replay log is slot-wide. A bench Pokemon must not inherit the
    # active slot's Mega or forme change.
    if _is_active_pokemon(pokemon, battle):
        logged = _forme_from_log(pokemon, battle)
        if logged and _base_species(logged) == _base_species(ident):
            return logged
        if ident == "cherrim" and _sun_is_up(battle):
            return "cherrimsunshine"
    matched = _forme_matching_bases(pokemon, ident)
    return matched or ident


def _sun_is_up(battle: object | None) -> bool:
    if battle is None:
        return False
    weather = getattr(battle, "weather", None)
    if not isinstance(weather, Mapping) or not weather:
        return False
    key = next(iter(weather))
    name = normalize_name(str(getattr(key, "name", key) or ""))
    return name in {"sun", "sunnyday", "desolateland"}


def _forme_from_log(pokemon: object, battle: object | None) -> str:
    """Latest mega or forme id for this Pokémon, from the replay log."""
    if battle is None or pokemon is None:
        return ""
    key = _pokemon_log_key(pokemon, battle)
    if not key:
        return ""
    formes = _forme_log(battle)
    found = formes.get(key, "")
    return found


def _pokemon_log_key(pokemon: object, battle: object) -> str:
    side = _pokemon_side(pokemon, battle)
    name = normalize_name(str(getattr(pokemon, "name", "") or ""))
    if not side or not name:
        return ""
    return f"{side}: {name}"


def _ident_key(ident: str) -> str:
    """``p2a: Aegislash`` is stored as ``p2: Aegislash``."""
    if len(ident) >= 4 and ident[0] == "p" and ident[1] in "12" and ident[2] in "abc":
        ident = ident[:2] + ident[3:]
    if ": " in ident:
        side, name = ident.split(": ", 1)
        return f"{side}: {normalize_name(name)}"
    return ident


_FORME_LOG_LIMIT = 8
_FormeCache = tuple[int, str, dict[str, str], dict[str, bool], dict[str, str]]
_FORME_LOGS: OrderedDict[int, _FormeCache] = OrderedDict()


def forget_forme_log(battle: object) -> None:
    """Drop one battle's forme cache. Safe to call when the battle is missing."""
    _FORME_LOGS.pop(id(battle), None)


def _remember_forme_log(cache_key: int, entry: _FormeCache) -> None:
    _FORME_LOGS[cache_key] = entry
    _FORME_LOGS.move_to_end(cache_key)
    while len(_FORME_LOGS) > _FORME_LOG_LIMIT:
        _FORME_LOGS.popitem(last=False)


def _cached_forme_log(battle: object) -> _FormeCache | None:
    log = _replay_text(battle)
    cache_key = id(battle)
    cached = _FORME_LOGS.get(cache_key)
    if cached is not None and cached[0] == len(log) and cached[1] == log:
        _FORME_LOGS.move_to_end(cache_key)
        return cached
    return None


def _revealed_species(pokemon: object, battle: object | None) -> str:
    """Species named by |replace| for this side's active Pokemon."""
    if battle is None or pokemon is None or not _is_active_pokemon(pokemon, battle):
        return ""
    side = _pokemon_side(pokemon, battle)
    if not side:
        return ""
    _forme_log(battle)
    cached = _FORME_LOGS.get(id(battle))
    if cached is None:
        return ""
    return cached[4].get(side, "")


def _forme_log(battle: object) -> dict[str, str]:
    """Per-Pokémon forme map. Mega formes stay. Other formes clear on switch."""
    cached = _cached_forme_log(battle)
    if cached is not None:
        return cached[2]
    log = _replay_text(battle)
    cache_key = id(battle)
    formes: dict[str, str] = {}
    mega: dict[str, bool] = {}
    active: dict[str, str] = {}
    revealed: dict[str, str] = {}
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) < 3:
            continue
        ident = parts[2]
        key = _ident_key(ident)
        side = key[:2] if key.startswith(("p1", "p2")) else ""
        if not side:
            continue
        if parts[1] in {"switch", "drag"}:
            previous = active.get(side, "")
            if previous and not mega.get(previous, False):
                formes[previous] = ""
            if not mega.get(key, False):
                formes[key] = ""
            active[side] = key
            revealed.pop(side, None)
            continue
        if parts[1] == "replace" and len(parts) > 3:
            # Illusion broke. The previous nickname was the disguise.
            previous = active.get(side, "")
            if previous and previous != key and not mega.get(previous, False):
                formes[previous] = ""
            species = normalize_name(parts[3].split(",")[0])
            if species:
                revealed[side] = species
                formes[key] = species
                mega[key] = _is_mega_species(species)
            active[side] = key
            continue
        if parts[1] == "-mega" and len(parts) > 3:
            stone = normalize_name(parts[-1])
            current = formes.get(key, "")
            base = _base_species(current) if current else ""
            if not base:
                # The nickname is the species name in random battles.
                base = normalize_name(key.split(": ", 1)[-1])
            guess = base + "mega"
            if stone.endswith("x"):
                guess = base + "megax"
            elif stone.endswith("y"):
                guess = base + "megay"
            if guess in _pokedex():
                formes[key] = guess
                mega[key] = True
            continue
        if parts[1] in {"detailschange", "-formechange"} and len(parts) > 3:
            changed = normalize_name(parts[3].split(",")[0])
            if not changed:
                continue
            formes[key] = changed
            mega[key] = _is_mega_species(changed)
    _remember_forme_log(cache_key, (len(log), log, formes, mega, revealed))
    return formes


def _is_active_pokemon(pokemon: object, battle: object | None) -> bool:
    if battle is None or pokemon is None:
        return False
    return pokemon is getattr(battle, "active_pokemon", None) or pokemon is getattr(
        battle, "opponent_active_pokemon", None
    )


def _pokemon_side(pokemon: object, battle: object) -> str:
    role = str(getattr(battle, "player_role", "") or "")
    other = "p2" if role == "p1" else "p1" if role == "p2" else ""
    if pokemon is getattr(battle, "active_pokemon", None):
        return role
    if pokemon is getattr(battle, "opponent_active_pokemon", None):
        return other
    team = getattr(battle, "team", None)
    if isinstance(team, dict) and pokemon in team.values():
        return role
    opp = getattr(battle, "opponent_team", None)
    if isinstance(opp, dict) and pokemon in opp.values():
        return other
    return ""


def _base_map(pokemon: object) -> dict[str, int] | None:
    raw = getattr(pokemon, "base_stats", None) or {}
    if not isinstance(raw, Mapping):
        return None
    bases: dict[str, int] = {}
    for key in _BASE_KEYS:
        value = raw.get(key)
        if isinstance(value, bool) or not isinstance(value, int):
            return None
        bases[key] = value
    return bases


_FORME_MATCH: dict[tuple[object, ...], str] = {}
_COPY_MATCH: dict[tuple[object, ...], str] = {}


def _stats_key(bases: dict[str, int]) -> tuple[int, ...]:
    return tuple(bases[stat] for stat in _BASE_KEYS)


def _forme_matching_bases(pokemon: object, ident: str) -> str:
    bases = _base_map(pokemon)
    if bases is None:
        return ident
    cache_key = (ident, _stats_key(bases), _types(pokemon))
    cached = _FORME_MATCH.get(cache_key)
    if cached is not None:
        return cached
    matched = _forme_matching_bases_uncached(pokemon, ident, bases)
    _FORME_MATCH[cache_key] = matched
    return matched


def _forme_matching_bases_uncached(pokemon: object, ident: str, bases: dict[str, int]) -> str:
    dex = _pokedex()
    entry = dex.get(ident)
    family = ident
    if isinstance(entry, Mapping):
        family = normalize_name(str(entry.get("baseSpecies", ident))) or ident
    matches: list[str] = []
    for key, raw in dex.items():
        if not isinstance(raw, Mapping):
            continue
        kid = normalize_name(str(key))
        base = normalize_name(str(raw.get("baseSpecies", kid))) or kid
        if kid != ident and base not in {ident, family}:
            continue
        stats = raw.get("baseStats")
        if not isinstance(stats, Mapping):
            continue
        if all(int(stats.get(stat, -1) or -1) == bases[stat] for stat in _BASE_KEYS):
            matches.append(kid)
    if not matches:
        return ident
    if ident in matches and len(matches) == 1:
        return ident
    typed = [kid for kid in matches if _pokedex_types(kid) == _types(pokemon)]
    if len(typed) == 1:
        return typed[0]
    if len(matches) == 1:
        return matches[0]
    if ident in matches:
        return ident
    return matches[0]


def _species_matching_battle_stats(pokemon: object) -> str:
    """Best pokedex id for a transformed Ditto's copied stats and types."""
    bases = _base_map(pokemon)
    types = _types(pokemon)
    if bases is None:
        return ""
    cache_key = (_stats_key(bases), types)
    cached = _COPY_MATCH.get(cache_key)
    if cached is not None:
        return cached
    matched = _species_matching_battle_stats_uncached(bases, types)
    _COPY_MATCH[cache_key] = matched
    return matched


def _species_matching_battle_stats_uncached(bases: dict[str, int], types: tuple[str, str]) -> str:
    dex = _pokedex()
    typed: list[str] = []
    stats_only: list[str] = []
    for key, raw in dex.items():
        if not isinstance(raw, Mapping):
            continue
        stats = raw.get("baseStats")
        if not isinstance(stats, Mapping):
            continue
        if not all(int(stats.get(stat, -1) or -1) == bases[stat] for stat in _BASE_KEYS):
            continue
        kid = normalize_name(str(key))
        stats_only.append(kid)
        if _pokedex_types(kid) == types:
            typed.append(kid)
    pool = typed or stats_only
    if not pool:
        return ""
    # Prefer the ordinary forme when several ids share the copied stats.
    pool.sort(key=lambda kid: (len(kid), kid))
    non_ditto = [kid for kid in pool if kid != "ditto"]
    return (non_ditto or pool)[0]


def _transform_target(pokemon: object, battle: object | None, copied: str) -> object | None:
    if battle is None or not copied:
        return None
    teams = (
        getattr(battle, "team", None),
        getattr(battle, "opponent_team", None),
    )
    for team in teams:
        if not isinstance(team, dict):
            continue
        for mon in team.values():
            if mon is pokemon:
                continue
            if live_species(mon, battle) == copied or set_species_name(mon) == copied:
                found: object = mon
                return found
    return None


def set_species_name(pokemon: object) -> str:
    return normalize_name(str(getattr(pokemon, "species", "") or ""))


def _copied_moves(
    pokemon: object,
    battle: object | None,
    snapshot: RandbatsSnapshot,
    copied: str,
) -> list[tuple[str, int]]:
    target = _transform_target(pokemon, battle, copied)
    if target is None:
        return [("tackle", 16)]
    lookup = set_species(snapshot, copied)
    found = _moves(target, snapshot, lookup, None, fill=True, legal=None)
    return [(move, min(pp, 5)) for move, pp in found] or [("tackle", 16)]


def _transformed_numbers(
    pokemon: object,
    battle: object | None,
    snapshot: RandbatsSnapshot,
    copied: str,
    lookup: str,
    role: str | None,
    moves: list[str],
) -> _Nums:
    """Copied stats, with Ditto's own HP. Transform does not copy HP."""
    ditto_hp = _ditto_max_hp(pokemon, snapshot)
    level = _positive(getattr(pokemon, "level", 0), 0) or ditto_hp.level
    stats = getattr(pokemon, "stats", None) or {}
    if isinstance(stats, Mapping) and stats.get("atk") and stats.get("hp"):
        return _Nums(
            level=level,
            hp=int(stats["hp"]),
            atk=_positive(stats.get("atk"), 1),
            defn=_positive(stats.get("def"), 1),
            spa=_positive(stats.get("spa"), 1),
            spd=_positive(stats.get("spd"), 1),
            spe=_positive(stats.get("spe"), 1),
        )
    target = _transform_target(pokemon, battle, copied)
    if target is not None:
        copied_stats = _numbers(
            target,
            snapshot,
            set_species(snapshot, live_species(target, battle)),
            role,
            moves,
            live=live_species(target, battle),
        )
        return _Nums(
            level=level,
            hp=ditto_hp.hp,
            atk=copied_stats.atk,
            defn=copied_stats.defn,
            spa=copied_stats.spa,
            spd=copied_stats.spd,
            spe=copied_stats.spe,
        )
    bases = (
        _base_map(pokemon)
        or _pokedex_bases(copied)
        or {
            "hp": 80,
            "atk": 80,
            "def": 80,
            "spa": 80,
            "spd": 80,
            "spe": 80,
        }
    )
    _set_level, evs, ivs = role_spreads(snapshot, lookup, role, tuple(moves))
    evs, ivs = finalize_attack(evs, ivs, tuple(moves))
    computed = compute_stats(bases, level=level, evs=evs, ivs=ivs)
    return _Nums(
        level=level,
        hp=ditto_hp.hp,
        atk=computed.atk,
        defn=computed.defn,
        spa=computed.spa,
        spd=computed.spd,
        spe=computed.spe,
    )


def _ditto_max_hp(pokemon: object, snapshot: RandbatsSnapshot) -> _Nums:
    level = _positive(getattr(pokemon, "level", 0), 0)
    stats = getattr(pokemon, "stats", None) or {}
    if isinstance(stats, Mapping) and stats.get("hp") and level:
        return _Nums(
            level=level,
            hp=int(stats["hp"]),
            atk=1,
            defn=1,
            spa=1,
            spd=1,
            spe=1,
        )
    bases = _pokedex_bases("ditto") or {
        "hp": 48,
        "atk": 48,
        "def": 48,
        "spa": 48,
        "spd": 48,
        "spe": 48,
    }
    set_level, evs, ivs = role_spreads(snapshot, "ditto", None, ("transform",))
    computed = compute_stats(bases, level=level or set_level, evs=evs, ivs=ivs)
    return _Nums(
        level=level or set_level,
        hp=computed.hp,
        atk=computed.atk,
        defn=computed.defn,
        spa=computed.spa,
        spd=computed.spd,
        spe=computed.spe,
    )


def set_species(snapshot: RandbatsSnapshot, name: object) -> str:
    """Species id used for the pinned set.

    Cosmetic formes such as Florges-Yellow are not in the snapshot. Their
    base species is. Mega formes keep their own id.
    """
    ident = normalize_name(str(name)) or "pikachu"
    if _is_mega_species(ident) or _in_sets(snapshot, ident):
        return ident
    entry = _pokedex().get(ident)
    if isinstance(entry, Mapping):
        base = normalize_name(str(entry.get("baseSpecies", "")))
        if base and _in_sets(snapshot, base):
            return base
    return ident


def _in_sets(snapshot: RandbatsSnapshot, ident: str) -> bool:
    return any(normalize_name(species.species) == ident for species in snapshot.sets)


def _fill_order(names: list[str]) -> list[str]:
    """Put one setup move first so it is not dropped for a fourth attack."""
    setup = next((name for name in names if name in _SETUP_MOVES), None)
    if setup is None:
        return names
    return [setup, *[name for name in names if name != setup]]


def engine_move_id(name: object) -> str:
    """Showdown ``Hidden Power Ice`` is the engine id ``hiddenpowerice60``."""
    ident = normalize_name(str(name))
    if ident.startswith("hiddenpower") and not ident[-1].isdigit() and ident != "hiddenpower":
        return ident + "60"
    return ident


def _species(name: object) -> str:
    return normalize_name(str(name)) or "pikachu"


def _stat(pokemon: object, key: str) -> int:
    stats = getattr(pokemon, "stats", None) or {}
    value = stats.get(key, 100) if isinstance(stats, Mapping) else getattr(stats, key, 100)
    return _positive(value, 100)


def _boosts(pokemon: object) -> tuple[int, int, int, int, int, int, int]:
    raw = getattr(pokemon, "boosts", {}) or {}
    keys = ("atk", "def", "spa", "spd", "spe", "accuracy", "evasion")
    values: list[int] = []
    for key in keys:
        try:
            values.append(int(raw.get(key, 0) or 0))
        except (TypeError, ValueError, AttributeError):
            values.append(0)
    return (values[0], values[1], values[2], values[3], values[4], values[5], values[6])


def _hazards(conditions: object) -> tuple[int, int, int, int]:
    rocks = spikes = web = toxic_spikes = 0
    if not isinstance(conditions, Mapping):
        return (0, 0, 0, 0)
    for key, value in conditions.items():
        name = str(getattr(key, "name", key)).lower()
        try:
            level = int(value)
        except (TypeError, ValueError):
            level = 1
        if "stealth" in name:
            rocks = 1
        elif "toxic" in name and "spike" in name:
            toxic_spikes = max(1, min(2, level if 1 <= level <= 2 else 1))
        elif "sticky" in name:
            web = 1
        elif "spike" in name:
            spikes = max(1, min(3, level if 1 <= level <= 3 else 1))
    return (rocks, spikes, web, toxic_spikes)


def _flag(
    conditions: object,
    needle: str,
    turn: int,
    *,
    duration: int,
    extended: int = 0,
) -> int:
    """Turns remaining for a timed side condition.

    poke-env stores the turn the condition started. A screen still up after
    its base duration was extended, which in gen 6 means Light Clay.
    """
    if not isinstance(conditions, Mapping):
        return 0
    for key, value in conditions.items():
        name = str(getattr(key, "name", key)).lower().replace("_", "")
        if needle not in name:
            continue
        start = value if isinstance(value, int) and not isinstance(value, bool) else turn
        span = extended or duration
        if not extended and duration == 5 and _elapsed(turn, start) >= duration:
            span = 8
        return _remaining(span, start, turn)
    return 0


def _weather(battle: object, parsed: _TurnParse | None = None) -> tuple[str, int]:
    """Weather name and turns remaining.

    poke-env rewrites ``battle.weather`` on every ``[upkeep]`` line, so the
    stored integer is the last upkeep turn, not turns remaining. The replay
    log keeps the original start. In gen 6 the matching rock extends both
    move weather and ability weather to 8 turns.
    """
    weather = getattr(battle, "weather", None)
    if not isinstance(weather, Mapping) or not weather:
        return "NONE", 0
    key_obj = next(iter(weather))
    key = _WEATHER.get(normalize_name(str(getattr(key_obj, "name", key_obj) or "")), "NONE")
    if key == "NONE":
        return "NONE", 0
    turn = _battle_turn(battle)
    if parsed is None:
        parsed = _parse_turn(battle)
    start = parsed.weather_start
    duration = 5
    rock = {"SUN": "heatrock", "RAIN": "damprock", "SAND": "smoothrock", "HAIL": "icyrock"}[key]
    rocked = _side_has_item(battle, ours_side=True, item=rock) or _side_has_item(
        battle, ours_side=False, item=rock
    )
    if rocked or _elapsed(turn, start) >= 5:
        duration = 8
    return key, _remaining(duration, start, turn)


def _trick_room(battle: object) -> tuple[bool, int]:
    fields = getattr(battle, "fields", None)
    if not isinstance(fields, Mapping):
        return False, 0
    turn = _battle_turn(battle)
    for key, value in fields.items():
        name = str(getattr(key, "name", key)).lower().replace("_", "")
        if "trickroom" not in name:
            continue
        start = value if isinstance(value, int) and not isinstance(value, bool) else turn
        return True, _remaining(5, start, turn)
    return False, 0


def _remaining(duration: int, start: int, turn: int) -> int:
    left = duration - _elapsed(turn, start)
    if left <= 0:
        return 1
    return left


def _elapsed(turn: int, start: int) -> int:
    """Turns already finished since the effect started.

    A start of 0 is weather set before ``|turn|1``. The turn-1 request still
    has the full duration.
    """
    begun = start if start > 0 else 1
    return max(0, turn - begun)


def _battle_turn(battle: object) -> int:
    raw = getattr(battle, "turn", 1)
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return 1
    return max(1, int(raw))


def _replay_text(battle: object) -> str:
    raw = getattr(battle, "replay_log", None)
    if isinstance(raw, str) and raw:
        return raw
    builder = getattr(battle, "_build_replay_log", None)
    if not callable(builder):
        return ""
    try:
        text = builder()
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return ""
    return text if isinstance(text, str) else ""


def _empty_clock() -> _SideClock:
    return _SideClock(False, "", 0, "", False, -1, -1, False, "", False, False, False, frozenset())


def _parse_turn(battle: object) -> _TurnParse:
    """Read the replay log once for weather, locks, Wish, and delayed hits."""
    log = _replay_text(battle)
    walked = _walk_log(log)
    start, ability = walked.weather_start, walked.weather_ability
    if not walked.weather_found:
        start, ability = _weather_fallback(battle)
    role = str(getattr(battle, "player_role", "") or "")
    our_last = ""
    opp_last = ""
    our_must_recharge = False
    opp_must_recharge = False
    our_truant_loaf = False
    opp_truant_loaf = False
    our_clock = _empty_clock()
    opp_clock = _empty_clock()
    if role in {"p1", "p2"}:
        our_side = role
        opp_side = "p2" if role == "p1" else "p1"
        our_last = walked.last_move.get(our_side, "")
        opp_last = walked.last_move.get(opp_side, "")
        our_must_recharge = walked.must_recharge.get(our_side, False)
        opp_must_recharge = walked.must_recharge.get(opp_side, False)
        our_truant_loaf = walked.truant_loaf.get(our_side, False)
        opp_truant_loaf = walked.truant_loaf.get(opp_side, False)
        our_clock = _side_clock(battle, walked, our_side, ours_side=True)
        opp_clock = _side_clock(battle, walked, opp_side, ours_side=False)
    else:
        start, ability = _weather_start_from_log(log, battle)
    return _TurnParse(
        start,
        ability,
        our_last,
        opp_last,
        bool(log),
        our_must_recharge,
        opp_must_recharge,
        our_truant_loaf,
        opp_truant_loaf,
        our_clock,
        opp_clock,
    )


@dataclass
class _Walk:
    """One replay-log pass. Slot clocks reset on that side's switch or drag."""

    weather_start: int = 0
    weather_ability: bool = False
    weather_found: bool = False
    last_move: dict[str, str] = field(default_factory=dict)
    must_recharge: dict[str, bool] = field(default_factory=dict)
    truant_loaf: dict[str, bool] = field(default_factory=dict)
    wish_pending: dict[str, bool] = field(default_factory=dict)
    wish_turn: dict[str, int] = field(default_factory=dict)
    wish_user: dict[str, str] = field(default_factory=dict)
    future_sight_turn: dict[str, int] = field(default_factory=dict)
    future_sight_user: dict[str, str] = field(default_factory=dict)
    substitute_up: dict[str, bool] = field(default_factory=dict)
    substitute_hit: dict[str, bool] = field(default_factory=dict)
    disable_move: dict[str, str] = field(default_factory=dict)
    rest_sleep: dict[str, bool] = field(default_factory=dict)
    rest_sleep_species: dict[str, set[str]] = field(default_factory=dict)
    yawn: dict[str, bool] = field(default_factory=dict)


def _side_key(ident: str) -> str:
    if ident.startswith("p1"):
        return "p1"
    if ident.startswith("p2"):
        return "p2"
    return ""


def _walk_log(log: str) -> _Walk:
    walked = _Walk()
    if not log:
        return walked
    turn = 0
    for line in log.splitlines():
        parts = line.split("|")
        if len(parts) > 2 and parts[1] == "turn":
            try:
                turn = int(parts[2])
            except ValueError:
                continue
            continue
        if len(parts) > 2 and parts[1] == "-weather":
            if parts[2] == "none":
                walked.weather_found = False
                walked.weather_ability = False
                continue
            if "[upkeep]" in parts[3:]:
                continue
            walked.weather_start = turn
            walked.weather_ability = any("ability:" in part for part in parts[3:])
            walked.weather_found = True
            continue
        if len(parts) < 3:
            continue
        ident = parts[2]
        side = _side_key(ident)
        if not side:
            if parts[1] in {"-sidestart", "-sideend"} and len(parts) > 2:
                side = _side_key(parts[2])
            if not side:
                continue
        if parts[1] in {"switch", "drag"} and ident.startswith(f"{side}a:"):
            walked.last_move[side] = ""
            walked.must_recharge[side] = False
            walked.truant_loaf[side] = False
            walked.substitute_up[side] = False
            walked.substitute_hit[side] = False
            walked.disable_move[side] = ""
            walked.rest_sleep[side] = False
            walked.yawn[side] = False
        elif parts[1] == "-mustrecharge" and ident.startswith(f"{side}a:"):
            walked.must_recharge[side] = True
        elif parts[1] == "move" and ident.startswith(f"{side}a:") and len(parts) > 3:
            if any(part.startswith("[from]") for part in parts[4:]):
                continue
            walked.must_recharge[side] = False
            walked.truant_loaf[side] = True
            move = engine_move_id(parts[3])
            walked.last_move[side] = move
            if move == "wish":
                walked.wish_pending[side] = True
                walked.wish_turn[side] = turn
                walked.wish_user[side] = normalize_name(ident.split(":", 1)[-1])
            elif move == "futuresight":
                walked.future_sight_turn[side] = turn
                walked.future_sight_user[side] = normalize_name(ident.split(":", 1)[-1])
        elif parts[1] == "-fail" and ident.startswith(f"{side}a:"):
            if walked.last_move.get(side) == "wish":
                walked.wish_pending[side] = False
                walked.wish_turn.pop(side, None)
                walked.wish_user.pop(side, None)
        elif parts[1] == "cant" and ident.startswith(f"{side}a:"):
            walked.must_recharge[side] = False
            walked.truant_loaf[side] = False
        elif parts[1] == "-start" and len(parts) > 3:
            effect = normalize_name(parts[3])
            if effect in {"wish", "movewish"}:
                walked.wish_pending[side] = True
                walked.wish_turn.setdefault(side, turn)
            elif effect == "substitute":
                walked.substitute_up[side] = True
                walked.substitute_hit[side] = False
            elif effect == "disable":
                walked.disable_move[side] = engine_move_id(parts[4]) if len(parts) > 4 else ""
            elif effect in {"yawn", "moveyawn"}:
                walked.yawn[side] = True
        elif (
            parts[1] == "-activate" and len(parts) > 3 and normalize_name(parts[3]) == "substitute"
        ):
            walked.substitute_hit[side] = True
        elif parts[1] == "-end" and len(parts) > 3:
            effect = normalize_name(parts[3])
            if effect in {"substitute"}:
                walked.substitute_up[side] = False
                walked.substitute_hit[side] = False
            elif effect in {"disable", "movedisable"}:
                walked.disable_move[side] = ""
            elif effect in {"yawn", "moveyawn"}:
                walked.yawn[side] = False
            elif effect in {"wish", "movewish"}:
                walked.wish_pending[side] = False
            elif effect in {"futuresight", "movefuturesight"}:
                attacker = "p2" if side == "p1" else "p1"
                walked.future_sight_turn.pop(attacker, None)
                walked.future_sight_user.pop(attacker, None)
        elif parts[1] == "-heal" and any("wish" in normalize_name(part) for part in parts[3:]):
            # Wish heals the recipient, which may have switched in.
            walked.wish_pending[side] = False
        elif parts[1] == "-status" and len(parts) > 3 and parts[3] == "slp":
            if any("rest" in normalize_name(part) for part in parts[4:]):
                walked.rest_sleep[side] = True
                walked.rest_sleep_species.setdefault(side, set()).add(
                    normalize_name(ident.split(":", 1)[-1])
                )
        elif parts[1] in {"-curestatus", "faint"}:
            species = normalize_name(ident.split(":", 1)[-1])
            walked.rest_sleep_species.setdefault(side, set()).discard(species)
            if not walked.rest_sleep_species.get(side):
                walked.rest_sleep[side] = False
    return walked


def _weather_fallback(battle: object) -> tuple[int, bool]:
    weather = getattr(battle, "weather", None)
    turn = _battle_turn(battle)
    if isinstance(weather, Mapping) and weather:
        raw = next(iter(weather.values()))
        if isinstance(raw, int) and not isinstance(raw, bool):
            if raw >= turn - 1:
                return max(0, turn - 1), False
            return raw, False
    return turn, False


def _effect_counter(pokemon: object, name: str) -> int | None:
    effects = getattr(pokemon, "effects", {}) or {}
    if not isinstance(effects, Mapping):
        return None
    wanted = normalize_name(name)
    for key, value in effects.items():
        ident = normalize_name(str(getattr(key, "name", key) or ""))
        if ident == wanted:
            try:
                return max(0, int(value or 0))
            except (TypeError, ValueError):
                return 0
    return None


def _has_effect(pokemon: object, name: str) -> bool:
    return _effect_counter(pokemon, name) is not None


def _duration_from_counter(counter: int | None) -> int:
    """poke-env starts these counters at 1 on the first locked request."""
    if counter is None:
        return -1
    return max(0, min(2, counter - 1 if counter > 0 else 0))


def _side_clock(battle: object, walked: _Walk, side: str, *, ours_side: bool) -> _SideClock:
    active = getattr(battle, "active_pokemon" if ours_side else "opponent_active_pokemon", None)
    yawn = bool(walked.yawn.get(side, False)) or _has_effect(active, "yawn")
    taunt = _duration_from_counter(_effect_counter(active, "taunt"))
    encore = _duration_from_counter(_effect_counter(active, "encore"))
    disable = _has_effect(active, "disable") or bool(walked.disable_move.get(side, ""))
    torment = _has_effect(active, "torment")
    disable_move = walked.disable_move.get(side, "") or walked.last_move.get(side, "")
    rest_species = frozenset(walked.rest_sleep_species.get(side, set()))
    active_species = normalize_name(str(getattr(active, "species", "") or ""))
    rest_sleep = active_species in rest_species
    wish_pending = bool(walked.wish_pending.get(side, False))
    wish_turn = walked.wish_turn.get(side, 0)
    turn = _battle_turn(battle)
    if wish_pending and (wish_turn <= 0 or turn > wish_turn + 1 or turn <= wish_turn):
        wish_pending = False
    fs_user_side = side
    fs_turn = walked.future_sight_turn.get(fs_user_side, 0)
    fs_user = walked.future_sight_user.get(fs_user_side, "")
    fs_turns = 0
    # Future Sight is stored on the attacking side. The target holds the effect.
    other = getattr(battle, "opponent_active_pokemon" if ours_side else "active_pokemon", None)
    target_counter = _effect_counter(other, "futuresight")
    if fs_turn:
        remaining = 3 - max(0, turn - fs_turn)
        fs_turns = remaining if remaining >= 1 else 0
    elif target_counter is not None and target_counter > 0:
        remaining = 3 - target_counter
        fs_turns = remaining if remaining >= 1 else 0
    return _SideClock(
        wish_pending,
        walked.wish_user.get(side, ""),
        fs_turns,
        fs_user,
        yawn,
        taunt,
        encore,
        disable,
        disable_move if disable else "",
        torment,
        bool(walked.substitute_hit.get(side, False)),
        rest_sleep,
        rest_species,
    )


def _wish_pair(clock: _SideClock | None, party: list[object]) -> tuple[int, int]:
    if clock is None or not clock.wish_pending or not party:
        return (0, 0)
    amount = int(getattr(party[0], "maxhp", 0) or 0) // 2
    user = normalize_name(clock.wish_user)
    if user:
        for mon in party:
            if normalize_name(str(getattr(mon, "id", "") or "")) == user:
                amount = int(getattr(mon, "maxhp", 0) or 0) // 2
                break
    return (1, max(1, amount))


def _future_sight_pair(clock: _SideClock | None, party: list[object]) -> tuple[int, str]:
    if clock is None or clock.future_sight_turns <= 0:
        return (0, "0")
    index = "0"
    user = normalize_name(clock.future_sight_user)
    if user:
        for slot, mon in enumerate(party):
            if normalize_name(str(getattr(mon, "id", "") or "")) == user:
                index = str(slot)
                break
    return (clock.future_sight_turns, index)


def _mon_rest_sleep(pokemon: object, parsed: _TurnParse | None, *, pad: bool) -> bool:
    if pokemon is None:
        return False
    if parsed is None:
        return False
    clock = parsed.opp if pad else parsed.our
    species = normalize_name(str(getattr(pokemon, "species", "") or ""))
    return species in clock.rest_sleep_species


def _bench_rest_sleep(pokemon: object, parsed: _TurnParse | None, *, pad: bool) -> bool:
    return _mon_rest_sleep(pokemon, parsed, pad=pad)


def _weather_start_from_log(log: str, battle: object) -> tuple[int, bool]:
    """Original weather start turn and whether an ability set it."""
    if log:
        turn = 0
        start = 0
        ability = False
        found = False
        for line in log.splitlines():
            parts = line.split("|")
            if len(parts) > 2 and parts[1] == "turn":
                try:
                    turn = int(parts[2])
                except ValueError:
                    continue
            elif len(parts) > 2 and parts[1] == "-weather":
                if parts[2] == "none":
                    found = False
                    ability = False
                    continue
                if "[upkeep]" in parts[3:]:
                    continue
                start = turn
                ability = any("ability:" in part for part in parts[3:])
                found = True
        if found:
            return start, ability
    weather = getattr(battle, "weather", None)
    turn = _battle_turn(battle)
    if isinstance(weather, Mapping) and weather:
        raw = next(iter(weather.values()))
        if isinstance(raw, int) and not isinstance(raw, bool):
            # Live poke-env rewrites this to the last upkeep turn.
            if raw >= turn - 1:
                return max(0, turn - 1), False
            return raw, False
    return turn, False


def _side_has_item(battle: object, *, ours_side: bool, item: str) -> bool:
    team = getattr(battle, "team" if ours_side else "opponent_team", None)
    if not isinstance(team, dict):
        return False
    wanted = normalize_name(item)
    for pokemon in team.values():
        held = getattr(pokemon, "item", None)
        if held in (None, "", "unknown_item", "unknownitem"):
            continue
        if normalize_name(str(getattr(held, "name", held))) == wanted:
            return True
    return False


def _truant_loafing(
    active: object,
    party: list[object],
    battle: object,
    *,
    ours_side: bool,
    parsed: _TurnParse | None = None,
) -> bool:
    """True when Truant will skip this turn's move.

    poke-env 0.17.0 does not keep a Truant volatile. Showdown sets it after
    a move and clears it on switch-in, a loaf ``|cant|``, or recharge.
    """
    if active is None or not party:
        return False
    if _must_recharge_now(active, battle, ours_side=ours_side, parsed=parsed):
        return False
    ability = normalize_name(str(getattr(party[0], "ability", "") or ""))
    if ability != "truant":
        return False
    if parsed is None:
        parsed = _parse_turn(battle)
    if not parsed.has_replay_log:
        return False
    return parsed.our_truant_loaf if ours_side else parsed.opp_truant_loaf


def _must_recharge_now(
    active: object,
    battle: object,
    *,
    ours_side: bool,
    parsed: _TurnParse | None = None,
) -> bool:
    """True on the request that is locked to Recharge.

    After ``|cant|...|recharge``, poke-env still reports ``must_recharge``.
    The replay log is the clock. An empty log falls back to the flag so a
    scripted battle can still mark the recharge turn.
    """
    if parsed is None:
        parsed = _parse_turn(battle)
    role = str(getattr(battle, "player_role", "") or "")
    if parsed.has_replay_log and role in {"p1", "p2"}:
        return parsed.our_must_recharge if ours_side else parsed.opp_must_recharge
    if ours_side:
        raw = getattr(battle, "available_moves", None) or []
        ids = [normalize_name(str(getattr(move, "id", "") or "")) for move in raw]
        if ids == ["recharge"]:
            return True
    return bool(getattr(active, "must_recharge", False))


def _protect_count(active: object) -> int:
    raw = getattr(active, "protect_counter", 0)
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return 0
    return max(0, min(6, int(raw)))


_CHOICE_ITEMS = frozenset({"choiceband", "choicespecs", "choicescarf"})


def _lock_active_moves(
    poke_engine: object,
    built: object,
    active: object,
    battle: object,
    parsed: _TurnParse | None,
    clock: _SideClock | None,
    *,
    pad: bool,
) -> object:
    """Apply Choice lock, then Disable or Torment on the last used slot.

    poke-engine 0.0.48 gen6 accepts Disable and Torment volatiles and does
    not stop the locked move. The ``disabled`` flag is what the search honors.
    """
    locked = _choice_lock_moves(poke_engine, built, active, battle, parsed, ours_side=not pad)
    if clock is None or not (clock.disable or clock.torment):
        return locked
    ident = clock.disable_move or _last_move_id(active, battle, ours_side=not pad, parsed=parsed)
    if not ident:
        return locked
    moves = list(getattr(locked, "moves", []) or [])
    if not any(str(getattr(move, "id", "") or "") == ident for move in moves):
        return locked
    flagged = [
        poke_engine.Move(  # type: ignore[attr-defined]
            id=str(getattr(move, "id", "") or "none"),
            pp=int(getattr(move, "pp", 16) or 0),
            disabled=bool(getattr(move, "disabled", False))
            or str(getattr(move, "id", "") or "") == ident,
        )
        for move in moves
    ]
    try:
        return poke_engine.Pokemon(  # type: ignore[attr-defined]
            id=getattr(locked, "id", "pikachu"),
            level=int(getattr(locked, "level", 80) or 80),
            types=getattr(locked, "types", ("normal", "typeless")),
            base_types=getattr(locked, "base_types", ("normal", "typeless")),
            hp=max(0, int(getattr(locked, "hp", 0) or 0)),
            maxhp=int(getattr(locked, "maxhp", 1) or 1),
            ability=getattr(locked, "ability", "none"),
            item=getattr(locked, "item", "none"),
            nature=getattr(locked, "nature", "serious"),
            attack=int(getattr(locked, "attack", 1) or 1),
            defense=int(getattr(locked, "defense", 1) or 1),
            special_attack=int(getattr(locked, "special_attack", 1) or 1),
            special_defense=int(getattr(locked, "special_defense", 1) or 1),
            speed=int(getattr(locked, "speed", 1) or 1),
            status=getattr(locked, "status", "none"),
            sleep_turns=int(getattr(locked, "sleep_turns", 0) or 0),
            rest_turns=int(getattr(locked, "rest_turns", 0) or 0),
            mega_evolved=bool(getattr(locked, "mega_evolved", False)),
            weight_kg=float(getattr(locked, "weight_kg", 1.0) or 1.0),
            moves=flagged,
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return locked


def _choice_lock_moves(
    poke_engine: object,
    built: object,
    active: object,
    battle: object,
    parsed: _TurnParse | None = None,
    *,
    ours_side: bool = False,
) -> object:
    """Disable the other slots when this active is already Choice-locked.

    poke-engine re-enables disabled moves on switch-out. Dropping the other
    moves would erase them for the rest of the tree.
    """
    item = normalize_name(str(getattr(built, "item", "") or ""))
    if item not in _CHOICE_ITEMS:
        return built
    ident = _last_move_id(active, battle, ours_side=ours_side, parsed=parsed)
    if not ident:
        return built
    moves = list(getattr(built, "moves", []) or [])
    if not any(str(getattr(move, "id", "") or "") == ident for move in moves):
        return built
    locked = [
        poke_engine.Move(  # type: ignore[attr-defined]
            id=str(getattr(move, "id", "") or "none"),
            pp=int(getattr(move, "pp", 16) or 0),
            disabled=str(getattr(move, "id", "") or "") != ident,
        )
        for move in moves
    ]
    try:
        return poke_engine.Pokemon(  # type: ignore[attr-defined]
            id=getattr(built, "id", "pikachu"),
            level=int(getattr(built, "level", 80) or 80),
            types=getattr(built, "types", ("normal", "typeless")),
            base_types=getattr(built, "base_types", ("normal", "typeless")),
            hp=max(0, int(getattr(built, "hp", 0) or 0)),
            maxhp=int(getattr(built, "maxhp", 1) or 1),
            ability=getattr(built, "ability", "none"),
            item=getattr(built, "item", "none"),
            nature=getattr(built, "nature", "serious"),
            attack=int(getattr(built, "attack", 1) or 1),
            defense=int(getattr(built, "defense", 1) or 1),
            special_attack=int(getattr(built, "special_attack", 1) or 1),
            special_defense=int(getattr(built, "special_defense", 1) or 1),
            speed=int(getattr(built, "speed", 1) or 1),
            status=getattr(built, "status", "none"),
            sleep_turns=int(getattr(built, "sleep_turns", 0) or 0),
            rest_turns=int(getattr(built, "rest_turns", 0) or 0),
            mega_evolved=bool(getattr(built, "mega_evolved", False)),
            weight_kg=float(getattr(built, "weight_kg", 1.0) or 1.0),
            moves=locked,
        )
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return built


_VOLATILE_IDS = {
    "leechseed": "leechseed",
    "substitute": "substitute",
    "taunt": "taunt",
    "encore": "encore",
    "confusion": "confusion",
    "yawn": "yawn",
    "lockedmove": "lockedmove",
    "partiallytrapped": "partiallytrapped",
    "bind": "partiallytrapped",
    "trapped": "trapped",
    "attract": "attract",
    "magnetrise": "magnetrise",
    "flashfire": "flashfire",
    "focusenergy": "focusenergy",
    "healblock": "healblock",
}


def _volatiles(pokemon: object) -> set[str]:
    names: set[str] = set()
    effects = getattr(pokemon, "effects", {}) or {}
    keys = effects.keys() if isinstance(effects, Mapping) else effects
    try:
        iterator = list(keys)
    except TypeError:
        iterator = []
    for key in iterator:
        ident = normalize_name(getattr(key, "name", key))
        mapped = _VOLATILE_IDS.get(ident)
        if mapped:
            names.add(mapped)
    if getattr(pokemon, "must_recharge", False):
        names.add("mustrecharge")
    return names


def _locked_move(
    active: object,
    party: list[object],
    battle: object,
    *,
    ours_side: bool,
    parsed: _TurnParse | None = None,
) -> str | None:
    """``move:N`` when the active's last move is still in slot N."""
    if not party:
        return None
    ident = _last_move_id(active, battle, ours_side=ours_side, parsed=parsed)
    if not ident:
        return None
    moves = list(getattr(party[0], "moves", []) or [])
    for index, move in enumerate(moves):
        if str(getattr(move, "id", "") or "") == ident:
            return f"move:{index}"
    return None


def _last_move_id(
    active: object,
    battle: object,
    *,
    ours_side: bool,
    parsed: _TurnParse | None = None,
) -> str:
    """Last move of the current active. Cleared by poke-env on switch-out."""
    last = getattr(active, "last_move", None)
    if last is not None:
        ident = engine_move_id(getattr(last, "id", "") or "")
        if ident:
            return ident
    return _last_move_from_log(battle, ours_side=ours_side, parsed=parsed)


def _last_move_from_log(
    battle: object, *, ours_side: bool, parsed: _TurnParse | None = None
) -> str:
    """Last move of the Pokémon still on the field, from the replay log.

    ``last_move_by`` is side-wide and survives a switch, so it cannot lock
    the replacement. This resets on that slot's switch or drag. A ``[from]``
    line is the called move, not the Choice-locking move.
    """
    if parsed is None:
        parsed = _parse_turn(battle)
    return parsed.our_last_move if ours_side else parsed.opp_last_move


@lru_cache(maxsize=1024)
def _initial_pp(move: str) -> int:
    from poke_env.battle import Move

    try:
        return int(Move(move, gen=6).max_pp)
    except ValueError:
        return 16


def _pp(move: object) -> int:
    current = getattr(move, "current_pp", None)
    if isinstance(current, bool) or not isinstance(current, int):
        return 16
    return max(0, min(64, current)) or 16


def _spent(move: object) -> bool:
    current = getattr(move, "current_pp", None)
    if current is None:
        return False
    try:
        return int(current) <= 0
    except (TypeError, ValueError):
        return False


def _positive(value: object, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return default
    number = int(value)
    return number if number > 0 else default
