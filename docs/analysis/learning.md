# Learning from Foul Play games

Date: 2026-12-20. Local gen6randombattle. Foul Play stayed an external
process at 800 ms, parallelism 2, one thread. Nothing here is a ladder
result. The champion was not replaced.

## Data

`train collect` saved records with our request, public features, the
search score, visits, and the outcome.

| Source | Finished games | Wins | Notes |
| --- | ---: | ---: | --- |
| Foul Play collection | 200 | 68 | 0.338, 0.276-0.406 |
| One earlier Foul Play smoke game | 1 | 0 | same recorder |
| SimpleHeuristics | 40 | 38 | 0.950, 0.835-0.986 |
| Self-play | 7 | | games 8 and 9 hit the 720 s timeout |

The self-play battle then logged the 1000-turn auto-tie warning. The
collector was stopped. Those unfinished games are not in the counts.
The 40 older records from the first league cycles have no opponent
label and no public features, so the value model did not use them.

The collection win rate against Foul Play is 68 of 200. That is the
champion with learning off, not a promotion match.

## Models

The opponent model predicts attack, switch to a revealed Pokémon,
switch to an unrevealed Pokémon, setup, heal, or hazard. Training rows
came from both sides of the cached rated replays, from Foul Play's
actions in the collection logs, and from the opponent side of our
saved protocols. The holdout is 20% of games.

| Model | Rows | Holdout | Model | Baseline |
| --- | ---: | ---: | --- | --- |
| Opponent category | 160137 | 31421 | accuracy 0.634 | species frequency 0.565 |
| Value | 8787 | 1764 | AUC 0.745, Brier 0.191 | search score AUC 0.726, Brier 0.207 |

The value baseline is the search score clipped to 0 through 1. The
value model uses the public features plus that score.

## Challenger

Learning on means two search adjustments. The opponent model's setup
probability scales the existing passive penalty. The value model
chooses among root actions whose search scores are within 0.03. It
does not replace the search with a policy.

| Match | Games | Wins | Losses | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | --- |
| Challenger vs champion | 100 | 44 | 56 | 0.440 | 0.347-0.538 |
| Challenger vs Foul Play | 100 | 37 | 63 | 0.370 | 0.282-0.468 |

Both matches had no ties, no forfeits, and no `|error|` lines. The
head-to-head lower bound is below 0.5, so the gate failed. The Foul
Play interval overlaps the champion's earlier 41-59 sample
(0.319-0.508). The challenger was not promoted.

## Next step

The value model beat the search score on this holdout, and the
opponent model beat species frequency, but the combined adjustment
lost the head-to-head. The next cycle should keep the models and
change only one adjustment at a time, then repeat the 100-game gates.
