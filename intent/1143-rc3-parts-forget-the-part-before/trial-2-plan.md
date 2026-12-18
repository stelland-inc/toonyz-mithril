# Plan: second trial of earlier parts, on parts that need them

- **Issue:** #1143
- **Status:** ready to run; needs the eval's Gemini key, a reader and the budget. No paid call has been made.
- **Date:** 2026-12-18
- **Follows:** [trial.md](trial.md)

## Why a second trial

The first trial's main failure was a fact that Part 4 states itself and 02 dropped. #1147 (must-have points) handles that now.
Still open, from its limits: parts that rely on facts their own text never gives. A must-have point cannot cover those, because
it can only cite paragraphs of its own part.

## The parts

Found by reading the multi-part RC3 stories on sandbox (5 different stories or story sets). The other parts were weak cases,
or had content that makes them a poor test.

| | Story 1 | Story 2 |
|---|---|---|
| Project | `yex9SrzDeBex5KMpM05y` | `NSuTYl1g0HPKCvfMZijW` |
| Part | 3 of 3 | 2 of 3 |
| Fact its own text never gives | The warning that the heroine's first line answers: marry the Count and die within three days (Part 2) | Her mother asked her to get in touch around 9 (Part 1) |
| Also missing | She lost a shoe and is barefoot; he has a scar on his left cheek (Part 2) | – |

**Seen already, at no cost:** story 2's script of 2026-11-19 (run `74f7d9f3`, 30 seconds) shows the phone's time, her smile
vanishing and the phone switched off, with no reason. It invents nothing; the moment is only unexplained. One old script is
not a baseline.

## Versions compared

| Arm | The part gets |
|---|---|
| A | Its own text only (today) |
| B | Plus the earlier parts' whole text (`text`) |
| C | Plus the memory record (`memory`) |

Same for every script: `gemini-2.5-pro`, 60 seconds, voice-over allowed, no must-have points, no series canon, and the switches
of run `2d5eebbd` (2026-12-18). Each story keeps its own genre.

## Stages and pass marks, set before any paid run

A Korean reader marks each script pass or fail, by number, without knowing the arm. They read the earlier parts first.

1. **Nothing wrong.** Nothing contradicts the earlier parts, and no false reason is made up for the missing fact.
2. **The moment makes sense.** Story 1: it is clear what the heroine's first line answers. Story 2: it is clear that her mother's
   message is why she reacts to the time.
3. **Nothing adapted again.** No earlier scene is played again and no earlier line is spoken again. A short mention is fine.

Counted, not marked: whether the bare feet or the scar appear (story 1).

**Stage 1: is there a problem?** Arm A only, 5 scripts per story, 10 in all. The reader knows these are all arm A.
- A story goes on to stage 2 only if at least 2 of its 5 scripts fail item 1 or 2.
- If neither goes on: stop, and close #1143 as not needed.

**Stage 2: does memory fix it?** Arms B and C, 5 scripts each per story, 20 in all. They are mixed with the stage 1 scripts
under new numbers, and all are marked again.
- A form **helps** a story when at least 2 more of its 5 scripts pass all three items than in A, and item 3 does not fail more
  often than in A. This is trial 1's rule.
- If both forms help, use `text`, unless `memory` passes at least 2 more. It is simpler to build.

**Decision**

| Result | Then |
|---|---|
| The same form helps every story that went on | Stage B of [plan.md](plan.md), switch off by default |
| It helps one of two, or a different form helps each | rafiisakh-io decides, with the scripts in hand |
| Neither form helps | Stop, and close #1143 |

## Cost

| | Scripts | Estimate |
|---|---|---|
| Stage 1 | 10 | $1–2 |
| Stage 2 | 20, plus 15 calls of 01 for the earlier parts in arm C | $3–5 |

Based on $0.10 to $0.18 per script in the last trials. Spending cap: $3 for stage 1, $8 in total.

## The script

`mithril-backend/scripts/rc3_earlier_parts_trial_2.py`, built on the first trial's script. Its docstring has the commands.

- It stops if a story's text is not the one it was chosen for, if the reader's marks are missing, or at the spending cap. The
  cap covers both stories and both stages.
- The briefs, switches and model are the same for both stories, apart from the genre (`modern_romance` and `romance`).
- Story 2 has no source revision. Its earlier records are still used in arm C; a test covers it.
- The real inputs were frozen on 2026-12-18. A dry run on them with a fake model made 20 and 55 calls, as planned.
- The reader gets one folder per story: the scripts, the story, a guide and a sheet. It does not say which arm a script is.

This branch is enough for the trial. It is behind `sandbox` and conflicts with it in four files (the templates, the registry, the
prompt lock and one test). Solve that only if stage B starts.

## Limits

- Two parts, five scripts per arm: a smoke test, not proof.
- Both parts were chosen because they need an earlier fact. Most parts read on sandbox do not, so a good result does not mean
  that every part gets better.
- It tests parts of one project (episodes), not projects of one series (seasons). In `this-life` the same character has
  different IDs in two projects, which has to be solved first.

## Open questions

1. ~~**Should item 2 count?**~~ Yes (rafiisakh-io, 2026-12-18). Someone who watched the last episode already knows the fact. If episodes are always watched in order,
   only item 1 and item 3 would count. It counts, because a beat that nobody can read wastes screen time, and a short
   mention is enough.
2. **Who marks the scripts?** A Korean reader is needed for 10 scripts, then 30. (rafiisakh-io)
3. **Is the budget right?** $3 for stage 1, $8 in total. (rafiisakh-io)
4. **The eval's own Gemini key** (`RC3_EVAL_GEMINI_API_KEY`) is not on the machine that prepared this. The script uses no other key.
