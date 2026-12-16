# Local evaluation

Date: 2026-12-16. Checkpoint: `src/geonbubot/models/checkpoints/policy.npz`,
self-play iteration 2, started from the behavior-cloned net.

Each matchup is 20 games of `gen6randombattle` on a local Pokémon Showdown
server. The agent and the opponent each send half of the challenges. Search
budget was 0 ms: one-ply type-chart scores plus the policy-value net, with
max-damage as the fallback. This run did not use the multi-second poke-engine
search.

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
