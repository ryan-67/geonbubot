"""State-based opponent action prior.

The pinned poke-engine ``mcts`` call has no opponent-policy argument, so this
prior does not change replies inside the Rust tree. Search uses it to reweight
belief worlds after an observed action. The weights come from the current
state: damage and KO threat, switching when threatened, and setup or recovery
from HP and boosts. They are not replay move frequencies.
"""

from __future__ import annotations

_RECOVERY = frozenset(
    {
        "recover",
        "roost",
        "softboiled",
        "milkdrink",
        "moonlight",
        "morningsun",
        "synthesis",
        "slackoff",
        "healorder",
        "shoreup",
        "rest",
    }
)
_SETUP = frozenset(
    {
        "swordsdance",
        "dragondance",
        "calmmind",
        "nastyplot",
        "quiverdance",
        "bulkup",
        "coil",
        "shellsmash",
        "agility",
        "rockpolish",
        "growth",
        "workup",
        "honeclaws",
        "bellydrum",
        "shiftgear",
        "tailglow",
    }
)


def opponent_action_prior(state: object, *, seed: str = "") -> dict[tuple[str, bool], float]:
    """Return a distribution over the opponent's current actions.

    ``seed`` is accepted so callers can key the prior. The weights themselves
    are a function of the state only, so the same state always yields the
    same distribution.
    """
    del seed
    side = getattr(state, "side_two", None)
    ours = getattr(state, "side_one", None)
    if side is None or ours is None:
        return {}
    active = _active(side)
    target = _active(ours)
    if active is None or target is None:
        return {}
    forced = bool(getattr(side, "force_switch", False)) or int(getattr(active, "hp", 0) or 0) <= 0
    weights: dict[tuple[str, bool], float] = {}
    if not forced:
        threat = _our_threat(state, target, active)
        hp_frac = _frac(active)
        for move in getattr(active, "moves", ()) or ():
            move_id = str(getattr(move, "id", "") or "")
            if not move_id or move_id == "none" or int(getattr(move, "pp", 0) or 0) <= 0:
                continue
            if bool(getattr(move, "disabled", False)):
                continue
            weights[(move_id, False)] = _move_weight(
                state, move_id, active, target, hp_frac, threat
            )
            if _can_mega(active):
                weights[(move_id, True)] = weights[(move_id, False)]
    threatened = _frac(active) <= 0.35 or _our_threat(state, target, active) >= 0.45
    for mon in getattr(side, "pokemon", ()) or ():
        if mon is active or int(getattr(mon, "hp", 0) or 0) <= 0:
            continue
        species = str(getattr(mon, "id", "") or "")
        if not species:
            continue
        weights[(species, False)] = 1.6 if threatened or forced else 0.35
    return _normalize(weights)


def _move_weight(
    state: object,
    move_id: str,
    active: object,
    target: object,
    hp_frac: float,
    threat: float,
) -> float:
    damage = _damage_fraction(state, move_id, target)
    weight = 0.4 + damage
    if damage >= _frac(target) and damage > 0:
        weight += 1.5
    if move_id in _RECOVERY:
        weight += 1.4 if hp_frac <= 0.5 else 0.2
    if move_id in _SETUP:
        boost = int(getattr(getattr(state, "side_two", None), "attack_boost", 0) or 0)
        boost += int(getattr(getattr(state, "side_two", None), "special_attack_boost", 0) or 0)
        weight += 1.2 if hp_frac >= 0.6 and threat < 0.45 and boost < 2 else 0.15
    return max(weight, 0.05)


def _damage_fraction(state: object, move_id: str, target: object) -> float:
    import poke_engine

    try:
        rolls, _ours = poke_engine.calculate_damage(state, "tackle", move_id, False)
    except (TypeError, ValueError, RuntimeError, AttributeError):
        return 0.0
    if not rolls:
        return 0.0
    maximum = max(int(value) for value in rolls)
    hp = max(1, int(getattr(target, "hp", 1) or 1))
    return min(1.5, maximum / hp)


def _our_threat(state: object, attacker: object, target: object) -> float:
    best = 0.0
    for move in getattr(attacker, "moves", ()) or ():
        move_id = str(getattr(move, "id", "") or "")
        if not move_id or move_id == "none":
            continue
        import poke_engine

        try:
            rolls, _theirs = poke_engine.calculate_damage(state, move_id, "tackle", True)
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue
        if rolls:
            hp = max(1, int(getattr(target, "hp", 1) or 1))
            best = max(best, max(int(value) for value in rolls) / hp)
    return best


def _can_mega(mon: object) -> bool:
    if bool(getattr(mon, "mega_evolved", False)):
        return False
    item = str(getattr(mon, "item", "") or "")
    return item.endswith("ite") or item.endswith("itex") or item.endswith("itey")


def _active(side: object) -> object | None:
    party = list(getattr(side, "pokemon", ()) or ())
    if not party:
        return None
    index = int(getattr(side, "active_index", 0) or 0)
    chosen = party[index] if 0 <= index < len(party) else party[0]
    return chosen if chosen is not None else None


def _frac(mon: object) -> float:
    maximum = max(1, int(getattr(mon, "maxhp", 1) or 1))
    return max(0.0, int(getattr(mon, "hp", 0) or 0) / maximum)


def _normalize(weights: dict[tuple[str, bool], float]) -> dict[tuple[str, bool], float]:
    total = sum(weights.values())
    if total <= 0:
        return {}
    return {key: value / total for key, value in weights.items()}
