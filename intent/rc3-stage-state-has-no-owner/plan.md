# Plan: stage state has no owner (part 1)

Source: intent/rc3-stage-state-has-no-owner/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

None. These are bug fixes, so they apply in every profile.

## Changes

| File | Change |
|---|---|
| `src/components/Mithril/IdConverter.tsx` | `uploadTypeRef` read by `processFile`; `handleUploadTypeChange` saves whenever a project is open. |
| `src/components/Mithril/Rc3Script/utils/runLabel.ts` | `seqById`: a stable number per doc, oldest first. |
| `components/DirectionSection.tsx`, `StoryboardSection.tsx`, `VideoSection.tsx` | Tab labels count from the oldest. |
| `hooks/useRc3Upstream.ts` | `directionSeq` and `storyboardSeq`. |
| `steps/Rc3StoryboardStep.tsx`, `steps/Rc3VideoStep.tsx` | Picker labels use the same numbers as the tabs. |
| Tests | `runLabel.test.ts` (`seqById`); `DirectionSection.test.tsx` and `VideoSection.test.tsx` follow the new numbering. |

## Verification

- **Frontend:** the Mithril suite passes (159 files, 1,881 tests). `tsc` is clean.
- **Manual (free, sandbox):** choose Single Chapter before loading a file, reload, and check the type is still Single Chapter. Then load a file and check the chapter doc is stored as `single`.
