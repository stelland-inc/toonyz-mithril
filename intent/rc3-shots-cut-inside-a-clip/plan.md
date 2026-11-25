# Plan: One framing per RC3 shot, behind a gate

Source: intent/rc3-shots-cut-inside-a-clip/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch1`; needs acceptance)
Date: 2026-11-14

## Files that change

Backend (`mithril-backend/`)

| File | Change |
|------|--------|
| app/prompts/rc3_shot_rules.py (new) | `RC3_ONE_FRAMING_RULES` (Korean), `ONE_CONTINUOUS_SHOT`, `multi_framing_shots(direction)` |
| app/prompts/rc3_templates.py | `ACTIVE_RC3_DIRECTION_ONE_FRAMING_PROMPT` (`rc3_direction_one_framing` v1) = direction + the block |
| app/prompts/registry.py, prompts.lock.json | register and lock the new template; existing hashes unchanged |
| app/workers/handlers/rc3_direction_generation.py | gate picks the template; writes `framingWarnings` |
| app/workers/handlers/rc3_clip_generation.py | gate appends `ONE_CONTINUOUS_SHOT` to the sent prompt |
| app/config.py | `rc3_one_framing_enabled: bool = False` |
| tests/test_rc3_shot_rules.py (new) | heuristic on the run's real compositions; template; direction gate on and off; clip suffix |

Frontend

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3Direction.framingWarnings?` |
| Rc3Script/components/DirectionSection.tsx + test | warning line under the issues |
| public/translations.csv (+ generated) | `rc3_direction_framing_warning` |

## Measurement

Rerun the client's episode 1 with the gate on and compare with 2026-11-13:
- hard cuts inside clips (ffmpeg scene score, about 9 in 7 of 16 clips before);
- shot count and total length against the 60 s target (more shots may be planned);
- the door-push shot.

## Verification

Backend: shot rules, direction handler, clip handler, templates, prompt lockfile and RC3 package tests (127 passed).
Frontend: Direction tests (37 passed), `tsc` and ESLint clean.
