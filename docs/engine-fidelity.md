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

The default move search is an iterative-deepening expectiminimax over that
forward model: each ply is one simultaneous turn, opponent moves are averaged,
and a deeper ply is kept only when it finishes inside the time budget
(default 3000 ms). A unit check on Charizard's Flamethrower versus Earthquake
into Water/Flying reaches depth of at least 2 and prefers Flamethrower.

## Gaps

- The live adapter sends the active Pokémon, its known types, speed, and the
  sampled opponent moves. The bench, most abilities, and Mega Evolution are
  still not reconstructed.
- Mega Evolution is not sent (`mega_evolved` stays false).
- Side conditions, weather, and status in the engine state stay at defaults
  during that bonus search.
- The engine itself is an approximation of Pokémon Showdown. It is not the
  simulator the smoke battle uses.
- If the extension is not installed, search returns the one-ply action and
  does not raise.

Foul Play is not vendored. It remains an optional external program.
