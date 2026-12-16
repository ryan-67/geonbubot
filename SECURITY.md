# Security policy

## Reporting a vulnerability

Open a private security advisory on this repository. Please include a
description, the version or commit, and a way to reproduce the issue. Do not
file a public issue for an unfixed credential leak, injection bug, or
supply-chain problem.

## Credentials

Showdown credentials are environment variables only:

- `SHOWDOWN_USERNAME`
- `SHOWDOWN_PASSWORD`
- `SHOWDOWN_WEBSOCKET_URI`

Copy `.env.example` to `.env`. `.env` is gitignored. The example file has
empty values. CI runs gitleaks over the git history and fails if a secret is
committed.

Do not put passwords, login assertions, or replay-account cookies in code,
tests, logs, or issues. The smoke battle does not read `SHOWDOWN_PASSWORD`
and refuses a websocket that is not on localhost.

## What this tree will not do

- Log in to the public Pokémon Showdown ladder. That harness is a later
  session, on a dedicated bot account, and it is not part of CI.
- Load weights with `pickle`. Checkpoints will be safetensors or ONNX.
- Vendor GPL-licensed code. An external opponent, if added, runs in its own
  process.

## Dependencies

Python dependencies are pinned in `uv.lock`. The local Showdown server is
pinned to the commit in `config/showdown.ref`. Dependabot opens update pulls
for Python packages and GitHub Actions.
