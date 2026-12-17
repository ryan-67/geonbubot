"""Behavior cloning and a value head on parsed replay decisions."""

from __future__ import annotations

import random
from collections import defaultdict
from dataclasses import dataclass

import torch
from torch import nn

from geonbubot.data.decisions import DecisionRow
from geonbubot.models.features import ACTION_DIM, STATE_DIM
from geonbubot.models.net import PolicyValueNet


@dataclass(frozen=True)
class TrainStats:
    """What one training run measured. No player names."""

    rows: int
    epochs: int
    train_accuracy: float
    holdout_accuracy: float
    holdout_top3: float
    holdout_rows: int
    holdout_brier: float
    holdout_auc: float


def train_policy(
    rows: list[DecisionRow],
    *,
    epochs: int = 4,
    lr: float = 1e-3,
    seed: int = 0,
    holdout_fraction: float = 0.1,
    module: PolicyValueNet | None = None,
) -> tuple[PolicyValueNet, TrainStats]:
    """Fit the net. Returns the module and accuracies on train and holdout rows."""
    if not rows:
        raise ValueError("train_policy needs at least one decision")
    if epochs < 1:
        raise ValueError("epochs must be at least 1")
    rng = random.Random(seed)
    shuffled = list(rows)
    rng.shuffle(shuffled)
    holdout_n = int(len(shuffled) * holdout_fraction) if len(shuffled) >= 10 else 0
    holdout = shuffled[:holdout_n]
    train = shuffled[holdout_n:] or shuffled
    torch.manual_seed(seed)
    if module is None:
        module = PolicyValueNet(state_dim=STATE_DIM, action_dim=ACTION_DIM)
    optimizer = torch.optim.Adam(module.parameters(), lr=lr)
    for _ in range(epochs):
        _epoch(module, optimizer, train, rng)
    train_top1, _train_top3 = _accuracy(module, train)
    scored = holdout or train
    if holdout:
        holdout_top1, holdout_top3 = _accuracy(module, holdout)
    else:
        holdout_top1, holdout_top3 = train_top1, _train_top3
    brier, auc = _value_scores(module, scored)
    return module, TrainStats(
        rows=len(rows),
        epochs=epochs,
        train_accuracy=train_top1,
        holdout_accuracy=holdout_top1,
        holdout_top3=holdout_top3,
        holdout_rows=len(holdout),
        holdout_brier=brier,
        holdout_auc=auc,
    )


def _epoch(
    module: PolicyValueNet,
    optimizer: torch.optim.Optimizer,
    rows: list[DecisionRow],
    rng: random.Random,
) -> None:
    groups: dict[int, list[DecisionRow]] = defaultdict(list)
    order = list(rows)
    rng.shuffle(order)
    for row in order:
        groups[len(row.actions)].append(row)
    module.train()
    loss_fn = nn.BCEWithLogitsLoss()
    for batch in groups.values():
        for start in range(0, len(batch), 32):
            chunk = batch[start : start + 32]
            states = torch.tensor([list(row.state) for row in chunk], dtype=torch.float32)
            actions = torch.tensor(
                [[list(action) for action in row.actions] for row in chunk],
                dtype=torch.float32,
            )
            value_targets = torch.tensor(
                [1.0 if row.won else 0.0 for row in chunk],
                dtype=torch.float32,
            )
            policy_targets = torch.tensor(
                [_policy_target(row) for row in chunk],
                dtype=torch.float32,
            )
            scores, values = module(states, actions)
            log_probs = torch.log_softmax(scores, dim=1)
            policy_loss = -(policy_targets * log_probs).sum(dim=1).mean()
            loss = policy_loss + loss_fn(values, value_targets)
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()


def _policy_target(row: DecisionRow) -> list[float]:
    if row.distribution is not None and len(row.distribution) == len(row.actions):
        return list(row.distribution)
    target = [0.0] * len(row.actions)
    target[row.label] = 1.0
    return target


def _accuracy(module: PolicyValueNet, rows: list[DecisionRow]) -> tuple[float, float]:
    if not rows:
        return 0.0, 0.0
    module.eval()
    top1 = 0
    top3 = 0
    with torch.no_grad():
        groups: dict[int, list[DecisionRow]] = defaultdict(list)
        for row in rows:
            groups[len(row.actions)].append(row)
        for batch in groups.values():
            states = torch.tensor([list(row.state) for row in batch], dtype=torch.float32)
            actions = torch.tensor(
                [[list(action) for action in row.actions] for row in batch],
                dtype=torch.float32,
            )
            scores, _values = module(states, actions)
            order = scores.argsort(dim=1, descending=True)
            labels = [row.label for row in batch]
            top1 += sum(
                int(int(rank[0]) == label) for rank, label in zip(order, labels, strict=True)
            )
            top3 += sum(
                int(label in {int(item) for item in rank[:3]})
                for rank, label in zip(order, labels, strict=True)
            )
    return top1 / len(rows), top3 / len(rows)


def _value_scores(module: PolicyValueNet, rows: list[DecisionRow]) -> tuple[float, float]:
    """Brier score and ROC AUC of P(win). AUC is 0.5 when one class is missing."""
    if not rows:
        return 0.0, 0.5
    module.eval()
    probabilities: list[float] = []
    labels: list[int] = []
    with torch.no_grad():
        groups: dict[int, list[DecisionRow]] = defaultdict(list)
        for row in rows:
            groups[len(row.actions)].append(row)
        for batch in groups.values():
            states = torch.tensor([list(row.state) for row in batch], dtype=torch.float32)
            actions = torch.tensor(
                [[list(action) for action in row.actions] for row in batch],
                dtype=torch.float32,
            )
            _scores, values = module(states, actions)
            probs = torch.sigmoid(values)
            probabilities.extend(float(item) for item in probs.tolist())
            labels.extend(1 if row.won else 0 for row in batch)
    brier = sum((prob - label) ** 2 for prob, label in zip(probabilities, labels, strict=True))
    brier /= len(labels)
    return brier, _auc(labels, probabilities)


def _auc(labels: list[int], scores: list[float]) -> float:
    positives = [score for label, score in zip(labels, scores, strict=True) if label == 1]
    negatives = [score for label, score in zip(labels, scores, strict=True) if label == 0]
    if not positives or not negatives:
        return 0.5
    ordered = sorted((score, label) for label, score in zip(labels, scores, strict=True))
    rank_sum = 0.0
    index = 1
    cursor = 0
    while cursor < len(ordered):
        end = cursor
        while end + 1 < len(ordered) and ordered[end + 1][0] == ordered[cursor][0]:
            end += 1
        average_rank = (index + (index + (end - cursor))) / 2
        for _score, label in ordered[cursor : end + 1]:
            if label == 1:
                rank_sum += average_rank
        index += end - cursor + 1
        cursor = end + 1
    return (rank_sum - len(positives) * (len(positives) + 1) / 2) / (
        len(positives) * len(negatives)
    )
