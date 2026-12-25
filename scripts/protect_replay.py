#!/usr/bin/env python3
"""Replay Protect clicks from a gitignored session JSONL file."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from geonbubot.engine.native import WorldPool
from geonbubot.eval.protect_replay import load_jsonl, replay_session, summarize


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jsonl", type=Path, help="Session JSONL under data/games/")
    parser.add_argument("--out", type=Path, default=None, help="Optional JSON summary path")
    parser.add_argument("--wins", action="store_true", help="Also replay Protect clicks from wins")
    args = parser.parse_args()
    pool = WorldPool(workers=4)
    try:
        replays = replay_session(load_jsonl(args.jsonl), pool=pool, include_wins=args.wins)
    finally:
        pool.close()
    payload = {
        "summary": summarize(replays),
        "rows": [row.__dict__ for row in replays],
    }
    text = json.dumps(payload, indent=2, sort_keys=True)
    if args.out is not None:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
