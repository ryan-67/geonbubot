# Architecture and roadmap

Written 2026-12-16 after `docs/research/strong-bots.md` and
`docs/research/randbats-strategy.md`. The ladder gate from
`docs/design.md` is unchanged: GXE at least 75% and Elo at least 1550
over at least 200 rated gen6randombattle games, with no forfeits from
timeouts or crashes in the last 100. We have not played that ladder.
Local gates (at least 95% versus max-damage and 85% versus a heuristic,
200 games, search on) come first. v0.1.0's 20-game sample was 19-1, 19-1,
and 8-12 against random-legal, max-damage, and SimpleHeuristics, at a
0 ms budget. That does not meet the local gates.

## Components

| Owner requirement | Component | Gate |
| --- | --- | --- |
| Priors from human games | Behavior cloning on both sides of rated replays. Checkpoint in `models/checkpoints/`. | Holdout top-1 and top-3 reported, not just train accuracy. |
| Predict their move, including switches | `belief/opponent.py`: empirical P(move \| species) from rated replays, used as the weights in expectiminimax instead of a flat average. Switches are not in the table yet. | On a 200-file holdout of the 2000-replay cache (8269 move decisions), species top-1 was 0.339. The single most common move in the training files, Knock Off, was 0.041. |
| Simultaneous-move planning | `engine/multiplys.py` plus `search/duct.py`. Payoff over our moves and a weighted opponent average. Mixed play is the softmax of that row, not a forced pure move, when the top two scores are close. | Unit test: depth at least 2, and a resisted move loses to a neutral one in a scripted state. |
| Learn from outcomes | Value head on the same net, trained from the winner of the replay. | Holdout value loss reported next to policy accuracy. |
| Self-improve, and know why it lost | `train/selfplay.py` promotion only when a comparison's Wilson lower bound is above 0.5. `eval/mistakes.py` tags a finished log (hazards never set, sacked into a setup, speed order wrong) and writes `docs/research/weaknesses.md`. | A cycle that names at least one real tag from a real loss. |
| Hazards, status, setup, long horizon | Features already include hazards, status, boosts, speed, and the role posterior. The leaf of multi-ply search is the value net plus HP. No "if hazard, click it" rule. | Ablation later: with the feature zeroed, win rate versus the heuristic drops. Not run yet. |
| Exact set bank | Pinned snapshot plus `belief/posterior.py`. | Posterior sums to 1. Covered by `tests/unit/test_belief.py`. |
| Exact damage and roll inference | `belief/damage.py` calls poke-engine for each surviving item and keeps items whose roll range can produce the observed damage. Not yet called from the live player. | Scripted Flamethrower from Charizard into Blastoise: Life Orb fraction is above no item, and the filter keeps only Life Orb. |
| Bookkeeping | `belief/book.py`: PP, toxic and weather and screen turns, sleep clause, revealed moves. Fed into features and into the engine state. | PP of a move used twice is 2 less, and a second sleep while ours is asleep is marked illegal. |
| Human pacing | The ladder and play commands wait a fraction of a second per move and do not chat. Instant search still returns immediately in tests. | A local game's log shows no chat lines from us. |

Foul Play stays an external GPL-3.0 process. `@smogon/calc` is MIT
(`smogon/damage-calc`) and is the preferred exact roller if poke-engine's
grouped rolls are too coarse for item inference. We use poke-engine first
because it is already built for gen6.

## Order

1. Damage-roll item filter and the book, wired into the posterior before
   search. This is the Foul Play lesson.
2. Opponent frequencies as the expectiminimax weights, including switches.
3. Retrain the value head with hazard and book features. Report holdout
   top-1 and top-3.
4. Self-play cycles that append a weakness note and only promote on the
   Wilson gate.
5. Two hundred local games with the default 3 second budget against
   random-legal, max-damage, and SimpleHeuristics. Two runs are in
   `docs/results.md`. At `1525dc9` (active Pokémon only): 154-46,
   140-60, 54-146. At `430bd4e` (bench, hazards, boosts, status, and
   switches scored): 171-29, 151-49, 85-115. Wilson intervals against
   SimpleHeuristics do not overlap. At `6ec77e8` (that search, plus the
   opponent's likely item): 167-33, 162-38, 92-108. Those intervals
   overlap the switch-aware run. The 95% and 85% local gates were not
   met in any run.
6. Only then a ladder account, one battle at a time, paced, no chat.

## What is still far from the ladder gate

The 2026-12-17 run is 85-115 against SimpleHeuristics (win rate 0.425,
interval 0.359-0.494). The local gate is 85%. The gap is still the
part of the position the engine does not model: the opponent's bench,
Mega Evolution, Knock Off removing an item, and a value function trained
on games where hazards and setup decided the result. Damage-roll item
filtering exists and is unit-tested, and it is not called from the live
player. A 200-game local pass of this search takes about two and a half
hours on this machine.

Matching the ladder gate (GXE at least 75 and Elo at least 1550 over
200 rated games) still needs that item filter in the loop, the
opponent's bench in the search, Mega, and self-play cycles that only
promote on the Wilson gate. That is more than one more evening. No
gen6randombattle ladder number has been measured.
