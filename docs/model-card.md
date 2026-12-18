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

## Replay fit, 2026-12-17

`policy-replay.npz` is a new fit. The cache held 2,400 public
`gen6randombattle` replays, every one rated at least 1500 (the fetch
added 400 to a cache that already had 2,000; search skipped 2,776 rows
below 1500). Both players' moves become rows. The state vector includes
HP, boosts, status, hazards, weather, and the role posterior. Five
epochs, seed 1.

| Split | Rows | Top-1 | Top-3 | Brier | AUC |
| --- | ---: | ---: | ---: | ---: | ---: |
| Train | 86,866 | 0.2356 |  |  |  |
| Holdout | 9,651 | 0.2319 | 0.5722 | 0.2207 | 0.6916 |

Train rows are total 96,517 minus the holdout. Brier and AUC are the
value head's P(win) on the holdout. A constant 0.5 predictor has Brier
0.25. The live policy weight is 0. A 0.25 blend lost 39 of 40 games to
pure MCTS, and 0 of 24 after switch scores were dropped from the prior.
One self-play iteration on 140 MCTS-labeled rows was not kept. MCTS chooses.

## Limits

The net does not see the full team, items, or a reconstructed simulator
state. Candidate moves are the species' randbats movepool, not the exact
four moves from the replay. No public ladder games were played for this card.
