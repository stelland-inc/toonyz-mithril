# Intent: An RC3 episode with more than 20 clips cannot be exported, and the page does not say why

- **Author:** mizan
- **Issue:** none yet (batch 2 of the production-workflow redesign; enabler for RC-3)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The final cut refuses more than 20 clips, and more than 180 s:
- `RC3_CUT_MAX_CLIPS = 20` on the request (`models/job.py`);
- `MAX_CLIPS = 20`, `MAX_TOTAL_SEC = 180` in the builder (`core/video_cut.py`).

The limit was sized so that one ffmpeg graph never decodes more inputs than the shared worker can carry (#1017 plan step 1: the sandbox audit saw at most 17 clips and 45 s).

In the 2026-11-13 batch 1 run:
- **One framing per shot planned 28 shots for a 60 s episode.** 25 clips rendered before the cost cap stopped the chain.
- **"Export final cut" then failed with a 422.**
- **The reason never reached the page.** The Next.js route keeps `detail` only when it is a string, and a FastAPI validation detail is a list. The page showed "Could not start the export: Failed to submit RC3 cut job" in a toast that disappears.

Any episode longer than 20 shots therefore has no export, with or without the batch 1 gates.

## Proposed outcome

1. **Raise the limits, and keep the per-graph size.**
   - A cut may hold up to 60 clips and 600 s.
   - Up to 20 clips nothing changes: the same single graph writes the output.
   - A longer cut renders groups of at most 20 clips with that same graph to MP4 segments, then joins them with the ffmpeg concat demuxer by stream copy. No re-encode, so the worker never holds more inputs than today.
   - Each group is its own timeline, so captions and fades stay clip-local.
2. **Show the backend's reason.** The submit route turns a validation list into one line, for example "clips: List should have at most 60 items…", so the failure toast says why.

No gate: up to 20 clips the arguments are byte-for-byte the same, and above 20 the request used to be refused.

## Out of scope

- **Fitting the shot count to the target duration.** That is a separate batch 2 record, `rc3-shot-count-ignores-target-duration`.
- **Transitions other than hard cuts and the existing per-clip fades** (redesign batch 5).
