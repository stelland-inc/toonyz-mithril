# Trial results: earlier parts, and the must-keep point

- **Date:** 2026-12-16
- **Input:** Part 4 of 4, sandbox project `Ti6STiVFalJJxwo7mErx`, split job `8f440b64-3227-4868-9c71-d2354e40f795`
- **Model:** `gemini-2.5-pro`, five scripts per arm
- **Decision:** neither form of `earlier_parts` is used. Stage B is paused. The work continues in #1147.

Story text, scripts and marks stay in the git-ignored `.rc3_eval/`.

## 1. Earlier parts (spec §6)

`scripts/rc3_earlier_parts_trial.py`, $2.07.

| Arm | Place passes | Traitor passes | Passes all five items |
|---|---|---|---|
| A: the part's own text | 2 of 5 | 1 of 5 | 0 of 5 |
| B: plus the earlier text | 5 of 5 | 0 of 5 | 0 of 5 |
| C: plus the memory record | 5 of 5 | 1 of 5 | 1 of 5 |

No script failed the other three items (losses, the Count's gender, nothing adapted again).

**By the rule, neither helps.** It is close: C is one script short. Both forms fixed the place, and neither brought back the
traitor, although Part 4's own text states it.

## 2. Why the traitor is left out

`scripts/rc3_key_point_trial.py`, $1.26 for the 15 new scripts. No arm gets `earlier_parts`. The A scripts are those of
trial 1. The rule was fixed before the run and is in the script's docstring.

| Arm | Traitor passes | Place passes | Helps |
|---|---|---|---|
| A: no change | 1 of 5 | 2 of 5 | – |
| **K: the traitor as a must-keep moment** | **5 of 5** | **5 of 5** | **yes** |
| V: voice-over allowed | 2 of 5 | 2 of 5 | no |
| L: 90 seconds instead of 60 | 0 of 5 | 2 of 5 | no |

No script failed the other three items.

- **K** keeps the point by turning narration into dialogue. Estimated length stays at 58 to 60 seconds.
- **V** has one script that uses a voice-over line for the traitor.
- **L** gets longer scenes but no more speech.
- Two traitor passes are close calls, one in A and one in V. Failing both does not change the result.

## Who marked

- Claude marked every script before opening the key, but knew the design. In trial 2 it had also seen the A scripts before.
- The PD then read the five K scripts and agreed that the traitor is clear in each. This was not a blind check.
- No PD has checked the other scripts of either trial.
- The PD also decided that narration may become dialogue.

## Limits

- One part of one story, five scripts per arm.
- K's moment was written by hand and states the conclusion. The app's page cannot do that yet (#1147).
- K also fixed the place without earlier parts. Why was not tested.
- Parts that rely on facts their own text never gives may still need `earlier_parts`.

# Second trial: parts that need a fact only an earlier part gives

- **Date:** 2026-12-20
- **Plan and pass marks:** [trial-2-plan.md](trial-2-plan.md), fixed before any paid run
- **Model:** `gemini-2.5-pro`, five scripts per arm, $2.43 in all
- **Decision:** neither form of `earlier_parts` helps. Stage B is not built, and #1143 is closed.

## Stage 1: is there a problem?

Arm A only. A story goes on when at least 2 of its 5 scripts fail item 1 or 2.

| Story | Something wrong | Moment unclear | Adapted again | Goes on |
|---|---|---|---|---|
| 1 (`contract`) | 0 of 5 | 0 of 5 | 0 of 5 | no |
| 2 (`danang`) | 0 of 5 | 5 of 5 | 0 of 5 | yes |

## Stage 2: does memory fix it?

Story 2 only. The stage 1 scripts were mixed in under new numbers and marked again.

| Arm | Moment clear | Passes all three items |
|---|---|---|
| A: the part's own text | 0 of 5 | 0 of 5 |
| B: plus the earlier text | 1 of 5 | 0 of 5 |
| C: plus the memory record | 0 of 5 | 0 of 5 |

A form needed 2 full passes to help. No script adapted an earlier scene or line again.

Only one of the 10 new scripts (B-2) names the mother's message as the reason. It failed item 1, because it gives the
message a wrong time. With that fail forgiven, B would still have only 1 pass. The other scripts had the earlier part and
did not use it.

## Who marked

A Korean reader marked both stages, without the key. They had seen the five stage 1 scripts of story 2 before.

## Limits

- One story in stage 2, five scripts per arm.
- Story 1's marks for item 2 are open to doubt. All five scripts keep the line "삼 년 만에 나타나서 한다는 말이 그거야?" and none
  shows the warning it answers, but all five were marked as clear. The reader was not asked again before the decision.
- The problem in story 2 is still there. The trial shows that handing over the earlier text or record is not enough. Naming the
  earlier fact that a moment needs was not tested.
- The script's `mentions` count missed B-2: it looks for other words than "모친". The count is not part of the rule.
