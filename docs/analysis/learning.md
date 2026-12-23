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

## Corrected opponent model

Training features now use the observer's side, with boosts, status,
hazards, and weather. On 7591 live decisions from the 201 Foul Play
records, the previous model's setup probability averaged 0.052 and
maxed at 0.288. Three decisions were above 0.25. After the retrain,
the same decisions averaged 0.087 and maxed at 0.523. 350 decisions
were above 0.25. Holdout accuracy was 0.639 against a species
frequency baseline of 0.569, on 37573 holdout rows from 187166.

On 40 diagnostic Foul Play games, the champion won 21. The search's
top opponent category disagreed with Foul Play's action on 599 of
1390 paired turns. Foul Play switched on 347 of those turns, and the
search's top line was a switch on 122. Foul Play set up on 79 turns,
and the search missed 58. The corrected model's switch argmax caught
16 of 386 switches. A setup probability of at least 0.20 caught 27 of
81 setups and also fired on 144 of 1426 other turns.

The disagreement rule uses that 0.20 cutoff only when the search's
top opponent action is not setup and our pick is passive. Head to
head it finished 50-50 (0.500, 0.404-0.596). Against Foul Play it
finished 47-53 (0.470, 0.375-0.567). Both matches had no ties, no
forfeits, and no `|error|` lines. The head-to-head lower bound is
below 0.5, so the rule was not promoted.

## Blind switch penalty, stopped

A passive penalty when the opponent still had unrevealed Pokémon and
the search's top line was not a switch was measured against Foul Play.
After 78 games it had 25 wins (0.321, 0.227-0.430). The sample was
stopped and the change was reverted. It is not a 100-game result.

## Next step

The disagreement rule is not the champion. The blind penalty was
worse and is gone. Search still predicts a stay on most unrevealed
switches, so the next strength change has to put those switches into
the search itself rather than only penalizing our passive moves.

The current champion then played the local gates: 198 of 200 against
max-damage (0.990, 0.964-0.997) and 177 of 200 against
SimpleHeuristics (0.885, 0.833-0.922). No public ladder game was
played, because the account password was not in the environment.

## Close hazard, not promoted

On the 241 champion Foul Play records, our first hazard had median
turn 6 in both wins and losses. Foul Play's first hazard had median
turn 7 in our wins and turn 4 in our losses. Before we had set a
hazard, a hazard was in the search scores on 193 decisions and chosen
5 times. 108 of those hazards were within 0.03 of the best score.

A challenger that takes such a close hazard finished 59-41 against
the champion (0.590, 0.492-0.681) in 10736 seconds, and 36-64 against
Foul Play (0.360, 0.273-0.458) in 10006 seconds. No ties, no
forfeits, no inactivity losses. The head-to-head lower bound is below
0.5, so the preference stays off.

## Early hazard stay, not promoted

After the opponent set hazards, switches were 176 of 891 decisions in
wins and 459 of 1487 in losses. On scored decisions while those hazards
were up, 412 of 595 switches had another line within 0.05.

A challenger that stays and attacks when such a switch is within 0.05,
and the turn is 6 or earlier, finished 46-54 against the champion
(0.460, 0.366-0.557) in 11603 seconds, and 31-69 against Foul Play
(0.310, 0.228-0.406) in 9902 seconds. No ties, no forfeits, no
`|error|` lines. It was not promoted.

## Safer switch under hazards, not promoted

On the 241 champion Foul Play records, 398 of our switches happened
after the opponent had used Stealth Rock. 86 of those switches were
into a Rock weakness, 251 were neutral, and 61 resisted Rock. Rock-weak
switches were 26 of 99 in wins and 60 of 299 in losses. On 595 scored
switches while hazards were up, the chosen switch was not the top
search score on 7.

A challenger that, when hazards are up and at least two switches are
within 0.05 of the best switch score, takes the close switch with the
lower entry cost, finished 52-48 against the champion (0.520,
0.423-0.615) in 11265 seconds, and 38-62 against Foul Play (0.380,
0.291-0.478) in 11134 seconds. No ties, no forfeits, no `|error|`
lines. The head-to-head lower bound is below 0.5, so the preference
stays off.

## Status clocks, not promoted

On the 241 champion Foul Play records, 9204 decisions had search
scores. The chosen action was below the top recorded score on 78.
The visit leader differed from the score leader on 299. Median
roles still alive was 1.0 in wins and in losses.

The engine state did not receive sleep turns or the toxic count.
poke-engine treats sleep turns 0 as a fresh sleep, so the sleeper
cannot act, and toxic count 0 as the first tick. Sleep was on an
active Pokémon for 254 decisions, in 66 games and 21 wins. Toxic was
on an active Pokémon for 1084 decisions, in 145 games and 62 wins.
A sleep clock of 4 panics MCTS, so the challenger stores a longer
clock as 3.

A challenger that copies the counters into the state finished 43-57
against the champion (0.430, 0.337-0.528) in 11798 seconds, and
36-64 against Foul Play (0.360, 0.273-0.458) in 10644 seconds. No
ties, no forfeits, no `|error|` lines, and no NonFinite panics after
the sleep clock was capped. The head-to-head lower bound is below
0.5, so the flag stays off.

## Search time

The current champion at 800 ms per world was stopped after 31 Foul
Play games with 5 wins (0.161, 0.071-0.326). The live budget stays
400 ms. An older 800 ms sample on an earlier build was 40-60.

## Switches already in the search

On the 40 diagnostic Foul Play games, 173 opponent switches were to
an unrevealed Pokémon. The search scores already contained a switch
on 169 of those turns. The top line was a switch on 26. The missing
piece was the ranking, not the absence of a switch action.

A challenger filled unrevealed slots from replay species frequencies
and searched a share of worlds after the opponent had switched to the
bench mon that hits us hardest. Head to head it finished 40-60
(0.400, 0.309-0.498) in 11038 seconds. No ties, no forfeits, no
`|error|` lines. The interval is entirely below 0.5, so Foul Play was
not run and the flags stay off. The champion's local gates above
still stand.
