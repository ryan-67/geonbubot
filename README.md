# geonbubot

A learning Pokémon Showdown bot for **[Gen 6] Random Battle**.

It plays `gen6randombattle`: hidden opponent sets drawn from the random-battle
distribution, simultaneous moves, and a few seconds to choose. The bot is
built to get stronger from data. A belief model tracks which sets are still
possible, search plays out sampled worlds, and small policy and value networks
are trained on public replays and then on self-play.

Status: **S2 data ingest**. The gen6 set distribution is pinned, and public
replays can be fetched into a local cache. Two baselines can finish a local
game. Belief, search, and training are not implemented. Nothing here logs in
to the public ladder.

[![CI](https://github.com/ryan-67/geonbubot/actions/workflows/ci.yml/badge.svg)](https://github.com/ryan-67/geonbubot/actions/workflows/ci.yml)
[![Secrets](https://github.com/ryan-67/geonbubot/actions/workflows/secrets.yml/badge.svg)](https://github.com/ryan-67/geonbubot/actions/workflows/secrets.yml)

## Why this is hard

Random battles are an imperfect-information game with a huge team space.

- The opponent's six Pokémon, abilities, items, and moves are sampled from the
  format's set distribution. Almost none of that is visible on turn 1.
- Evidence arrives slowly: a move is revealed when it is used, an item when it
  activates, speed when turn order disagrees with a naive calc, damage rolls
  when they are inconsistent with an assumed spread.
- Both players choose at the same time, so a complete plan is a distribution
  over actions, not a single minimax line.
- A ladder game still has to answer in a few seconds, on CPU.

The thing random battles give us, which constructed formats do not, is that a
public replay's input log contains the team seed. Re-simulating that log
recovers both players' true sets. That is the training signal for the belief
model and for a privileged value network. The deployable net only sees public
information. Details are in [docs/design.md](docs/design.md).

## Architecture

```mermaid
flowchart LR
  subgraph showdown [Showdown]
    server["Local server or ladder"]
  end

  subgraph agent [geonbubot]
    client["poke-env client"]
    belief["Belief over randbats sets"]
    search["DUCT search on sampled worlds"]
    nets["Policy prior and value, ONNX"]
    client --> belief --> search
    nets --> search
  end

  subgraph training [CPU training]
    learn["Behavior cloning, value distillation, self-play"]
  end

  store[("Parquet dataset")]
  replays["Public replay API"]

  server <--> client
  search -->|trajectories| store
  store --> learn
  learn -->|weights| nets
  replays -->|offline re-simulation| store
```

`poke-engine` (MIT) is the intended forward model inside search. It is not
linked in this session. Foul Play is GPL-3.0 and is only ever an external
opponent process. Its code is not vendored and is not a dependency.

## Roadmap

- [x] **S1** — Project scaffold, local Showdown, random-legal and max-damage baselines, one smoke game
- [x] **S2** — Pinned gen6 set snapshot, a rate-limited replay fetcher, and a rating-count probe
- [ ] **S3** — Enumerative belief model and damage-consistency filter
- [ ] **S4** — Arena, heuristic baseline, Elo with confidence intervals
- [ ] **S5** — Input-log re-simulation and a go/no-go on privileged-information training
- [ ] **S6** — Belief calibration and a behavior-cloned policy
- [ ] **S7** — Value net and a 1-ply agent that uses the belief
- [ ] **S8** — poke-engine bridge and DUCT search
- [ ] **S9** — Net-guided search and a move clock
- [ ] **S10** — Self-play and a checkpoint league
- [ ] **S11** — Ablations and search-budget tuning
- [ ] **S12** — Ladder harness: reconnect, timers, one battle at a time
- [ ] **S13** — Rated games and a comparison against the local gates
- [ ] **S14** — Model card, packaged weights, and a tagged release

## Quickstart

Requires Python 3.11+, [uv](https://docs.astral.sh/uv/), and Node.js 22 (the
Showdown server). Docker is optional.

```bash
uv sync --all-groups
cp .env.example .env   # leave the password empty; S1 does not log in

make showdown          # or: docker compose up --build showdown
make test              # unit tests, no server
make smoke             # one gen6randombattle, random-legal vs max-damage
uv run geonbubot smoke
```

`make showdown` clones [Pokémon Showdown](https://github.com/smogon/pokemon-showdown)
at the commit in `config/showdown.ref` into `.showdown/` (gitignored) and
starts it on port 8000 with guest login enabled. The smoke battle uses
throwaway local usernames and an empty password. It refuses any websocket that
is not loopback.

Lint, types, and tests:

```bash
make lint
make typecheck
make test
```

## Data

The gen6 random-battle sets and occurrence stats are pinned in
`data/sets/gen6randombattle/` (the JSON, its sha256, and the UTC fetch date).
Public replays download into `data/replays/`, which is gitignored, and are not
redistributed. The derived index hashes usernames. Search does not honor a
rating filter, so `--min-rating` is applied locally and skips unrated games.

```bash
uv run geonbubot fetch-sets
uv run geonbubot fetch-replays --limit 20 --min-rating 1500
uv run geonbubot probe-replays --max-requests 50
```

Counts from one capped search are in [docs/data-probe.md](docs/data-probe.md).

## Results

No rated games and no arena table yet. The smoke battle only checks that one
local game finishes.

| Match | Games | Win rate | 95% CI | Notes |
| --- | ---: | ---: | --- | --- |
| vs random-legal | — | — | — | smoke only, S1 |
| vs max-damage | — | — | — | smoke only, S1 |
| vs heuristic | — | — | — | S4 |
| vs external Foul Play | — | — | — | S4, separate process |
| Ladder GXE / Elo | — | — | — | S13 |

Local gates, once the arena exists: at least 300 games, win rate at least 99%
versus random, 95% versus max-damage, and 85% versus the heuristic. Parity
with a pinned external Foul Play build is a lower confidence bound of 45%.
Competitive ladder play, later, means GXE at least 75% and Elo at least 1550
over at least 200 rated games. Those gates are not claimed here.

## Layout

```
src/geonbubot/    agent, belief, search, models, data, train, eval, ladder
tests/            unit tests, plus one integration smoke battle
data/sets/        pinned gen6randombattle snapshot
data/replays/     local replay cache (gitignored, not redistributed)
scripts/          local Showdown
docker/           Showdown image
docs/design.md    architecture and session plan
```

## License

MIT. See [LICENSE](LICENSE). Third-party code is linked only when its license
is compatible with MIT. GPL components, if used at all, stay in a separate
process.

[Security](SECURITY.md) · [Contributing](CONTRIBUTING.md) · [Design](docs/design.md)
