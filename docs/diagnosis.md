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
