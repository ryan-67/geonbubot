"""Build or remeasure the offline budget suite.

Examples:
  uv run python scripts/budget_suite.py sample --records /tmp/fp-confirm-100-records
  uv run python scripts/budget_suite.py oracle
  uv run python scripts/budget_suite.py sweep
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from geonbubot.engine.native import WorldPool
from geonbubot.eval.budget_suite import (
    ARMS,
    ORACLE_SEEDS,
    ORACLE_WORLD_MS,
    ORACLE_WORLDS,
    SUITE_SEED,
    SUITE_SIZE,
    agreement,
    default_snapshot,
    load_records,
    load_suite,
    majority_move,
    percentile,
    position_fingerprint,
    sample_positions,
    search_position,
    write_suite,
)

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "data" / "suite" / "positions.jsonl"
ORACLE = ROOT / "data" / "suite" / "oracle.jsonl"
ORACLE_JOINT = ROOT / "data" / "suite" / "oracle-joint.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("sample", "oracle", "sweep", "adaptive"))
    parser.add_argument("--records", type=Path, default=Path("/tmp/fp-confirm-100-records"))
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--joint-sets", action="store_true")
    parser.add_argument("--visit-share", action="store_true")
    args = parser.parse_args()
    if args.command == "sample":
        rows = sample_positions(load_records(args.records), size=SUITE_SIZE, seed=SUITE_SEED)
        write_suite(SUITE, rows)
        print(f"wrote {len(rows)} positions to {SUITE}")
        return
    if args.command == "oracle":
        _oracle(args.limit, joint_sets=args.joint_sets)
        return
    if args.command == "sweep":
        _sweep(args.limit, joint_sets=args.joint_sets, visit_share=args.visit_share)
        return
    _adaptive(args.limit)


def _oracle(limit: int, *, joint_sets: bool = False) -> None:
    rows = load_suite(SUITE)
    if limit:
        rows = rows[:limit]
    path = ORACLE_JOINT if joint_sets else ORACLE
    expected = {str(row["id"]): position_fingerprint(row, joint_sets=joint_sets) for row in rows}
    kept = [
        item
        for item in _load_done_rows(path)
        if str(item.get("id") or "") in expected
        and item.get("fingerprint") == expected[str(item.get("id") or "")]
    ]
    path.write_text(
        "".join(json.dumps(item, sort_keys=True) + "\n" for item in kept),
        encoding="utf-8",
    )
    done = {str(item.get("id") or "") for item in kept}
    snapshot = default_snapshot()
    pool = WorldPool()
    try:
        with path.open("a", encoding="utf-8") as handle:
            for index, row in enumerate(rows, start=1):
                if row["id"] in done:
                    continue
                votes: list[str] = []
                seconds = 0.0
                for _seed in range(ORACLE_SEEDS):
                    move, elapsed, _visits = search_position(
                        row,
                        snapshot,
                        pool,
                        worlds=ORACLE_WORLDS,
                        world_ms=ORACLE_WORLD_MS,
                        joint_sets=joint_sets,
                    )
                    votes.append(move)
                    seconds += elapsed
                payload = {
                    "id": row["id"],
                    "votes": votes,
                    "oracle": majority_move(votes),
                    "seconds": round(seconds, 3),
                    "joint_sets": joint_sets,
                    "fingerprint": expected[str(row["id"])],
                }
                handle.write(json.dumps(payload, sort_keys=True) + "\n")
                handle.flush()
                print(
                    f"oracle {index}/{len(rows)} {row['id']} {payload['oracle']} "
                    f"votes={votes} seconds={seconds:.1f}",
                    flush=True,
                )
    finally:
        pool.close()


def _sweep(limit: int, *, joint_sets: bool = False, visit_share: bool = False) -> None:
    rows = load_suite(SUITE)
    if limit:
        rows = rows[:limit]
    oracle_path = ORACLE_JOINT if joint_sets else ORACLE
    oracle_rows = _load_done_rows(oracle_path)
    expected = {str(row["id"]): position_fingerprint(row, joint_sets=joint_sets) for row in rows}
    fresh = {
        str(item.get("id") or ""): item
        for item in oracle_rows
        if str(item.get("id") or "") in expected
        and item.get("fingerprint") == expected[str(item.get("id") or "")]
    }
    if any(str(row["id"]) not in fresh for row in rows):
        raise SystemExit(
            f"{oracle_path.name} has no current fingerprint for every position; "
            "rerun the oracle command before scoring"
        )
    oracle = fresh
    snapshot = default_snapshot()
    pool = WorldPool()
    summary: dict[str, object] = {}
    try:
        for name, (worlds, world_ms) in ARMS.items():
            times: list[float] = []
            scored: list[dict[str, str]] = []
            for row in rows:
                move, elapsed, _visits = search_position(
                    row,
                    snapshot,
                    pool,
                    worlds=worlds,
                    world_ms=world_ms,
                    joint_sets=joint_sets,
                    visit_share=visit_share,
                )
                times.append(elapsed)
                scored.append(
                    {
                        "oracle": str(oracle.get(row["id"], {}).get("oracle") or ""),
                        name: move,
                    }
                )
            summary[name] = {
                "agreement": round(agreement(scored, name), 4),
                "p50_s": round(percentile(times, 0.50), 3),
                "p95_s": round(percentile(times, 0.95), 3),
                "mean_s": round(sum(times) / len(times), 3) if times else 0.0,
            }
            print(name, summary[name], flush=True)
    finally:
        pool.close()
    suffix = "-joint-oracle" if joint_sets else ""
    if visit_share:
        suffix += "-visits"
    out = ROOT / "data" / "suite" / f"sweep{suffix}.json"
    out.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _adaptive(limit: int) -> None:
    """Placeholder filled after the static sweep picks a base arm."""
    del limit
    raise SystemExit("adaptive measurement is run after the static sweep")


def _load_done(path: Path) -> set[str]:
    return {str(row.get("id") or "") for row in _load_done_rows(path)}


def _load_done_rows(path: Path) -> list[dict[str, object]]:
    if not path.exists():
        return []
    rows: list[dict[str, object]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            payload = json.loads(line)
            if isinstance(payload, dict):
                rows.append(payload)
    return rows


if __name__ == "__main__":
    main()
