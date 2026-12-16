# Contributing

Thanks for looking. The project is early: S1 is a scaffold plus two baselines
that can finish one local random battle. S2 pins the gen6 set distribution
and can fetch public replays into a local cache.

## Setup

```bash
uv sync --all-groups
cp .env.example .env
make showdown
make lint
make typecheck
make test
make smoke
```

Python 3.11 or newer. Node.js 22 is required only to run the local Showdown
server. Docker Compose is an alternative to `make showdown`.

## Tests

`make test` runs the unit tests and skips anything marked `integration`.
`make smoke` starts the local server if needed and plays one
`gen6randombattle` between the random-legal player and the max-damage player.
That test checks that the game finishes. It does not check which baseline
wins.

Do not point tests at the public ladder.

## Changes

- Use [conventional commits](https://www.conventionalcommits.org/) (`feat:`,
  `fix:`, `docs:`, `test:`, `ci:`, `chore:`).
- Run `make lint` and `make typecheck` before pushing. Optional:
  `uvx pre-commit install` runs the same ruff checks and gitleaks on each commit.
- Keep new dependencies on licenses compatible with MIT. Do not vendor GPL
  code. Foul Play, if it is ever used as an opponent, stays an external
  process pinned by commit.
- Do not commit `.env`, weights, raw replays, or a Showdown checkout. The
  pinned set snapshot under `data/sets/gen6randombattle/` is the exception.
  Fetch details are in `data/README.md`.

## Scope of a session

The session plan is in [docs/design.md](docs/design.md). A change that belongs
to a later session (belief math, search, training, ladder login) should wait
for that session rather than landing half-finished gameplay.
