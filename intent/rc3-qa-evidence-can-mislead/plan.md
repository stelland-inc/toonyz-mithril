# Plan: evidence belongs to its draw; frames name their model; unpriced models are logged

Source: intent/rc3-qa-evidence-can-mislead/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_EVIDENCE_FIXES_ENABLED` | off | A new keyframe draw clears `visualQa`. A clip draw or reuse clears every `CLIP_DRAW_EVIDENCE` field before writing its own. A frame restore brings back the restored draw's model, prompt and checks (or none). |

Always on, additive only:
- the frame's `imageModel` and `sentPrompt`;
- the per-draw evidence kept in frame history entries;
- the log line for the $0.01 fallback.

## Changes

| File | Change |
|---|---|
| `app/providers/image/gemini.py` | `IMAGE_MODEL_USED` context variable: reset per call, set to the primary model or to the Imagen fallback when it returns. A context variable, so concurrent calls never see each other's value. |
| `app/workers/handlers/rc3_frame_generation.py` | Writes `sentPrompt` (the full text sent) and `imageModel`. With the gate, writes `visualQa: None` on a new draw. |
| `app/core/rc3_storyboard.py` | `DRAW_EVIDENCE`; `history_entry` keeps those fields when present; `restore_frame(..., evidence)` returns the entry's fields with the gate. |
| `app/services/firestore.py` | The restore transaction passes the gate. |
| `app/core/rc3_video.py` | `CLIP_DRAW_EVIDENCE`: lip-sync fields, dialogue timing and layers, raw and last frame, clip checks, audio QA, visual QA, redo, re-voice, reuse source. |
| `app/workers/handlers/rc3_clip_generation.py` | `_fresh_draw()` is first in the done write (then this draw's skipped-line fields, then its results) and in the reuse write. |
| `app/services/credits.py` | `_fallback()` logs each unpriced image, text or video name once. The value is unchanged. |
| `app/config.py` | The gate. |

## Verification

- **New tests,** in `tests/test_rc3_qa_evidence.py`:
  - a frame drawn by the fallback records `imageModel` and the full `sentPrompt`;
  - with the gate, a redraw clears the old checks and history keeps them; without it, nothing changes;
  - history and restore carry a draw's evidence;
  - a stale clip doc keeps its old checks, last frame, timing and reuse source without the gate, and loses them with it;
  - the fallback is booked unchanged and logged once per name.
- **Full backend:** 4,179 passed.
- **ruff:** no new errors (`rc3_frame_generation.py` keeps its old UP017).
- **Prompt lock:** 77.
- **Frontend:** no changes. The new frame fields are optional and are not read by the page yet.
- **QA (paid):** IMG-008 and VID-012 run with the gate in Q2 and Q4.
