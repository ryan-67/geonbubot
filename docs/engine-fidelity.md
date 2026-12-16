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

## Gaps

- The live adapter fills only the active Pokémon and sends Normal/typeless
  when it asks the engine to re-rank a decision. Types, abilities, items, and
  the bench are not fully reconstructed, so engine scores are a bonus on top
  of the one-ply type chart, not a full battle sim.
- Mega Evolution is not sent (`mega_evolved` stays false).
- Side conditions, weather, and status in the engine state stay at defaults
  during that bonus search.
- The engine itself is an approximation of Pokémon Showdown. It is not the
  simulator the smoke battle uses.
- If the extension is not installed, search returns the one-ply action and
  does not raise.

Foul Play is not vendored. It remains an optional external program.
