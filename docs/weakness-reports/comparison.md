# Decision comparison against Foul Play

The games are the 100-game 400 ms sample in `/tmp/fp-battles-400`:
36 wins and 64 losses. Usernames in those logs are the local guest
accounts. Foul Play's own decision was not re-run on our positions.
The saved HTML has the public protocol and no `|request|` JSON, so
Foul Play's search cannot be given our unrevealed moves. The
comparison below uses the action each side actually took on the same
turn. That is a simultaneous choice, not Foul Play playing our seat.

## Action rates

A turn counts when we chose a move or a voluntary switch. Forced
switches after a faint are not our choice. Foul Play's `none` rows
are turns where it had no voluntary action in the log, usually
because it fainted.

| Side | Turns | Attack | Switch | Heal | Setup | Hazard | Priority |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Us, losses | 1873 | 0.556 | 0.232 | 0.114 | 0.049 | 0.019 | 0.029 |
| Foul Play, losses | 1873 | 0.637 | 0.177 | 0.076 | 0.045 | 0.012 | 0.019 |
| Us, wins | 1189 | 0.628 | 0.206 | 0.072 | 0.056 | 0.017 | 0.021 |
| Foul Play, wins | 1189 | 0.499 | 0.244 | 0.117 | 0.051 | 0.013 | 0.023 |

In losses we attack less than Foul Play and switch and heal more. In
wins the split reverses: we attack more, and Foul Play switches and
heals more. Setup, hazard, and priority rates are close on both sides.

The most common loss pairs, our action then Foul Play's, were both
attacking (565), we switched while Foul Play attacked (346), we
attacked while Foul Play switched (252), and we healed while Foul
Play attacked (180).

## Ten loss turns

Each line is one loss, the first turn in that game where we switched,
healed, or set up and Foul Play attacked. HP is the value on the log
at the moment of the action, which can be after damage.

- `4846` turn 1: Deoxys-Speed 127/214 used Nasty Plot, Delibird used Freeze-Dry.
- `4847` turn 16: Plusle 262/262 switched in, Pikachu used Extreme Speed.
- `4849` turn 1: Arceus-Psychic 196/288 switched in, Deoxys used Psycho Boost.
- `4850` turn 2: Moltres 277/277 switched in, Flygon used Earthquake.
- `4851` turn 1: Camerupt 167/258 switched in, Muk used Poison Jab.
- `4852` turn 2: Sigilyph 159/255 switched in, Jumpluff used Acrobatics.
- `4853` turn 3: Purugly 268/268 switched in, Linoone used Extreme Speed.
- `4855` turn 2: Steelix 248/248 switched in, Tauros used Zen Headbutt.
- `4856` turn 5: Arbok 252/252 switched in, Mawile used Play Rough.
- `4857` turn 2: we switched to Jumpluff, Dustox had been in, Throh used Circle Throw.

## Structural checks

poke-engine's `mcts`, which we call, is decoupled UCT. At each node
both sides choose with UCB, and the opponent's root visits are a
distribution, not one fixed reply. On 12 reconstructed loss positions
at 400 ms, the opponent's top action held a median 0.913 of visits
(minimum 0.481, maximum 0.999). The algorithm is simultaneous. On
most of those positions the visit mass still sat on one reply.

The Python result does not include tree depth. Each iteration expands
a node and scores it with the static evaluation. There is no separate
random playout. Depth is not reported here because it was not measured.

On 20 reconstructed loss positions, 400 ms produced 126000 to 1243000
iterations, median 163000. The same six positions at 800 ms produced
241000 to 282000 iterations, median 274000. Foul Play's match settings
were 800 ms, parallelism 2, threads 1. Those settings were not re-run
as a Foul Play process for this comparison. The 800 ms figure is the
same engine call on our reconstructed state.

On those 20 positions the most-visited action and the highest average
agreed 20 times. On 8 further positions searched as 12 worlds at
200 ms, the world-weighted mean and the summed visits also agreed 8
times. The logged action matched the reconstructed average choice on
6 of the 20. The reconstruction is missing items, abilities, and the
unrevealed moves, so that 6 is not a measurement of the live chooser.

No game in the 100 logs contains `forfeit`, `lost due to inactivity`,
or `|error|`. The battle timer was on. The median gap between turn
timestamps was 2 seconds in losses (p90 3, max 6, 1897 gaps) and 2
seconds in wins (p90 4, max 5, 1191 gaps). These losses are not time
forfeits.

Gen 6 random battles in these logs have no team preview. The lead is
the first switch the server sends. We do not choose it. We set a
hazard in 16 of 64 losses (median first turn 7) and 10 of 36 wins
(median turn 6). Foul Play set a hazard in 17 of 64 losses (median
turn 4) and 9 of 36 wins (median turn 10). Hazard frequency is
similar. In losses Foul Play's first hazard came earlier.

## Change under test

`7623dd2` selected the root action with the most visits across worlds,
weighted the same way as the averages. The penalized average was only
the tie break.

Versus SimpleHeuristics, 100 games finished 95-5 (0.950, 0.888-0.978)
in 3491 seconds. No forfeits, no `|error|`, turns 11 to 52, median 21.
That interval overlaps the penalty repeat 0.838-0.952.

Versus the same Foul Play settings, 100 games finished 37-63 (0.370,
0.282-0.468) in 7449 seconds. No forfeits, no `|error|`. That interval
overlaps 0.319-0.508 from the 41-59 sample. The point estimate is
lower. The change was reverted in `454e92e`.
