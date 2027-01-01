# Local evaluation

Worker counts are written next to a result when the run recorded them.
Older Foul Play rows below do not record a worker count. The live default
is now 4 worlds at 800 ms. A 12 × 400 ms search is legacy.

## Promotion rule

A challenger is promoted only when a Foul Play SPRT accepts and the
challenger did not clearly lose the head-to-head against the current
champion. A clear loss is a head-to-head Wilson upper bound below
0.50. This replaces the earlier screen of at least 8 extra wins over
100 games. `should_promote` still prints the old Wilson comparison.
It does not set `promoted`.

- Sequential test. `train league` and the Foul Play promotion match play
  one game at a time. The test is an SPRT of the challenger's win rate:
  `p0 = 0.50`, `p1 = 0.56`, `alpha = 0.05`, `beta = 0.05`. Stop and
  accept the challenger when the log-likelihood ratio reaches
  `ln((1 - beta) / alpha)`. Stop and reject it when the ratio reaches
  `ln(beta / (1 - alpha))`. The cap is 890 games. A match that hits the
  cap without crossing a bound is not promoted. A tie counts as a loss
  for this test.
- Fixed screen. Play 200 games and report the win rate and the Wilson
  interval. This screen does not promote.

A 400-game cap does not realize the error rates. In 20,000 simulated
matches at that cap, the accept rate was 0.030 at `p = 0.50` and 0.627
at `p = 0.56`, and 34.6% of matches hit the cap. The cap of 890 is the
smallest limit, in steps of 10, whose 20,000-trial simulation kept the
accept rate at 0.50 at or below 0.05 and the miss rate at 0.56 at or
below 0.10.

| True win rate | Cap | Accept | Reject | Hit cap | Mean games |
| --- | ---: | ---: | ---: | ---: | ---: |
| 0.50 | 400 | 0.030 | 0.625 | 0.346 | 284.7 |
| 0.56 | 400 | 0.627 | 0.033 | 0.341 | 285.0 |
| 0.50 | 890 | 0.044 | 0.904 | 0.052 | 360.2 |
| 0.56 | 890 | 0.902 | 0.045 | 0.053 | 363.4 |
| 0.60 | 890 | 0.999 | 0.001 | 0.000 | 177.7 |

The simulated average games to a decision at the 890 cap is 360.2 at
`p = 0.50` and 363.4 at `p = 0.56`, about 362 games. `train league`
SPRT mode can run up to 890 Foul Play games in one cycle. At recent
live game times that is roughly 8 hours on average and about 20 hours
if the match reaches the cap.

`geonbubot eval --promotion sprt` uses the same cap on the local
baselines. `geonbubot eval --promotion fixed` is the 200-game screen.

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

## Multi-world MCTS, 200 games

Date: 2026-12-17. The chooser is `poke_engine.mcts` on up to four belief
worlds. Each world gets at most 320 ms. The wheel holds the GIL, so the
worlds run one after another. Random-legal and SimpleHeuristics loaded
`94cb693`. Max-damage loaded `aae72d3` and its log has no engine panic;
the later commits only stop an Encore panic from hanging the battle.
There were no ties. Elo is the logistic map against a 1000-rated
opponent. It is not a ladder rating.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 200 | 194 | 6 | 0 | 0.970 | 0.936-0.986 | 1604 |
| max-damage | 200 | 190 | 10 | 0 | 0.950 | 0.910-0.973 | 1512 |
| simple-heuristics | 200 | 171 | 29 | 0 | 0.855 | 0.800-0.897 | 1308 |

The recorded win rates meet the local gates (at least 95% versus
max-damage, at least 85% versus SimpleHeuristics). The intervals still
include values under those lines (0.910 and 0.800). A 50-game probe
before this table was 38-12 against SimpleHeuristics (0.760,
0.626-0.857) with 4 searches out of 1,448 returning nothing.

The 4-16 MCTS probe was a broken state. Opponent stats from the battle
were all missing while ours were real, and a party shorter than six is
padded with fainted slots, so knocking out the one revealed Pokémon won
the search. Omitted EVs are 85 and omitted IVs are 31. That matched
Showdown's stats on our team in one live battle, 6 of 6. The factory
path's 84 is a different generator. Hidden Power Ice is the engine id
`hiddenpowerice60`.

The earlier "engine returned nothing" count (300 of 978) was the Python
search, mostly forced switches, where that path had no move to score.
It was not an MCTS dropout count.

No public ladder games were played. The behavior-cloning net was not
retrained for this table. Three replay files were on disk, not the
1,500-row corpus. The net is only the fallback when MCTS returns nothing.

## Twelve-world MCTS, 200 games

Date: 2026-12-18. The chooser is `poke_engine.mcts` on 12 belief worlds,
400 ms each, on a process pool of 4 workers. Policy weight is 0. The
process loaded `5b62e1e`. There were no ties. Elo is the logistic map
against a 1000-rated opponent. It is not a ladder rating.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI | Elo vs 1000 |
| --- | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| random-legal | 200 | 197 | 3 | 0 | 0.985 | 0.957-0.995 | 1727 |
| max-damage | 200 | 195 | 5 | 0 | 0.975 | 0.943-0.989 | 1636 |
| simple-heuristics | 200 | 180 | 20 | 0 | 0.900 | 0.851-0.934 | 1382 |

Against the four-world table above, SimpleHeuristics moved from 0.855
(0.800-0.897) to 0.900 (0.851-0.934). The intervals overlap. Max-damage
moved from 0.950 (0.910-0.973) to 0.975 (0.943-0.989). Those intervals
also overlap. The recorded SimpleHeuristics rate is 0.900. The recorded
max-damage rate is above 0.95. The max-damage interval still reaches 0.943.

A 0.25 blend of the replay policy against this MCTS lost 39 of 40, and
0 of 24 after switch scores were removed from the prior. One self-play
iteration (6 games, 140 rows, train top-1 0.222) was not kept. The
promotion gate is a Wilson lower bound above 0.5, and that iteration
did not clear it. Foul Play was not run in that table.

## External Foul Play, 100 games

Date: 2026-12-18. Foul Play was a separate process, cloned outside this
repo and not vendored. It accepted challenges on the local server for
`gen6randombattle` with `search-time-ms 800`, `search-parallelism 2`,
and `search-threads 1`. Our chooser was the twelve-world MCTS at 400 ms
per world, policy weight 0. No ties.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Foul Play | 100 | 36 | 64 | 0 | 0.360 | 0.273-0.458 |

The same Foul Play settings against 800 ms per world, still 12 worlds,
finished 40-60 (0.400, 0.309-0.498) in 10154 seconds. The intervals
overlap the 400 ms result, so the live budget stays 400 ms.

Modeling cosmetic formes as their base species, and keeping one setup
move in the four-move fill, then played the same Foul Play settings at
400 ms per world: 40-60 (0.400, 0.309-0.498) in 6957 seconds. That
interval also overlaps 0.273-0.458. The same build versus
SimpleHeuristics was 91-9 (0.910, 0.838-0.952) on 100 games, against
the prior 180-20 on 200 games (0.900, 0.851-0.934). The intervals
overlap. The forme and setup-slot change stays, because Florges-Yellow
had been modeled as Tackle. It is not a separated win-rate gain.

Loss tags are in `docs/weakness-reports/v0.3.0.md`. A new 60-game
SimpleHeuristics sample with logs finished 54-6 (0.900, 0.799-0.953).
The original 20 losses from the 180-20 run were not saved.

## Passive-move penalty, 100 games

Date: 2026-12-18. Player code loaded at process start was `7f2808e`.
When the weight-averaged opponent root move is a setup move, heals and
our own setup lose 0.05 before the choice. Same Foul Play process
settings as the table above. Our worlds stayed at 400 ms. No ties.
Replay logs confirmed the win counts.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Foul Play | 100 | 41 | 59 | 0 | 0.410 | 0.319-0.508 |
| SimpleHeuristics | 100 | 100 | 0 | 0 | 1.000 | 0.963-1.000 |

Foul Play took 7629 seconds. SimpleHeuristics took 3304 seconds. The
Foul Play interval overlaps 0.309-0.498 from the 40-60 sample. The
SimpleHeuristics interval does not overlap 0.838-0.952 from the 91-9
sample. The penalty stays. It is a separated gain against
SimpleHeuristics and not a separated gain against Foul Play. The
replayed decisions and the reason a longer search and a worst-case mix
were not the next change are in `docs/weakness-reports/v0.3.0.md`.

The 100-0 logs were checked before the next change. They are finished
games against the same `SimpleHeuristicsPlayer`, with no forfeits and
no `|error|` lines. Median length is 19 turns. The win count in that
file is real. A later repeat does not support calling it a separated
gain.

## Penalty build, SimpleHeuristics repeat

Date: 2026-12-18. Same penalty build, same `SimpleHeuristicsPlayer`,
100 games, no ties. Accounts `gbotrpt` and `gopprpt`. No forfeits, no
`|error|`. Turns ran from 10 to 71, median 19. The match took 3468
seconds.

| Sample | Games | Wins | Losses | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | --- |
| before the penalty | 100 | 91 | 9 | 0.910 | 0.838-0.952 |
| penalty, first sample | 100 | 100 | 0 | 1.000 | 0.963-1.000 |
| penalty, repeat | 100 | 91 | 9 | 0.910 | 0.838-0.952 |

The repeat matches the pre-penalty sample and does not overlap
0.963-1.000. The 100-0 result is not a separated gain. The penalty
stays. It was not a regression against Foul Play (41-59, interval
overlapping 0.309-0.498), and this repeat is the same 91-9 rate as
the build before the penalty.

## Setup world, reverted

Date: 2026-12-18. `16f75c2` gave one extra world to a setup move the
searched fills omitted. Versus SimpleHeuristics, 100 games finished
90-10. No ties. The same Wilson definition.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| SimpleHeuristics | 100 | 90 | 10 | 0 | 0.900 | 0.826-0.945 |

The match took 3415 seconds. The interval does not overlap
0.963-1.000, so the change was reverted (`7cec578`). Foul Play was
not run on this build. Ten-loss score drops are in
`docs/weakness-reports/v0.3.0.md`.

## Plausible hidden teams, not kept

Date: 2026-12-18. `c7a8d80` can fill unrevealed opponent slots from
rated-replay species frequencies (one mega, one per base species, at
most two of a type). That flag was on. The switch prior was off. The
passive penalty stayed on. Same opponents and Wilson definition. No
ties. Logs had no forfeits and no `|error|`.

| Opponent | Games | Wins | Losses | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | --- |
| SimpleHeuristics | 100 | 88 | 12 | 0.880 | 0.802-0.930 |
| Foul Play | 100 | 31 | 69 | 0.310 | 0.228-0.406 |

SimpleHeuristics took 3434 seconds. Foul Play took 7169 seconds, with
the same external settings (`search-time-ms 800`, parallelism 2,
threads 1). The SimpleHeuristics interval overlaps the penalty
repeat 0.838-0.952. The Foul Play interval overlaps the penalty
build's 0.319-0.508. Both point estimates are lower (88 against 91,
31 against 41). The flag stays off. It is not an improvement.

The switch prior is in the same commit and was not on for these
games. Rated players switched on 13901 of 34678 disadvantage turns
(0.401), 15604 of 62963 even turns (0.248), and 6579 of 34357
advantage turns (0.191). Disadvantage means the opponent's active is
hit harder by our types than we are by theirs.

## Switch prior, not kept

The prior alone, on the random pads, played 100 games against
SimpleHeuristics. Hidden teams stayed off. No ties. The logs had no
forfeits and no `|error|`. Turns ran from 11 to 82, median 19. The
match took 3531 seconds.

| Opponent | Games | Wins | Losses | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | --- |
| SimpleHeuristics | 100 | 91 | 9 | 0.910 | 0.838-0.952 |

That is the same 91-9 as the penalty repeat. Foul Play was not run
for this flag. The prior does not move the weaker benchmark, and the
hidden teams it would switch into already finished 31-69 against
Foul Play. The flag stays off.

## Visit selection, reverted

`7623dd2` chose the root action with the most visits. Versus
SimpleHeuristics, 100 games finished 95-5 (0.950, 0.888-0.978) in
3491 seconds. Versus Foul Play, 100 games finished 37-63 (0.370,
0.282-0.468) in 7449 seconds. Both intervals overlap the previous
samples. The Foul Play point estimate is below 41 wins. The change
was reverted in `454e92e`.

## League cycles

Two cycles of `geonbubot train league` played 4 games against Foul
Play, 4 against SimpleHeuristics, 4 against the same bot, and 8
head-to-head games with the heal correction on. Neither cycle was
promoted. The head-to-head Wilson lower bound stayed below 0.5.

| Cycle | Foul Play | SimpleHeuristics | Self | Head to head |
| --- | --- | --- | --- | --- |
| 1 | 1/4, 0.046-0.699 | 4/4, 0.510-1.000 | 3/4, 0.301-0.954 | 3/8, 0.137-0.694 |
| 2 | 2/4, 0.150-0.850 | 3/4, 0.301-0.954 | 2/4, 0.150-0.850 | 4/8, 0.215-0.785 |

The first fit, before those games, counted 147835 opponent actions
from 2400 cached replays and the saved Foul Play logs, including 6063
setup clicks and 48900 switches. After both cycles, 40 local records
held 1423 decisions. Switch share was 167/841 (0.199) in records our
side won and 152/582 (0.261) in records our side lost. Those records
include both players in the self games and the head-to-head games, so
24 wins and 16 losses is not a win rate. No promoted bot was measured
over 100 games.

## Learned challenger, not promoted

The later collection and the 100-game gates are in
`docs/analysis/learning.md`. The challenger won 44 of 100 against the
champion (0.440, 0.347-0.538) and 37 of 100 against Foul Play
(0.370, 0.282-0.468). It was not promoted.

Setup scaling alone won 54 of 100 against the champion and 43 of 100
against Foul Play. The value tiebreak alone won 54 of 100 against the
champion and 29 of 100 against Foul Play. Neither was promoted.

The corrected opponent model, used only on a setup disagreement,
finished 50-50 against the champion (0.404-0.596) and 47-53 against
Foul Play (0.375-0.567). It was not promoted. A later unrevealed-switch
penalty was stopped at 25 wins in 78 Foul Play games (0.227-0.430)
and reverted.

## Current champion, local gates

Date: 2026-12-21. The champion with learning off played 200 games
against max-damage and 200 against SimpleHeuristics. No ties.

| Opponent | Games | Wins | Losses | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | --- |
| max-damage | 200 | 198 | 2 | 0.990 | 0.964-0.997 |
| simple-heuristics | 200 | 177 | 23 | 0.885 | 0.833-0.922 |

Both measured rates meet 95% and 85%. The SimpleHeuristics interval
still includes values under 0.85. No public ladder game was played:
the account password was not in the environment.

## Hidden teams and switch prior, not kept

A challenger used replay-frequency hidden teams and searched some
worlds after the opponent switched. Head to head it finished 40-60
(0.400, 0.309-0.498) in 11038 seconds. Foul Play was not run. The
flags stay off.

## Close hazard, not promoted

A challenger that takes a hazard within 0.03 of the best search score
finished 59-41 against the champion (0.492-0.681) and 36-64 against
Foul Play (0.273-0.458). It was not promoted.

The current champion at 800 ms per world was stopped at 5 wins in 31
Foul Play games (0.071-0.326). The budget stays 400 ms.

## Early hazard stay, not promoted

A challenger that stays when an early switch is within 0.05 of an
attack, after the opponent has set hazards, finished 46-54 against the
champion (0.366-0.557) and 31-69 against Foul Play (0.228-0.406). It
was not promoted.

## Safer switch under hazards, not promoted

A challenger that, when hazards are up, replaces a switch with a close
switch of lower entry cost finished 52-48 against the champion
(0.423-0.615) and 38-62 against Foul Play (0.291-0.478). It was not
promoted.

## Status clocks, not promoted

The search state left sleep turns and toxic count at 0. A challenger
that copies those counters into the state finished 43-57 against the
champion (0.337-0.528) and 36-64 against Foul Play (0.273-0.458). It
was not promoted. The flag stays off.

## Champion remeasure, 100 games

Date: 2026-12-23. Player code was `208f3a8`. Learning was off. The
chooser searched 12 belief worlds at 400 ms each. Games were
`gen6randombattle` on a loopback Showdown server. There were no ties,
forfeits, or `|error|` lines. The interval is the same 95% Wilson
interval as the tables above.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| simple-heuristics | 100 | 92 | 8 | 0 | 0.920 | 0.850-0.959 |
| Foul Play | 100 | 31 | 69 | 0 | 0.310 | 0.228-0.406 |

SimpleHeuristics took 3573 seconds. Foul Play took 7653 seconds.

Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. That commit is not a
pinned dependency of this repository, and Foul Play is not vendored.

The SimpleHeuristics interval overlaps the 2026-12-21 champion row
177/200 (0.885, 0.833-0.922). The Foul Play interval overlaps the
champion collection 68/200 (0.340, 0.278-0.408). These 100-game rows
are a remeasure of `208f3a8`, not a new champion claim.

Loss modes from the 69 Foul Play losses, counted on that same run:

1. Passive Protect, heal, or switch while Foul Play attacked. Protect
   was clicked 67 times in the 69 losses and 8 times in the 31 wins.
   Every Protect in a loss faced an attack. One 110-turn loss
   (`660772f5fd32f300`) had 16 Protects. Another (`2f2cb9063170a4bd`)
   was a Gliscor Protect/Substitute loop against Trevenant Horn Leech.
   Heal-into-attack pairs were 170 in losses and 61 in wins.
2. Hazard chip from repeated switches. Stealth Rock or Spikes chipped
   129 times in the 69 losses (1.87 per game) and 30 times in the 31
   wins (0.97 per game).
3. Setup was not punished. Foul Play set up in 40 of 69 losses. On the
   first setup turn the search attacked 18 times, switched 16, set up
   3, and healed 3.
4. Search returned nothing on 4 decisions in one loss
   (`ef177bb80d407ef7`, Slaking recharge / Truant).

## Protect diagnosis sample, 2026-12-25

Date: 2026-12-25. Player code was `0aea8f0`. Learning was off. The
chooser searched 12 belief worlds at 400 ms each. Games were
`gen6randombattle` on a loopback Showdown server. Collection stopped
at the 35-minute wall after 15 finished games. There were no ties,
forfeits, or `|error|` lines. This is a diagnosis sample, not a
champion row.

| Opponent | Games | Wins | Losses | Ties | Win rate | 95% CI |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Foul Play | 15 | 12 | 3 | 0 | 0.800 | 0.548-0.930 |

The match took 2376 seconds. Foul Play was an external process at
commit `8f541f80f91f960603673796559f796b10ccf0fb`, with
`search-time-ms 800`, `search-parallelism 2`, and `search-threads 1`.
That commit is not a pinned dependency of this repository, and Foul
Play is not vendored.

The 15-game Wilson interval 0.548-0.930 does not overlap the
2026-12-23 100-game Foul Play interval 0.228-0.406. Under the
2026-12-23 rate `p=0.31`, `P(X >= 12 | n=15)` is about `1.31e-4`
(1 in 7,648). The sample was also slower: 158.4 s/game against
76.5 s/game, 2.07x. A 15-game diagnosis sample cannot remeasure or
promote a champion without a matched 100-game run. Protect was legal
on 41 decisions and clicked twice. The replay table is in
`docs/diagnosis.md`.

A 2026-12-26 bounded check on the same external Foul Play commit
finished 4-5 in nine games before a 20-minute wall. Mean time was
112.1 s/game. That check is not a champion row. Details are in
`docs/diagnosis.md`.

## Search allocation screen, 2026-12-27

Date: 2026-12-27. Player code was `d4c121f` plus the Protect-replay
nits in this change. Learning was off. Live defaults stayed 12 belief
worlds at 400 ms. Games were `gen6randombattle` on a loopback Showdown
server against external Foul Play at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. Each screen is 25 games. There were no ties. The interval is
the same 95% Wilson interval as the tables above. These 25-game rows
are a screen, not a champion remeasure.

A mid-game synthetic position, four process-pool workers, three repeats:

| Worlds | ms/world | Unique worlds | Mean wall s | Mean visits/world | Ideal wall s |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 12 | 400 | 12 | 1.558 | 154806 | 1.200 |
| 6 | 800 | 6 | 1.990 | 291333 | 1.600 |
| 4 | 1200 | 4 | 1.547 | 423417 | 1.200 |
| 3 | 1600 | 3 | 2.039 | 545222 | 1.600 |

Serial visits on that same position were 152000 at 400 ms, 289000 at
800 ms, 404000 at 1200 ms, and 497000 at 1600 ms. Two workers made
12 x 400 ms take 2.986 s and 4 x 1200 ms take 3.028 s.

World uniqueness on three synthetic positions:

| Position | 12 worlds built | Unique | Duplicate share |
| --- | ---: | ---: | ---: |
| turn 1, one revealed opponent | 12 | 12 | 0.000 |
| turn 12, three revealed, one remaining role | 12 | 12 | 0.000 |
| turn 28, six revealed, one remaining role | 12 | 1 | 0.917 |

The salt on unrevealed padding keeps early and mid-game worlds distinct
even when only one role remains. Once the party is fully revealed,
repeated roles collapse to one engine state. `_expand_worlds` still
schedules 12 searches of that state. `mcts_pick` averages each world's
visit mean with the role weight. It does not pick by visit count.

| Candidate | Games | Wins | Losses | Win rate | 95% CI | Mean s/game |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| 12 x 400 ms, baseline | 25 | 10 | 15 | 0.400 | 0.234-0.593 | 81.1 |
| 4 x 1200 ms | 25 | 9 | 16 | 0.360 | 0.202-0.555 | 83.4 |
| 6 x 800 ms | 25 | 7 | 18 | 0.280 | 0.143-0.476 | 75.3 |
| 12 x 400 ms, dedupe identical worlds and give leftover time to the survivors, cap 1600 ms | 25 | 10 | 15 | 0.400 | 0.234-0.593 | 85.5 |

The 4 x 1200, 6 x 800, and dedupe intervals all overlap the baseline
0.234-0.593. The point estimates are 9, 7, and 10 wins against 10.
No candidate beat the baseline, so the live default stays 12 worlds at
400 ms. A 50-100 game confirmation was not run. SimpleHeuristics and
max-damage were not replayed, because the chooser did not change.
3 x 1600 ms was profiled and not match-screened: it leaves one of four
workers idle, and the deeper 4-world and 6-world splits already failed
to beat 12 x 400 ms.

The next concrete change is state fidelity, not another split of the
same search budget. `native.py` still leaves `Side.wish` at `(0, 0)`.
poke-env 0.17.0 also records Yawn and Future Sight as effects, and
`native.py` does not copy those clocks, taunt/encore durations, or
the default-off toxic counter. Foul Play's mapper already sends Wish,
Future Sight, Yawn, and those durations into poke-engine. Wiring Wish
from the replay log is the smallest documented gap.

## State fidelity mapper, 2026-12-27

Date: 2026-12-27. The challenger is `a4260d6` on top of `af85349`.
Learning was off. Live search stayed 12 belief worlds at 400 ms.
`native.py` now parses Wish, Future Sight, Yawn, Taunt, Encore,
Disable, Torment, Substitute hits, and Rest from one replay-log walk
per turn, and it sends the gen6 poke-engine 0.0.48 fields that
changed simulation. Status clocks are on. Games were
`gen6randombattle` on a loopback Showdown server. There were no ties,
forfeits, or `|error|` lines. The interval is the same 95% Wilson
interval as the tables above.

Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. Each Foul Play row is 50 games against that same process
setup. The `af85349` row is the same-session control.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| `af85349` | Foul Play | 50 | 23 | 27 | 0.460 | 0.330-0.596 | 56.2 |
| `a4260d6` | Foul Play | 50 | 19 | 31 | 0.380 | 0.259-0.518 | 70.4 |
| `a4260d6` | simple-heuristics | 50 | 45 | 5 | 0.900 | 0.786-0.957 | 103.9 |
| `a4260d6` | max-damage | 50 | 50 | 0 | 1.000 | 0.929-1.000 | 30.6 |

The Foul Play intervals overlap. The challenger won 19 games against
23 for `af85349`. This 50-game sample does not show a Foul Play gain.
SimpleHeuristics stayed at 0.900, above the 0.85 gate. Max-damage
stayed at 1.000, above the 0.95 gate. The SimpleHeuristics interval
still includes values under 0.85. No public ladder game was played.

The saved logs from that same session averaged 30.2 turns for
`af85349` and 29.4 turns for `a4260d6`.

## State fidelity clock fixes, 2026-12-27

Date: 2026-12-27. The challenger is `6abece5`. Future Sight now
clears on `|-end|` and expires when `turn - start >= 3`. Wish stays
pending only on the next request, and a failed Wish is ignored. Rest
sleep is tracked per species from `|-status|...|slp|[from] move: Rest`.
Rest sleep sends `rest_turns` and leaves `sleep_turns` at 0. Same
Foul Play commit and search settings as the table above. Learning
was off. Live search stayed 12 worlds at 400 ms. There were no ties,
forfeits, or `|error|` lines.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `6abece5` | Foul Play | 50 | 21 | 29 | 0.420 | 0.294-0.558 | 102.5 | 34.2 |
| `6abece5` | simple-heuristics | 50 | 47 | 3 | 0.940 | 0.838-0.979 | 115.6 | 20.8 |
| `6abece5` | max-damage | 50 | 50 | 0 | 1.000 | 0.929-1.000 | 31.4 | |

The Foul Play interval overlaps both the `af85349` 0.330-0.596
interval and the `a4260d6` 0.259-0.518 interval. The point estimate
is 21 wins, against 23 and 19. Mean turns rose from 29.4 to 34.2, and
mean seconds per game rose from 70.4 to 102.5. SimpleHeuristics
stayed at 0.940, above 0.85. Max-damage stayed at 1.000, above 0.95.
The SimpleHeuristics interval still includes values under 0.85. No
public ladder game was played. Max-damage turns were not saved.

## Belief determinization screen, 2026-12-28

Date: 2026-12-28. Control is `8621445`. The challenger was `9499f59`.
Learning was off. Live search stayed 12 worlds at 400 ms on a
4-worker pool. Games were `gen6randombattle` on a loopback Showdown
server. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. There were no ties, forfeits, or `|error|` lines. The
interval is the same 95% Wilson interval as the tables above. Mean
MCTS iterations are the summed root visits across the 12 worlds.

A 40-game diagnosis sample on `8621445` finished 19-21 (0.475,
0.329-0.625). Across 1,576 decisions the mean wall time was 1.846 s
and the mean visit count was 993,858. Replay parsing stayed under
1 ms. Building and serializing 12 worlds took 179-495 ms. Late-game
positions can collapse to 2 unique worlds out of 12; an earlier
dedupe screen did not beat 12 x 400 ms, so that default stayed.

The diagnosis logs showed two recurring determinization gaps. On 40
of 229 revealed opposing Pokémon, the heaviest prior role was already
ruled out by revealed moves, item, or ability. That happened in 15 of
21 losses. Examples: Whiscash after Dragon Dance was still filled as
Staller with Leftovers, and Azelf after Nasty Plot was still filled
as Fast Support. On 18 turns, an implied Life Orb or Leftovers would
have changed the active role, including Seismitoad with Earthquake
and Life Orb recoil. Hidden items also used the first `sets.json`
entry rather than the `stats.json` occurrence weight: 14 of 40 later
revealed items disagreed with that default.

`9499f59` conditioned active role weights on implied item, revealed
item, and ability, filled a revealed bench mon from the posterior
role, and chose the occurrence-weighted item and ability. The matched
100-game Foul Play sample did not show a gain. The challenger won 37
games against 39 for `8621445`. The intervals overlap, and the
challenger point estimate is lower. The live chooser stays at
`8621445`.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `8621445` | Foul Play | 100 | 39 | 61 | 0.390 | 0.300-0.488 | 78.9 | 31.0 | 1036768 |
| `9499f59` | Foul Play | 100 | 37 | 63 | 0.370 | 0.282-0.468 | 85.1 | 33.5 | 941770 |
| `8621445` | simple-heuristics | 50 | 43 | 7 | 0.860 | 0.738-0.930 | 42.9 | 21.9 | 1808457 |
| `8621445` | max-damage | 50 | 50 | 0 | 1.000 | 0.929-1.000 | 34.0 | 17.9 | 1911997 |

SimpleHeuristics stayed at 0.860, above 0.85. Max-damage stayed at
1.000, above 0.95. The SimpleHeuristics interval still includes
values under 0.85. No public ladder game was played.

## Engine-state mapper screens, 2026-12-28

Date: 2026-12-28. Control is `6bfe1d3`. Learning was off. Live search
stayed 12 worlds at 400 ms. Games were `gen6randombattle` on a
loopback Showdown server. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. There were no ties. The interval is the same 95% Wilson
interval as the tables above. These screens are not a champion
remeasure, and none cleared 55%.

The audit found that every mapped Pokémon had `weight_kg` 0, so Low
Kick and Grass Knot were 20 BP. Our moveset was also cut to the
current request, pivot requests left `force_switch` false, fainted
Megas were dropped, Hidden Power engine ids did not map back to
Showdown, and the unrevealed pad pool treated mega formes as separate
bench Pokémon.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| `b086271` mapper | Foul Play | 30 | 10 | 20 | 0.333 | 0.192-0.512 | 61.0 |
| `d31f11b` legal pad | Foul Play | 30 | 12 | 18 | 0.400 | 0.246-0.577 | 62.2 |
| `94dc368` hidden teams | Foul Play | 30 | 16 | 14 | 0.533 | 0.361-0.698 | 59.8 |
| `94dc368` hidden teams | Foul Play | 50 | 21 | 29 | 0.420 | 0.294-0.558 | 67.7 |

The 50-game hidden-team row is the 16-14 sample plus the next 20
games, which finished 5-15. Hidden teams stay off. The live chooser
keeps the mapper and legal-pad fixes. A 100-game confirmation was not
run. Local gates were not replayed. No public ladder game was played.

## Mega-set screens, 2026-12-28

Date: 2026-12-28. Control is `e22cdea`. Learning was off. Live search
stayed 12 worlds at 400 ms. Games were `gen6randombattle` on a
loopback Showdown server. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. There were no ties. The interval is the same 95% Wilson
interval as the tables above. These 30-game rows are screens, not a
champion remeasure. None cleared 55%.

The live generator writes a mega forme as the base species, often at
the mega set's lower level. Search had been filling the base set, so a
level-78 Manectric was modeled as Choice Specs. Public level, a
revealed stone, or Dragon Ascent now selects the mega pin. Until a
mega is revealed, one unrevealed pad can hold that unused stone. The
engine id stays the battle species so Mega Evolution can still happen.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: |
| `e5abaa5` mega lookup | Foul Play | 30 | 14 | 16 | 0.467 | 0.302-0.639 | 128.1 |
| `779fcdc` pad mega | Foul Play | 30 | 15 | 15 | 0.500 | 0.332-0.668 | 152.3 |
| `779fcdc` at 800 ms/world | Foul Play | 30 | 13 | 17 | 0.433 | 0.274-0.608 | 248.0 |
| `5b266f8` visit share | Foul Play | 30 | 9 | 21 | 0.300 | 0.167-0.479 | |
| `df799c0` item/ability roles | Foul Play | 30 | 14 | 16 | 0.467 | 0.302-0.639 | |

The pad-mega sample averaged 38.1 turns and 2,685,051 summed root
visits per turn. Visit share and the 800 ms budget were reverted or
left off. Item and ability conditioning was reverted. The live chooser
keeps the mega lookup and the pad-mega fill, still at 400 ms and visit
averages. A 20-game local sample on that build finished 19-1 versus
max-damage (0.950, 0.764-0.991) and 17-3 versus SimpleHeuristics
(0.850, 0.640-0.948). Those 20-game intervals are wide. A 100-game
confirmation was not run. No public ladder game was played.

## Item and level screens, 2026-12-28

Date: 2026-12-28. Start build is `aac0022`. Learning was off. Live
search stayed 12 worlds at 400 ms. Games were `gen6randombattle` on a
loopback Showdown server. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Both sides used
poke-engine 0.0.48 built with the gen6 feature. Foul Play was not
vendored. There were no ties or `|error|` lines. The interval is the
same 95% Wilson interval as the tables above.

A 10-game diagnosis on `aac0022` finished 2-8. All 272 decisions used
native MCTS. There were no fallbacks, exceptions, or rejected orders.
Mega Evolution was legal on 5 turns and used on 4. Our switch share
was 94 of 272 decisions. The live state matched our Showdown request
for stats, HP, and held items, except when the request item was `""`.
After Knock Off or a consumed White Herb, Sitrus Berry, or Life Orb,
the mapper treated that empty string as hidden and put the set item
back on. A second leak kept the previous opponent's item hint, such as
Porygon2 Eviolite, on the next active. Opponent stats also used the
pre-mega set level. A stone holder is generated at the mega forme
level, so Gardevoir at L78 was given L81 stats.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `aac0022` diagnosis | Foul Play | 10 | 2 | 8 | 0.200 | 0.057-0.510 | — | — | — |
| `2bcfb04` empty item | Foul Play | 30 | 10 | 20 | 0.333 | 0.192-0.512 | 123.0 | 30.8 | 1604592 |
| `5cab90e` item hint | Foul Play | 30 | 13 | 17 | 0.433 | 0.274-0.608 | 131.6 | 33.2 | 1695976 |
| `b3c716f` revealed level | Foul Play | 30 | 16 | 14 | 0.533 | 0.361-0.698 | 129.0 | 33.0 | 1782514 |
| `b3c716f` revealed level | Foul Play | 50 | 25 | 25 | 0.500 | 0.366-0.634 | 132.5 | 34.4 | 1830968 |
| `d3f030f` mega set | Foul Play | 30 | 10 | 20 | 0.333 | 0.192-0.512 | 139.3 | 37.1 | 1832706 |
| `42aa875` mega stone | Foul Play | 30 | 14 | 16 | 0.467 | 0.302-0.639 | 118.1 | 31.5 | 1992389 |

The 50-game revealed-level row is the 16-14 sample plus the next 20
games, which finished 9-11. Combined means are weighted by games. The
two mega-set screens stayed at
or under 48% and were reverted. The live chooser keeps the empty-item,
per-species item hint, and revealed-level fixes. None of these screens
cleared 55%. A 100-game confirmation was not run. Local gates were not
replayed. No public ladder game was played.

## Combined item, level, and mega-set screen, 2026-12-28

Date: 2026-12-28. The build is `300f04f`, which keeps the empty-item,
per-species hint, and revealed-level fixes from `a97a3b7` together with
mega-set lookup and the unused pad stone. Learning was off. Live search
stayed 12 worlds at 400 ms. Games were `gen6randombattle` on a
loopback Showdown server. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. There were no ties. The interval is the same 95% Wilson
interval as the tables above.

Before this screen, revealed Hidden Power ids were compared with
engine ids, and a level-65 Rayquaza did not count as the team's mega.
Those two mapping bugs were fixed in `300f04f`.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `300f04f` combined | Foul Play | 50 | 25 | 25 | 0.500 | 0.366-0.634 | 148.0 | 31.0 | 1924227 |

The 50-game row is 25-25, short of 28 wins. A 100-game confirmation
and the 200-game local gates were not run. No public ladder game was
played.

## Forme, Transform, and damage screens, 2026-12-28

Date: 2026-12-28. Start build is `a97a3b7`. Learning was off. Live
search stayed 12 worlds at 400 ms except on the two pooled-world
screens. Games were `gen6randombattle` on a loopback Showdown server.
Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Both sides used
poke-engine 0.0.48 built with the gen6 feature. Foul Play was not
vendored. There were no ties. The interval is the same 95% Wilson
interval as the tables above. These 30-game rows are screens, not a
champion remeasure.

poke-env 0.17.0 keeps `pokemon.species` on the pre-mega name after
`|-mega|`, `|detailschange|`, and `|-formechange|`. Native search now
sends the live forme id, mega flag, typing, and weight. A transformed
Ditto copies the target's stats, except HP, plus the copied moves,
types, ability, and boosts. Damage inference uses the current slot's
move on the last completed turn. An empty or missing item stays empty
in the public state.

A logged forme is applied only to the active Pokemon, and only when it
shares that Pokemon's base species. Without those two checks, a bench
member or the next switch-in inherited the previous Mega id.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `a97a3b7` control | Foul Play | 30 | 15 | 15 | 0.500 | 0.332-0.668 | 76.5 | 1867274 |
| `420e254` forme map | Foul Play | 30 | 9 | 21 | 0.300 | 0.167-0.479 | 116.5 | 1728115 |
| `f9cb338` pooled worlds | Foul Play | 30 | 14 | 16 | 0.467 | 0.302-0.639 | 152.1 | 1756402 |
| `105a247` 12 x 400 ms | Foul Play | 30 | 11 | 19 | 0.367 | 0.219-0.545 | 127.3 | 1742395 |
| `5d04463` active forme | Foul Play | 30 | 15 | 15 | 0.500 | 0.332-0.668 | 130.6 | 2152309 |
| `22938e5` pooled retry | Foul Play | 30 | 10 | 20 | 0.333 | 0.192-0.512 | 124.0 | 1828279 |
| `3d7b772` Mega stone | Foul Play | 30 | 11 | 19 | 0.367 | 0.219-0.545 | 112.3 | 1956315 |

The `420e254` and `105a247` rows still leaked a logged Mega id onto a
later active. The pooled-world rows finished 14-16 and 10-20 and were
reverted. Visit-average aggregation stayed in place. `5d04463` matched
the same-session `a97a3b7` control at 15-15. `3d7b772` keeps the forme,
Transform, damage, and empty-item fixes, and reads the Mega Stone from
the last Showdown field. Its 30-game interval overlaps the control.
The two mapper screens after the leak fix, `5d04463` and `3d7b772`,
won 26 of 60 (0.433, 0.316-0.559). That combined interval also overlaps
the control. No screen cleared 55%. A 100-game confirmation was not
run. The 200-game local gates were not replayed. No public ladder game
was played.

The `3d7b772` records averaged 32.4 protocol turns. Mean seconds per
game are the summed game timers divided by finished games, with two
challenge loops running at once.

## Rebased Ditto item screen, 2026-12-28

Date: 2026-12-28. The build is `ba5bd8d`, rebased onto `d8fb8b7`.
A transformed Ditto keeps its own held item. Transform still copies
stats, moves, types, ability, and boosts. Learning was off. Live
search stayed 12 worlds at 400 ms. Games were `gen6randombattle` on a
loopback Showdown server. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. There were no ties. The interval is the same 95% Wilson
interval as the tables above.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `ba5bd8d` rebased | Foul Play | 30 | 11 | 19 | 0.367 | 0.219-0.545 | 161.7 | 36.3 | 1975772 |

The 30-game row finished 11-19. The interval overlaps the earlier
15-15 control. This screen did not clear 55%. A 100-game confirmation
was not run. The 200-game local gates were not replayed. No public
ladder game was played. Mean turns are protocol `|turn|` counts from
the saved records.

## Matched Foul Play A/B, 2026-12-28

Date: 2026-12-28. One session compared `d8fb8b7` with `56b1230`.
The two builds alternated, and the first player in each pair also
alternated. Games were one at a time on a loopback Showdown server.
The local challenge path does not accept a battle seed, so each game
drew its own random teams. Foul Play was an external process at
commit `8f541f80f91f960603673796559f796b10ccf0fb`, with
`search-time-ms 800`, `search-parallelism 2`, and `search-threads 1`.
Foul Play was not vendored. Learning was off. Live search stayed 12
worlds at 400 ms. There were no ties or unfinished games. The
interval is the same 95% Wilson interval as the tables above.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `d8fb8b7` | Foul Play | 50 | 23 | 27 | 0.460 | 0.330-0.596 | 80.3 | 28.5 |
| `56b1230` | Foul Play | 50 | 29 | 21 | 0.580 | 0.442-0.706 | 105.7 | 31.6 |

`56b1230` won 29 games and `d8fb8b7` won 23. The intervals overlap,
so this A/B is a screen, not a confirmed gain. The `56b1230` interval
still includes values under 0.55. The ablation screens were not run.
A 100-game confirmation was not run. The 200-game local gates were
not replayed. No public ladder game was played. Mean turns are the
client battle turn at the end of each game.

## Per-Pokemon forme screen, 2026-12-29

Date: 2026-12-29. The build is `6be96f0`. Forme tracking is keyed on
each Pokemon, Mega formes stay for the battle, and other formes clear
when that Pokemon switches. Pokedex and replay-log lookups are cached.
On one fixed position, mean visits over 6 searches were 54,520,167
before the cache and 58,165,667 after it. Learning was off. Live
search stayed 12 worlds at 400 ms. Foul Play was an external process
at commit `8f541f80f91f960603673796559f796b10ccf0fb`, with
`search-time-ms 800`, `search-parallelism 2`, and `search-threads 1`.
Foul Play was not vendored. There were no ties. The interval is the
same 95% Wilson interval as the tables above.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `6be96f0` | Foul Play | 30 | 11 | 19 | 0.367 | 0.219-0.545 | 101.0 | 29.3 | 2007766 |

The 30-game sanity screen finished 11-19. That is below the 29-21
A/B row for `56b1230`, and the intervals overlap. This screen does
not confirm the earlier A/B point estimate. A 100-game confirmation
was not run. No public ladder game was played. Mean turns are
protocol `|turn|` counts from the saved records.

## Merged main confirmation, 2026-12-29

Date: 2026-12-29. The build is `15369d3`, the merge of PR #18 on
`main`. The cache bound and the `|replace|` mapper were not loaded
for these games. Learning was off. Live search stayed 12 worlds at
400 ms. Games were `gen6randombattle` on a loopback Showdown server,
one game at a time. Foul Play was an external process at commit
`8f541f80f91f960603673796559f796b10ccf0fb`, with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`. Foul Play was not
vendored. There were no ties or unfinished games. The interval is
the same 95% Wilson interval as the tables above.

| Build | Opponent | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `15369d3` | Foul Play | 100 | 37 | 63 | 0.370 | 0.282-0.468 | 84.7 | 32.5 | 2854000 |

The confirmation finished 37-63. The interval sits below 0.55, so
the README win-rate claim is unchanged. Mean turns are protocol
`|turn|` counts from the 100 saved records. Mean visits are the mean
of each game's mean visits per decision. No public ladder game was
played.

The 63 losses have three common patterns. A Pokemon that was
poisoned, burned, paralyzed, frozen, or asleep from a move fainted
in 51 losses and 17 wins. One opposing Pokemon was the last mover
before at least three of our faints in 40 losses and 4 wins. We were
down to two Pokemon while the opponent still had four or more in 37
losses and 1 win.

The highest-leverage fix is to stop treating Recover, Roost, Wish,
Protect, and similar passive turns as progress when the opponent is
free to attack. Losses used those moves on 342 of 2357 decisions
(0.15). Wins used them on 101 of 1361 decisions (0.07). A streak of
four or more passive turns happened in 15 losses and 1 win. In
`battle-gen6randombattle-459`, Xatu chose Roost for more than ten
turns against Lickilicky and Starmie then chose Recover for more
than ten turns against Seismitoad, with search scores staying near
0.35. That fix is not in this change.

## Complete opponent sets, 2026-12-29

[Diagnosis, decisions and ranked follow-ups](analysis/joint-sets.md) · [Game results in play order](results/joint-sets.csv)

| Build | Opponent | Games | Wins | Losses | Win rate | Wilson 95% CI | Mean s/game | Mean turns/game | Mean visits/turn |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |
| `9aed221` | Foul Play | 50 | 17 | 33 | 0.340 | 0.224–0.478 | 143.54 | 29.72 | 1,194,636 |
| `105256c` joint sets | Foul Play | 50 | 27 | 23 | 0.540 | 0.404–0.670 | 181.67 | 38.92 | 1,204,327 |

A single session alternated control then challenger 50 times with fresh
random teams, one game at a time. Four diagnostic games and one preflight
with a result parser error preceded the run. No games were dropped from
the session. There were no ties or protocol errors. All 3,865 recorded
decisions returned 12 nonempty searches.

Loopback Showdown `f81cfd08` ran `gen6randombattle` with local guests.
One external Foul Play process at `8f541f80` used `--search-time-ms 800
--search-parallelism 2 --search-threads 1`. Both bots used the same Gen 6
build of poke-engine 0.0.48. Each geonbubot process used three workers
on a host with a two-CPU quota, 12 × 400 ms, visit averages, status clocks
on, learning and hidden-team filtering off. The challenger enabled
`GeonbuPlayer(joint_sets=True)`.

Seconds run from challenge through completion. The CSV's
`mean_mcts_seconds` includes state construction. Turns count protocol
turns. Visits/turn averages each game's mean summed root visits per
recorded decision including replacements. Pooling decisions gives
1,171,393 vs 1,082,785. The challenger remains opt-in. No public ladder
games or 200-game readiness gates were run.

## Joint-set confirmation, seed, and budget sweep, 2026-12-30

[Game results in play order](results/joint-sets-confirm.csv)

| Build | Opponent | Games | Wins | Losses | Win rate | Wilson 95% CI | Mean s/game | Mean game p50 s | Mean game p95 s | Workers |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `c62f33f` control, legacy 12 × 400 ms | Foul Play | 100 | 48 | 52 | 0.480 | 0.385–0.577 | 96.0 | 2.445 | 2.967 | 4 |
| `c62f33f` joint sets, legacy 12 × 400 ms | Foul Play | 100 | 57 | 43 | 0.570 | 0.472–0.663 | 102.2 | 2.440 | 2.921 | 4 |

A single session alternated control then joint sets, then the reverse on
the next pair, 100 times, one game at a time, against one external Foul
Play process at `8f541f80` with `--search-time-ms 800 --search-parallelism
2 --search-threads 1`. Both arms used the legacy 12 worlds at 400 ms and the same
four-worker pool. There were no ties or unfinished games. Joint sets won
9 more games than the control. The mean of each game's p95 decision time
did not rise. The pre-registered gate was at least 8 extra wins with no
p95 regression, so `GeonbuPlayer` now samples complete opponent sets by
default. `--no-joint-sets` restores the previous sampler. The 57-43
result, Wilson 95% CI 0.472–0.663, is competitive with Foul Play. The
two-proportion comparison with the 48-52 control is p≈0.20, so this is
not a confirmed improvement over the previous sampler. It is
not a claim that this build beats Foul Play. That claim waits until a
second 100-game confirmation on `main` holds above 0.55. Decision times
are the mean of each game's p50 and p95, because the session stored those
per game rather than every decision. No public ladder games were played.

The offline comparisons below are provisional. `_oracle` called
`search_position` without `joint_sets`, so `data/suite/oracle.jsonl` is
the majority vote of the old sampler. The budget sweep, the seed-turn
test, and the visit-share result all scored against that oracle.

The offline suite of 150 positions compared the live seed
`battle_tag:key` with `battle_tag:key:turn`, both using joint sets at
12 × 400 ms. Provisional agreement with the non-joint majority oracle
was 0.713 without the turn and 0.693 with it. The two seeds chose
different moves on 5 positions. The live seed stays `battle_tag:key`.

The same suite then scored budget shapes on the joint-set baseline.
Provisional agreement is with that non-joint oracle. Times are wall
seconds per position.

| Arm | Agreement | p50 s | p95 s | Mean s |
| --- | ---: | ---: | ---: | ---: |
| 12 × 400 ms, score average | 0.720 | 2.175 | 2.689 | 2.146 |
| 6 × 800 ms, score average | 0.747 | 2.360 | 2.705 | 2.310 |
| 4 × 800 ms, score average | 0.733 | 1.278 | 1.518 | 1.253 |
| 8 × 600 ms, score average | 0.733 | 1.960 | 2.146 | 1.905 |
| 12 × 400 ms, visit share | 0.707 | 2.689 | 3.084 | 2.632 |
| 6 × 800 ms, visit share | 0.727 | 2.574 | 2.782 | 2.489 |
| 4 × 800 ms, visit share | 0.713 | 1.410 | 1.554 | 1.374 |
| 8 × 600 ms, visit share | 0.720 | 2.301 | 2.604 | 2.246 |

Visit share weights each world's root visits by that world's sample
probability and picks the largest share. On every shape the provisional
agreement with the non-joint oracle was lower than the score average.
Those provisional numbers are superseded by the joint-oracle rerun below.

## Joint oracle, rebuilt suite, and budget confirmation

The forced-switch replay had stopped at our faint, and every rebuilt
position used the synthetic tag `battle-gen6randombattle-suite`. After
replaying through the recorded request and restoring each row's battle
tag, the same 150 positions were rebuilt from the same records. The
sample itself did not change. Rebuilt state changed on all 19
forced-switch positions: p004, p011, p018, p020, p039, p050, p053, p059,
p069, p083, p085, p086, p089, p104, p107, p124, p128, p130, and p133.
The opponent identity or faint status changed on p020 (Raichu to
Latios-Mega), p083 (Darkrai still up to fainted), and p086 (Mewtwo still
up to fainted). Every position's battle tag changed from the synthetic
tag to the recorded tag. A later fix keeps an opponent switch that has
no `[from]` tag, so p083 now ends on Accelgor and p086 now ends on
Pangoro. A later boundary stops at the first replacement switch after
`|upkeep|`, so those opponent replacements stay hidden. The recomputed
joint-oracle labels are `electivire` for p083 and `azelf` for p086.
Each oracle row stores a fingerprint of the rebuilt state and the
sampler mode. `--limit` recomputes only the requested positions and
keeps the other current rows. A non-joint sweep fails until
`oracle.jsonl` is regenerated with current fingerprints.

`data/suite/oracle-joint.jsonl` regenerates the majority oracle with
joint sets, 24 worlds at 4000 ms, and three seeds. 37 of 150 oracle
labels differ from the earlier non-joint oracle: p012, p022, p023, p024,
p025, p031, p036, p038, p039, p040, p041, p043, p044, p045, p062, p063,
p068, p077, p083, p086, p090, p092, p095, p099, p101, p105, p106, p107,
p110, p114, p115, p122, p134, p135, p139, p145, and p149.

Agreement below is with `oracle-joint.jsonl`. Times are wall seconds.

| Arm | Agreement | p50 s | p95 s | Mean s |
| --- | ---: | ---: | ---: | ---: |
| 12 × 400 ms, score average | 0.827 | 2.722 | 3.224 | 2.653 |
| 6 × 800 ms, score average | 0.847 | 2.596 | 2.819 | 2.506 |
| 4 × 800 ms, score average | 0.873 | 1.432 | 1.584 | 1.493 |
| 8 × 600 ms, score average | 0.847 | 2.362 | 2.629 | 2.290 |
| 12 × 400 ms, visit share | 0.767 | 2.752 | 3.219 | 2.671 |
| 6 × 800 ms, visit share | 0.820 | 2.596 | 2.818 | 2.580 |
| 4 × 800 ms, visit share | 0.840 | 1.424 | 1.559 | 1.381 |
| 8 × 600 ms, visit share | 0.813 | 2.327 | 2.636 | 2.272 |

The seed comparison at 12 × 400 ms agreed with the joint oracle on 0.800
of positions both without the turn and with it. The two seeds chose
different moves on 8 positions. The live seed stays `battle_tag:key`.
Visit share agreed less often than the score average on every shape.

[Budget games in play order](results/budget-4x800.csv) · [Main confirmation in play order](results/main-confirm-100.csv)

| Build | Opponent | Games | Wins | Losses | Win rate | Wilson 95% CI | Mean s/game | Mean game p50 s | Mean game p95 s | Workers |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| legacy 12 × 400 ms | Foul Play | 100 | 45 | 55 | 0.450 | 0.356–0.548 | 86.8 | 2.046 | 2.206 | 4 |
| 4 × 800 ms | Foul Play | 100 | 58 | 42 | 0.580 | 0.482–0.672 | 76.8 | 1.180 | 1.287 | 4 |
| `main` joint sets, legacy 12 × 400 ms | Foul Play | 100 | 46 | 54 | 0.460 | 0.366–0.557 | 98.0 | 2.045 | 2.230 | 4 |

The budget session alternated 12 × 400 ms and 4 × 800 ms, one game at a
time, with joint sets on, against Foul Play at `8f541f80` with
`--search-time-ms 800 --search-parallelism 2 --search-threads 1`.
4 × 800 ms won 13 more games, and its mean game p95 decision time was
lower. The two-proportion comparison of 58-42 against 45-55 is p≈0.066.
Both arms used a four-worker pool. The gate was at least 8 extra wins
with no p95 regression, so live search is now 4 worlds at 800 ms. The separate 100-game
confirmation of `main` went 46-54. That does not hold above 0.55, so the
earlier 57-43 remains competitive with Foul Play and is not a claim that
this build beats it. No public ladder games were played.

## Live 4 × 800 ms confirmation and two-worker parity

[Confirmation games](results/main-4x800-confirm.csv) · [Two-worker games](results/parity-2workers.csv)

| Build | Opponent | Games | Wins | Losses | Win rate | Wilson 95% CI | Mean s/game | Mean game p50 s | Mean game p95 s | Workers |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| `f5e0812` live 4 × 800 ms | Foul Play | 100 | 48 | 52 | 0.480 | 0.385–0.577 | 79.7 | 1.188 | 1.292 | 4 |
| 4 × 800 ms, two workers | Foul Play | 100 | 49 | 51 | 0.490 | 0.394–0.587 | 91.3 | 2.109 | 2.213 | 2 |

Both sessions played `gen6randombattle` against external Foul Play at
`8f541f80` with `--search-time-ms 800 --search-parallelism 2
--search-threads 1`, one game at a time, with joint sets on. The live
confirmation used the default four-worker pool. The parity arm kept
4 worlds at 800 ms and used two workers, so each decision took two
waves. The two-worker arm went 49-51, one win from the four-worker
confirmation, and its decision times were higher. It is not much weaker
on wins. It is a compute-matched result only in worker count: Foul Play
used two search processes, and this arm used two search workers. No
public ladder games were played.

The two 4 × 800 ms Foul Play samples together are 58 + 48 = 106 wins in
200 games, a win rate of 0.530 and a Wilson 95% interval of
0.461–0.598. That pooled interval includes 0.50. It does not show that
4 × 800 ms beats Foul Play.

## Time scaling, not compute-matched

[4 × 1600 ms games](results/scale-4x1600.csv) · [4 × 3200 ms games](results/scale-4x3200.csv)

| Search | Opponent | Games | Wins | Losses | Win rate | Wilson 95% CI | Mean s/game | Mean game p50 s | Mean game p95 s | Workers |
| --- | --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 4 × 800 ms | Foul Play | 100 | 48 | 52 | 0.480 | 0.385–0.577 | 79.7 | 1.188 | 1.292 | 4 |
| 4 × 1600 ms | Foul Play | 100 | 53 | 47 | 0.530 | 0.433–0.625 | 92.4 | 2.145 | 2.267 | 4 |
| 4 × 3200 ms | Foul Play | 100 | 44 | 56 | 0.440 | 0.347–0.538 | 164.8 | 4.114 | 4.395 | 4 |

The 4 × 800 ms row reuses the live confirmation above. The longer arms
kept 4 worlds and the default four-worker pool, and only increased the
time per world. Foul Play stayed at 800 ms, so these rows are not
compute-matched. Win rate did not rise steadily with think time:
0.480, then 0.530, then 0.440. Extra search time is not a reliable
ladder lever on this sample. No public ladder games were played.

## Draft PRs 22 and 24 on the joint oracle

Both drafts conflict with current `main` in `player.py`, `cli.py`,
`native.py`, and `test_cli.py`. The conflicts are the joint-set default
and the search flags added after those branches. Local copies were
merged onto this branch for measurement only. Neither draft branch was
changed or pushed.

The suite used 4 worlds at 800 ms, joint sets, and `oracle-joint.jsonl`.

| Build | Agreement | p50 s | p95 s | Mean s |
| --- | ---: | ---: | ---: | ---: |
| current branch | 0.887 | 1.198 | 1.296 | 1.154 |
| PR 22 local copy, `sample_teams` | 0.847 | 1.178 | 1.274 | 1.137 |
| PR 24 local copy, `sample_teams` and identity evidence | 0.840 | 1.169 | 1.258 | 1.129 |

PR 22 still adds hidden-team sampling that `main` does not have. PR 24
still adds Mega and Illusion evidence plus the Shedinja HP and PP
corrections. On this suite neither local copy agreed with the joint
oracle as often as the current branch. No live screen was run after
these suite results.
