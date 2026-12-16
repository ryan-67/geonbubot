"""Small CPU policy and value network.

The policy scores candidate actions. The value head predicts P(win) from the
public state. Weights are stored as NumPy arrays, not pickle.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch import nn

from geonbubot.models.features import ACTION_DIM, STATE_DIM


class PolicyValueNet(nn.Module):
    """Two-layer scorer. Hidden size stays small so training fits in minutes."""

    def __init__(
        self, state_dim: int = STATE_DIM, action_dim: int = ACTION_DIM, hidden: int = 64
    ) -> None:
        super().__init__()
        self.state_dim = state_dim
        self.action_dim = action_dim
        self.hidden = hidden
        self.state_net = nn.Sequential(
            nn.Linear(state_dim, hidden),
            nn.ReLU(),
            nn.Linear(hidden, hidden),
            nn.ReLU(),
        )
        self.action_net = nn.Sequential(nn.Linear(action_dim, hidden), nn.ReLU())
        self.value_head = nn.Linear(hidden, 1)

    def forward(
        self,
        state: torch.Tensor,
        actions: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor]:
        """Return action scores ``[batch, n_actions]`` and a win logit ``[batch]``."""
        hidden = self.state_net(state)
        action_hidden = self.action_net(actions)
        scores = (hidden.unsqueeze(1) * action_hidden).sum(dim=-1)
        value = self.value_head(hidden).squeeze(-1)
        return scores, value


@dataclass(frozen=True)
class LoadedNet:
    """A net plus the dims it was trained with."""

    module: PolicyValueNet
    state_dim: int
    action_dim: int


def save_net(module: PolicyValueNet, path: Path, *, metadata: dict[str, object]) -> None:
    """Write weights next to a JSON sidecar. Neither file contains names."""
    path.parent.mkdir(parents=True, exist_ok=True)
    arrays = {key: value.detach().cpu().numpy() for key, value in module.state_dict().items()}
    np.savez(path, **arrays)
    sidecar = path.with_suffix(".json")
    payload = {
        "state_dim": module.state_dim,
        "action_dim": module.action_dim,
        "hidden": module.hidden,
        **metadata,
    }
    sidecar.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def load_net(path: Path) -> LoadedNet:
    """Load a checkpoint saved by :func:`save_net`."""
    sidecar = path.with_suffix(".json")
    meta = json.loads(sidecar.read_text(encoding="utf-8"))
    state_dim = int(meta["state_dim"])
    action_dim = int(meta["action_dim"])
    hidden = int(meta["hidden"])
    module = PolicyValueNet(state_dim=state_dim, action_dim=action_dim, hidden=hidden)
    with np.load(path) as blob:
        state = {key: torch.from_numpy(blob[key]) for key in blob.files}
    module.load_state_dict(state)
    module.eval()
    return LoadedNet(module=module, state_dim=state_dim, action_dim=action_dim)


def score_actions(
    loaded: LoadedNet,
    state: list[float],
    actions: list[list[float]],
) -> tuple[list[float], float]:
    """Score candidates. Returns scores and P(win)."""
    if not actions:
        return [], 0.5
    module = loaded.module
    module.eval()
    with torch.no_grad():
        state_tensor = torch.tensor([state], dtype=torch.float32)
        action_tensor = torch.tensor([actions], dtype=torch.float32)
        scores, value = module(state_tensor, action_tensor)
        probabilities = torch.sigmoid(value)
    return [float(item) for item in scores[0].tolist()], float(probabilities[0].item())
