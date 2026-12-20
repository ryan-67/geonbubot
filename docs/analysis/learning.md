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

## Ablations

Each variant kept the other adjustment off. Both finished 54-46
against the champion, so both also played 100 games against Foul Play.
Neither head-to-head lower bound is above 0.5. Nothing was promoted.

| Variant | Head to head | Foul Play |
| --- | --- | --- |
| Setup scaling only | 54-46, 0.443-0.634 | 43-57, 0.337-0.528 |
| Value tiebreak only | 54-46, 0.443-0.634 | 29-71, 0.210-0.385 |

All four matches had no ties, no forfeits, and no `|error|` lines.
The setup Foul Play interval overlaps the champion's earlier 41-59
sample (0.319-0.508). The value Foul Play interval also overlaps that
sample, and its point estimate is lower.

## What the saved choices show

The first combined match saved only the champion's side. Both players
wrote the same hashed filename, so the challenger records were
overwritten. Those 100 champion records have 56 wins. On 3729 champion
decisions with features, the value tiebreak would have changed 78
choices. Games with such a change: champion won 12 of 22. Games with
no such change: champion won 44 of 78. A setup replay on the raw
scores, which are stored before the existing penalty, changed 165 of
3729 champion choices. That replay is not the live adjustment.

The later ablations kept both sides. The champion left the raw search
argmax on 927 of 3861 decisions in the setup match and 959 of 3571 in
the value match. The setup variant left it on 976 of 3851. The value
variant left it on 871 of 3549. In 2503 close value positions, the
value model never preferred an action other than the raw top score.

## Bugs checked

The opponent model was trained on features from the acting side's
perspective, with boosts and hazards left at zero. Live setup scaling
queries it with our full public features. On 60 sampled decisions,
swapping the perspective changed the setup probability by 0.045 on
average. Live setup probability averaged 0.056 and never exceeded
0.246, so the extra penalty stayed below 0.013.

The value model was trained on the same live feature vector that play
records. That path matches. Category index 3 is setup, and the saved
protocols contain setup, heal, hazard, attack, and both switch labels.

The collector timeout now forfeits an unfinished battle. The earlier
self-play stall is the reason.

## Next step

Keep both models as analysis tools. Do not use the value tiebreak in
play: it never changed the raw top action, and the value-only Foul
Play match was 29-71. The next learned change should fix the opponent
model's perspective and missing boosts, then use it only where Foul
Play's observed action disagrees with the search. Passive choices,
allowed setup, unrevealed switches, and late hazards are the gaps that
comparison should measure.
