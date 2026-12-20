"""Opponent-category and value models trained from replays and local records.

The opponent model predicts attack, switch to a revealed Pokémon, switch to
an unrevealed Pokémon, setup, heal, or hazard. The value model predicts
P(win) from public features plus the search score. Holdout games are split
by game, not by turn.
"""

from __future__ import annotations

import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

import torch
from torch import nn

from geonbubot.belief.posterior import normalize_name
from geonbubot.models.features import STATE_DIM, blank_state, state_vector

CATEGORIES = (
    "attack",
    "switch_revealed",
    "switch_unrevealed",
    "setup",
    "heal",
    "hazard",
)
_SETUP = {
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
_HEAL = {
    "recover",
    "roost",
    "softboiled",
    "slackoff",
    "synthesis",
    "moonlight",
    "morningsun",
    "wish",
    "rest",
    "healorder",
    "milkdrink",
}
_HAZARD = {"stealthrock", "spikes", "toxicspikes", "stickyweb"}


@dataclass(frozen=True)
class OpponentRow:
    """One observed opponent action."""

    game: str
    species: str
    features: tuple[float, ...]
    label: int


@dataclass(frozen=True)
class ValueRow:
    """One of our decisions and whether we won."""

    game: str
    features: tuple[float, ...]
    search_score: float
    won: bool


@dataclass(frozen=True)
class OpponentMetrics:
    rows: int
    holdout_rows: int
    holdout_accuracy: float
    baseline_accuracy: float


@dataclass(frozen=True)
class ValueMetrics:
    rows: int
    holdout_rows: int
    holdout_auc: float
    holdout_brier: float
    baseline_auc: float
    baseline_brier: float


class CategoryNet(nn.Module):
    """Small classifier over the six action categories."""

    def __init__(self, dim: int = STATE_DIM, hidden: int = 32) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(dim, hidden),
            nn.ReLU(),
            nn.Linear(hidden, len(CATEGORIES)),
        )

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        logits: torch.Tensor = self.net(features)
        return logits


class ScoreNet(nn.Module):
    """Win probability from public features and the search score."""

    def __init__(self, dim: int = STATE_DIM + 1, hidden: int = 32) -> None:
        super().__init__()
        self.net = nn.Sequential(
            nn.Linear(dim, hidden),
            nn.ReLU(),
            nn.Linear(hidden, 1),
        )

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        logits: torch.Tensor = self.net(features).squeeze(-1)
        return logits


def category_of(move: str, *, revealed: bool, switched: bool) -> str:
    """Map one observed action onto a category."""
    if switched:
        return "switch_revealed" if revealed else "switch_unrevealed"
    name = normalize_name(move)
    if name in _SETUP:
        return "setup"
    if name in _HEAL:
        return "heal"
    if name in _HAZARD:
        return "hazard"
    return "attack"


def opponent_rows_from_log(log: str, game: str, sides: set[str]) -> list[OpponentRow]:
    """Read opponent actions and the public position just before each one."""
    active = {"p1": "", "p2": ""}
    hp = {"p1": 1.0, "p2": 1.0}
    remaining = {"p1": 6, "p2": 6}
    seen: dict[str, set[str]] = {"p1": set(), "p2": set()}
    boosts = {"p1": [0.0] * 5, "p2": [0.0] * 5}
    status = {"p1": "", "p2": ""}
    rocks = {"p1": False, "p2": False}
    spikes = {"p1": 0, "p2": 0}
    weather = ""
    turn = 1
    rows: list[OpponentRow] = []
    for raw in log.splitlines():
        if not raw.startswith("|"):
            continue
        parts = raw.split("|")
        kind = parts[1] if len(parts) > 1 else ""
        if kind == "turn" and len(parts) > 2 and parts[2].isdigit():
            turn = int(parts[2])
        elif kind in {"switch", "drag"} and len(parts) > 3:
            side = parts[2][:2]
            species = normalize_name(parts[3].split(",")[0])
            if side not in {"p1", "p2"} or not species:
                continue
            if side in sides and active[side] and species != active[side]:
                revealed = species in seen[side]
                rows.append(
                    OpponentRow(
                        game,
                        active[side],
                        _features(
                            active,
                            hp,
                            remaining,
                            turn,
                            side,
                            boosts,
                            status,
                            rocks,
                            spikes,
                            weather,
                        ),
                        CATEGORIES.index(category_of("", revealed=revealed, switched=True)),
                    )
                )
            active[side] = species
            seen[side].add(species)
            boosts[side] = [0.0] * 5
            fraction = _fraction(parts[4] if len(parts) > 4 else "")
            if fraction is not None:
                hp[side] = fraction
        elif kind == "move" and len(parts) > 3:
            side = parts[2][:2]
            if side not in sides or not active.get(side):
                continue
            rows.append(
                OpponentRow(
                    game,
                    active[side],
                    _features(
                        active,
                        hp,
                        remaining,
                        turn,
                        side,
                        boosts,
                        status,
                        rocks,
                        spikes,
                        weather,
                    ),
                    CATEGORIES.index(category_of(parts[3], revealed=False, switched=False)),
                )
            )
        elif kind == "-damage" and len(parts) > 3:
            side = parts[2][:2]
            fraction = _fraction(parts[3])
            if side in hp and fraction is not None:
                hp[side] = fraction
        elif kind in {"-boost", "-unboost"} and len(parts) > 4:
            side = parts[2][:2]
            stat = parts[3]
            if side in boosts and stat in {"atk", "def", "spa", "spd", "spe"}:
                index = ("atk", "def", "spa", "spd", "spe").index(stat)
                try:
                    amount = float(parts[4])
                except ValueError:
                    amount = 0.0
                if kind == "-unboost":
                    amount = -amount
                boosts[side][index] = max(-6.0, min(6.0, boosts[side][index] + amount))
        elif kind == "-clearboost" and len(parts) > 2:
            side = parts[2][:2]
            if side in boosts:
                boosts[side] = [0.0] * 5
        elif kind == "-status" and len(parts) > 3:
            side = parts[2][:2]
            if side in status:
                status[side] = parts[3]
        elif kind == "-curestatus" and len(parts) > 2:
            side = parts[2][:2]
            if side in status:
                status[side] = ""
        elif kind in {"-sidestart", "-sideend"} and len(parts) > 3:
            side = parts[2][:2]
            text = parts[3].casefold()
            if side in rocks and "stealth rock" in text:
                rocks[side] = kind == "-sidestart"
            if side in spikes and "spikes" in text:
                spikes[side] = 1 if kind == "-sidestart" else 0
        elif kind == "-weather" and len(parts) > 2:
            weather = "" if parts[2].casefold() in {"none", ""} else parts[2]
        elif kind == "faint" and len(parts) > 2:
            side = parts[2][:2]
            if side in remaining:
                remaining[side] = max(0, remaining[side] - 1)
                hp[side] = 0.0
    return rows


def load_opponent_rows(
    replay_dir: Path, game_dir: Path, foul_play_logs: Path | None
) -> list[OpponentRow]:
    """Foul Play actions, our saved protocols, and rated replay logs."""
    rows: list[OpponentRow] = []
    raw = replay_dir / "raw"
    if raw.is_dir():
        for path in sorted(raw.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            log = payload.get("log") if isinstance(payload, dict) else None
            if isinstance(log, str):
                rows.extend(opponent_rows_from_log(log, path.stem, {"p1", "p2"}))
    if game_dir.is_dir():
        for path in sorted(game_dir.glob("*.json")):
            payload = _read(path)
            if payload is None:
                continue
            log = payload.get("protocol")
            side = payload.get("side")
            if not isinstance(log, str) or side not in {"p1", "p2"}:
                continue
            other = "p2" if side == "p1" else "p1"
            rows.extend(opponent_rows_from_log(log, path.stem, {other}))
    if foul_play_logs is not None and foul_play_logs.is_dir():
        for path in sorted(foul_play_logs.glob("*.html")):
            log = _html_log(path)
            side = _named_side(log, "fp")
            if log and side:
                rows.extend(opponent_rows_from_log(log, path.stem, {side}))
    return rows


def load_value_rows(game_dir: Path) -> list[ValueRow]:
    """Our decisions that stored public features and a search score."""
    rows: list[ValueRow] = []
    if not game_dir.is_dir():
        return rows
    for path in sorted(game_dir.glob("*.json")):
        payload = _read(path)
        if payload is None or payload.get("won") not in {True, False}:
            continue
        decisions = payload.get("decisions")
        if not isinstance(decisions, list):
            continue
        for decision in decisions:
            if not isinstance(decision, dict):
                continue
            features = decision.get("features")
            score = decision.get("search_score")
            if not isinstance(features, list) or len(features) != STATE_DIM:
                continue
            if not isinstance(score, int | float):
                continue
            rows.append(
                ValueRow(
                    path.stem,
                    tuple(float(value) for value in features),
                    float(score),
                    bool(payload["won"]),
                )
            )
    return rows


def train_opponent(
    rows: list[OpponentRow], *, seed: int = 0, epochs: int = 8
) -> tuple[CategoryNet, OpponentMetrics]:
    """Fit the category model and score a game-level holdout."""
    train, holdout = _split(rows, seed)
    model = CategoryNet()
    if train:
        _fit_category(model, train, epochs, seed)
    baseline = _species_baseline(train)
    accuracy = _category_accuracy(model, holdout) if holdout else 0.0
    base = _baseline_accuracy(baseline, holdout) if holdout else 0.0
    return model, OpponentMetrics(len(rows), len(holdout), accuracy, base)


def train_value(
    rows: list[ValueRow], *, seed: int = 0, epochs: int = 12
) -> tuple[ScoreNet, ValueMetrics]:
    """Fit the value model and compare it with the search score alone."""
    train, holdout = _split(rows, seed)
    model = ScoreNet()
    if train:
        _fit_value(model, train, epochs, seed)
    if not holdout:
        return model, ValueMetrics(len(rows), 0, 0.0, 0.0, 0.0, 0.0)
    predicted = _value_predict(model, holdout)
    labels = [1.0 if row.won else 0.0 for row in holdout]
    baseline = [min(max(row.search_score, 0.0), 1.0) for row in holdout]
    return model, ValueMetrics(
        len(rows),
        len(holdout),
        _auc(labels, predicted),
        _brier(labels, predicted),
        _auc(labels, baseline),
        _brier(labels, baseline),
    )


def save_models(opponent: CategoryNet, value: ScoreNet, dest: Path) -> None:
    """Write both models under the gitignored learn directory."""
    dest.mkdir(parents=True, exist_ok=True)
    torch.save(opponent.state_dict(), dest / "opponent.pt")
    torch.save(value.state_dict(), dest / "value.pt")


def _features(
    active: dict[str, str],
    hp: dict[str, float],
    remaining: dict[str, int],
    turn: int,
    side: str,
    boosts: dict[str, list[float]],
    status: dict[str, str],
    rocks: dict[str, bool],
    spikes: dict[str, int],
    weather: str,
) -> tuple[float, ...]:
    """Features from the observer's side. ``side`` is the acting opponent."""
    observer = "p2" if side == "p1" else "p1"
    state = blank_state()
    filled = state.__class__(
        our_hp=hp[observer],
        opp_hp=hp[side],
        turn=turn,
        our_remaining=remaining[observer] or 1,
        opp_remaining=remaining[side] or 1,
        our_boosts=_boost_tuple(boosts[observer]),
        opp_boosts=_boost_tuple(boosts[side]),
        our_status=status[observer],
        opp_status=status[side],
        our_rocks=rocks[observer],
        opp_rocks=rocks[side],
        our_spikes=spikes[observer],
        opp_spikes=spikes[side],
        weather=weather,
        our_species=active[observer] or "pikachu",
        opp_species=active[side] or "pikachu",
    )
    return tuple(state_vector(filled))


def _boost_tuple(values: list[float]) -> tuple[float, float, float, float, float]:
    padded = (values + [0.0] * 5)[:5]
    return (padded[0], padded[1], padded[2], padded[3], padded[4])


def _fraction(text: str) -> float | None:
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
    return current / maximum


def _read(path: Path) -> dict[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) else None


def _html_log(path: Path) -> str:
    text = path.read_text(errors="replace")
    start = text.find("|player|")
    end = text.find("</script>", start)
    if start < 0 or end < 0:
        return ""
    return text[start:end]


def _named_side(log: str, marker: str) -> str:
    for raw in log.splitlines():
        if raw.startswith("|player|") and marker in raw.casefold():
            parts = raw.split("|")
            if len(parts) > 2 and parts[2] in {"p1", "p2"}:
                return parts[2]
    return ""


_Row = TypeVar("_Row", OpponentRow, ValueRow)


def _split(rows: list[_Row], seed: int) -> tuple[list[_Row], list[_Row]]:
    games = sorted({row.game for row in rows})
    rng = random.Random(seed)
    rng.shuffle(games)
    hold_n = max(1, len(games) // 5) if len(games) >= 5 else 0
    held = set(games[:hold_n])
    train = [row for row in rows if row.game not in held]
    holdout = [row for row in rows if row.game in held]
    return train, holdout


def _fit_category(model: CategoryNet, rows: list[OpponentRow], epochs: int, seed: int) -> None:
    torch.manual_seed(seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
    features = torch.tensor([row.features for row in rows], dtype=torch.float32)
    labels = torch.tensor([row.label for row in rows], dtype=torch.long)
    loss_fn = nn.CrossEntropyLoss()
    model.train()
    order = torch.randperm(len(rows))
    for _ in range(epochs):
        for start in range(0, len(rows), 256):
            index = order[start : start + 256]
            optimizer.zero_grad()
            loss = loss_fn(model(features[index]), labels[index])
            loss.backward()
            optimizer.step()
        order = torch.randperm(len(rows))
    model.eval()


def _fit_value(model: ScoreNet, rows: list[ValueRow], epochs: int, seed: int) -> None:
    torch.manual_seed(seed)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3)
    loss_fn = nn.BCEWithLogitsLoss()
    features = torch.tensor(
        [(*row.features, row.search_score) for row in rows],
        dtype=torch.float32,
    )
    labels = torch.tensor([1.0 if row.won else 0.0 for row in rows], dtype=torch.float32)
    model.train()
    for _ in range(epochs):
        order = torch.randperm(len(rows))
        for start in range(0, len(rows), 256):
            index = order[start : start + 256]
            optimizer.zero_grad()
            loss = loss_fn(model(features[index]), labels[index])
            loss.backward()
            optimizer.step()
    model.eval()


def _category_accuracy(model: CategoryNet, rows: list[OpponentRow]) -> float:
    if not rows:
        return 0.0
    features = torch.tensor([row.features for row in rows], dtype=torch.float32)
    with torch.no_grad():
        predicted = model(features).argmax(dim=1).tolist()
    hits = sum(int(pred) == row.label for pred, row in zip(predicted, rows, strict=True))
    return hits / len(rows)


def _species_baseline(rows: list[OpponentRow]) -> dict[str, int]:
    counts: dict[str, Counter[int]] = defaultdict(Counter)
    for row in rows:
        counts[row.species][row.label] += 1
    overall = Counter(row.label for row in rows)
    fallback = overall.most_common(1)[0][0] if overall else 0
    table = {species: slot.most_common(1)[0][0] for species, slot in counts.items()}
    table[""] = fallback
    return table


def _baseline_accuracy(table: dict[str, int], rows: list[OpponentRow]) -> float:
    if not rows:
        return 0.0
    fallback = table.get("", 0)
    hits = sum(table.get(row.species, fallback) == row.label for row in rows)
    return hits / len(rows)


def _value_predict(model: ScoreNet, rows: list[ValueRow]) -> list[float]:
    features = torch.tensor(
        [(*row.features, row.search_score) for row in rows],
        dtype=torch.float32,
    )
    with torch.no_grad():
        probs = torch.sigmoid(model(features)).tolist()
    return [float(value) for value in probs]


def _brier(labels: list[float], probs: list[float]) -> float:
    return sum((prob - label) ** 2 for prob, label in zip(probs, labels, strict=True)) / len(labels)


def _auc(labels: list[float], probs: list[float]) -> float:
    pairs = sorted(zip(probs, labels, strict=True))
    positives = sum(labels)
    negatives = len(labels) - positives
    if positives == 0 or negatives == 0:
        return 0.5
    rank = 0.0
    seen_neg = 0.0
    index = 0
    while index < len(pairs):
        end = index
        while end < len(pairs) and pairs[end][0] == pairs[index][0]:
            end += 1
        block = pairs[index:end]
        pos = sum(label for _prob, label in block)
        neg = len(block) - pos
        rank += pos * (seen_neg + neg / 2.0)
        seen_neg += neg
        index = end
    return rank / (positives * negatives)
