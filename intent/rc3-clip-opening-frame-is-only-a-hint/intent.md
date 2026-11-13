# Intent: The approved RC3 frame is only a hint to Seedance, so clips open somewhere else

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; RC-2, V-02, V-09; #983 left the first-frame probe open)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The PD approves one storyboard frame per shot, and the clip is meant to open on it. RC3 sends the frame and every sheet to Seedance as `role: "reference_image"` (`providers/seedance.py`) and names the frame only in text: "Image 1 is the opening frame."

Seedance 2.0 has three request modes that "cannot be mixed" (ModelArk API reference, read 2026-11-13):
- first frame, optionally with a last frame;
- multi-reference images;
- text only.

RC3 always uses multi-reference, where naming an image as the opening frame has only an "indirect" effect. For strict matching, the docs point to `first_frame` / `last_frame`.

In the 2026-11-13 batch 1 run, 2 of 25 clips opened elsewhere although the right frame was sent:
- S03_SH010 opened on the empty room for 1.5 s, then Narin popped in.
- S03_SH030 opened on a different point of view.

Nothing keeps the end of a clip either. Seedance 2.0 can return the clip's last frame (`return_last_frame`), which later continuity work needs:
- chaining a continuous action;
- checking that the next clip starts where this one ended;
- the episode's end state.

## Proposed outcome

Behind a default-off gate (`RC3_FIRST_FRAME_MODE_ENABLED`):

1. **The approved frame becomes the clip's first frame (`role: first_frame`), and no sheets are sent.**
   - Identity, outfit and staging come from the frame, which the PD already approved.
   - The prompt loses the image roster.
   - "(asset TAG)" asides are removed, and other tags become the asset's name.
   - The prompt opens with "Start exactly from the given first frame and keep every character's face, hair and clothes as they appear in it."
2. **Code chooses the mode per clip, and falls back to today's reference mode when first-frame mode would lose something.** The fallbacks are:
   - no frame image;
   - lip-sync sends reference audio (audio belongs to the reference mode);
   - the clip references a character the frame was not drawn with (they would enter with no sheet).
3. **The clip records `frameMode` and `frameModeReason`.** The clip card shows "bound as the first frame" or "reference mode: <reason>", and notes that sheets are not sent in first-frame mode.
4. **Every clip asks for its last frame.** It is copied next to the clip (`lastFrameKey`, `lastFrameUrl`; fail-open) and shown on the card.

The provider gains `bind_frames` and `return_last_frame` on the submit request, and `last_frame_url` on the status. A bound request with reference images, video or audio is refused rather than silently changed.

## Out of scope

- **Using the last frame as the next clip's first frame** (`chain`, redesign batch 5).
- **End frames for state-critical shots** (`keyframe_pair`, batch 5).
- **Measuring identity drift without sheets.** That needs the paid probe in the [design](../../docs/audit/MITHRIL_SCENE_STATE_AND_PERFORMANCE.md) §14 and the PD's go-ahead.
