# Data

The pinned gen6randombattle snapshot is committed. Raw replays are not.

## Sets and stats

`data/sets/gen6randombattle/` holds the publisher's JSON bytes plus
`manifest.json` (source URL, sha256, byte size, species and role counts, and
the UTC fetch date).

```bash
uv run geonbubot fetch-sets
```

`load_sets()` checks the hashes, then parses species, roles, partial EV/IV
spreads, and occurrence weights. Role weights are the prior. The stats file
has no species-level weight. Some roles omit items.

The optional `full.json` pin records joint draws from the
[public generator](https://data.pkmn.cc/randbats/full/gen6randombattle.json).
The initial supplement was fetched on 2026-12-29. The original role files
retain their 2026-12-16 date. Each count is for a complete set generated on
a random team, independent of battle outcomes. The loader verifies the
species, levels and membership in a single role before using any of these
draws. Subsequent CLI refreshes fetch all three files together. Old
two-file manifests still load and use the role model.

The data is from [pkmn/randbats](https://github.com/pkmn/randbats) under
the [MIT license](sets/gen6randombattle/LICENSE).

## Replays

`geonbubot fetch-replays` pages `replay.pokemonshowdown.com/search.json` and
downloads `/<id>.json` into `data/replays/` (gitignored):

- `raw/<id>.json` is the replay with the `password` field removed
- `index.jsonl` is derived metadata; usernames are sha256 prefixes
- `state.json` is the resume cursor

```bash
uv run geonbubot fetch-replays --limit 20 --min-rating 1500
```

Requests are at most one per second, with a descriptive User-Agent and retries
on HTTP 429 and 5xx. The server ignores a `rating` query, so `--min-rating`
filters on this machine and drops unrated replays. A later run with a
different `--min-rating` needs a new `--cache` directory, because the cursor
does not go backward.

Do not commit `data/replays/`. Do not redistribute raw replays.

## Position suite

`data/suite/positions.jsonl` was recorded before protocol scrubbing hashed
every account field. The names in those logs are random local loopback bot
names, not ladder accounts. The suite file is left unchanged so the oracle
fingerprints stay valid.

## Legacy records

`load_records` re-scrubs a legacy game record that has no scrubber marker.
That second pass hashes the already hashed `|player|` and `|win|` names
again. The hashes stay consistent inside one record. Do not compare those
hashes with hashes from a newly written record. Re-sampling the suite from
legacy records would change the fingerprints.

## Local games

From this version, each finished local game writes `data/games/<hash>.json`.
The file keeps our request, the public protocol with names hashed, the chosen
action, search scores and visits, and the outcome. Older logs that never
stored the request cannot be backfilled. `data/games/` and `data/learn/` are
gitignored. `geonbubot train league` fits counts from those files, the replay
cache, and optional Foul Play HTML logs.

## Probe

`geonbubot probe-replays` counts recent public replays by rating from search
pages only. It does not download full replays and does not record usernames.
The latest capped count is `docs/data-probe.md`.
