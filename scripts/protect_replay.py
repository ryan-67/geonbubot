#!/usr/bin/env python3
"""Replay Protect clicks from a gitignored session JSONL file."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from geonbubot.data.sets import load_sets
from geonbubot.engine.native import WorldPool
from geonbubot.eval.protect_replay import (
    curated_protect_positions,
    evaluate_protect_position,
    gate_opponent_root,
    load_jsonl,
    replay_session,
    summarize,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "jsonl",
        type=Path,
        nargs="?",
        default=None,
        help="Session JSONL under data/games/",
    )
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON summary path")
    parser.add_argument("--wins", action="store_true", help="Also replay Protect clicks from wins")
    parser.add_argument(
        "--experiment",
        action="store_true",
        help="Run the opponent-root-line check on the curated Protect-argmax rows",
    )
    parser.add_argument("--worlds", type=int, default=12)
    parser.add_argument("--world-ms", type=int, default=400)
    args = parser.parse_args()
    if args.experiment:
        payload = _run_experiment(worlds=args.worlds, world_ms=args.world_ms)
    else:
        if args.jsonl is None:
            parser.error("jsonl is required unless --experiment is set")
        payload = _run_replay(args.jsonl, include_wins=args.wins)
    text = json.dumps(payload, indent=2, sort_keys=True)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


def _run_replay(path: Path, *, include_wins: bool) -> dict[str, object]:
    pool = WorldPool(workers=4)
    try:
        replays = replay_session(load_jsonl(path), pool=pool, include_wins=include_wins)
    finally:
        pool.close()
    return {
        "summary": summarize(replays),
        "rows": [row.__dict__ for row in replays],
    }


def _run_experiment(*, worlds: int, world_ms: int) -> dict[str, object]:
    snapshot = load_sets()
    pool = WorldPool(workers=4)
    rows: list[dict[str, object]] = []
    try:
        for item in curated_protect_positions():
            battle = item["battle"]
            rows.append(
                evaluate_protect_position(
                    battle,
                    snapshot,
                    label=str(item["label"]),
                    source=str(item["source"]),
                    pool=pool,
                    worlds=worlds,
                    world_ms=world_ms,
                )
            )
    finally:
        pool.close()
    return {
        "real_live_rows": 0,
        "synthetic_rows": len(rows),
        "note": (
            "Dec 25 JSONL live rows stayed gitignored and were not in this sandbox. "
            "Counts below are synthetic curated reconstructions only."
        ),
        "gate": gate_opponent_root(rows),
        "rows": rows,
    }


if __name__ == "__main__":
    main()
