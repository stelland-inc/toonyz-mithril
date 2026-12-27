# Spec: A demo storyboard made from a finished video

- **Issue:** #1186
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-23

Backend and frontend, the storyboard, video and final cut steps only, for the projects that turn it on. Built on
`sandbox` and shown there. No prompt change, no AI call and no new collection. New UI text in Korean and English.

---

## 1. Summary

In a demo project, the last three steps are filled from one uploaded video:

| Step | What it shows | Where it comes from |
|---|---|---|
| Final cut (45) | The finished video | Uploaded here |
| Video (44) | One clip per shot, and the tools to fix the cuts | The finished video, cut by shot count |
| Storyboard (43) | One picture per shot, with camera, action and dialogue | A frame 10% into each clip, and the direction |

A backend job finds the strongest cuts, one fewer than the direction has shots, and saves their times on the
direction. Clip 1 is shot 1, clip 2 is shot 2, and so on. The video is never cut into files: a clip is the uploaded
video played between two times, and a picture is that video paused at one time. "Piece" below means one such clip.

## 2. Facts (from code on `sandbox`, 2026-12-23)

1. Both RC3 project types share `RC3_STAGES` (`config/projectTypes.ts:232`). RC3 types are also listed by name in
   `isRc3ProjectType`, `ProjectListPage.tsx`, `ContinuitySection.tsx` and others, and on the backend in
   `id_converter_generation.py:104`. A new project type would have to be added to each.
2. Stages 43, 44 and 45 render `Rc3StoryboardStep`, `Rc3VideoStep` and `Rc3FinalCutStep`. The storyboard step picks an
   approved run and direction (`useRc3Upstream`, depth 2). The video step also needs an approved storyboard, and the
   final cut works from a video plan and its clips. A demo project has none of those three.
3. A direction is `projects/{p}/rc3Runs/{r}/directions/{d}`. The page already listens to it, and `toRc3Direction`
   passes unknown fields through, so a new field on it reaches the page.
4. `directionDigest` is the digest of the direction's own content, so another field on the document does not change
   it or undo the approval.
5. A direction edit (`apply_shot_edit`) changes a shot's text, acting and assets only. It cannot add, remove or
   reorder shots. A direction made again is a new document.
6. A shot has `camera_movement`, `composition`, `acting` and `primary_beat_ids`. Dialogue is the text of those beats
   in the run's script where `kind` is `dialogue` (`shotBeats` in `ShotView.tsx`).
7. `/api/video-splitter/orchestrator/presign` gives a 5-minute upload link for
   `projects/{p}/source_clips/{uuid}.mp4`. It checks the session but not the project. Its submit route does check the
   project (`check_source`), and accepts that key.
8. The splitter worker runs `detect(video_path, ContentDetector())` (PySceneDetect 0.7.4 locally: threshold 27,
   shortest scene 15 frames). A `StatsManager` gives each frame's score (`content_val`), so cuts can be ranked. The
   worker reads the whole file into memory.
9. `refuse_if_running` with `TARGET_FIELDS` allows one running job per target.
10. The step bar (`rc3StepOverview`, `storySetup/stepStatus.ts`) makes video wait for an approved storyboard and final
    cut wait for a plan with clips. A waiting step can still be opened, but it is marked as a preview and Next into it
    is held.
11. A direction leaves the picker when its script is no longer current or a sheet it read changes (`useRc3Upstream`).

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | Two switches, both needed. The service: `RC3_VIDEO_STORYBOARD_ENABLED` on the backend, off by default, which the page reads as `videoStoryboard` in `/rc3-approvals/config`. The project: `videoStoryboard: true` on the project document, set by its owner or an admin in the project's settings (`RenameProjectModal`), as `outputLanguage` is. "Listed project" below means one with both on. | Fact 1. Normal projects on the same deployment are untouched, with no new project type. A PD chooses the project with no deploy. |
| D2 | For a listed project, each of the three steps shows its demo page instead of its normal content, chosen in `Mithril.tsx` so the existing step files are not touched. All three pick only the run and the direction. No step is added, and the order stays storyboard, video, final cut. | Fact 2. The audience sees the usual flow. The person preparing the demo opens Final cut first. |
| D3 | The upload uses the existing presign route, with `canWriteProject` added to it (403). | Fact 7. Someone without access is already refused at submit, so allowed users see no change. |
| D4 | MP4 only, 512 MB at most. The page checks before the upload and the worker checks again before the download. The presigned link itself sets no size, so a larger file can still reach S3; it is never used. | Fact 8, and the same limit as `/api/mithril/s3/video`. |
| D5 | A new job, `rc3_finished_video`, on one direction, one at a time. Submit checks, in order: the service switch (404), owner or admin with `accessible_project` (403), the project's switch (404), the project's series (403), the source file (403), the direction is approved (409), none running (409). No spend check. | Facts 7, 9. The video splitter is not changed. Only CPU is used. |
| D6 | The worker finds cuts with `ContentDetector` at its defaults and ranks them by frame score. With N shots it keeps the N−1 strongest. | Intent D2. |
| D7 | With too few cuts, it splits the longest piece in half until there are N, and marks each added cut as guessed. If no piece is long enough to halve, all cuts are spaced evenly and all are guessed. | Intent. A guessed cut needs a person. |
| D8 | A piece is at least 0.5 seconds. If the video is shorter than N × 0.5 seconds, the job fails with a clear message. | About the detector's own shortest scene at 30 fps. |
| D9 | The result is one field on the direction, `finishedVideo` (section 4), written by the backend only. | Facts 3, 4. No new collection. Progress and failure are read from the job, as for a direction job. |
| D10 | A new upload replaces the video, cuts and chosen frames, after the page asks. The replacement is written only when its job succeeds, so a failed one leaves the old storyboard in place. | Cut times mean nothing on another video. |
| D11 | A direction edit keeps the video and cuts. The page shows the new text with a notice that the direction changed after the video was added. | Fact 5: the shot count cannot change. |
| D12 | A direction made again starts with no video. | Fact 5: its shots may differ. |
| D13 | Pictures are `<video>` elements paused at a time, loaded as they come near the screen. No image is extracted or stored. | Moving a cut needs no new job. If playback proves too heavy, `extract_frames` can make stills. |
| D14 | Cuts are fixed as a draft on the page and saved together. Save is allowed only with exactly N−1 cuts, so removing one means adding another. On the same video, the last save wins. | One person prepares the demo. |
| D15 | The page shows how many cuts were found against how many were needed. | A difference is the only sign the app has that a pairing may be wrong. |
| D16 | Frame picker (optional): 5 positions in the piece, at 10, 30, 50, 70 and 90 %. The position is saved, not the time. | It still fits after a cut moves. |
| D17 | For a listed project, all three steps wait only for an approved direction. All three are complete once the direction has a finished video with no guessed cut left to check, and need attention while one is left. | Fact 10. Otherwise they show as waiting and Next is held. |
| D18 | Upload and replace are on Final cut only, fixing cuts on Video only, and the frame picker on Storyboard only. Before the upload, Video and Storyboard say the video is added in Final cut, with a link to it. | One place for each action. |
| D19 | All three steps label the video as uploaded. Export, music, captions and final approval are not shown for a demo project. | It was not made by the app, and those tools need a plan and clips. |
| D20 | Turning the project's switch off deletes nothing: the normal steps come back, and the video and cuts stay for when it is turned on again. Turning it on asks first when the project already has a storyboard, a video plan or a final cut, since those are hidden (not deleted) meanwhile. | A PD can turn it on for a real project. |
| D21 | A copied project starts with it off. | `copyProject` names the fields it carries, and this is not one of them. |

## 4. Data

`finishedVideo` on the direction document:

| Field | Meaning |
|---|---|
| `videoUrl` | The uploaded video on the videos CDN |
| `durationSec` | Measured with ffprobe |
| `cuts` | N−1 times in seconds, rising. Piece i runs from cut i−1 (or 0) to cut i (or the end) |
| `guessedCuts` | The times in `cuts` that were not detected (D7) |
| `detectedCount` | Cuts found before D6 and D7 |
| `directionDigest` | The direction the video was added to (D11) |
| `picks` | Optional: shot ID → position from 0 to 1 (D16) |
| `jobId`, `uploadedBy`, `uploadedAt`, `editedAt` | Who and when |

Start and end times are worked out from `cuts`, so pieces cannot overlap or leave a gap.

## 5. Requirements

Switch and access
- R1. With the service switch off, or for a project that did not turn it on, the three steps, the step bar and every
  request are as today.
- R2. The new backend routes answer 404 with the service switch off or for a project that did not turn it on, and 403
  for anyone but its owner or an admin.
- R25. The project's settings show the switch only while the service switch is on, and only for an RC3 project. It
  follows D20.
- R3. The presign route answers 403 for a project the user may not write. The video-to-video page works as before.

Cutting
- R4. A direction with N shots always gets exactly N pieces that cover the whole video, each at least 0.5 seconds.
- R5. With more than N−1 cuts found, the N−1 with the highest scores are kept, in time order.
- R6. With fewer, the longest piece is split until there are N, and those cuts are in `guessedCuts`.
- R7. A one-shot direction gets one piece and no cuts.
- R8. A file that is not a readable video, is too large or is too short fails with its own message, and nothing on the
  direction changes. The message is on Final cut.
- R9. The job finishes after the tab is closed, and a reload shows it as running until it ends.

Storyboard page
- R10. The layout of the normal storyboard step: a tile per shot in the direction's order, with its picture and shot
  number, and beside them the open shot's picture, camera, action and dialogue. A shot with no dialogue shows none. Text
  is read-only.
- R11. The picture is 10% into the piece, or the chosen position (D16).
- R14. The page shows the notice in D11.


Video page
- R12. The layout of the normal video step: a tile per clip in the direction's order, with its shot number and length,
  and beside them the open clip's player and the tools for the cuts at its start and end. A person can play one clip on
  its own; it stops at the clip's end.
- R13. The page shows the counts (D15) and marks both clips beside a guessed cut.


Fixing cuts (Video page)
- R15. A person can move a cut to the player's current time, remove a cut, and add one at the current time.
- R16. Save is disabled, with the reason shown, until there are N−1 cuts with every piece at least 0.5 seconds. The
  backend checks the same rules and refuses with 400.
- R17. Saving a moved cut removes its guessed mark. A person can also confirm a guessed cut without moving it.
- R18. Unsaved cuts are marked as unsaved, and are still there after changing steps or reloading in the same tab.
- R24. Saving is refused with 409 when the video was replaced after the page read it.

Final cut page
- R19. A person can upload the finished video, watch it whole, and replace it after a question (D10).
- R20. While the job runs the page shows its progress, and Video and Storyboard keep showing the old result, if any.


All three pages
- R21. With no approved direction, the step says so, as it does today.
- R22. The step bar follows D17, and Next works from Direction through to Final cut.
- R23. A cut fixed on Video changes the pictures on Storyboard with no reload.


## 6. Risks

- **A wrong cut shifts every shot after it.** R13 and the player help a person see it, but the app cannot detect it
  when the counts happen to match. Someone checks every shot (intent, Done when).
- **Cut detection may do badly on this style.** Fades are missed, and flashes or fast motion look like cuts. The
  sample video decides. If it does badly, a person sets most cuts by hand, which R15 allows.
- **Many players on one large file may load slowly.** Try it on the sample. A web-optimised MP4 helps; D13 names the
  fallback.
- **A browser may not play the file** even though ffmpeg reads it (for example HEVC). Ask for H.264.
- **All three pages can go empty.** Redrawing a character or place, or changing the script, takes the
  direction out of the picker (fact 11). The video stays saved on it, but the demo project should not be changed after
  the video is made.
- **The audience may think the app made this video.** The steps look like the usual flow. D19 labels the video as
  uploaded; whoever presents should say so too.
- **The direction's text may not describe the picture** if the studio changed a shot. The page shows the direction's
  text as it is.

## 7. Out of scope

As in the intent. Also: trimming or reordering clips, downloading single clips, and approving the uploaded video as the
episode's final cut.

## 8. Open questions

1. From the intent: who makes the video, whether they can keep every shot in order with nothing added, and the demo
   date (it decides D16).

Answered 2026-12-23: the video and final cut steps are used, not hidden (D2); the demo is on sandbox; this is built on
`sandbox`.
