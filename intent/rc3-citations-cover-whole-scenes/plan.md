# Plan: Split RC3 sources on line breaks, behind a gate, and record the rule on the run

Source: intent/rc3-citations-cover-whole-scenes/intent.md
Issue: none yet
Status: draft (implemented on `fix/rc3-batch1`; needs acceptance)
Date: 2026-11-14

## Files that change

| File | Change | Outcome |
|------|--------|---------|
| mithril-backend/app/core/rc3_script.py | `PARAGRAPH_SPLIT_BLANK/LINE`; `split_paragraphs(text, mode)`; `paragraph_split_mode(run)` (absent → `blank`) | 1, 2 |
| mithril-backend/app/config.py | `rc3_line_paragraphs_enabled: bool = False` | 1 |
| mithril-backend/app/workers/handlers/rc3_script_generation.py | choose the mode from the gate; record `source.paragraphSplit` | 1, 2 |
| mithril-backend/app/api/routes/rc3_script_jobs.py | edit re-split uses `paragraph_split_mode(run)` | 2 |
| src/components/Mithril/services/firestore/types.ts | `source.paragraphSplit?` on the run type | 2 |
| tests: `test_rc3_script_core.py`, `test_rc3_script_handler.py`, `test_rc3_script_route.py` | line mode; mode recorded and items per line under the gate; edit re-split per run | 1–3 |

## Rollout

- Default OFF in code. Set `RC3_LINE_PARAGRAPHS_ENABLED=true` in the sandbox backend env to measure.
- **Measure on the client's episode 1** (same source as the 2026-11-13 run):
  - paragraph count (7 → about 88);
  - shots with an item they don't show (9 → expected 0–1);
  - storyboard `INCONSISTENT_ASSET_REFERENCE` issues.
- Prompt sizes grow slightly: each line gets a `P` tag. Check the 01/02 token counts in `calls[].usage` before and after.

## Verification

Backend tests in the sandbox image: RC3 script core, handler and route, plus direction core and handler (188 passed).
`tsc --noEmit` clean.
