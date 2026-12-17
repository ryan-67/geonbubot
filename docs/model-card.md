# Model card

## What this is

A small CPU network for `gen6randombattle`. It scores legal actions and
predicts P(win) from public battle features: HP, boosts, hazards, weather,
a hash bucket for each active species, and move features (power, type
matchup, and a hash of the move name).

Hidden size 64. State dimension 46. Action dimension 10. Weights are NumPy
arrays in `src/geonbubot/models/checkpoints/policy.npz` (about 33 KB), with
`policy.json` beside them. They are not pickle. The state vector adds our
speed, the opponent's speed, the top role posterior, and how many roles are
still alive.

## Data

Behavior cloning used public `gen6randombattle` replays with rating at least
1500, fetched at 2 requests/second into gitignored `data/replays/`. Player
names are not stored in the rows. The file on disk is the 2026-12-16 fit on
80,745 decision rows from that cache (5 epochs). An earlier 27,020-row fit
and a 2-game self-play checkpoint were replaced by this file.

| Split | Rows | Top-1 | Top-3 |
| --- | ---: | ---: | ---: |
| Train | 72,671 | 0.205 |  |
| Holdout | 8,074 | 0.2018 | 0.5452 |

Train rows are total minus holdout. Candidates are the species' randbats
movepool (up to 12 moves), so chance is well below 0.20. Top-3 is the
useful number.

## Limits

The net does not see the full team, items, or a reconstructed simulator
state. It is the fallback when MCTS returns nothing. The 2026-12-17
200-game table in `docs/results.md` is the multi-world MCTS player, not
a new fit of this file. The replay cache on that machine had 3 files, so
the net was not retrained. No public ladder games were played for this card.
