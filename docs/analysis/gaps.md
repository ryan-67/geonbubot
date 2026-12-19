# Gaps against Foul Play and strong humans

Numbers below are from the saved 400 ms Foul Play sample (36-64), the
later local matches already written in `docs/results.md`, and the
visit-selection match. They are not ladder ratings.

## What the logs show

In the 64 losses, our action shares were attack 0.556, switch 0.232,
heal 0.114. Foul Play's shares on those same turns were attack 0.637,
switch 0.177, heal 0.076. In the 36 wins we attacked on 0.628 of turns
and Foul Play attacked on 0.499. The losses are the games where we
switched and healed more than Foul Play did.

The opponent used a setup move in 38 of the 64 losses. On the turn the
setup was first clicked, we attacked in 23, switched in 10, stalled in
3, and set up ourselves in 2.

Of 887 opponent switches in those 100 games, 471 were to a Pokémon that
had not been revealed. On those 471 turns a twelve-world search at
120 ms had a stay or an attack as the top opponent line 376 times, and
a switch to a padded species 95 times. The species that actually
entered was not on the bench.

We set a hazard in 16 of 64 losses, median first turn 7. Foul Play set
a hazard in 17 of 64 losses, median first turn 4. In the 36 wins the
medians were turn 6 for us and turn 10 for Foul Play. Hazard frequency
is similar. In losses Foul Play's first hazard came earlier.

No game in that sample contains a forfeit, an inactivity loss, or an
`|error|` line. Median time between turns was 2 seconds.

## Tweaks that stayed inside the Foul Play band

| Change | Foul Play | SimpleHeuristics | Kept |
| --- | --- | --- | --- |
| 400 ms baseline | 36-64, 0.273-0.458 | not this sample | baseline |
| 800 ms per world | 40-60, 0.309-0.498 | | no |
| Forme and setup slot | 40-60, 0.309-0.498 | 91-9, 0.838-0.952 | yes, correctness |
| Passive penalty, first sample | 41-59, 0.319-0.508 | 100-0, 0.963-1.000 | |
| Passive penalty, repeat | | 91-9, 0.838-0.952 | yes, not a separated gain |
| Setup world | | 90-10, 0.826-0.945 | reverted |
| Hidden teams | 31-69, 0.228-0.406 | 88-12, 0.802-0.930 | no |
| Switch prior | not run | 91-9, 0.838-0.952 | no |
| Visit selection | 37-63, 0.282-0.468 | 95-5, 0.888-0.978 | reverted |

Visit selection's Foul Play interval overlaps 0.319-0.508. The point
estimate is 37 wins against 41. The SimpleHeuristics interval overlaps
0.838-0.952. The change was reverted in `454e92e`.

## What is still missing

The search sees a setup move when that move is in the role, and still
often ranks a heal or a switch beside the attack. Unrevealed switches
cannot be named from the public log. The old saved logs have no
`|request|` JSON, so our full team and move list cannot be rebuilt
from them. New local games have to save that request if a later model
is going to learn from our own decisions.

Rated human replays and the pinned randbats sets are already on disk.
They have not been used to fit an opponent model of Foul Play's
switches and setup clicks, or a value model of our own Foul Play
games. The behavior-cloning blend that was tried earlier lost 39 of
40, so a learned score cannot replace the search choice.

## League

Two short cycles did not promote a new bot. Head to head, the heal
correction won 3 of 8 and then 4 of 8. The Wilson lower bounds were
0.137 and 0.215. Across 1423 recorded decisions, switches were 0.199
of decisions in won records and 0.261 in lost records. The sample is
the 40 local records from those cycles, including both sides of the
mirror games. It is not a Foul Play benchmark.
