# Intent: RC3 clips have no final cut

- **Author:** Rafi Ramadhan
- **Issue:** #1017 (child of #979)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-12

## Problem
RC3 is the main text-to-video pipeline (since 2026-11-06), but it ends at loose clips. The
`rc3-video` step (`Rc3VideoStep` → `VideoSection`) shows one Seedance clip per shot. Nothing
in `src/components/Mithril/Rc3Script/` trims, reorders, captions, merges or exports them. A
PD who finishes an RC3 project cannot get one finished video out of Mithril.

The A pipeline has this step: `timeline-review` (`WebnovelTrailerTimelineReview`), a tool
stage after `video-gen`. It cannot serve RC3 as it stands:
- It loads clips from the A clip store (`getWebnovelTrailerClips`). RC3 clips are `Rc3Clip`
  docs under run → direction → storyboard → video plan.
- It builds captions from A storyboard scenes (`getScenesForPart`). RC3 dialogue lives in
  the RC3 script beats.
- `/api/mithril/trailer/concat` re-reads the A clip store (`getWebnovelTrailerClipsByPart`).
  The timeline it receives holds ids and trims, not video URLs.
- The step order adds it only after `video-gen` (`MithrilContext.tsx` `pipelineStageIds`,
  `Mithril.tsx` `lastStageId`).

A second gap sits in `rc3-video`: each clip keeps its earlier draws in `clip.history`, but
the step only shows their count ("N earlier draws", `VideoSection.tsx`). The PD cannot go
back to an older draw that was better than the latest.

## Proposed outcome
A new final-cut step follows `rc3-video` on both RC3 project types (`text-to-video-rc3`,
`webnovel-trailer-rc3`; they share `RC3_STAGES`). In it the PD:
1. Picks the run, direction and storyboard, the same way as the other RC3 steps. The cut
   uses the video plan selected in `rc3-video` (the `#1`, `#2`… builds). If none is
   selected, it uses the newest plan.
2. Sees that plan's clips on the existing timeline editor (`VideoTimelineEditor`), in shot
   order. The editor's usual edits work: trim, reorder, speed, volume, fades and the
   captions toggle.
3. Sees captions timed to each spoken line. Where the clip has measured line timing
   (`dialogueTiming`, #1009), each line shows at its own moment, so a clip with two
   speakers gets two captions. A clip with no timing shows its line over the whole clip,
   as A does. Captions are in Korean only, the language the clip speaks. There is no
   KO/EN switch, because RC3 stores no English dialogue (#1010).
4. Exports through the existing `ExportDialog` and gets one mp4. It downloads when ready and
   is saved as the project's final video, the same way A's export works.

In `rc3-video`, the PD can mark any earlier draw of a clip as the one to use, instead of
the latest. The final cut always takes the marked draw, and the choice is made only in
`rc3-video`, not in the timeline.

Agreed behavior (originator, 2026-11-12):
- **Missing clips: warn, then export what is ready.** If a shot has no finished clip
  (`failed`, still generating, or never drawn), the step names those shots by number.
  Export joins the finished clips in shot order, and its result names what was left out.
  Export is never blocked, and nothing is dropped silently.
- **Audio: the draw the PD chose in `rc3-video`, as it shipped.** That is the lip-synced
  clip when lip-sync ran on that draw (`lipsyncStatus: 'applied'`), and the raw clip
  otherwise. No per-clip choice between lip-synced and raw.
- **Export runs on the backend, as its own job.** RC3 cuts may run past the Next.js concat
  route's 300 s `maxDuration`, so export is a backend job that reports progress through
  Firestore. It is a new RC3 job type, not an extension of `video-assemble`, so the
  video-to-video contract stays untouched. The job reads each chosen draw from Firestore
  itself and does not trust clip URLs sent by the browser.
- **Credits: export is free.** It runs on our own ffmpeg with no provider cost. Its compute
  cost is logged and added to #1014's list of RC3 spend that is not booked yet. It is not
  charged here.
- **A stays as it is.** `timeline-review` keeps working exactly as today on every A type.

## Affected users and systems
- Users: PD / creator.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: new step after `rc3-video`; `rc3-video` gains the draw choice. `timeline-review`
  (A types) must not change.
- Backend: a new export job type (full new-job-type checklist in CLAUDE.md). The existing
  `video-assemble` job is video-to-video only (takes `restyle_job_ids`, no trims or
  captions) and is left unchanged.
- Data: reads `Rc3VideoPlan`, `Rc3Clip` (`videoUrl`, `history`, `durationSec`, `order`,
  `status`, `lipsyncStatus`, `dialogueTiming`) and the RC3 script beats. Writes the chosen
  draw on the clip and the project's `finalVideoUrl`, like A. RC3 clips made before
  lip-sync (#1009) or before line timing shipped must still load.
- Prompts: none.

## Constraints
- No new user-facing settings beyond what the timeline editor already has
  ([[feedback_ease_of_use_no_knobs]]). Reasons for left-out shots go in the warning and
  the logs.
- A's `timeline-review` and the A concat path keep their behavior. Any shared route
  change must be backward-compatible.
- The timeline editor holds one caption per clip today. Timed captions must not change how
  A's `timeline-review` captions look or export.
- Choosing an older draw must not delete or rewrite any draw. Cost history stays intact.
- The frontend never polls the backend; export progress comes through Firestore.
- Originator suggests putting the trim, concat, caption and fade work in a pure shared
  `app/core/` module, so `video-assemble` or A's concat route can move onto it later.
  This is for the spec to decide; this change does not migrate them.
- New Mithril UI text uses typed `t()` keys (KO first). No raw Hangul.
- Stage keys only, no hardcoded numeric stage ids in navigation.

## Out of scope
- A single voice or music track laid over the whole cut (ElevenLabs SFX/BGM).
- Booking credits for export (that belongs to #1014).
- Filling a missing shot with a still frame or placeholder.
- Changes to `timeline-review` on the A types.
- English (or any translated) subtitles. If needed later, that is its own intent that
  covers export for both pipelines.
- Moving `video-assemble` or A's concat route onto the new export code.

## Measurement
No baseline: RC3 has never produced a merged video. First step: measure a real sandbox RC3
run (shot count, total clip seconds) to size the export job.

Done means one sandbox RC3 project of each type exports an mp4 whose shot order, length (sum
of trimmed clips) and captions match the timeline, with lip-synced audio on the shots that
had it. In the same project, a clip set to an older draw exports that draw. A second run
with one failed shot exports the rest and names the missing shot.

## Open questions
None. All answered by the originator on 2026-11-12.
