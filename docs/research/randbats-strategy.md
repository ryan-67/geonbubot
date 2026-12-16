# gen6randombattle strategy

High-level only. This is the decision vocabulary the value function and
the opponent model have to understand. It is not a move script.

Sources:

- Antar, [Randbats - How to Play from an Expert](https://www.smogon.com/smog/issue35/randbats-expert)
  (Smogon, Smog 35). Written while XY random battles were current.
- [Random Battles for Dummies](https://www.smogon.com/articles/randbats-beginners-guide)
  (Smogon, Gen 7). The hazard and momentum sections still describe the
  same decisions; the sets do not.
- [Beginner's Guide to Entry Hazards: XY Edition](https://www.smogon.com/smog/issue36/xy-hazards)
  (Smogon, Smog 36).
- Our pinned snapshot, `data/sets/gen6randombattle/`, fetched 2026-12-16.
  482 species. Levels run from 64 to 100. The most common level is 87
  (34 species). Level 84 is only 32 species. 150 species list an IV
  spread; the rest omit IVs. Do not assume every Pokémon is level 84
  with 31 IVs. Use the snapshot.

## Hazards and removal

Antar's article calls hazards the most important resource when the team
has them. Switching is how you find a better matchup, and hazards tax
every switch. Stealth Rock is the usual reason a Rock-weak Pokémon stops
being safe to pivot. Spikes reward a sack: the article says it is often
correct to lose the setter to get two or three layers up. Sticky Web
matters because random-battle Speed tiers are close, so one stage flips
a lot of races. Toxic Spikes let a bulky Pokémon win by existing.

The Gen 7 guide adds the caution the expert article implies: do not sack
into a Pokémon that threatens the rest of the team just to finish a
layer. Removal is scarce. Defog, from the XY hazards article, clears
hazards on both sides and also clears the target's screens. It is not
free. Rapid Spin clears only your side.

## Status, setup, and the win condition

A burn or a paralysis is a win condition when the opponent's breaker is
the thing that got statused, and it is a wasted turn when they have a
cleric or a Pokémon that wants to be statused (Guts, for example). Toxic
is a clock. The value of that clock depends on how many turns are left
and whether you can stall.

Setup (Swords Dance, Dragon Dance, Calm Mind, and the rest) is correct
when the Pokémon on the field cannot punish it and you still have the
checks to the rest of their team. It is how games are thrown when you
boost into a faster revenge killer or a phazer. Identifying the win
condition means naming which of your six Pokémon, after one boost or one
status, actually beats their remaining team.

## Momentum, pivoting, scouting, sacking

U-turn, Volt Switch, and similar moves keep the turn. The Gen 7 guide
treats them as a resource you generate, not as chip. A pivot that gives
them a free switch is worse than staying in.

Scouting is using a weak hit, a Protect, or a switch to see the item,
the ability, or the coverage move before you commit the check. In random
battles the set list is small, so one revealed move often deletes a role.
That is the belief model's whole job.

A sack is spending one Pokémon to get hazards, to rack a Toxic, or to
preserve the Pokémon that actually wins. A bad sack is the same trade
when the Pokémon you preserved does not win.

## Speed, Choice items, and attrition

Choice Scarf flips a Speed order and locks the move. Choice Band and
Choice Specs are damage multipliers you can sometimes see in the roll.
If they move first when your snapshot Speed says they should not, Scarf
(or a speed-boosting ability, or paralysis on your side) is in the
posterior. If they stay locked after a resisted hit when a coverage move
would have killed, the lock is information.

Knock Off in Generation 6 is stronger while the target still holds an
item (1.5×). After the item is gone the move is ordinary, and the
posterior over items collapses to "nothing."

PP stalls and Struggle are real in long random battles. A wall that is
out of recovery is a faint you do not have to attack into. Tracking PP
is bookkeeping, not a special strategy.

## Endgames, double switches, and hiding information

The endgame is often two or three Pokémon and a hazard stack. The right
play is frequently a double switch: you leave, they leave, and the
Pokémon that arrives takes the hazard and faces the check. Because both
players choose at once, there is no "correct" pure action. The search
has to return a mixed strategy, or at least score the matrix, not assume
they will do the move that loses to the move you already picked.

Hiding information is not revealing the coverage move, the sash, or the
Mega until it changes the kill. Mega Evolution spends the item slot and
can be used once. Using it to win a race you were going to win anyway
tells them the set for nothing.

## What the bot has to represent

A value function that only sees HP and base power will set Stealth Rock
only by accident and will sack the wrong Pokémon. The features that
match this note are: hazard layers on both sides, whose removal is still
alive, status and its turn count, boosts, a speed comparison under the
current posterior (including Scarf), which of our Pokémon still beats
their remaining roles, and PP on recovery and hazards. The search then
has something to plan with. Hand-written "if Stealth Rock is legal, use
it" rules are how we will miss the games where clicking Rock is the loss.
