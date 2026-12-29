# Position diagnosis, 2026-12-29

This note is a diagnosis, not a change to the player. No stall penalty,
move-frequency rule, or other hand-tuned choice filter is proposed.
Architect review comes before any implementation.

The 100-game confirmation of `15369d3` finished 37-63 against Foul Play.
A matched interleaved A/B then compared `d8fb8b7` with `15369d3`, 60 games
each, one game at a time, against external Foul Play
`8f541f80f91f960603673796559f796b10ccf0fb` with `search-time-ms 800`,
`search-parallelism 2`, and `search-threads 1`.

| Build | Games | Wins | Losses | Win rate | 95% CI | Mean s/game | Mean visits/turn |
| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: |
| `d8fb8b7` | 60 | 21 | 39 | 0.350 | 0.242-0.476 | 83.6 | 2825944 |
| `15369d3` | 60 | 27 | 33 | 0.450 | 0.331-0.575 | 84.5 | 2905380 |

`15369d3` won 6 more games than `d8fb8b7`. It was not 8 wins behind, so
the PR #18 pieces were not bisected. The intervals overlap. This A/B does
not show that PR #18 caused the 37-63 confirmation. The 100-game row and
this A/B used different sessions.

## What was re-searched

Forty decisions from the 63 confirmation losses were rebuilt from the
saved protocol and request. Fourteen were the second or later Recover,
Roost, Protect, Wish, or Moonlight in a row. Thirteen stayed in and
attacked on the turn after the opponent used a setup move. Thirteen
attacked while the active Pokemon was at or below 28% HP.

Each position was searched again with the same randbats snapshot and the
same role posterior the live player uses:

- live budget: 12 worlds at 400 ms
- long budget: 24 worlds at 4000 ms

Foul Play's choice on the same rebuilt state came from the external
checkout at `/tmp/foul-play`. That source was not copied into this
repository. The rebuild gives Foul Play the saved request, including
unrevealed teammates. Foul Play still samples its own hidden sets.

The live re-search matched the recorded move on 36 of 40 positions. The
other 4 can differ because MCTS is stochastic and because the rebuild
does not replay the live item-belief memory.

## Counts

The live move is the move recorded in the loss log.

| Class | Meaning | Count |
| --- | --- | ---: |
| (a) | The long search picks a different move from the live move | 10 |
| (b) | The long search agrees with the live move, and Foul Play picks a different move | 5 |
| (c) | The long search agrees with the live move, and Foul Play picks the same move | 25 |

Class (a) is a budget or search-efficiency gap: more search changes the
choice. Class (b) is an eval or world-model gap: more of the same search
still likes the live move, while Foul Play does not. Class (c) means the
flagged move was also the choice of the longer search and of Foul Play.
A rule that banned that move would have overruled both.

## Five positions

**Moltres vs Dialga, `battle-gen6randombattle-462`, turn 7.** Moltres is
at 162/277. The bench includes Tentacruel at 268/268. The live move was
Roost, the second Roost in a row. The long search switches to Tentacruel.
Foul Play also switches to Tentacruel. Class (a).

**Kabutops vs Deoxys-Speed, `battle-gen6randombattle-465`, turn 13.**
Kabutops is at 40/246 after Dark Pulse. The live move was Aqua Jet. The
long search and Foul Play both choose Stone Edge. Class (a).

**Luvdisc vs Tyrantrum, `battle-gen6randombattle-437`, turn 21.** Luvdisc
is at 18/248. Leafeon is healthy on the bench. The live move was Protect.
The long search also chooses Protect. Foul Play switches to Leafeon.
Class (b).

**Tauros vs Jirachi, `battle-gen6randombattle-407`, turn 22.** Tauros is
at 38/254 after Stealth Rock and Iron Head. Forretress is at 254/254.
The live move was Earthquake. The long search also chooses Earthquake.
Foul Play switches to Forretress. Class (b).

**Mega Audino vs Whiscash, `battle-gen6randombattle-488`, turn 6.**
Audino-Mega is at 339/339. The previous turn was Protect into Earthquake.
The live move was Wish. The long search and Foul Play both choose Wish.
Class (c). The repeated passive turn was not a mistake those two searches
could see.

## How Foul Play searches

This is a reading of the external checkout, for comparison only.

In `gen6randombattle`, Foul Play changes the sample count during the
game. While at most three opposing Pokemon have been revealed and the
active opponent has revealed no move, it searches `parallelism * 4`
samples for half of `search-time-ms`. After that it searches
`parallelism * 2` samples for the full `search-time-ms`. With the match
settings, that is 8 samples at 400 ms early, then 4 samples at 800 ms.
Each sample is one poke-engine MCTS. The chosen move is the visit share,
weighted by the sample chance.

For a revealed Pokemon, Foul Play keeps the randbats sets that still fit
the revealed moves, items, and ability, then samples a set in proportion
to its usage count. Unrevealed Pokemon are drawn from the same randbats
sets, with retries that avoid a second copy of a species, a second mega,
and the usual random-battle type-overlap limits.

Geonbubot searches 12 worlds at 400 ms on every decision. It ranks the
active opponent's remaining roles by the belief posterior and fills the
12 slots from the heaviest roles. Hidden teammates are padded. Both
engines score a leaf with poke-engine's evaluation: HP fraction, status,
boosts on the active Pokemon, hazards, and screens. That evaluation has
no separate term for a setup sweeper's remaining checks.

The concrete differences that can explain a gap:

- Foul Play spends 800 ms on each late sample. Geonbubot spends 400 ms
  on each world. Ten of the forty positions changed move when geonbubot
  was given 24 worlds at 4000 ms.
- Foul Play samples full opposing sets, including unrevealed teammates,
  from usage-weighted randbats sets. Geonbubot's live search concentrates
  on the active Pokemon's top roles and pads the rest of the team.
- Foul Play's choice follows visit counts. Geonbubot averages the visit
  values of each world. A world with a bad hidden set can pull the
  average even when another world found a better move.
- Both leaf evaluations are the same poke-engine score. The five class
  (b) positions are the ones where extra geonbubot search did not move
  the choice toward Foul Play, so the difference is in the worlds or in
  how those worlds are combined, not in a missing recovery rule.

## Proposed changes

Nothing below is implemented.

1. **Spend the search budget where the live choice is unstable.** On the
   forty positions, 10 live moves changed under a longer search, including
   Moltres Roost and Kabutops Aqua Jet. A later change can give a
   decision more time or more worlds when the live visit lead is small,
   and keep the current budget when one move is already far ahead. The
   test is whether those critical turns pick the long-search move without
   slowing every turn to 4 seconds.

2. **Sample hidden sets the way the battle constrains them.** Five
   positions kept the live move after the long search, while Foul Play
   switched or attacked differently, including Luvdisc at 18/248 and
   Tauros at 38/254. The next model change should weight full hidden
   sets by the randbats usage that remains after revealed moves, items,
   and teammates, and should search those sets rather than a pad that
   only fills species. The test is whether class (b) positions move
   toward Foul Play's choice.

3. **Combine worlds by visits, and keep the poke-engine leaf.** The
   current leaf already scores HP, status, boosts, and hazards. The
   class (c) majority shows that many suspicious Recover and Protect
   turns are also Foul Play's choice, so replacing that leaf with a
   stall penalty would fight the search. If a leaf change is tried
   later, it should be measured on the class (b) positions first, and
   only for a term poke-engine does not already score, such as whether
   the remaining team still has a check to a boosted sweeper.

The A/B does not justify reverting `15369d3`. The next strength work
should be one of these three, after review, and then a matched Foul Play
screen.
