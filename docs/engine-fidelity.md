# poke-engine fidelity

Generation 6 is not the default feature of the published `poke-engine` 0.0.48
sdist (that default is generation 4). `scripts/build-engine.sh` builds the
MIT bindings with `--features poke-engine/gen6`.

Checked on 2026-12-16 against that build, using one-move scripted states
(`generate_instructions`, attacker move versus Tackle):

| Exchange | Outcomes that damage the defender |
| --- | ---: |
| Ember (Fire) into Bulbasaur (Grass) | 100% |
| Water Gun (Water) into Charmander (Fire) | 100% |
| Tackle (Normal) into Snorlax (Normal) | 100% |
| Growth (status) into Squirtle | 0% |

The live chooser is native MCTS in `src/geonbubot/engine/native.py`. That
module builds a `poke_engine.State` from the poke-env battle and reads visit
averages. The older one-ply bonus search in `bridge.py` is a fallback path.

## What `native.py` sends today

Checked on 2026-12-23 against poke-env 0.17.0, the pinned Showdown
`f81cfd08cd6a764e56d90f7a1f137d2a29580c7d`, and a gen6 `poke-engine` build.
Live loopback `gen6randombattle` games were used for the clock fields.

| Field | Source | What the engine receives |
| --- | --- | --- |
| Party, HP, boosts, status, hazards | poke-env battle | Active first, fainted slots dropped, opponent padded to six |
| Weather | Replay log start turn | Turns remaining. Duration 5, or 8 with the matching rock on move or ability weather |
| Trick Room | `battle.fields` start turn | Turns remaining out of 5 |
| Reflect / Light Screen | `side_conditions` start turn | Turns remaining out of 5, or 8 with Light Clay or after the screen has already lasted 5 turns |
| Tailwind | `side_conditions` start turn | Turns remaining out of 4 |
| Last used move | `pokemon.last_move`, else the current slot's last `|move|` | `move:N` for Encore and related locks |
| Choice lock | Revealed or sampled Choice item plus that last move | All four moves stay on the Pokémon. The other slots are `disabled` |
| Protect | `pokemon.protect_counter` on each active Pokémon | `side_conditions.protect` on that side |
| Must recharge | Replay `|-mustrecharge|` / `|cant| recharge` | `mustrecharge` volatile. poke-env's flag stays set after the recharge |
| Truant loaf | Replay last slot `|move|` with Truant | `truant` volatile. poke-env 0.17.0 has no Truant effect |
| Types | Current `pokemon.types` | Current types |
| Base types | Pinned species types | Original types, so Protean and Color Change can revert |
| Sleep / Toxic clocks | `status_counter` | Sent only when `status_clocks=True`. Default stays off |

### Clock storage in poke-env 0.17.0

`battle.fields` and non-stackable `side_conditions` store the turn the effect
started. A Reflect set on turn 8 is still `8` on turn 10.

`battle.weather` is documented as the starting turn, and a synthetic parse
does store that start. Live Showdown also sends `|-weather|Sandstorm|[upkeep]`
every residual. poke-env writes that line back into `battle.weather`, so on
turn 8 the dict value is `7`. Treating that integer as turns remaining, or as
the original start, is wrong. `native.py` reads the last non-upkeep
`|-weather|` line and `battle.turn`.

Weather set before `|turn|1` starts at turn 0. The turn-1 request still has
the full duration.

On this Showdown pin, ability weather in gen6randombattle lasted 5 turns in
the loopback games (Hippowdon Sand Stream, Abomasnow Snow Warning). That
matches `poke-engine` gen6 `WEATHER_ABILITY_TURNS = 5`. A revealed Smooth
Rock, Heat Rock, Damp Rock, or Icy Rock extends that weather to 8 turns.

### Last move and Choice items

poke-env `last_move` is per Pokémon and is cleared on switch-out. Live games
often leave the opponent `last_move` empty on the request after a switch,
which is correct. `BattleMemory` / `last_move_by` is side-wide and still
names the previous Pokémon's move after a switch, so the search does not use
it for locks.

poke-engine disables the other Choice slots only after a Choice move is used
inside the tree, and it re-enables those slots on switch-out. Our side is
already filtered by `available_moves`. The opponent active keeps all four
moves, with the unlocked slots marked `disabled`, when the engine item is a
Choice item and that last move is known. Replay `|move|` lines tagged
`[from]` are skipped so Sleep Talk stays the locking move.

### Protect, recharge, and Truant

Checked on 2026-12-24 against poke-env 0.17.0, the same Showdown pin, and
the gen6 `poke-engine` build. Protect sequences used live
`gen6customgame` loopback battles. Recharge and Truant used a live
Slaking custom game.

A successful Protect is `|move|...|Protect` plus `|-singleturn|`. The
next request has `protect_counter` 1, and `native.py` copies that into
`side_conditions.protect`. A failed consecutive Protect is
`|move|...|Protect||[still]`. poke-env treats `[still]` as a failed
move and resets the counter to 0. Earthquake, Soft-Boiled, a switch,
and a flinch `|cant|` also reset it. Detect, King's Shield, and Spiky
Shield increment the same counter in a scripted parse.

poke-engine gen6 uses `CONSECUTIVE_PROTECT_CHANCE = 1/3`. With
`side_conditions.protect` 0, Protect into Horn Leech succeeds in every
instruction group. At 1 the success mass is 1/3, at 2 it is 1/9, at 3
it is 1/27. That matches this Showdown pin's stall counter, which
starts at 3 and triples after each success.

On a recharge request Showdown offers only `recharge`, sets
`must_recharge`, and traps the switch. poke-engine answers that state
with `No Move`. Search used to drop that row. After `|cant| recharge`,
the next request lists the real moves again, but poke-env still reports
`must_recharge=True`. The replay log is what clears the volatile.

Truant loaf requests still list every move. poke-env has no Truant
volatile. After a slot `|move|`, including a miss, the next request is
a loaf unless recharge is pending. After recharge, this Showdown pin
removes Truant, and the following turn can move.

### Status clocks

poke-env `status_counter` counts SLEEP and TOXIC only. Sleep starts at 0 on
the request after the Pokémon falls asleep and increments when it tries to
move. Toxic increments at end of turn and resets to 0 on switch-out.
`status_clocks` stays `False` by default. The 2026-12 status-clock experiment
was not promoted.

## Gaps

- Substitute HP is sent as one quarter of max HP. poke-env records that a
  substitute is up and does not record remaining substitute HP. A 250 ms
  Gliscor MCTS probe scored Toxic first both when the sub was sent as 70
  HP and when it was sent as 10 HP, so that gap did not flip Protect to
  the top line in that position.
- Wish and Future Sight are not reconstructed. poke-env 0.17.0 does not keep
  Wish as a side condition, and Future Sight turns are not a public clock
  `native.py` can copy. The engine `Side.wish` field therefore stays
  `(0, 0)` unless a later mapper fills it.

## Wish, 2026-12-26

Checked against poke-env 0.17.0 and the gen6 `poke-engine` 0.0.48 build.
A scripted protocol `|move|p1a: Vaporeon|Wish` then
`|-start|p1a: Vaporeon|move: Wish` left `battle.side_conditions` empty.
poke-env logged `Unexpected effect 'WISH'` and stored `Effect.UNKNOWN`.
The later `|-heal|...|[from] move: Wish` line did not create a Wish clock
or a Wish HP amount. poke-env has no `wish` attribute on `Battle` or
`Pokemon`.

`native.py` therefore cannot copy Wish turn or HP from poke-env fields.
The replay log still keeps the `|move|...|Wish`, `|-start|...|move: Wish`,
and `|-heal|...|[from] move: Wish` lines, the same source already used
for recharge and Truant. poke-engine `Side.wish` is `(turns, amount)` and
can be passed when constructing a `Side`; the Python object does not
allow assigning `side.wish` after construction.

A small follow-up PR should wire `Side.wish` from that replay log. This
note does not change live search.
- In the gen6 `poke-engine` 0.0.48 build used here, Detect shares the
  Protect volatile and the consecutive counter. King's Shield applies
  `KINGSSHIELD`, and a scripted Ice Shard still damaged the user. That
  block is an engine gap. `native.py` still copies `protect_counter`
  after a King's Shield click, because poke-env counts that move.
- Hidden opponent items and abilities are still sampled from the pinned set.
- Unrevealed bench species are padded. `hidden_teams` samples from the replay
  prior when that flag is on.
- The engine itself is an approximation of Pokémon Showdown. It is not the
  simulator the smoke battle uses.
- If the extension is not installed, search returns the one-ply action and
  does not raise.

Foul Play is not vendored. It remains an optional external program.
