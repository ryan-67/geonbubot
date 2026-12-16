# geonbubot — design

Status: draft v1. Format: **[Gen 6] Random Battle** (`gen6randombattle`), singles.
S1 is the scaffold. Later sessions implement the systems described here.

## 1. Goal and non-goals

**Goal.** An open-source Pokémon Showdown bot that is ladder-competitive in
gen6randombattle and learns: value and policy networks trained on human
replays, then improved by self-play. A stranger can install it, run the tests,
and reproduce an evaluation.

**Non-goals.** No team building (random-battle teams are generated). No other
formats in v1. No language model in the move loop. No GPU requirement.

## 2. Prior art

| Project | Approach | Reported results | License | Takeaway |
| --- | --- | --- | --- | --- |
| **Foul Play** | Python client and poke-engine (Rust). Root-parallel MCTS with DUCT, a hand-written evaluation, and opponent-set prediction. Plays singles formats including gen6 random battles. | PokéBench local server: Elo 1693, 165–25 against 13 other agents, about 5 s/move on 4 threads. A different public pool reported Elo about 1500. Numbers are not comparable across pools. | GPL-3.0 (engine: MIT) | The baseline to beat. Run it as a separate process. Do not link or copy GPL code. Its evaluation function is hand-tuned, not learned. |
| **Metamon** | Offline RL with transformers on reconstructed human trajectories. Gens 1–4 and Gen 9 OU, not random battles. | Best public policy reported GXE in the 60–80% range on sample teams in those formats. | Verify before any reuse | Replays can train a strong policy. Trajectories must be reconstructed because a replay is one public view. |
| **PokéChamp** | A language model as policy, value, and opponent model inside minimax. Gen 9 OU. | Strong against other language-model and rule bots in that format. Expensive per move. | Verify | Useful as an evaluation idea, not the core of this bot. |
| **PokéLLMon** | Language-model agent with in-context feedback. | Reported below a strong ladder level, and weak to stalling. | Verify | Confirms a language-model-only policy is not the target. |
| **poke-env** | Python client and Gymnasium env for Showdown. v0.17.0, Python ≥ 3.10. | n/a | MIT | Client and protocol layer. |
| **pkmn/randbats** and data.pkmn.cc | Hourly set data for every random-battle format (100k generated teams per format). | gen6randombattle covers on the order of 480 species or forms, with level, roles, and per-role moves, abilities, items, and EVs. `/stats/` has occurrence weights. | MIT | Prior for the belief model. |

A gen6 random-battle ladder snapshot from 2026-12-15 (top 500): #1 GXE 89.2 /
Elo 1857 (114 games); #10 GXE 88.2 / Elo 1741; #50 GXE 80.5 / Elo 1636; #100
GXE 77.7 / Elo 1584; #200 GXE 75.9 / Elo 1549. The ladder is small, so ratings
around 1550 already sit near the top 200.

## 3. Key insight

Metamon has to reconstruct hidden information because a replay shows one
public view. For random battles, teams are generated from a seed, and Showdown
exposes the replay input log (`https://replay.pokemonshowdown.com/<id>.inputlog`):
the seeds plus every choice. Re-simulating an input log on the Showdown
simulator yields the exact full-information state sequence for both players.
That gives:

1. Perfect-information labels (true opponent sets, items, and abilities at
   every turn) for belief calibration and for a privileged value net, which is
   then distilled into the net that only sees public information.
2. A way to grow data: the same harness runs self-play locally.

Risk: input logs carry a Showdown commit, and simulator drift can desync old
replays. S5 measures the re-simulation success rate on recent replays and
gates the plan. The fallback is public-information trajectories from the
replay log.

## 4. Architecture

```mermaid
flowchart LR
  subgraph showdown [Showdown]
    server["Local server or ladder"]
  end
  subgraph agent [geonbubot agent]
    client["poke-env client and battle tracker"]
    belief["Set inference"]
    search["DUCT / MCTS on sampled worlds"]
    nets["Policy prior and value, ONNX"]
    client --> belief --> search
    nets --> search
  end
  subgraph training [CPU training]
    learn["Behavior cloning, then value, then self-play"]
  end
  store[("Parquet and a manifest")]
  replays["replay.pokemonshowdown.com"]
  server <--> client
  search -->|trajectories| store
  store --> learn
  learn -->|weights| nets
  replays -->|re-sim and features| store
```

The re-simulation tool is Node, offline only, and is never required at
inference time. The forward model inside search is poke-engine (MIT). This
project does not contain Rust of its own.

### 4.1 Belief model

- Prior: the data.pkmn.cc gen6 role distribution and `/stats` weights, pinned
  as a dated snapshot.
- State: for each opposing Pokémon, a posterior over role, ability, item, and
  move subset.
- Evidence: moves used, revealed abilities and items, damage taken versus a
  damage calc (roll consistency filters items, EVs, and roles), observed speed
  order, and the Mega Evolution flag.
- The set space per species is small, so the posterior is enumerated. No
  sampling error, and it is fast.
- Outputs: worlds for search, and belief features for the nets.
- Evaluation: log loss and top-1 accuracy of the hidden set at turns 1, 5, and
  10 against re-simulated ground truth.

### 4.2 Search

- Simultaneous moves, so DUCT (decoupled UCT), or a sampled payoff matrix and
  a Nash equilibrium at the root.
- Imperfect information via determinization: sample K worlds from the belief,
  search each, aggregate visit counts.
- Forward model: poke-engine's Python bindings (MIT, Rust built from source,
  generations 4–9). Mismatches against the real simulator are a fidelity
  metric on re-simulated replays.
- Net guidance: policy priors at nodes and a value at leaves, instead of a
  hand-tuned evaluation or rollouts. Time budget about 2–5 seconds per move,
  anytime.
- Staged so the bot is useful before full MCTS. S7 is a 1-ply payoff-matrix
  agent (belief plus learned value). S8 deepens the search.

### 4.3 Learning

1. **Behavior cloning** on decisions from games at or above a rating threshold
   (for example 1500), using public-information features. Metric: top-1 and
   top-3 agreement, per turn.
2. **Value net.** Regress P(win). A teacher sees the true hidden sets. A
   student sees public information plus belief features. Metric: Brier score
   and log loss by turn, plus a calibration plot.
3. **Self-play / expert iteration** on a local Showdown or in-process
   poke-engine. Search produces improved policy targets. Evaluate in an Elo
   league against frozen checkpoints and baselines. Jobs are bounded and
   resumable.
4. **Net.** Entity-token encoder: 12 Pokémon tokens plus a field token,
   embeddings for species, moves, items, and abilities, a small transformer,
   about 1–5 million parameters. Small enough to train on CPU and to run in
   well under 10 ms via ONNX Runtime.

### 4.4 Evaluation

- Arena: N games between two agents on a local Showdown server, alternating
  sides, fixed seeds, resume. JSONL output and a Bradley-Terry / Elo table
  with 95% intervals (Wilson intervals for win rates).
- Baselines shipped over time: random-legal, max-damage, a heuristic
  (type, damage, and switch rules), and a Foul Play adapter. Foul Play is a
  separate image at a pinned commit. GPL code stays isolated.
- Ablations: belief on or off, search on or off, heuristic evaluation versus
  learned value, behavior cloning versus behavior cloning plus self-play.
- Ladder tracker: a script logs ladder games to a local sqlite database. The
  README table reports GXE and Elo over time. S1 does not log in.

## 5. Ladder-competitive criteria

Local gates (`gen6randombattle`, at least 300 games each, 95% CI):

- versus random ≥ 99%
- versus max-damage ≥ 95%
- versus heuristic ≥ 85%
- versus Foul Play (pinned, 5 s/move, 4 threads): lower CI bound ≥ 45% is
  parity; a point estimate ≥ 55% is the stretch goal

Ladder gates (one dedicated account, at least 200 rated games):

- **Competitive:** GXE ≥ 75% and Elo ≥ 1550 (about the top 200 on the
  2026-12-15 ladder)
- **Strong:** GXE ≥ 80% and Elo ≥ 1640 (about the top 50)
- **Reliability:** 0 forfeits from timeouts, crashes, or invalid choices in
  the last 100 games

S1 does not claim any of these.

## 6. Tech stack

- Python 3.11+, uv, ruff, mypy, pytest, hypothesis
- poke-env (MIT)
- poke-engine (MIT; needs Rust to build wheels from an sdist, documented when
  it is added; a prebuilt image can remove that for users)
- PyTorch (CPU) and ONNX Runtime, when the nets exist
- pandas, pyarrow, and duckdb for datasets, when ingest exists
- Typer for the CLI
- A small Node tool (`@pkmn/sim`, MIT) used only offline for replay
  re-simulation, isolated in `tools/resim`, never needed at inference
- Docker for a local Showdown server pinned by commit, and Compose for the arena
- GitHub Actions: lint, types, tests, gitleaks, and a smoke battle against the
  local server. Nightly eval and tagged releases come with the arena and the
  model card.
- License: MIT. Dependencies that are linked must be compatible with MIT.
  Foul Play is run as an external process or not at all.

## 7. Compute

v1 targets CPU only. Nets are 1–5 million parameters. Behavior-cloning and
value training are minutes to hours. Search is 2–5 seconds per move across at
most 8 threads. Self-play throughput is measured in S8 rather than promised.
A GPU is optional for a larger-net experiment and is not required to
reproduce results.

Replay downloads are throttled (at most 1–2 requests per second), cached, and
resumable. The ladder is small, so rated human games may be tens of thousands
at most. Self-play supplies volume. The S2 probe measures the actual counts.

## 8. Showdown policy

The rules page has no bot ban. The relevant rule is no cheating and no gaming
the system: no win-trading, no throwing games, no exploiting bugs, and no
multi-accounting to farm rating. A Showdown change
([smogon/pokemon-showdown#12398](https://github.com/smogon/pokemon-showdown/pull/12398))
describes bots as welcome on the ladder and adds an opt-out for players who
do not want to face registered bots.

When ladder play exists it uses one dedicated account that is obviously a bot
(name, avatar, and status). One concurrent battle. Human-like pacing, no
queue spamming, respect for the battle timer, no chat spam, reconnect with
backoff, and a stop on any moderator warning. Ladder only. No challenging
people who did not ask to play.

Replays: the public replay API, polite rate limits, a descriptive User-Agent,
and public replays only. Raw replays are not redistributed. Released artifacts
are scripts plus derived features with usernames hashed.

S1 never connects to the public ladder.

## 9. Security and privacy

- Credentials only via the environment (`SHOWDOWN_USERNAME`,
  `SHOWDOWN_PASSWORD`, `SHOWDOWN_WEBSOCKET_URI`), loaded from a gitignored
  `.env`. `.env.example` has empty placeholders. CI fails on committed secrets
  (gitleaks).
- Logs must redact passwords and tokens and must never print a login
  assertion. Battle logs store opponent names hashed unless that is explicitly
  turned off.
- No personal data in the tree.
- Dependencies pinned in `uv.lock`. Dependabot. This document's sibling
  `SECURITY.md`. Untrusted weights are safetensors or ONNX, never pickle.
- Network surface, once the later sessions exist: a websocket to Showdown and
  HTTPS to data.pkmn.cc and the replay API. The smoke test uses loopback only.

## 10. Repository layout

```
geonbubot/
  README.md  LICENSE  SECURITY.md  CONTRIBUTING.md  CHANGELOG.md
  .env.example  .gitignore  pyproject.toml  uv.lock  Makefile
  Dockerfile  compose.yaml
  .github/workflows/{ci.yml,secrets.yml,nightly-eval.yml,release.yml}
  src/geonbubot/
    agent/        # player loop, time management, action selection
    belief/       # set priors, posterior update, damage-consistency filters
    search/       # DUCT/MCTS, poke-engine bridge, world sampling
    models/       # encoder, policy and value nets, ONNX export and runtime
    data/         # randbats set ingest, replay fetcher, dataset schema
    train/        # behavior cloning, value, self-play, league
    eval/         # arena, baselines, external opponent adapter, Elo, reports
    ladder/       # rated-session driver (not used in S1)
    cli.py        # geonbubot play|ladder|arena|train|eval|fetch-replays|smoke
  tools/resim/    # Node: input log to full-info trajectories (offline, S5)
  tests/          # unit tests, property tests, and the smoke battle
  docs/           # this design, plus results/
  configs/        # yaml for train, search, and arena
  data/README.md  # how data is fetched; nothing large is committed
```

## 11. Milestones

| # | Goal | Exit criteria |
| --- | --- | --- |
| S1 | Scaffold: uv, ruff, mypy, pytest, CI, MIT, `.env.example`, security notes, README. Local Showdown. A poke-env random-legal bot plays a game. | Green CI. Smoke battle passes. |
| S2 | gen6 set snapshot and stats (pinned, typed, tested). Replay fetcher (search pagination, cache, rate limit). Probe replay counts by rating. | Counts table in `docs/`. Unit tests. |
| S3 | Belief model v0 (enumerative posterior) and a damage-consistency filter. Hand-made cases. | Posterior sums to 1. Property tests. |
| S4 | Arena, random / max-damage / heuristic baselines, Elo and CI report. Foul Play as an external image. | Baseline table committed. |
| S5 | Node re-sim tool: input log to full-info trajectories. Success rate on recent replays. Dataset v1 (parquet and a manifest). Go/no-go on the privileged-information plan. | Re-sim at least 90% on the last 30 days of replays, otherwise the public-info fallback. |
| S6 | Belief calibration against ground truth, feature encoder, behavior-cloned policy on CPU. | Calibration plot. Behavior-cloning top-1. |
| S7 | Value net (teacher and student) and a 1-ply payoff-matrix agent using the belief and the value. | Beats the heuristic at least 85% in the arena. |
| S8 | poke-engine bridge and DUCT over belief worlds. Throughput benchmark. Go/no-go on the forward model. | At least 95% versus max-damage. Nodes per second recorded. |
| S9 | Net-guided search (policy priors, value leaves) and time management. | Parity trend versus the heuristic plus search. |
| S10 | Self-play loop, checkpoints, league Elo. | First checkpoint that improves on behavior cloning. |
| S11 | Training iteration, ablation table, search-budget tuning. | Ablation table in the README. |
| S12 | Ladder harness: reconnect, timeouts, Mega Evolution, tracker. 20-game soft launch. | 0 protocol errors in 20 games. |
| S13 | Ladder run to 200 games. Fix the failure modes in the logs. | Section 5 gates evaluated. |
| S14 | Docs, model card, demo, Docker image, release with weights. | Release tag and a results page. |

Sessions can split. If a go/no-go fails, take the documented fallback instead
of extending the session.

## 12. Risks

| Risk | Mitigation |
| --- | --- |
| Re-sim desync (input log commit mismatch) | S5 gate. Fall back to public-info trajectories from the replay log. Pin `@pkmn/sim` to the replay-era commit when that is feasible. |
| poke-engine gen6 fidelity gaps (Mega Evolution, rare abilities and moves) | Fidelity metric on re-simulated replays. Whitelist or blacklist. Fall back to damage-calc heuristics for unsupported mechanics. Send fixes upstream. |
| Search throughput too low for MCTS | The S7 1-ply agent already ships a value. The decision point is S8. |
| Not enough human data | Self-play supplies volume. Behavior cloning only warm-starts. |
| Beating Foul Play is hard | Parity is the success bar. Ablations are still the scientific result. |
| Compute | CPU only, bounded jobs, resumable checkpoints. |
| Ladder etiquette | Section 8. One clearly labeled account. Stop on moderator contact. |
| License boundary | Python code in this repo is MIT. poke-engine (Rust) and the re-sim tool (Node) are dependencies or tools. Foul Play (GPL-3.0) is never vendored. |

## 13. S1 decisions

- Environment names are `SHOWDOWN_USERNAME`, `SHOWDOWN_PASSWORD`, and
  `SHOWDOWN_WEBSOCKET_URI`. The smoke battle ignores the password.
- The smoke test asserts that one local game finishes. It does not assert a
  winner.
- Showdown is pinned to the commit in `config/showdown.ref`
  (`f81cfd08cd6a764e56d90f7a1f137d2a29580c7d`, 2026-12-15).
- Package version is 0.0.1 until the S14 release.
