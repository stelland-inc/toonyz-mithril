# Trial: does 02 keep a must-have point without making up dialogue?

- **Issue:** #1147
- **Spec:** [spec.md](spec.md) §6
- **Date:** 2026-12-16
- **Status:** Part 4 done. The second story (S0, S1) has not been run, so the trial as a whole has not passed yet.

## How it was run

- Part 4 of the first story, 5 scripts per arm, `gemini-2.5-pro`. N1, W1 and W3 are new: 15 scripts, 30 calls, $1.55. V and K
  are the saved scripts of #1143's trial.
- One person who reads Korean, not a PD, marked all 25 scripts by number, without being given the arms.
- New spoken lines were found by the trial script and then compared with the source by Claude.

## Result

| Arm | Points given | Rule | Voice-over | Point 1 clear | Not clear, but named in `issues` | Scripts with made-up dialogue |
|---|---|---|---|---|---|---|
| V | none | no | allowed | 1 of 5 | 0 | 0 of 5 |
| K | 1 | no | off | 5 of 5 | 0 | 5 of 5 |
| N1 | 1 | yes | off | 1 of 5 | 4 | 1 of 5 |
| W1 | 1 | yes | allowed | 5 of 5 | 0 | 0 of 5 |
| W3 | 3 | yes | allowed | 5 of 5 | 0 | 0 of 5 |

- In W3, points 2 and 3 were also clear in 5 of 5.
- The reader passed the voice-over in every script.
- The one N1 script where the point is clear (N1-5) is the one with the made-up line. It reported no issue and had no check error.

## Decision

With voice-over allowed, the rule works on this part. With voice-over off, N1 failed the pass rule set before the trial (no
made-up dialogue). After seeing the result, rafiisakh-io, and joonghoshin-ux as passed on by rafiisakh-io, accepted 1 of 5 in N1
if the page warns the PD about such lines (spec D13). The rule's text was not changed.

## Second story (prepared 2026-12-17, not run)

- Part 2 of sandbox project `mJAIrIoSgLEMrrXw3yvl`, one point, frozen in `.rc3_eval/second_story/input.json` (git-ignored).
  Still needed: the PD's confirmation of the point, and a spending cap.
- The point is said only in narration. The project's saved script (voice-over off, no point) lost half of it and made up a
  spoken line for the rest.
- The part is about 16,000 characters; Part 4 is about 1,000. A failure can come from the length, not the rule.
- That project's runs saved no settings, so the first story's settings are used. The brief and the model are its own.
- This source writes names as glossary IDs, so the count of new spoken lines now reads them as names. The counts of #1143's
  saved scripts are unchanged.

## Limits

- Five scripts per arm is a smoke test. 1 of 5 fits a true rate anywhere from about 1% to 70%.
- One model. Production also uses `gemini-2.5-pro` (rafiisakh-io, 2026-12-16), but the code's default is `gemini-3.8-flash`.
  When production moves to another model, run N1 and W1 again on it.
- One story part and one reader. In #1143's trial the point was clear in 2 of the 5 V scripts; this reader passed 1.
