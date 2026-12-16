# What actually moved Elo

Notes for geonbubot, 2026-12-16. Numbers below are copied from the cited
pages. Pools are not comparable: a PokéBench Elo is not a Showdown ladder
Elo, and a Gen 9 OU GXE is not a gen6randombattle GXE. Licenses are stated
so we do not copy code we cannot ship.

## Foul Play and poke-engine

[Foul Play](https://github.com/pmariglia/foul-play) is GPL-3.0. Study only.
Do not vendor, link, or translate its source into this MIT tree.
[poke-engine](https://github.com/pmariglia/poke-engine) is the MIT forward
model it searches with. We already build the gen6 feature of that library.

The author's 2025 write-up,
[Foul Play: A Competitive Pokémon Showdown Battle Bot](https://pmariglia.github.io/posts/foul-play/)
(11 May 2025), is the useful design document:

- Search is root-parallel MCTS with **DUCT** so both players choose at once.
  Older builds used two-turn expectiminimax and could not practically go
  past about five turns. MCTS spends depth 10+ on the live lines and depth
  2–3 on the rest.
- Randomness is not averaged inside the tree walk. `generate_instructions`
  stores every outcome and its probability; the walk samples one. Damage
  rolls are grouped by whether they faint, because the 16 rolls from 85%
  to 100% otherwise explode the branching factor.
- The evaluation function is hand-written. There is no rollout to the end
  of the game and no learned value net in that description.
- Set prediction is described as at least as important as search. Random
  battles are easier than OU because each species has a small set list.
  The client filters that list with damage rolls, speed order, weather
  lasting past five turns (the extending item), status moves (not Assault
  Vest), and hazard chip on switch-in (not Heavy-Duty Boots).

Published ladder peaks from that post, GXE taken only after Glicko
deviation fell below 50. **gen6randombattle is not in the table.**

| Format | GXE | Peak Elo | Rank |
| --- | ---: | ---: | --- |
| gen9ou | 80% | 1879 | top 100 |
| gen4randombattle | 85% | 1728 | 3 |
| gen9randombattle | 88% | 2341 | top 50 |
| gen9battlefactory | 81% | 1624 | 1 |

A different pool: [PokéBench](https://pokebench.xyz/models/bot-foulplay)
ran Foul Play at about 5 seconds and 4 threads and reports Elo 1693
(interval 1590–1828) and 165–25 in 190 local games. That is not the
Showdown ladder.

[pkmn.ai](https://pkmn.ai/projects/foul-play/) is a third pool (GPL-3.0
listed there too). Its 2026-10-04 artifact is Elo 1500 ±37 and GXE 37.2%
inside that arena, about 5.9 seconds per turn. Again, not our ladder.

What moved Elo, in the author's own argument: reliable sets first, then
DUCT search deep on the lines that matter. Expectiminimax without pruning
was the thing they left behind.

## Metamon

[Human-Level Competitive Pokémon via Scalable Offline Reinforcement
Learning with Transformers](https://arxiv.org/abs/2504.04395)
(Grigsby, Xie, Sasek, Zheng, Zhu; arXiv 2504.04395, 2025). Code and data:
[UT-Austin-RPL/metamon](https://github.com/ut-austin-rpl/metamon), **MIT**.
We may read it and reimplement ideas. We should not copy their weights or
dataset into this repo without checking the data license on the release
we would actually download.

The result that matters for us is the data pipeline, not the 142M
transformer. Replays are spectator views. They reconstruct a first-person
trajectory for each player, discard battles that become ambiguous, and
anonymize names. The paper reports more than 475k reconstructed Gen 1–4
demonstrations, two points of view each, about 950k sequences. The best
agents are imitation, then offline RL, then self-play fine-tuning, and
they play with **no search**. The abstract says the best agents landed
inside the top 10% of active players on the ladders they queued, and that
they beat both a recent LLM agent and a strong heuristic search engine.
The public [Kakuna](https://github.com/ut-austin-rpl/metamon) note (142M,
Dec 2025) lists GXE 82/70/63/64/71% on Gen 1, 2, 3, 4, and 9 OU. Those are
constructed-team formats. Metamon does not cover random battles.

What moved Elo: first-person reconstruction doubled the labels and made
offline RL possible. Search was not the lever.

## PokéChamp and PokéLLMon

[PokéChamp](https://arxiv.org/abs/2503.04094) (Karten et al., ICML 2025,
arXiv 2503.04094) puts an LLM in three slots of minimax: sample our
actions, sample the opponent's actions, and score the leaf. No extra LLM
training. On Gen 9 OU with GPT-4o they report 84% versus the Abyssal
heuristic, Elo 1268 in that bot pool, and a projected ladder Elo of
1300–1500 (top 30%–10%). They also release a dataset they describe as
over 3 million games. The LLM is the expensive part. We are not putting
one in the move loop.

[PokéLLMon](https://arxiv.org/abs/2402.01118) (Hu, Huang, Liu; arXiv
2402.01118) is in-context learning from text feedback: HP change, type
effectiveness, who moved first, and status. They report 49% on the ladder
and 56% in invited human games. The paper itself shows the agent is weak
to stalling and panic switches. Useful as a negative result: a language
policy without a damage model or a set prior does not reach the top of a
ladder.

## Random-battles RL

Jett Wang, [Winning at Pokémon Random Battles Using Reinforcement
Learning](https://hdl.handle.net/1721.1/153888) (MIT EECS thesis, February
2024, advisor Joshua Tenenbaum). Copyright retained by the author
("In Copyright - Educational Use Permitted"). Do not copy the thesis text
or code. The method is the AlphaZero shape: PPO self-play trains an
actor-critic, and MCTS at decision time uses that policy as a prior and
the value net at leaves. The reported peak is rank 8, **1693 Elo**, on
the official **gen4randombattle** ladder. The thesis calls that the best
known non-human result in that format at the time. Foul Play's later
gen4randombattle line (GXE 85%, Elo 1728, rank 3) is higher and is search
plus sets, not this PPO agent.

What moved Elo there: a value function good enough to stop the rollout,
plus a policy prior so MCTS does not expand junk, trained by self-play
because random-battles teams are generated rather than built.

## What we should copy as ideas

1. Sets and damage clues before more search. Foul Play says this outright,
   and random battles are the format where the set list is small.
2. Simultaneous-move search (DUCT or a payoff matrix), not "we move, then
   they answer."
3. A learned prior and a learned leaf, as in the MIT thesis, so depth is
   spent on human-like lines. Metamon says the prior can be trained from
   reconstructed human decisions. For randbats the reconstruction is
   easier: the input log has the team seed (see `docs/design.md`).
4. Do not spend the move clock on an LLM.

Gen6randombattle ladder numbers for these bots were not in the sources
above. We will not invent them.
