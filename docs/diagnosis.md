# Search diagnosis, 2026-12-17

Measured on the player at `0e7d938` (damage rolls, battle book, opponent
switches in the Python tree) against poke-env's SimpleHeuristics, on a
local gen6randombattle server. Search budget 3000 ms. No public ladder
games.

## What 3 seconds actually buys

40 games, 15 wins and 25 losses. 978 decisions. MaxDamage fallback was
called 0 times.

| Source | Decisions | Median wall | Median `generate_instructions` calls |
| --- | ---: | ---: | ---: |
| engine-depth-2 | 597 | 474.5 ms | 1008 |
| net (engine search did not return) | 300 | 0.3 ms | 0 |
| engine-depth-3 | 51 | 2086.9 ms | 7356 |
| engine-depth-4 | 29 | 125.4 ms | 556 |
| engine-depth-1 | 1 | 3000.4 ms | 3075 |

Across all 978 decisions the median wall time was 336.5 ms (p90 1162.3,
max 3001.3). The median call count was 812 (p90 1920, max 11971). 32
decisions ran at least 2900 ms. 200 decisions made zero
`generate_instructions` calls; that count matches switch-only turns,
which the Python search refuses because the engine path requires a move.

A separate microbench of `generate_instructions` on one Charizard versus
Blastoise state did 200 calls in 0.006 s, 30,997 calls/s. At that rate,
812 calls are about 26 ms of engine time. The median decision took
336.5 ms, so the Python tree around those calls is the bottleneck, not
the Rust damage routine.

`poke_engine.mcts` on a 4-move Charizard versus Blastoise state, 200 ms
budget, 1 thread, returned 1,660,000 iterations. The same call with
Charizardite X and mega choices, 250 ms budget, returned 1,576,000
iterations. That is the search the Python expectiminimax is not using.

## Why the losses look like they do

A second sample of 12 games finished 4-8. The 8 losses were saved and
read. `tag_log` marked 4 of the 8 `lost-to-hazards`. None of the 8 logs
contain a `-mega` line.

Counted from those logs, our side (the challenger) switched more than
SimpleHeuristics in every loss. The worst was 17 of our switches against
5 of theirs over 26 turns: Pidgeot U-turned into Reuniclus and back,
including after Stealth Rock was up, and ate the rock chip on the way
in. Other losses are the active Pokémon staying in on a move that knocks
it out (Feraligatr on Moonblast, Jirachi on Earthquake, Lumineon on
Giga Drain) or clicking Rock Polish at 11 HP.

Knock Off appears in 5 of the 8 logs. The engine does remove the item:
a scripted Knock Off into Leftovers produced `ChangeItem LEFTOVERS ->
NONE`. The live state builder still defaults many Pokémon to Leftovers,
so the search heals Pokémon that are not holding it and prices Knock Off
as the boosted hit after the item is gone.

## What to change, and what not to

The opponent-switch weights added in `0e7d938` sit in this shallow
Python tree. The 100-game SimpleHeuristics rate after that change was
0.360 (interval 0.273-0.458), against 0.460 (0.392-0.529) on the
previous 200-game run. The intervals overlap, and the point estimate
went down. Those weights do not stay as the main search.

The replacement is native MCTS on a state that has the real party, the
real item (or none), hazards with spike layers, and mega choices
(`move-mega` when the item is a mega stone). The Python value net is
not a callback the Rust rollout accepts, so it stays a fallback, not a
leaf inside that tree.

## What was tried after this note

Native MCTS as the live chooser, 20 games against SimpleHeuristics:
4-16, win rate 0.200, interval 0.081-0.416, 960 seconds. It is not the
live chooser.

Exact damage as the whole move picker (`f3afb8f`), 200 games: 169-31
against random-legal (0.845, 0.788-0.889), 162-38 against max-damage
(0.810, 0.750-0.858), 72-128 against SimpleHeuristics (0.360,
0.297-0.429). The SimpleHeuristics interval does not overlap the
previous 200-game run's 0.392-0.529. Opponent stats were missing
(all `None`) while ours were real, so the first version of that calc
was on two different scales. After scaling both sides from base stats
onto a 100 HP bar, the 200-game result was still the one above.

The damaging-move half of that chooser was removed. Hazards, hazard
removal, setup at full HP, and the terrible-matchup switch stay in
front of the Python search. A 40-game check of that hybrid was 19-21
(0.475, 0.329-0.625) in 588 seconds. That interval overlaps 0.46. It
is not a gate measurement.

## Protect overuse, 2026-12-24

The 2026-12-23 Foul Play losses clicked Protect 67 times. Live
loopback custom games on this Showdown pin show that poke-env
`protect_counter` tracks consecutive Protect, resets on `[still]`,
resets on another move, and resets on switch. `native.py` copies that
integer into `side_conditions.protect`. poke-engine gen6 then applies
the 1/3 consecutive-success rule. The counter path is not the missing
piece.

A 200-250 ms MCTS probe on synthetic Gliscor positions did not make
Protect the stall loop by itself. Against Trevenant, Toxic was first
with Poison Heal, with Leftovers, and with a Substitute up. Against
Weavile, Protect was first at 40 HP and also at full HP, including
after one successful Protect (`protect=1`, average 0.0332 against
Earthquake 0.0257). Search can still rank Protect first when it
expects a heavy hit. That is an evaluation result on those positions,
not a dropped counter.

No Protect penalty was added. The next experiment is to take each
Protect click from the 69 Foul Play losses, rebuild the native state
with the live `protect_counter`, and record whether Protect is still
the twelve-world argmax at 400 ms. If it is, the follow-up is the
engine's attack-versus-Protect score on those positions, not a new
counter field.

## Protect replay, 2026-12-25

The 2026-12-23 loss logs were not in this sandbox, so a fresh local
sample was collected on `0aea8f0`. Learning was off. The chooser
searched 12 worlds at 400 ms. Foul Play was an external process at
commit `8f541f80f91f960603673796559f796b10ccf0fb` with
`search-time-ms 800`, `search-parallelism 2`, and `search-threads 1`.
Collection stopped at the 35-minute wall: 15 games, 12 wins and 3
losses, 2376 seconds. Protect was legal on 41 decisions and clicked
twice. One click was in a win (Audino-Mega versus Cresselia, turn 29,
80% HP, `protect_counter` 0). One click was in a loss (Whiscash versus
Tangrowth, turn 12, 58% HP, `protect_counter` 0). Both next turns had
`protect_counter` 1 and `side_conditions.protect` 1, and the search
switched instead of clicking Protect again. Live opponent
`protect_counter` values 0, 1, and 2 matched `side_conditions.protect`
on every recorded decision.

Both live Protect clicks were replayed through the same twelve-world
400 ms search.

| Position | Live counter | Replay argmax | Protect | #2 | Margin | Worlds preferring Protect |
| --- | ---: | --- | ---: | --- | ---: | ---: |
| Audino-Mega vs Cresselia, 80% HP, win | 0 | Protect | 0.2861 | Wish 0.2777 | 0.0085 | 11 / 12 |
| Whiscash vs Tangrowth, 58% HP, loss | 0 | Protect | 0.4521 | Scald 0.4454 | 0.0067 | 7 / 12 |

Protect stayed the argmax on both clicks. The margins are small. On
the loss, 5 of 12 worlds preferred another line, so the mean is not
one broken world. After those clicks the live search did not keep
Protect at `protect_counter` 1.

A curated twelve-world 400 ms pass on synthetic stall positions, with
the same counter mapping:

| Position | Argmax | Protect score | Worlds preferring Protect |
| --- | --- | ---: | ---: |
| Gliscor vs Weavile, full HP, protect=0 | Substitute 0.0689 | 0.0657 | 1 / 12 |
| Gliscor vs Weavile, full HP, protect=1 | Substitute 0.0656 | 0.0465 | 0 / 12 |
| Gliscor vs Weavile, 40% HP, protect=0 | Protect 0.0035 | 0.0035 | 12 / 12 |
| Gliscor vs Weavile, 40% HP, protect=1 | Protect 0.0023 | 0.0023 | 12 / 12 |
| Gliscor vs Trevenant, full HP | Substitute 0.5443 | 0.4963 | 0 / 12 |
| Ferrothorn vs Infernape, 70% HP | Protect 0.0030 | 0.0030 | 12 / 12 |
| Alomomola vs Haxorus, 55% HP | Scald 0.1387 | 0.0783 | 1 / 12 |
| Vaporeon vs Raikou, 45% HP | Protect 0.0035 | 0.0035 | 12 / 12 |

The 2026-12-24 single-world note had Protect first for Gliscor versus
Weavile at full HP. The twelve-world pass does not. Protect still
wins at 40% HP, including at `protect=1`, because Ice Shard is a
heavy hit and a successful Protect keeps the HP. That is the engine
score on a losing matchup, not a dropped counter.

State checks on this build:

- `_side` copies `protect_counter` from whichever active Pokémon is
  passed in. A unit battle with our counter 2 and the opponent
  counter 3 produced `side_conditions.protect` 2 and 3.
- poke-engine gen6 consecutive Protect success mass was 1, 1/3, 1/9,
  1/27 at counters 0 through 3. Earthquake and a switch both wrote
  `Protect: -1`.
- Poison Heal, Toxic Orb, Leftovers, Leech Seed, and Substitute were
  present on the mapped state and produced the matching residual or
  block instructions. Wish still defaults to `(0, 0)` because
  `native.py` does not set `Side.wish`.
- Detect uses the Protect volatile and the consecutive counter.
  King's Shield applies `KINGSSHIELD` and, in this gen6 build, Ice
  Shard still damaged the user. That is an engine gap, not a
  `native.py` mapping miss.

No Protect penalty was added. Heal-into-attack pairs in this sample
were 33 in the 12 wins and 0 in the 3 losses. Foul Play's first setup
turn was unpunished in 4 of 9 wins that saw setup and 1 of 2 losses
that saw setup.

The next experiment is one falsifiable check. Hypothesis: when
Protect is the twelve-world argmax, the opponent root line with the
most visits is a damaging move that Protect blocks, and replacing
that predicted line with the opponent's best status or setup move
drops Protect below the best attack. Code surface:
`src/geonbubot/eval/protect_replay.py` plus the opponent visit map
already returned by `mcts_pick`. Gate: on the two live Protect
clicks and the curated Protect-argmax rows above, at least 80% have
a damaging opponent root move, and the forced status/setup
replacement flips Protect off the top line on at least 80% of those
same rows. If that fails, the remaining gap is the leaf evaluation,
not the opponent model and not a new counter field.

## Opponent root line, 2026-12-26

`_search_one` now returns the opponent visit map from `mcts` `s2`.
`protect_replay.world_search` keeps those visits and records the
top-visit opponent move, visit share, total visits, and whether that
line is damaging, status, setup, or a switch. Live `mcts_pick` still
chooses from the same averaged scores.

The 2026-12-25 JSONL live rows (Audino-Mega versus Cresselia, 80% HP;
Whiscash versus Tangrowth, 58% HP) stayed gitignored and were not in
this sandbox. Real live rows in this check: 0. No synthetic stand-in
for those two clicks was scored. The four curated Protect-argmax
rows from the table above were rebuilt as synthetic stall positions
with no living bench, twelve worlds, and 400 ms per world. Each
fixture carries the species base stats from the gen6 pokedex, so
`native._numbers` does not fall back to a flat 80-base spread.

`poke_engine.mcts` has no forced opponent choice. The counterfactual
disables every opponent damaging move and every status/setup move
except the opponent's highest-visit status or setup move, leaves
switches legal, and reruns the same 400 ms search. A flip means
Protect's score is then strictly below the best remaining attack.

| Position | Protect | Best attack | Top opponent visit | Share | Kind | Replacement | Protect after | Best attack after | Flip |
| --- | ---: | --- | --- | ---: | --- | --- | ---: | --- | --- |
| Gliscor vs Weavile, 40% HP, protect=0 | 0.0056 | Earthquake 0.0007 | Ice Shard 6,656,567 / 10,541,000 | 0.631 | damaging | Swords Dance | 0.5023 | Earthquake 0.6010 | yes |
| Gliscor vs Weavile, 40% HP, protect=1 | 0.0064 | Earthquake 0.0008 | Ice Shard 3,762,673 / 7,576,000 | 0.497 | damaging | Swords Dance | 0.5119 | Earthquake 0.6197 | yes |
| Ferrothorn vs Infernape, 70% HP | 0.0095 | Gyro Ball 0.0007 | Close Combat 2,863,392 / 5,726,000 | 0.500 | damaging | Swords Dance | 0.0923 | Power Whip 0.1499 | yes |
| Vaporeon vs Raikou, 45% HP | 0.1383 | Scald 0.0543 | Thunderbolt 1,812,292 / 1,838,000 | 0.986 | damaging | Calm Mind | 0.3349 | Scald 0.4560 | yes |

Protect was the twelve-world argmax on all four reconstructed rows,
and all twelve worlds preferred Protect. Absolute scores differ from
the 2026-12-25 table because these are reconstructions, not the
original in-memory states. On Gliscor at `protect=1`, Knock Off drew
3,755,287 visits, just behind Ice Shard. On Ferrothorn, Flare Blitz
drew 2,845,606 visits; both top lines are damaging.

Gate on the four synthetic Protect-argmax rows: damaging opponent
root 4/4 (100%, PASS at 80%), status/setup replacement flip 4/4
(100%, PASS at 80%). Real live rows: 0, so the two 2026-12-25 clicks
are not in the denominator.

The result supports the opponent-model half of the hypothesis on
these synthetic rows. Protect is first while the visit mass sits on
a damaging move, and replacing that line with setup drops Protect
below the best attack. The remaining gap is not a missing Protect
counter. This check does not show that Foul Play actually clicked
those attacks, and it does not add a Protect penalty.

`git diff 208f3a8..0aea8f0` changes native search only on the
Slaking recharge / Truant path, plus mapping engine `No Move` onto
recharge. Protect mapping, world count, and the 400 ms budget are
unchanged. That diff does not explain a 12-3 Foul Play sample.

## Foul Play 12-3 check, 2026-12-26

External Foul Play at commit
`8f541f80f91f960603673796559f796b10ccf0fb` was available in this
sandbox and was not vendored. A bounded check used the same CLI
flags as the 2026-12-23 and 2026-12-25 rows: `search-time-ms 800`,
`search-parallelism 2`, `search-threads 1`, `gen6randombattle`,
`accept_challenge`. Our chooser stayed twelve worlds at 400 ms.
The check stopped at the 20-minute wall.

Nine games finished: 4 wins and 5 losses. The tenth game was still
running when the wall hit and is not counted. Finished-game wall
times were 134.0, 73.9, 103.7, 61.5, 91.8, 183.3, 147.4, 102.2, and
110.7 seconds (mean 112.1 s/game). Turns were 29, 16, 23, 13, 23,
45, 37, 22, and 26. Saved protocols had no `|error|` lines. Foul
Play stderr had no `ERROR`, `Traceback`, or timeout lines.

This 4-5 sample does not reproduce 12-3. The 9-game Wilson interval
is 0.189-0.733, which overlaps both the 2026-12-23 100-game interval
0.228-0.406 and the 2026-12-25 15-game interval 0.548-0.930. Mean
time 112.1 s/game sits between the 2026-12-23 76.5 s/game and the
2026-12-25 158.4 s/game. Nine games cannot separate a harness
timeout from ordinary variance, and they cannot remeasure the
champion. The 15-game 12-3 row stays a diagnosis sample.
