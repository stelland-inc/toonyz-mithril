# Intent: running work is invisible

- **Author:** mizan
- **Issue:** none yet. Roadmap task P2.2 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:**
  - The cost fix is a bug fix and is not gated.
  - Progress and health are a feature behind `RC3_PROGRESS_ENABLED`, on in `rc3.v3`.
  - The labels and the silent-clip re-voice button are UI fixes.
- **Status:** draft
- **Date:** 2026-11-15

## Problem

1. **PERF-20: work cannot be seen.** A running RC3 job showed only "running" or "drawing": no phase, no ETA. Stuck work and retries were seen only in logs.
2. **VIS-24: image cost was wrong.**
   - RC3 keyframes, plates, state sheets, ability effects and Prop Designer sheets are drawn by `gemini-3-pro-image-preview`. That model lists at $0.134 per 1K/2K image.
   - Every call was booked at the flat $0.039 of the 2.5 Flash Image entry, so the ledger under-counted image spend about 3.4 times.
   - Since 2026-11-13 the sandbox booked $5.62 for 144 images, which re-price to about $19.30.
   - The head crop pass, a second image call, was never booked.
   - A 403/404 could silently switch the drawing to Imagen.
3. **UX-13: confusing labels.**
   - The dialogue record showed raw ids.
   - The child and the adult share a name (나린, 나린).
   - Items were offered as speakers.
4. **P1.6 gap.** The Re-voice button only showed when a clip had a stored raw render, so the silent clips P1.6 made re-voiceable never offered it.

## Proposed outcome

1. **Real image cost.** Every RC3 image call books the model that drew it, at its price:
   - from the call's token usage, thinking tokens included;
   - else the model's list price.

   Frames record `imageCall` (model, tokens, cost). RC3 requests never fall back to another model. The head crop pass is booked.
2. **Phase and ETA.** Script, direction, frame and clip jobs write their phase, its start time and an ETA, both on the job and on the stage doc the page watches. The ETA is the job type's 24-hour median processing time. The page shows "Drawing · about 40 s left".
3. **Health.**
   - Every job the reaper takes back is counted and raises a `rc3_stuck_job` alert (within one reaper pass).
   - Stored retries are counted by error class.
   - `GET /rc3-health` shows running jobs with phase, age, ETA and lease state, plus the counters, provider readiness and provider latency percentiles.
4. **Labels.**
   - No raw ids: a missing name is spelled out.
   - Shared names get the variant word, e.g. "나린 (어린 시절)".
   - Items and places are not offered as speakers.
5. **Re-voice.** The button shows for a clip that shipped silent when voice identity is on.

## Out of scope

- A dashboard page for `/rc3-health`.
- A seed per image call. The image model's seed support is unconfirmed, and sending an unsupported field could fail every frame.
- Phases for the plan and the cut. The cut already reports a render fraction.
