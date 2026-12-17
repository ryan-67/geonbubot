# Local evaluation

Date: 2026-12-16. This table is a 0 ms search run of 20 games. The
checkpoint file has since been replaced by the behavior-cloning fit described
in `docs/model-card.md` (80,745 rows, holdout top-1 0.2018, holdout top-3
0.5452). These rows are not a measurement of that file, and they are not a
measurement of the 3 second poke-engine search.

Each matchup is 20 games of `gen6randombattle` on a local Pokémon Showdown
server. The agent and the opponent each send half of the challenges. Search
budget was 0 ms: one-ply type-chart scores plus the policy-value net, with
max-damage as the fallback.

Ties would count as not-wins. There were none. The interval is a 95% Wilson
interval. Elo is the logistic map of the win rate against a 1000-rated
opponent. These are not ladder ratings.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 20 | 19 | 1 | 0 | 0.950 | 0.764-0.991 | 1512 |
| max-damage | 20 | 19 | 1 | 0 | 0.950 | 0.764-0.991 | 1512 |
| simple-heuristics | 20 | 8 | 12 | 0 | 0.400 | 0.219-0.613 | 930 |

In this sample the agent beat random-legal and max-damage. It lost to
poke-env's SimpleHeuristics player. Twenty games is a small sample, and the
intervals are wide.

Foul Play was not run. It is GPL-3.0 and is not vendored.

## 3 second search, 200 games

Date: 2026-12-16. Player code loaded at process start was `1525dc9`
(expectiminimax on the two active Pokémon, opponent-move frequencies as
weights, behavior-cloning net at the leaves). The damage-roll filter and
the battle book were not called during these games. Each matchup is 10
batches of 20. There were no ties. Elo is the same logistic map as above,
against a 1000-rated opponent. It is not a ladder rating.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 200 | 154 | 46 | 0 | 0.770 | 0.707-0.823 | 1210 |
| max-damage | 200 | 140 | 60 | 0 | 0.700 | 0.633-0.759 | 1147 |
| simple-heuristics | 200 | 54 | 146 | 0 | 0.270 | 0.213-0.335 | 827 |

The local gates (at least 95% versus max-damage and 85% versus
SimpleHeuristics) were not met. The 0 ms sample above had looked stronger
against random and max-damage; that sample was 20 games and a different
checkpoint.

## Switches in the search, 200 games

Date: 2026-12-17. Player code loaded at process start was `430bd4e`.
The bench, hazards, boosts, and status are in the engine state, and a
switch is scored against staying in. Same budget, same three opponents,
same Wilson and Elo definitions. There were no ties.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 200 | 171 | 29 | 0 | 0.855 | 0.800-0.897 | 1308 |
| max-damage | 200 | 151 | 49 | 0 | 0.755 | 0.691-0.809 | 1196 |
| simple-heuristics | 200 | 85 | 115 | 0 | 0.425 | 0.359-0.494 | 947 |

Versus the table above, the SimpleHeuristics intervals do not overlap
(0.213-0.335, then 0.359-0.494). The random and max-damage intervals do
overlap. The 95% and 85% local gates are still not met. A 40-game probe
before this run was 18-22 against SimpleHeuristics and is not the result.

## Likely opponent item in the damage calc, 200 games

Date: 2026-12-17. Player code loaded at process start was `6ec77e8`.
Same search as the section above, plus the opponent's revealed item or
the heaviest item on the top remaining role. There were no ties.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 200 | 167 | 33 | 0 | 0.835 | 0.777-0.880 | 1282 |
| max-damage | 200 | 162 | 38 | 0 | 0.810 | 0.750-0.858 | 1252 |
| simple-heuristics | 200 | 92 | 108 | 0 | 0.460 | 0.392-0.529 | 972 |

These intervals overlap the switch-aware run on every opponent. This
table does not show a separated gain from the item. The local gates are
still not met.

## Damage rolls, the battle book, and opponent switches, 100 games

Date: 2026-12-17. Player code loaded at process start was `0e7d938`.
Same 3 second budget. 100 games each, because a 200-game pass did not
fit the session. There were no ties. Elo is the same logistic map.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 100 | 86 | 14 | 0 | 0.860 | 0.779-0.915 | 1315 |
| max-damage | 100 | 83 | 17 | 0 | 0.830 | 0.745-0.891 | 1275 |
| simple-heuristics | 100 | 36 | 64 | 0 | 0.360 | 0.273-0.458 | 900 |

Yesterday's 200-game item-aware intervals were 0.777-0.880, 0.750-0.858,
and 0.392-0.529. Each of those overlaps the interval above. The
SimpleHeuristics point estimate is 0.360 against yesterday's 0.460.
The local gates are still not met.

## Exact-damage chooser, 200 games

Date: 2026-12-17. Player `f3afb8f`. The move was chosen from engine
damage rolls, hazard checks, and a type matchup, not from the Python
tree. No ties. Elo is the logistic map against a 1000-rated opponent.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 200 | 169 | 31 | 0 | 0.845 | 0.788-0.889 | 1295 |
| max-damage | 200 | 162 | 38 | 0 | 0.810 | 0.750-0.858 | 1252 |
| simple-heuristics | 200 | 72 | 128 | 0 | 0.360 | 0.297-0.429 | 900 |

The SimpleHeuristics interval does not overlap the 0.392-0.529 interval
from the item-aware search above. This chooser is worse on that
matchup. The local gates are not met. Native MCTS was also probed for
20 games and went 4-16 (0.200, 0.081-0.416); it is not the live chooser.
