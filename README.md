# geonbubot

A learning Pokémon Showdown bot for **[Gen 6] Random Battle**.

It plays `gen6randombattle`: hidden opponent sets drawn from the random-battle
distribution, simultaneous moves, and a few seconds to choose. The bot is
built to get stronger from data. A belief model tracks which sets are still
possible, search plays out sampled worlds, and small policy and value networks
are trained on public replays and then on self-play.

Status: **v0.3.0**. The live chooser is twelve-world poke-engine MCTS.
A replay-trained policy was measured and not promoted. Local eval is in
[docs/results.md](docs/results.md). This repository has not played the public
ladder.

[![CI](https://github.com/ryan-67/geonbubot/actions/workflows/ci.yml/badge.svg)](https://github.com/ryan-67/geonbubot/actions/workflows/ci.yml)
[![Secrets](https://github.com/ryan-67/geonbubot/actions/workflows/secrets.yml/badge.svg)](https://github.com/ryan-67/geonbubot/actions/workflows/secrets.yml)

## Results

The current champion keeps learning off and searches twelve belief worlds
at 400 ms each. Local gates on 2026-12-21 are in
[docs/results.md](docs/results.md). The Foul Play row is the 200-game
champion collection in [docs/analysis/learning.md](docs/analysis/learning.md):
68 wins, confirmed against the saved `foul-play` records. The interval is
the repo Wilson interval. Elo is the logistic map against a 1000-rated
opponent. It is not a ladder rating.

| Opponent | Games | Wins | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | --- | ---: |
| max-damage | 200 | 198 | 0.990 | 0.964-0.997 | 1798 |
| simple-heuristics | 200 | 177 | 0.885 | 0.833-0.922 | 1354 |
| Foul Play | 200 | 68 | 0.340 | 0.278-0.408 | 885 |

The earlier twelve-world table on 2026-12-18 also played random-legal:
197 of 200 (0.985, 0.957-0.995). That opponent was not replayed in the
2026-12-21 gates. No public ladder games have been played. The model
card is [docs/model-card.md](docs/model-card.md).

### One logged turn

From champion record `004ac794e2a90df8`, a Foul Play loss, turn 5.
Scolipede is active against Entei. Entei has not revealed a move, so the
pinned prior still has two roles. The saved feature vector records
`belief_top` 0.503 and two roles alive. The search scores and visits
below are the values stored on that decision. The bot switched to
Salamence.

| Entei role | Posterior |
| --- | ---: |
| Wallbreaker | 0.503 |
| Fast Attacker | 0.497 |

| Action | Search score | Visits |
| --- | ---: | ---: |
| switch Salamence | 0.381 | 462916 |
| Earthquake | 0.373 | 278897 |
| switch Victini | 0.333 | 58994 |
| switch Swampert-Mega | 0.323 | 46025 |
| switch Conkeldurr | 0.313 | 32764 |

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

`poke-engine` (MIT) can re-rank moves when `scripts/build-engine.sh` has built
the gen6 extension. Without it, search still returns a one-ply action. Foul
Play is GPL-3.0 and is only ever an external process. Its code is not
vendored and is not a dependency. Fidelity notes are in
[docs/engine-fidelity.md](docs/engine-fidelity.md).

## Roadmap

- [x] **S1** — Project scaffold, local Showdown, random-legal and max-damage baselines, one smoke game
- [x] **S2** — Pinned gen6 set snapshot, a rate-limited replay fetcher, and a rating-count probe
- [x] **S3** — Role posterior from revealed moves, ability, item, and an implied item
- [x] **S4** — Local arena, Wilson intervals, results table
- [ ] **S5** — Input-log re-simulation
- [x] **S6** — Behavior-cloned policy on public replay decisions
- [x] **S7** — Value head and a 1-ply agent that uses the belief
- [ ] **S8** — Full poke-engine state and deep DUCT (optional gen6 build and a short bonus search exist)
- [ ] **S9** — Multi-second net-guided search as the default
- [x] **S10** — A short self-play loop that can keep a better checkpoint
- [ ] **S11** — Ablations
- [x] **S12** — Ladder command, one battle at a time, local by default
- [ ] **S13** — Public ladder games
- [x] **S14** — Model card, committed weights, v0.3.0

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

Train on the local cache, then evaluate on the local server:

```bash
uv run geonbubot train bc --epochs 4
uv run geonbubot train selfplay --iterations 3 --games 2
uv run geonbubot eval --games 20 --search-ms 0
uv run geonbubot play --games 1
```

`geonbubot ladder --games N` plays one battle at a time. Against loopback it
uses a local opponent and writes `data/ladder/results.csv` with hashed
usernames. A public websocket is refused unless `GEONBUBOT_ALLOW_LADDER=1`.

Gen6 poke-engine, optional:

```bash
bash scripts/build-engine.sh
```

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
