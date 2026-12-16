# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Pinned gen6randombattle sets and stats, with `geonbubot fetch-sets`.
- A throttled, resumable public replay fetcher, `geonbubot fetch-replays`.
- A rating-bucket probe. The latest counts are in `docs/data-probe.md`.
- Python package layout for belief, search, models, data, training, eval, and ladder.
- Random-legal and max-damage baselines, and a one-game local smoke battle.
- A pinned local Pokémon Showdown server via `make showdown` or Docker Compose.
- CI for lint, typecheck, unit tests, the smoke battle, and gitleaks.
