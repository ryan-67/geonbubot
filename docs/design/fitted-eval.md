# Fitted leaf evaluation

This note is a design. It does not change the live search, and it does
not implement the fork.

## License

`poke-engine` is MIT. The upstream license file is
https://github.com/pmariglia/poke-engine/blob/main/LICENSE
(Copyright 2024 pmariglia). The installed wheel used here is
`poke-engine` 0.0.48. Its public Python API exposes `mcts`,
`generate_instructions`, and `calculate_damage`. It does not expose the
leaf evaluation or its weights.

Foul Play is GPL-3.0. This project does not vendor Foul Play, and
neither delivery below may copy Foul Play source. Both deliveries keep
poke-engine's MIT notice.

## Delivery

Ryan chooses one of these. This note does not pick.

1. A separate fork repository under `ryan-67`, installed as a wheel the
   same way the current dependency is installed.
2. `third_party/poke-engine.patch` applied in CI to the pinned upstream
   tag, with upstream's MIT notice kept beside the patch.

## Step 1: expose the evaluation

The first change, in whichever delivery Ryan chooses, exposes
`evaluate(state, weights)` to Python. The default weight vector is the
current built-in evaluation. A test checks that those default weights
reproduce the built-in eval exactly on all 150 suite positions. The
evaluation stays in the engine. There is no Python reimplementation.

Python passes the vector into `mcts` for each search. The live player
keeps the default vector until a fitted vector passes the gates below.

## Scale

The search converts a leaf score with the engine constant
`sigmoid(x) = 1 / (1 + exp(-0.0125 * x))`, documented as tuned so that
about 200 points is close to 1. The fit keeps that scale fixed. Either
`k` stays `0.0125`, or the weights are normalized so only relative
weights change. The search's exploration must not shift because the
score units changed.

The current evaluation already scores HP fraction, status, boosts on the
active Pokemon, hazards, and screens. Each new term starts at weight 0,
which is again the current evaluation.

## Features

Each feature is computed from one side's point of view and entered as
the difference between our side and the opponent.

- Team HP: sum of remaining HP fractions across the party.
- Speed: 1 if our active Pokemon is faster than the opposing active
  Pokemon, 0 if slower, and 0.5 on a tie. Paralysis and Choice Scarf
  use the same speed the engine already uses for turn order.
- Faints: number of fainted Pokemon.
- Hazards: our hazard layers minus the opponent's, counting Stealth
  Rock, Spikes, Toxic Spikes, and Sticky Web as the engine counts them.
- Checks against a boosted threat: count of our remaining Pokemon that
  outspeed the boosted opposing active Pokemon or that the current
  damage calculator says can KO it. The same count is taken for the
  opponent against our active Pokemon. A boost is any positive Attack,
  Special Attack, or Speed stage.

"Checks vs boosted threat" is precomputed per root and per Pokemon pair.
It is never recomputed per leaf. The speed gate is that visits per turn
stay within 10% of the current search.

These features are the ones the position diagnosis named as missing
from the shared leaf score. They are not a second search.

## Data and split

Before fitting, collect about 2,000 self-play and league games at a
cheap budget, for example 4 worlds at 200 ms. The existing local
records are not enough on their own: 246 games and 9,023 decisions in
`data/games`. The 150-position suite is a held-out agreement check, not
training data.

The split is grouped by battle id. Every position from one game stays
in train, validation, or test. Positions from the same game never cross
the split. A game with no recorded result is dropped. The report of a
fit states the game count and the position count in each split.

## Fitting

Two targets are compared on the validation games, and the validation
choice is the one that is fit:

- A pure outcome target. Each position is labeled 1 if that side won
  and 0 if it lost.
- A TD(λ) blend of later search values from the same game, mixed with
  the final outcome.

The model is Texel-style logistic regression on the fixed eval scale.
The loss is log-loss plus L2 regularization on the weight delta from
the default vector. Training uses only public information at that
request.

An ablation refits only the existing evaluation terms, with the new
features held at weight 0. The new features are kept only if they beat
that ablation on the held-out games.

## Metrics and gates

The held-out metrics are log-loss and Brier score on the test games,
compared with the default weight vector on the same positions.

- Go: held-out log-loss and Brier score both improve, the paired
  difference is larger than the validation noise estimated by resampling
  games, and visits per turn stay within 10% of the current search.
- No-go: either metric fails to improve, the speed gate fails, or the
  fitted vector changes the live default before a live gate.

A vector that passes the offline gate still does not become the live
default until a Foul Play match passes the promotion rule in
`docs/results.md`. That rule is an SPRT with `p0 = 0.50`, `p1 = 0.56`,
likelihood `alpha = beta = 0.05`, and a cap of 890 games, plus a
head-to-head Wilson upper bound against the champion of at least 0.50.
The cap is
the smallest simulated limit with realized `alpha <= 0.05` and
`beta <= 0.10`. At that cap, 20,000 simulated matches gave:

| True win rate | Accept | Reject | Hit cap | Mean games |
| --- | ---: | ---: | ---: | ---: |
| 0.50 | 0.044 | 0.904 | 0.052 | 360.2 |
| 0.56 | 0.902 | 0.045 | 0.053 | 363.4 |
| 0.60 | 0.999 | 0.001 | 0.000 | 177.7 |

The fixed 200-game arm is a screen. It does not promote. No public
ladder games are part of this design.
