# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.1.0] - 2026-12-16

### Added

- Role posterior over the pinned gen6 sets, and a world sampler.
- One-ply search with a max-damage fallback, plus an optional gen6 poke-engine bonus.
- Behavior cloning and a three-iteration self-play loop. Weights are in `src/geonbubot/models/checkpoints/`.
- Local `eval`, `play`, and `ladder` commands. The 20-game table is in `docs/results.md`.
- Pinned gen6randombattle sets and stats, with `geonbubot fetch-sets`.
- A throttled, resumable public replay fetcher, `geonbubot fetch-replays`.
- A rating-bucket probe. The latest counts are in `docs/data-probe.md`.
- Python package layout for belief, search, models, data, training, eval, and ladder.
- Random-legal and max-damage baselines, and a one-game local smoke battle.
- A pinned local Pokémon Showdown server via `make showdown` or Docker Compose.
- CI for lint, typecheck, unit tests, the smoke battle, and gitleaks.
