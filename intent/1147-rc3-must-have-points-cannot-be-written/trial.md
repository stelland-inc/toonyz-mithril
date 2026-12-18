# Trial: does 02 keep a must-have point without making up dialogue?

- **Issue:** #1147
- **Spec:** [spec.md](spec.md) §6
- **Date:** 2026-12-16
- **Status:** both stories done (2026-12-17). It passes the rule in spec §6, as changed after the Part 4 result.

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

## Second story (2026-12-17)

Part 2 of sandbox project `mJAIrIoSgLEMrrXw3yvl`, with one point that the PD confirmed. 10 scripts, 20 calls, $1.83
(trial total $3.37). Both arms had voice-over allowed. A Korean reader marked them by
number, without being given the arms (confirmed by rafiisakh-io, 2026-12-17).

| Arm | Points given | Rule | Point clear | Voice-over faithful | Scripts with dialogue made from narration |
|---|---|---|---|---|---|
| S0 | none | no | 1 of 5 | 5 of 5 | 5 of 5 |
| S1 | 1 | yes | 5 of 5 | 5 of 5 | 0 of 5 |

- The script flagged 49 lines, 26 of them in S1. Claude compared them with the source: all 26 in S1 are the source's own
  dialogue, shortened, reworded or joined. The reader reported no other problem in S1. So S1 passes, although `score`
  prints `passes: false`: it counts every flagged line, and N1's one accepted line.
- In S0, each script has the son say that he wants to heal his mother. The source gives that only in narration.
- The one S0 script marked clear (S0-4) names the cause only in the description of a reaction, which a viewer does not see.
  Marked strictly, S0 is 0 of 5. The result does not depend on it.
- The warning on the page (D13) used the same count, so it was too noisy on a story like this one. It now leaves out lines
  that only reword the source's dialogue (spec R12). On the same scripts: S1 from 26 lines to 2, both harmless and in one
  script; S0 from 23 to 10, with the made-up line of every script among them; K and N1 as before. The rule was chosen on
  these scripts, so other stories can do worse. The counts above are the old ones.

## Sandbox runs (2026-12-18)

Seven script runs on the page, on Part 4 (`partIndex` 3) of sandbox project `Ti6STiVFalJJxwo7mErx`, with `gemini-2.5-pro` and one
must-have point. These are not part of the trial: they were not blind, and Claude read the scripts, not a Korean reader.

| Run | Voice-over | Point given | Point in the script | Made-up spoken line |
|---|---|---|---|---|
| 1 `38ca01a4` | off | no | not given | none |
| 2 `a63e79c8` | off | yes | not delivered, named in `issues` | none |
| 3 `656fd894` | allowed | yes | clear, but as spoken dialogue made from narration | 1 (`BEAT_002`) |
| 4 `cffcd714` | allowed | yes | clear, in voice-over | none |
| 5 `79a41c66` | allowed | yes | clear, in voice-over | none |
| 6 `37f78003` | allowed | yes | clear, in voice-over | none |
| 7 `2d5eebbd` | allowed | yes | clear, in voice-over | none |

- In run 3 the model itself wrote the line as `spoken`; the voice-over repair did not change it. The request had the rule and
  `allow_voiceover: true`.
- `made_up_lines` (D13), run on the saved scripts, lists that line and no other. The page shows the warning for run 3
  (checked by rafiisakh-io, 2026-12-18).
- With voice-over allowed and a point given, that is 1 of 5 on sandbox and 0 of 15 in the trial (W1, W3, S1): 1 of 20 together.
- **Decided (rafiisakh-io, 2026-12-18):** a rare made-up line is accepted with voice-over allowed too, because the page warns the
  PD, who can run the script again (spec question 6). The rule's text was not changed.

## Limits

- Five scripts per arm is a smoke test. 1 of 5 fits a true rate anywhere from about 1% to 70%.
- One model. Production also uses `gemini-2.5-pro` (rafiisakh-io, 2026-12-16), but the code's default is `gemini-3.8-flash`.
  When production moves to another model, run N1 and W1 again on it.
- Two story parts, both Korean fantasy. In the second story the arms could be guessed: every S1 script says the point in
  voice-over.
- The second part is about 16,000 characters, Part 4 about 1,000. Its project saved no settings, so the first story's were used.
- One set of marks. In #1143's trial the point was clear in 2 of the 5 V scripts; this reader passed 1.
