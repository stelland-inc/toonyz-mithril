# Plan: the ShotSpec

Source: intent/rc3-two-authors-write-one-keyframe/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_SHOT_SPEC_ENABLED` | off (on in `rc3.v2`) | Everything in the intent. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_shot_spec.py` (new) | `build`, `framing_line`, `validate`, `VISIBLE_WITHOUT_SHEET`. |
| `mithril-backend/app/workers/handlers/rc3_frame_generation.py` | Spec and validation before `frame_request`; the block; `shotSpec` and `specCheck` on the frame; FRAMING first; `_anchorable` for the previous shot. |
| `mithril-backend/app/config.py`, `app/core/rc3_profiles.py`, `app/api/routes/rc3_approvals.py` | The setting, `rc3.v2`, `shotSpec` in the server config. |
| `src/components/Mithril/Rc3Script/utils/sheets.ts`, `hooks/useRc3Sheets.ts`, `src/lib/rc3/useRc3Config.ts` | `allStoryCharacters`: rows for every `C_` entity of the story pack. |
| Tests | `tests/test_rc3_shot_spec.py` (12); `sheets.test.ts` (listener row); the `useRc3Sheets` test mocks the config. |

## Verification

- **Backend:** ShotSpec 12 passed. Frame, keyframe, provider-text, profile and runtime tests: 136 passed.
- **Frontend:** RC3 760 passed. `tsc` is clean.
- **Pending (paid, by the PD):** 12 ep.1 keyframes on `rc3.v2` (about $1.60). Check listeners are drawn from their sheets, no out-of-scene item appears, and the framing follows staging (VIS-T15/T34).
