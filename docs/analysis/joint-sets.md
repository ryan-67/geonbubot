# Complete opponent sets in Gen 6 Random Battles

**Keep the experiment opt-in.** It won ten more games than the control and recovered most of the missing opposing moves in a matched replay. The result warrants an independent confirmation. The target is above 55% over at least 100 challenger games.

## One interleaved screen against Foul Play

| Build | W–L | Win rate | Wilson 95% CI | s/game | Turns/game | Visits/turn |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Control `9aed221` | 17–33 | 34% | 22.4–47.8% | 143.54 | 29.72 | 1,194,636 |
| Joint sets `105256c` | 27–23 | 54% | 40.4–67.0% | 181.67 | 38.92 | 1,204,327 |

The observed gain of 20 percentage points is imprecise. The Newcombe 95% interval for the difference runs from +0.6 to +37.4 points. A two-sided Fisher exact test gives p = 0.069, so evidence for a gain is sensitive to the method. Challenger games averaged 9.2 extra turns. Mean time in `mcts_pick`, including state construction, was similar at 3.975 vs 4.019 seconds per decision.

[Protocol and metric definitions](../results.md#complete-opponent-sets-2026-12-29) · [100 games in order](../results/joint-sets.csv) · [Position re-searches](../results/joint-sets-positions.csv)

## What changed

`agent/player.py` reads poke-env requests and public events into battle memory. In `engine/native.py`, the control weights active roles by revealed moves, repeats roles across worlds and splits their mass. It favors setup in deterministic move completion, defaults to first-listed hidden items and abilities and usually assigns the heaviest role to a revealed reserve. Even with hidden-team filtering off, unknown slots receive sampled species.

Before any reveals, 139 of the 716 default combinations of moves, ability and item were absent from [100,000 generated teams](https://data.pkmn.cc/randbats/full/gen6randombattle.json). Only 25 move lists alone were absent. A finite sample can miss rare legal sets.

`belief/complete.py` samples from 3,138 complete sets across 482 species using generator counts. For each revealed living opponent, it conditions on level, moves, item and ability, accepting a compatible item hint. Systematic sampling and a per-species shuffle distribute draws across 12 worlds. Each sampled active world gets equal mass. Conflicts fall back to roles.

Both arms serialize forms, stats, clocks and move locks. They average each action’s scores over visits within a world, weight these averages across worlds, apply the existing adjustment against opposing setup and translate the top choice into a legal order. Tactical and one-ply fallbacks are unchanged.

## Did the worlds include the actual reply?

A miss means a previously unseen direct opposing move had no enabled, positive-PP copy in any world. Count the first direct move on regular turns before any opposing switch or replacement. Group Hidden Power types and exclude called moves, Struggle and recharge.

- Live misses were **75/519 (14.5%)** vs **6/608 (1.0%)**. These observations cluster within games and depend on the positions reached.
- In all 519 control positions we reproduced the saved active opponent and world weights from the public battle history and our request at decision time. Replacing only the opponent's active set recovered **71** misses and lost **zero** covered replies (CSV replay columns). The median recovered move appeared in six worlds. Coverage alone cannot establish a better choice.

## What deeper search changed

We re-searched eight selected positions from control losses using the 12 saved worlds and two workers. Only the opposing active changed. Each condition ran once at 400 and 4,000 ms per world. Scores are stochastic and uncalibrated. An asterisk in the position CSV indicates Mega Evolution.

- **Game 61, turn 10.** Braviary's Superpower hit a Substitute and lowered its own Attack and Defense. Klinklang had shown Shift Gear and Gear Grind. Substitute appeared in zero control worlds and all 12 revised worlds. At 4,000 ms it became Klinklang's top reply. Superpower stayed first, falling from 0.637 to 0.426. More search alone could never find that reply.
- **Game 55, turns 21–22.** Salamence used Dragon Dance into Zapdos's unseen Toxic and boosted again. Four Roosts and a recoil hit later, it fainted with Zapdos at 97%. After Toxic, the control preferred a second boost at 400 ms. At 4,000 ms Double-Edge narrowly led it 0.164 to 0.159. This is a fragile ranking.
- **Game 57, turn 7.** Butterfree boosted before using Sleep Powder and took Toxic. At 4,000 ms, replacing Jellicent's sets with draws that included Toxic moved Sleep Powder just 0.003 ahead of Quiver Dance. The gap is too small to call this a clear error.
- **Game 83, turn 27.** The mapper gave Shedinja 155 HP. Showdown fixes it at one. Changing only current and maximum HP to one left Raikou's Substitute first at both budgets. This separate mechanics bug remains open.

## Four priorities

1. **Complete sets (high impact, medium cost).** A later 100-game confirmation went 57-43 with joint sets and 48-52 without them, so complete-set sampling is now the live default. `--no-joint-sets` restores the previous sampler.
2. **Cache immutable lookups (high speedup, low cost).** On game 55 turn 21, bounding caches for normalized IDs and Mega checks at 4,096 entries cut median CPU time to build 12 control states from 718 to 89 ms (three runs each, byte-identical serialization). Validate this offline prototype at game scale before reallocating any time.
3. **Model uncertain identities (medium impact, medium cost).** Four games accounted for all six live challenger misses. In game 10, every world chose Mega Mewtwo X. Level 69 also fits Y, which appeared and used Calm Mind. Game 62 missed Gengar's Destiny Bond, available with its same-level Mega set. In games 32 and 68 an apparent Wigglytuff showed seven moves and an apparent Liepard used Dark Pulse. Illusion is plausible in both. In control game 31 a confirmed Zoroark's Dark Pulse still appeared in Tropius's evidence after the disguise broke. Test identity-specific histories.
4. **Evaluate remaining winning lines (high potential, high cost).** On endgames like game 55, estimate which remaining checks can stop a sweep after hazards, priority, recoil, status and recovery PP. Compare predictions to long searches before a separate live screen.

## Research implications

Foul Play's `fp/modes/random_battle.py` allocates 8 × 400 ms with at most three foes revealed and a living active showing no moves, otherwise 4 × 800 ms. It halves world counts at 60 seconds or less on the clock. Its inference modules use speed ranges and eligible damage rolls. `fp/search` samples whole sets, constrains unknown teammates and randomizes among options with at least 75% of the leader's normalized visit share. The GPL bot ran externally.

Both bots use poke-engine's decoupled UCT. Each side selects by UCB and the simulator samples a turn. Nonterminal scores reflect changes in HP, surviving Pokémon, boosts, status, items and field effects. Remaining checks and recovery resources have no direct term. Geonbubot also loses information when `mover_order` clears at a new turn and `belief/damage.py` uses level-80 proxy stats.

[Metamon](https://arxiv.org/abs/2504.04395) motivates perspective-correct replay evaluation. [PokéChamp](https://arxiv.org/abs/2503.04094) suggests isolating opponent prediction from action valuation in tactical tests. [PokéLLMon](https://arxiv.org/abs/2402.01118) motivates retaining turn feedback. These ideas fit offline diagnosis without language model latency during play.
