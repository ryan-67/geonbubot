# Model card

## What this is

A small CPU network for `gen6randombattle`. It scores legal actions and
predicts P(win) from public battle features: HP, boosts, hazards, weather,
a hash bucket for each active species, and move features (power, type
matchup, and a hash of the move name).

Hidden size 64. State dimension 42. Action dimension 10. Weights are NumPy
arrays in `src/geonbubot/models/checkpoints/policy.npz` (about 33 KB), with
`policy.json` beside them. They are not pickle.

## Data

Behavior cloning used public `gen6randombattle` replays with rating at least
1500, fetched at 2 requests/second into gitignored `data/replays/`. Player
names are not stored in the rows. The fit on 2026-12-16 used 27,020 decision
rows.

| Split | Accuracy |
| --- | ---: |
| Train | 0.230 |
| Holdout | 0.228 |

Candidates are the species' randbats movepool (up to 12 moves), so chance is
well below 0.23. The holdout was 10% of those rows.

## Self-play

Three iterations on a local Showdown server, 2 games each against max-damage,
then 2 comparison games against the previous net. Search budget 0 ms.

| Iteration | Games | Wins vs max-damage | Rows | Train acc | Kept |
| --- | ---: | ---: | ---: | ---: | --- |
| 1 | 2 | 2 | 53 | 0.771 | yes |
| 2 | 2 | 2 | 48 | 0.568 | yes |
| 3 | 2 | 2 | 53 | 0.771 | no |

The shipped file is iteration 2. Two games is not a stable comparison.

## Limits

The net does not see the full team, items, or a reconstructed simulator
state. The 20-game local eval lost to SimpleHeuristics. No public ladder
games were played for this card.
