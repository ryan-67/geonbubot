"""Search, replay rows, and a tiny training step. No Showdown server."""

from __future__ import annotations

import pytest

from geonbubot.data.decisions import DecisionRow, rows_from_replay
from geonbubot.data.sets import load_sets
from geonbubot.eval.elo import wilson_interval
from geonbubot.ladder.session import play_ladder
from geonbubot.models.features import (
    STATE_DIM,
    action_vector,
    blank_state,
    move_option,
    state_vector,
)
from geonbubot.search.duct import search
from geonbubot.train.bc import train_policy


def test_state_vector_length() -> None:
    assert len(state_vector(blank_state())) == STATE_DIM


def test_search_prefers_the_super_effective_move() -> None:
    state = blank_state()
    earthquake = move_option("earthquake", ("WATER", "FLYING"))
    thunderbolt = move_option("thunderbolt", ("WATER", "FLYING"))
    choice = search(state, [earthquake, thunderbolt])
    assert choice.index == 1
    assert choice.source == "one-ply"


def test_replay_rows_drop_player_names() -> None:
    log = "\n".join(
        [
            "|player|p1|alpha",
            "|player|p2|beta",
            "|switch|p1a: Alpha|Pikachu, L80|100/100",
            "|switch|p2a: Beta|Gyarados, L80|100/100",
            "|turn|1",
            "|move|p1a: Alpha|Thunderbolt|p2a: Beta",
            "|move|p2a: Beta|Waterfall|p1a: Alpha",
            "|win|alpha",
        ]
    )
    rows = rows_from_replay({"log": log}, load_sets())
    assert rows
    blob = " ".join(str(row) for row in rows)
    assert "alpha" not in blob
    assert "beta" not in blob
    assert rows[0].won is True
    assert rows[1].won is False


def test_replay_rows_keep_a_burn() -> None:
    log = "\n".join(
        [
            "|player|p1|alpha",
            "|player|p2|beta",
            "|switch|p1a: Alpha|Pikachu, L80|100/100",
            "|switch|p2a: Beta|Gyarados, L80|100/100",
            "|-status|p1a: Alpha|brn",
            "|turn|1",
            "|move|p1a: Alpha|Thunderbolt|p2a: Beta",
            "|win|alpha",
        ]
    )
    rows = rows_from_replay({"log": log}, load_sets())
    assert rows
    assert rows[0].state[15] > 0


def test_value_auc_ranks_a_perfect_split() -> None:
    from geonbubot.train.bc import _auc

    assert _auc([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9]) == 1.0


def test_train_policy_learns_a_constant_label() -> None:
    state = tuple(state_vector(blank_state()))
    tackle = tuple(action_vector(move_option("tackle", ("NORMAL",))))
    bolt = tuple(action_vector(move_option("thunderbolt", ("WATER",))))
    row = DecisionRow(state=state, actions=(tackle, bolt), label=1, won=True)
    _module, stats = train_policy([row] * 32, epochs=12, seed=0, holdout_fraction=0.0, lr=1e-2)
    assert stats.rows == 32
    assert stats.train_accuracy == 1.0


def test_wilson_interval_contains_the_point_estimate() -> None:
    interval = wilson_interval(8, 10)
    assert interval.low < interval.win_rate < interval.high
    assert interval.win_rate == 0.8


def test_ladder_refuses_the_public_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEONBUBOT_ALLOW_LADDER", raising=False)
    with pytest.raises(RuntimeError, match="non-local"):
        play_ladder(
            games=1,
            websocket_url="wss://sim.pokemonshowdown.com/showdown/websocket",
            username="guest",
            password="",
        )
