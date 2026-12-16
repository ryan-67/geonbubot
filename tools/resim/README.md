# Replay re-simulation

Offline only. This tool is not imported by the battle agent.

S5 adds a small Node program, using `@pkmn/sim` (MIT), that replays a Showdown
input log and writes the full-information state sequence for both players.
That sequence is the ground truth for belief calibration and for the
privileged value-net teacher.

The tool is not vendored in S1. Inference never needs it.
