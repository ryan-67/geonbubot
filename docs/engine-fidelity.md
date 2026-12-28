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
| Party, HP, boosts, status, hazards | poke-env battle | Active first, fainted members kept, opponent padded to six pre-mega species |
| Opponent level and stats | Showdown `pokemon.level` plus the pinned spread | A revealed level wins over the set level. Stone holders keep the mega forme level before they evolve |
| Stone holder before Mega | Revealed level versus the pre-mega and mega set levels | A unique mega-level match fills that mega set's item, role, and moves. The engine id stays the current forme until it Mega Evolves |
| Item | poke-env `pokemon.item` | A known item is copied. `None` and `""` are no item. `unknown_item` is filled from a legal implied item or the set |
| Weight | Gen 6 pokedex `weightkg` | `Pokemon.weight_kg`. A missing weight is sent as 1 kg |
| Force switch / trap | `battle.force_switch`, fainted active, `battle.trapped` | `Side.force_switch` and `Side.force_trapped` |
| Our moveset | Known moves, not the current request filter | Taunt, Disable, and Choice lock stay engine flags so later turns still have the other moves |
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
| Sleep / Toxic / Rest clocks | `status_counter`, Rest from last move or replay | Sent by default. Rest uses the engine 3-2-1 clock |
| Wish | Replay `|move|...|Wish` until the Wish heal | `Side.wish = (1, user max HP / 2)` |
| Future Sight | Replay `|move|...|Future Sight` and the target's poke-env counter | `Side.future_sight = (turns, user index)`. Hits when turns is 1 |
| Yawn | poke-env `YAWN` or replay `|-start|...|Yawn` | `yawn` volatile with duration 1, so sleep lands this residual |
| Taunt / Encore duration | poke-env effect counter | Duration 0 on the first locked request, then 1, then 2 |
| Disable / Torment | Replay Disable move, or last used move | The locked slot is `disabled`. The gen6 engine does not enforce those volatiles |
| Substitute HP | Fresh doll, or `|-activate| Substitute` | Quarter max HP, or one tenth after a hit |
| Accuracy / evasion | `pokemon.boosts` | `accuracy_boost` and `evasion_boost` |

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

The 2026-12 status-clock experiment stayed off because Rest was mapped as
`2, 1, 0`. Gen6 poke-engine Rest starts at 3, stays asleep at 2, and wakes
at 1. Sending 2 on the request after Rest made the search wake a turn early.
The Rest clock is now `3 - status_counter`, and live search sends the sleep,
Rest, and Toxic counters.

## Gaps

- Substitute remaining HP is still approximate. poke-env records that a
  substitute is up and does not record remaining substitute HP. After
  `|-activate| Substitute`, search sends one tenth of max HP.
- Hidden opponent items and abilities are still sampled from the pinned set.
- Unrevealed bench species are padded with pre-mega formes and at most one
  mega stone. `hidden_teams` samples from the replay prior when that flag is
  on. The flag stays off.
- The engine itself is an approximation of Pokémon Showdown. It is not the
  simulator the smoke battle uses.
- If the extension is not installed, search returns the one-ply action and
  does not raise.
- In the gen6 `poke-engine` 0.0.48 build used here, Detect shares the
  Protect volatile and the consecutive counter. King's Shield applies
  `KINGSSHIELD`, and a scripted Ice Shard still damaged the user. That
  block is an engine gap. `native.py` still copies `protect_counter`
  after a King's Shield click, because poke-env counts that move.

## Gen6 poke-engine 0.0.48 field check, 2026-12-27

Checked against the installed gen6 build with `generate_instructions` and a
40 ms MCTS probe.

| Field | Honored in simulation |
| --- | --- |
| `Side.wish` turns and heal amount | Yes. `(1, amount)` heals this residual. `(2, amount)` only decrements |
| `Side.future_sight` | Yes. Turns 1 damages the defender. Turns 2 or 3 only decrement |
| Doom Desire | Immediate damage in this gen6 build. It does not use the Future Sight clock |
| Yawn volatile | Yes, if duration is 0 or 1. Duration 2 panics |
| Taunt volatile and duration | Yes. Status moves leave the root set. Duration 3 panics |
| Encore volatile | Yes, when `last_used_move` is a slot. Duration 0 already locks |
| Disable / Torment volatiles | Applied, but the locked move stays legal unless `Move.disabled` is set |
| Substitute HP | Yes. A 0 HP doll does not block Ice Shard |
| `sleep_turns`, `rest_turns`, `toxic_count` | Yes. Sleep 4 and Rest 4 panic MCTS |

poke-env 0.17.0 still logs `Unexpected effect 'WISH'` and stores
`Effect.UNKNOWN`. `_parse_turn` reads the replay log once and fills Wish,
Future Sight, Yawn, Disable, Substitute hits, Rest, recharge, Truant, last
moves, and weather before any belief world is built. Future Sight clears
on `|-end|...|move: Future Sight` and is not left at 1 turn after it
lands. Wish is pending only on the request after a successful Wish. Rest
sleep is recorded from `|-status|...|slp|[from] move: Rest` and cleared
when that Pokémon is cured or faints.

Foul Play is not vendored. It remains an optional external program.
