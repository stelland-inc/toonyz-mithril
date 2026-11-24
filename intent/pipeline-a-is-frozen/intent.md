# Intent: Pipeline A is frozen

- **Author:** mizan
- **Issue:** none yet. Roadmap task P3.3 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local).
- **Type:** decision + guard (gated: `PIPELINE_A_FROZEN`, default off, in no quality profile)
- **Status:** decided 2026-11-15 (the user chose "Freeze it")
- **Date:** 2026-11-15

## Problem

- **Pipeline A is unfixed.** Pipeline A, the older text-to-video and webnovel-trailer path, still carries the audit's defects, and none of the RC3 fixes reach it:
  - VIS-23: an older image model, degraded references, keyword routing, polluted series memory.
  - VOX-14: the wrong voice per speaker, Korean-only STT, a silent soft-fail.
  - DUR-13: duration gaps, whole-clip captions, a forced 30 fps.
- **Nobody had decided its future.** The audit's RC-18 asked for a decision before any Pipeline A work.

## Decision

**Freeze Pipeline A.**
- Existing Pipeline A projects stay readable and exportable.
- Nothing new is generated in them.
- New text-to-video work goes through RC3.

## Proposed outcome

1. **The backend guard.**
   - With `PIPELINE_A_FROZEN` on, the generation routers refuse a write (POST, PUT, PATCH) whose project is a Pipeline A type, with `423 pipeline_a_frozen`.
   - Pipeline A types are `text-to-video`, `webnovel-trailer` and their `-nsfw` and `-anime-bg` variants.
   - Guarded routers: video jobs, image, background, prop design, glossary, story splitter, story adaptation, direction analysis, storyboard, I2V storyboard, storyboard editor, audio embed and series video guide.
   - RC3 projects (`*-rc3`) and other product lines pass, so the routers they share stay usable.
   - Reads, cancels and exports (audio export, video assemble) are never refused.
2. **The picker.** With `NEXT_PUBLIC_PIPELINE_A_FROZEN` on and RC3 off, the creation picker stops offering Pipeline A types. With RC3 on, creating one of those types already makes an RC3 project.

## Important

- **Production runs Pipeline A today.** `.env.production` has no RC3 keys, and Pipeline A types are what its picker offers.
- **Turn the freeze on only where RC3 serves text-to-video.** With the freeze on and RC3 off, no text-to-video path remains. So the switch is off by default and in no profile, and this change leaves production unchanged.

## Deviations

- **The Next.js-side generation routes are not guarded.** These are the `nano_banana` image route and the trailer concat. They are called by Pipeline A pages that the backend freeze already stops from producing new jobs.
- **Pipeline A pages show no banner.** A refused request shows the backend's message.

## Out of scope

- Porting any contract to Pipeline A.
- Deleting Pipeline A code.
