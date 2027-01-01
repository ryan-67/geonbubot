# Fitted leaf evaluation

This note is a design. It does not change the live search.

## License

`poke-engine` is MIT. The upstream license file is
https://github.com/pmariglia/poke-engine/blob/main/LICENSE
(Copyright 2024 pmariglia). The installed wheel used here is
`poke-engine` 0.0.48. Its public Python API exposes `mcts`,
`generate_instructions`, and `calculate_damage`. It does not expose the
leaf evaluation or its weights.

A fitted evaluation therefore needs a fork of that MIT repository. The
fork stays a separate repository and is installed as a wheel, the same
way the current dependency is installed. Foul Play is GPL-3.0. This
project does not vendor Foul Play, and the fork must not copy Foul Play
source. The fork may keep poke-engine's own MIT notice.

## Fork plan

The fork adds one evaluation weight vector. The default vector is the
current poke-engine evaluation, so an unset vector leaves search results
unchanged. Python passes the vector into `mcts` for each search. The
live player keeps the default vector until a fitted vector passes the
gates below.

The current evaluation already scores HP fraction, status, boosts on the
active Pokemon, hazards, and screens. The fitted vector keeps those
terms and adds the features in the next section. Each new term starts at
weight 0, which is again the current evaluation.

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

These features are the ones the position diagnosis named as missing
from the shared leaf score. They are not a second search.

## Data and split

The fit uses finished local games that store a battle id, a win or loss,
and the decision requests. On this machine that is 246 games and 9,023
decisions in `data/games`, plus 100 later Foul Play confirmation games
and 3,718 decisions in `/tmp/fp-confirm-100-records` if those records
are copied into the training set. The 150-position suite is a held-out
agreement check, not training data.

The split is grouped by battle id. Every position from one game stays
in train, validation, or test. Positions from the same game never cross
the split. A game with no recorded result is dropped. The report of a
fit states the game count and the position count in each split.

## Fitting

The target is the game outcome, not the move that was played. Each
position is labeled 1 if that side won and 0 if it lost. The model is
Texel-style logistic regression:

```
P(win) = 1 / (1 + exp(-k * eval(position, weights)))
```

`k` is fit with the weights or fixed after a validation sweep. The loss
is log-loss plus L2 regularization on the weight delta from the default
vector. Training uses only public information at that request. The
search that produced the position is not rerun during the fit.

## Metrics and gates

The held-out metrics are log-loss and Brier score on the test games,
compared with the default weight vector on the same positions.

- Go: held-out log-loss and Brier score both improve, and the paired
  difference is larger than the validation noise estimated by resampling
  games.
- No-go: either metric fails to improve, or the fitted vector changes
  the live default before a live gate.

A vector that passes the offline gate still does not become the live
default until a Foul Play match passes the promotion rule in
`docs/results.md`: SPRT with `p0 = 0.50`, `p1 = 0.56`, `alpha = beta =
0.05`, and a cap of 400 games, or the fixed 200-game arm. No public
ladder games are part of this design.
