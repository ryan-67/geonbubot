# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- Forme tracking drops a finished battle and keeps only the last 8 battles. `|replace|` maps the revealed Zoroark after Illusion breaks, including when the battle object still shows the disguise.
- Native search now looks up a mega randbats set from public level, a revealed stone, or Dragon Ascent, and can give one unrevealed pad that unused mega set. The engine id stays the battle species so Mega Evolution can still happen. Revealed Hidden Power ids are compared as engine ids, and a level-65 Rayquaza counts as the team's mega.
- Native search treats a Showdown request item of `""` as no item. After Knock Off, White Herb, or another consumed item, the live request is empty, and the mapper had been putting the set item back on.
- An item hint from the previous opposing active no longer follows the next Pokemon. Search also ignores an implied item that the current species cannot hold.
- Opponent stats use the level Showdown revealed. A stone holder is generated at the mega forme's level, which is often lower than the pre-mega set level.
- Native search now sends pokedex weights, keeps the full moveset, sets `force_switch` on pivot and faint requests, keeps fainted Mega Evolutions on the party, and maps Hidden Power engine ids back to Showdown. Unrevealed opponent slots are padded with pre-mega species and at most one mega stone.
- Mega Stone detection now recognizes items such as Venusaurite, Yanmega and Meganium are not treated as Mega formes, Struggle is kept when every known move is spent, and padded teams keep one forme per base species.
- Native search reconstructs Wish, Future Sight, Yawn, Taunt and Encore durations, Disable, Torment, Substitute hits, and accuracy boosts from the replay log and poke-env counters. Rest sleep now uses the engine 3-2-1 clock, and sleep/Toxic counters are sent by default.
- Future Sight clears when it lands and expires after three turns. Wish expires on the following request and ignores a failed Wish. Rest sleep is tracked per species from the Rest status line, and Rest sleep no longer also sends a non-zero `sleep_turns` clock.
- Native search keeps a recharge turn and a Truant loaf turn inside MCTS. A recharge request used to return nothing, and poke-env's `must_recharge` flag stayed set after the recharge.
- Protect replay treats `/choose move protect mega` as Protect, and the opponent-constraint docstring matches the status/setup disable path.

### Changed

- Protect replay keeps the opponent root visit map and records a documented status/setup counterfactual. Live search picks are unchanged.
- The 2026-12-27 search-allocation screen is in `docs/results.md`. Twelve worlds at 400 ms stays the live default.
- The 2026-12-27 state-fidelity match is in `docs/results.md`. The 50-game Foul Play sample was 19-31 against 23-27 for `af85349`. Local gates stayed at 45-5 versus SimpleHeuristics and 50-0 versus max-damage.
- The clock-fix remeasure on `6abece5` is in `docs/results.md`. Foul Play finished 21-29, mean 34.2 turns and 102.5 s/game. Local gates stayed at 47-3 versus SimpleHeuristics and 50-0 versus max-damage.
- The 2026-12-28 belief-determinization screen is in `docs/results.md`. Conditioning worlds on revealed roles and occurrence-weighted items finished 37-63 against Foul Play, versus 39-61 for `8621445`. The live chooser stays at `8621445`. Local gates stayed at 43-7 versus SimpleHeuristics and 50-0 versus max-damage.
- The 2026-12-28 engine-state screens are in `docs/results.md`. Mapper fixes finished 10-20 and 12-18 against Foul Play. Replay-prior hidden teams finished 21-29 over 50 games and stay off.
- The 2026-12-28 item and level screens are in `docs/results.md`. Empty-item, per-species item hints, and revealed opponent levels finished 25-25 over 50 games against Foul Play. The earlier mega-set screens on that branch stayed at or under 48% and were reverted.
- The 2026-12-28 mega-set screens are in `docs/results.md`. Pad-mega fill finished 15-15 against Foul Play. Visit share finished 9-21 and was reverted. The 55% Foul Play gate was not met.
- The combined item, level, and mega-set screen on `300f04f` finished 25-25 over 50 Foul Play games. The 100-game confirmation was not run.
- Native search sends the live Mega or battle forme after poke-env leaves `species` on the pre-forme name. A transformed Ditto copies stats, moves, types, ability, and boosts. Damage inference uses the current slot's completed-turn move, and an empty item stays empty.
- The 2026-12-28 forme screens are in `docs/results.md`. After the logged-forme leak was fixed, `5d04463` finished 15-15 against Foul Play, matching the same-session `a97a3b7` control. Pooled duplicate-world time finished 10-20 and was reverted. `3d7b772` finished 11-19. No screen cleared 55%.
- A transformed Ditto keeps its own held item. The rebased `ba5bd8d` screen finished 11-19 against Foul Play.
- The matched Foul Play A/B is in `docs/results.md`. `56b1230` finished 29-21 and `d8fb8b7` finished 23-27 over 50 games each. The intervals overlap, so that A/B is a screen, not a confirmed gain.
- Battle formes are tracked per Pokemon. A Mega stays for the battle, and Blade, Zen, and other temporary formes clear when that Pokemon switches. The `6be96f0` sanity screen finished 11-19 against Foul Play.
- The 100-game confirmation of `15369d3` is in `docs/results.md`. It finished 37-63 against Foul Play. The 55% gate was not met, and the README win-rate claim is unchanged.

## [0.3.0] - 2026-12-18

### Changed

- Twelve belief worlds are searched on a persistent process pool.
- A policy and value net was fit on 2,400 rated replays (96,517 decisions). A 0.25 blend of that policy lost to pure MCTS, and one self-play iteration was not promoted. The live chooser remains MCTS.
- The 200-game table is in `docs/results.md`. No public ladder games.

## [0.2.0] - 2026-12-17

### Changed

- The live chooser is multi-world poke-engine MCTS. Opponent stats come from the pinned sets (85 EVs and 31 IVs when the set omits them). Unrevealed opponent slots are filled so a short party is not six fainted placeholders.
- Local 200-game results are in `docs/results.md`. No public ladder games.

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
