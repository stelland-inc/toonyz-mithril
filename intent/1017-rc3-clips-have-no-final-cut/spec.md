# Spec: RC3 clips can be cut into one finished video

- **Issue:** #1017 (child of #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-12

Sandbox first, behind the RC3 kill-switch (`NEXT_PUBLIC_RC3_ENABLED`). Frontend and backend. No
prompt changes, no new feature gate (the step only exists on RC3 types, which the kill-switch
already gates).

---

## 1. Summary

A new stepper step, `rc3-final-cut`, follows `rc3-video` on both RC3 types. It loads the clips of
the selected video plan into the existing timeline editor, using the draw the PD chose for each
clip, with captions timed to the dialogue. Export sends the timeline to a new backend job,
`rc3_cut`. The job reads each chosen draw from Firestore, trims, captions and joins them with
ffmpeg, uploads one file and writes the result to Firestore. The page downloads it when it lands.
`rc3-video` gains a "use this draw" choice on each clip's earlier draws.

## 2. Facts (from code, 2026-11-12)

1. **Clips.** `projects/{p}/rc3Runs/{run}/directions/{d}/storyboards/{s}/videoPlans/{plan}/clips/{shotId}`
   (`services/firestore/rc3Runs.ts:536`). One clip per plan job (`jobKey` = the plan's `job_id`);
   a plan job can cover several shots (`Rc3VideoPlanJob.shot_ids`). `order` is the index in the plan.
2. **Draws.** A redraw moves the previous `videoKey`/`videoUrl`/`seedanceTaskId`/`costUsd`/`drawnAt`
   into `history` and writes the new draw as the current one (`rc3_clip_generation.py:547`).
   History entries do **not** keep `lipsyncStatus` or `dialogueTiming`. `rc3-video` shows only
   the count of earlier draws (`VideoSection.tsx:412`).
3. **Shipped file.** `videoUrl` is the shipped mp4: the lip-synced render when lip-sync applied,
   otherwise the raw render with a plain TTS mux when there was a line and a voice
   (`rc3_clip_generation.py:476`, `:516`). The raw render is archived as `rawVideoKey`.
4. **Line timing.** `dialogueTiming: {beatId, startSec, endSec}[]` is written only on lip-synced
   ships (#1009). A clip's spoken beats are the `kind == "dialogue"` beats in its shots'
   `primary_beat_ids`, in order (`core/rc3_dialogue.py:48`, `job_line`).
5. **Staleness.** `isRc3ClipCurrent` (`rc3Runs.ts:765`) fails a clip whose frame, storyboard
   or prompt changed after it was drawn. History entries carry none of the pins, so an older draw's
   staleness cannot be computed.
6. **Plan selection.** `rc3-video` keeps the selected plan in local state (`VideoSection.tsx:823`,
   default `plans[0]`). `Rc3Selection` (`hooks/useRc3Selection.ts`) holds part/run/direction/
   storyboard only, and only in memory: a reload clears it.
7. **Timeline editor.** `TimelineClip` (`VideoTimeline/mockClips.ts`) has one `caption?: string`
   per clip. The editor shows the current clip's caption (`VideoTimelineEditor.tsx:57`). Captions
   cannot be edited in the editor.
8. **A export.** `concatClipsToSingleVideo` (`utils/video/concatClips.ts`) scales/pads to the
   canvas, applies `atempo`/`setpts`, fades and volume (`utils/video/exportSpec.ts`), burns the
   caption with `drawtext` from a text file using `public/fonts/NotoSansKR-Variable.ttf`, and
   uploads to `projects/{p}/trailer/merged_*.{ext}`. It runs in a Next.js route with
   `maxDuration = 300`.
9. **Backend.** One Taskiq queue, `mithril_jobs` (`workers/broker.py:29`). The worker image
   installs `ffmpeg` (`Dockerfile:8`) but **no CJK font**. `services/lipsync_media.py` already
   wraps ffprobe/ffmpeg calls. `video_assemble` takes `restyle_job_ids` and stays untouched.
10. **Step chaining.** The `timeline-review` splice (`MithrilContext.tsx:731`, `Mithril.tsx:286`)
    is only for a tool stage after stage 8. A normal stage at the end of `RC3_STAGES` needs none.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | Step | New stage `{ id: 45, key: 'rc3-final-cut', component: 'Rc3FinalCutStep' }` at the end of `RC3_STAGES`, visible in the stepper. | Intent: new step after `rc3-video`. Fact 10: no chaining hack needed. |
| D2 | Plan choice | Add `planId` to `Rc3Selection`. `rc3-video` writes it when the PD clicks a plan button. The cut uses that plan, else the newest plan of the storyboard. The cut step also shows a plan picker (`Rc3UpstreamPicker`, same as the others). | Intent outcome 1. Fact 6: today the choice is lost when the PD leaves `rc3-video`. |
| D3 | Chosen draw: storage | New optional clip field `chosenVideoKey: string \| null`, written by the page (merge), like the approvals. Null or missing = the current draw. Valid only if it equals `videoKey` or a `history[].videoKey`, otherwise it is treated as null. | Intent: the PD can pick an older draw. Fact 2: history already keeps the files, so nothing is deleted or rewritten. |
| D4 | Chosen draw: after a redraw | A new draw clears `chosenVideoKey` (the clip handler writes `null`), so the newest draw becomes the one used. | A redraw is paid and deliberate: the PD wants to see it. Keeping the old pick would make the redraw look like it did nothing. The old draw stays one click away in the list (D5). The handler's write also settles any race with the page. |
| D5 | Chosen draw: UI | In `rc3-video`, the "N earlier draws" count opens a list of draws (newest first: time, cost, a player). Each has "Use this draw"; the chosen one shows a "Used in final cut" badge. | Intent: the choice is made only in `rc3-video`. |
| D6 | History keeps line data | From now on a history entry also copies `lipsyncStatus` and `dialogueTiming`. Old entries without them still load. | Fact 2: otherwise an older draw always loses timed captions. |
| D7 | Which clips appear | Every plan job in `order`. A clip with no finished draw (`failed`, `queued`, `submitting`, `generating`, or a chosen key that no longer resolves) is left out and listed by shot number in an amber note above the timeline. Export is enabled as long as one clip is ready. | Intent: warn, never block, never silent. |
| D8 | Stale clips | A ready clip whose current draw fails `isRc3ClipCurrent`, or whose chosen draw is an older one (fact 5), gets an amber "older than the current frame/prompt" note on its timeline label. It is still used. | Warn-only, same as D7. Older draws cannot be checked, so an older draw only gets the note when its current draw is stale. |
| D9 | Captions: text | Each clip's dialogue beats (fact 4 rule, raw beat text, Korean). Narration and action beats get no caption. This includes lines the unnamed-speaker repair (ff0ec523) turned into narration. | Intent: captions follow what the clip speaks. RC3 never voices narration (lip-sync and TTS read `kind == "dialogue"` only), so a narration caption would be text with no sound. Narration captions, if PDs ask, are a later change. |
| D10 | Captions: timing | New optional `TimelineClip.captionCues?: { startSec, endSec, text }[]` in source-clip seconds. A draw with `dialogueTiming` gets one cue per timed beat. A draw without it gets the clip's beats joined into the existing `caption`. Preview and export map cues through trim and playback rate; a cue fully outside the trim is dropped, a cue cut by the trim is clipped. | Intent outcome 3. A clips never set `captionCues`, so A preview and export do not change. |
| D11 | Caption rule lives in one place | A pure TS function `rc3TimelineClips(plan, clips, direction, script)` builds the `TimelineClip[]` (draw, URL, duration, cues). The browser sends the cue text and times with the export. | Caption text is not a trust risk (it only goes into the PD's own file), so no Python copy and no parity test. |
| D12 | Export job | New `JobType.RC3_CUT = "rc3_cut"`, routes `/api/v1/rc3-cut-jobs/{submit,status,cancel}`, handler `rc3_cut_generation.py`, Taskiq task, Next.js proxies `/api/rc3-cut/orchestrator/{submit,status,cancel}`. Full CLAUDE.md new-job-type checklist. | Intent: new RC3 job, `video_assemble` untouched. |
| D13 | Request | `{ project_id, run_id, direction_id, storyboard_id, plan_id, clips: [{ shot_id, video_key, trim_in, trim_out, playback_rate?, volume?, fade_in?, fade_out?, caption?, caption_cues? }], captions_enabled, export_options }`. `clips` order is the timeline order. | Ids, not URLs. |
| D14 | Server checks | The handler loads each clip doc and accepts `video_key` only if it is that clip's `videoKey` or a `history[].videoKey`. It then reads the file from S3 by key. Trims, rate, volume and fades are clamped to the same limits as `exportSpec.ts`. Caption text is capped (500 chars per cue, 50 cues per clip). Unknown shot or key fails the job with `invalid_request`. | Intent: never trust browser URLs. |
| D15 | ffmpeg work | A pure `app/core/video_cut.py` builds the ffmpeg arguments (canvas, trims, rate, fades, volume, silent audio for clips without audio, `drawtext` per cue with `enable='between(t,a,b)'`). The handler downloads, probes, runs, uploads. Output: one `format`/`aspect`/`resolution` file per `ExportOptions`, same look as A (fact 8). | One place to test. Intent: shared module suggested, A not migrated. |
| D16 | Font | Ship `NotoSansKR-Variable.ttf` in the backend image (copied into `mithril-backend/assets/fonts/`, path from settings). | Fact 9: the worker has no CJK font; drawtext needs a file. |
| D17 | Result | Job result doc `.../videoPlans/{plan}/cuts/{jobId}`: status, progress, `videoKey`, `videoUrl`, `downloadFileName`, `durationSec`, `leftOut: shotId[]`, `latencyMs`, `renderSec`, `error`. On success the handler also writes the project's `finalVideoUrl` (the field A's `updateMetadata` writes). S3 key `projects/{p}/rc3/{run}/cuts/{jobId}.{ext}`. | Fact 9 + CLAUDE.md: status flows through Firestore, never polled. Written by the backend so leaving the page does not lose it. |
| D18 | Page flow | Export → submit → progress bar from the cut doc (`onSnapshot`). On `completed` while the page is open: download starts, toast. The latest cut of the plan shows open with time, length and a download button. Older cuts sit in a collapsed "Earlier cuts (N)" list with the same fields. A second export while one is running is disabled. | Intent outcome 4. A PD who left still gets the file (R8) and can re-download an earlier version. The cut docs exist anyway (D17), so the list costs one query. CLAUDE.md hook pattern (initial snapshot race, jobs lost on navigation). |
| D19 | Cost | No credit booking. The cut doc keeps `latencyMs` and `renderSec`; the handler logs them. #1014 gets a comment naming `rc3_cut` as unbooked RC3 spend. | Intent: free, logged, listed under #1014. |
| D20 | i18n | New `t()` keys in `public/translations.csv`, ko first. No raw Hangul. | CLAUDE.md. |

## 4. Requirements

- R1. On both RC3 types, `rc3-final-cut` shows in the stepper after `rc3-video`; `timeline-review`
  on the A types looks and exports exactly as before (A snapshot tests unchanged).
- R2. With plan `#2` selected in `rc3-video`, the cut step opens on plan `#2`; with none
  selected, on the newest plan.
- R3. Marking an older draw in `rc3-video` makes the cut use that file; a redraw afterwards makes
  the cut use the new draw (D4). No draw or history entry is changed by marking.
- R4. A lip-synced clip with two timed lines shows two captions at their measured times in the
  preview and in the exported file; a clip without timing shows its line for the whole clip.
- R5. A plan with one `failed` clip shows the amber note naming that shot, exports the rest in
  order, and the cut doc's `leftOut` names it.
- R6. A request naming a `video_key` that is not on that clip (or a clip of another plan) fails
  with `invalid_request` and uploads nothing.
- R7. The exported file's length equals the sum of trimmed clip lengths ÷ playback rate, ±0.1 s
  per clip; its order matches the timeline.
- R8. Leaving the step while the export runs and coming back shows the finished cut in the list.
- R9. Clips drawn before #1009 or before D6 still load (no `dialogueTiming`, old history entries).

## 5. Risks and proof

- **Long cuts.** The worker holds every clip on disk and runs one ffmpeg graph. A 40-clip plan is
  ~40 inputs in one filter graph. Measure first (plan step 1): shot count and total seconds over
  sandbox `rc3Runs` plans. If the largest is far past a few minutes, render clips one by one into
  segments and concat with the demuxer instead of one graph.
- **Worker time.** A cut competes with paid clip jobs on `mithril_jobs`. Accepted for sandbox;
  revisit if cuts delay clips.
- **Font size in the image** (~10 MB). Accepted.
- **`chosenVideoKey` written by the page** races with a running redraw. The handler's write wins
  (D4) — the newest draw is used, which is the expected result.
- **Two caption paths in the editor** (`caption` and `captionCues`). Kept apart by D10: cues only
  when set; A never sets them.

Proof:

1. Unit, backend: `core/video_cut.py` argument builder (trim, rate, fades, cue enable windows after
   trim/rate, clip without audio); request checks (D14) with keys from current, history, other
   clip; history copy keeps line data (D6); redraw clears `chosenVideoKey` (D4).
2. Unit, frontend: `rc3TimelineClips` (chosen draw, invalid key, left-out clips, cues vs. joined
   caption, old docs); cue mapping through trim/rate; `useRc3Selection` with `planId`.
3. Component: cut step amber notes (D7, D8), plan picker default (R2), export disabled while
   running; `rc3-video` draw list and badge (D5); A `timeline-review` unchanged.
4. `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit code), `npm run i18n:generate -- --check`,
   backend `pytest`.
5. Sandbox, free: one project of each RC3 type, export, check R4, R5, R7 on the file
   (ffprobe length, frames at cue times). R3 by marking an older draw and exporting again.

## 6. Open questions

Answered 2026-11-12 (Rafi):

1. D4: a redraw clears the older-draw pick; the new draw is used.
2. D9: captions for dialogue only, no narration captions.
3. D18: latest cut open, earlier cuts in a collapsed list.

None open.
