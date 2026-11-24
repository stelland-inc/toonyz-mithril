# Intent: RC3 shots whose inputs did not change are paid for again

- **Author:** mizan
- **Issue:** none yet (batch 13; WR R5 "content-addressed artifact store; clips keyed by input digest")
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A clip belongs to one video plan. Rebuilding the plan, for example after a cap change or after one frame was redrawn, starts a new plan, and Generate renders every shot again. That includes shots whose Seedance request and spoken line are byte for byte the same as a clip already made. Each costs about $0.6–1.2.

A fix to one shot costs an episode.

## Proposed outcome

Behind a default-off gate (`RC3_CLIP_REUSE_ENABLED`):

1. **Store.** Every finished clip of a chained (Generate) job is stored under the digest of its inputs, in `projects/{p}/rc3ClipReuse/{digest}`. The inputs are:
   - the Seedance request as submitted: prompt, first frame or references, length, aspect, audio flags;
   - the spoken line laid on it: text, voice and tag, or the skip reason;
   - the model.

   The entry holds the shipped video, its lip-sync and dialogue data, its last frame and its checks. A clip with an unknown cost is not stored.
2. **Reuse.** A chained job whose digest is stored takes that clip instead of calling Seedance:
   - it costs $0 and records `reusedFrom`;
   - the clip card says so;
   - the earlier draw of the shot goes to history, as with a new render.
3. **A Redo always renders.** A Redo is not chained, and asking for a new take means a new take.

## Out of scope

- **Invalidating only the affected nodes when the script or direction changes** (the rest of R5). A changed input simply gives a new digest.
- **Sharing clips across projects.** The store is per project.
