# Plan: Reuse RC3 clips by input digest, behind a gate

Source: intent/rc3-unchanged-shots-are-paid-again/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Flow (clip handler, `RC3_CLIP_REUSE_ENABLED`, chained jobs only)

1. **Build.** The request is built and the clip doc is written `submitting` as before.
2. **Digest.** `clip_input_digest(submit.model_dump(), _line_key(lipsync), SEEDANCE_MODEL)` is a SHA-256 of the JSON with sorted keys.
3. **Hit.** `runs.get_clip_reuse(project, digest)` finds a stored clip. The handler writes `done`:
   - the `REUSED_FIELDS` from the entry;
   - `costUsd 0.0`, `reusedFrom`;
   - the earlier draw pushed to history (`_draw_entry`).

   The job completes with no Seedance call, and the chain continues as usual.
4. **Miss.** The normal render runs. After the `done` write, a clip with a known cost is stored (`_keep_for_reuse`, fail-open).

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/core/rc3_video.py | `REUSED_FIELDS`, `clip_input_digest` |
| app/services/firestore.py | `get_clip_reuse`, `put_clip_reuse` (`projects/{p}/rc3ClipReuse/{digest}`) |
| app/workers/handlers/rc3_clip_generation.py | the reuse check before Seedance; `_draw_entry` (shared with the normal history push); `_line_key`; `_keep_for_reuse` |
| app/config.py | the gate |
| tests/test_rc3_clip_reuse.py (new) | the digest follows every input; stored, then reused with no submit and cost 0; a Redo renders; nothing stored without the gate |

**Frontend**

| File | Change |
|------|--------|
| types.ts | `Rc3Clip.reusedFrom?` |
| VideoSection.tsx + test | "reused the SHx clip made from the same inputs (no cost)" |
| public/translations.csv (+ generated) | `rc3_video_reused` |

## Verification

- **Backend:** reuse tests 3 passed; full suite 3,860 passed; 8 failures, the same known environment failures as before.
- **Frontend:** VideoSection tests 66 passed; `tsc` and ESLint clean.
- **QA (in A3):** build a second plan for the batch 1 storyboard after changing one frame and Generate. Only that shot renders.
