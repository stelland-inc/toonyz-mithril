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
