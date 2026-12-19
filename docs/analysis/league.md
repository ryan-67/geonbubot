# League cycles

Date: 2026-12-19. Local gen6randombattle. Foul Play stayed an external
process at 800 ms, parallelism 2, one thread. Nothing here is a ladder
result.

## What was fit

The opponent counts use both sides of the cached rated replays and
Foul Play's public actions in the saved logs. The first fit counted
147835 actions, 6063 setup clicks, and 48900 switches. After the first
cycle the fit counted 148045 actions, 6064 setup clicks, and 48942
switches, and 764 decisions from our new records.

A later recount of all 40 records, after switch actions were labeled
correctly, counted 1423 decisions. In records our side won, 167 of 841
decisions were switches. In records our side lost, 152 of 582 were
switches.

## Cycles

| Cycle | Foul Play | SimpleHeuristics | Self | Head to head | Promoted |
| --- | --- | --- | --- | --- | --- |
| 1 | 1/4 (0.046-0.699) | 4/4 (0.510-1.000) | 3/4 (0.301-0.954) | 3/8 (0.137-0.694) | no |
| 2 | 2/4 (0.150-0.850) | 3/4 (0.301-0.954) | 2/4 (0.150-0.850) | 4/8 (0.215-0.785) | no |

The correction only replaces a heal, Protect, or Substitute when an
attack's search score is within 0.03. It stays off in normal play.
Promotion needed a head-to-head Wilson lower bound above 0.5. Neither
cycle reached that, so the champion is unchanged and no new 100-game
Foul Play match was played.

## Records

Each finished local game writes `data/games/<hash>.json` with our
request, the public protocol, the chosen action, search scores,
visits, and the outcome. Player names are hashed. Older logs without
the request cannot be backfilled.
