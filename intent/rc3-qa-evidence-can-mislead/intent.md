# Intent: RC3 QA evidence can describe the wrong draw, model or price

- **Author:** mizan
- **Issue:** none yet. This covers gaps G-IMG-1, G-VID-1 and G-OPS-2 of the master QA plan (`docs/audit/MITHRIL_MASTER_QA_PLAN.md` §10.2, local), part of step Q0, which the user approved on 2026-11-14.
- **Type:** fix (evidence and booking)
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The paid QA reads its results from the frame and clip docs and from the credits ledger. Three gaps can make it read the wrong thing.

- **A frame does not say which model drew it, or what it was told.**
  - **The model.** The Gemini image provider silently falls back to Imagen 3 on a 403 or 404 when a request has no reference images, and the frame doc stores no model, so a fallback frame would be judged as Gemini's.
  - **The prompt.** The doc keeps the storyboard text and the STAGING block. It does not keep the text actually sent, with the LASTING, ABILITY, no-lettering and correction blocks.
- **Evidence outlives its draw.**
  - **Clips.** Clip docs are merged on write. When a redraw skips or fails a step (clip checks, audio QA, the last frame, lip-sync), the previous draw's result stays on the doc and reads as this draw's. A chained shot can even start from the previous draw's last frame.
  - **Frames.** A frame redraw with vision checks off keeps the old checks, and restoring an older image keeps the newer image's checks.
- **An unpriced model is booked at $0.01 without a word.** `DEFAULT_COST_USD` hides a real price from the $100 QA budget.

## Proposed outcome

1. **Every frame records `imageModel`** (the model that drew it, taken from the provider, never guessed) **and `sentPrompt`** (the whole text sent). This is always on: it only adds fields.
2. **Each history entry keeps that draw's model, prompt and vision checks**, when the frame has them.
3. **With `RC3_EVIDENCE_FIXES_ENABLED`** (default off):
   - **A frame redraw** clears `visualQa` until the new draw is checked.
   - **A frame restore** brings back the restored draw's own evidence, or none.
   - **A clip draw or reuse** starts from none of the per-draw fields (`CLIP_DRAW_EVIDENCE`), so only what this draw produced is on the doc.
4. **An unpriced model, provider or job type is logged once** when it is booked at the $0.01 fallback. The value booked is unchanged. The QA runner also counts rows at that price.

## Out of scope

- **Verifying the frame price ($0.039 booked for `gemini-3-pro-image-preview`).** You read it from the billing console (OPS-003, IMG-013).
- **A run ID on credit rows.** QA uses one sandbox project per step instead.
- **Clip doc history entries carrying the full per-draw evidence.** History keeps what it kept before.
