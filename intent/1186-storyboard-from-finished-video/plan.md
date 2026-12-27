# Plan: A demo storyboard, video and final cut made from one finished video

Source: intent/1186-storyboard-from-finished-video/intent.md, spec.md
Issue: #1186
Status: draft
Date: 2026-12-23

Two checks first, then two parts, committed directly on `sandbox`. Neither does anything until the service switch is on
and a project turns it on, so the order does not matter. Only turning it on (step 13) needs both deployed.

## Before building

- **A. Consistency test (a person, no code).** Make 2–3 shots with the same character in the chosen tool, from the
  direction text and images copied by hand.
  Go on when: a person accepts that the character and place stay the same. If not, stop: this approach does not solve
  the problem.
- **B. Cut test on a sample video.** Run `ContentDetector` with a `StatsManager` on a sample in the demo's style, in a
  throwaway script outside the repo. Count right, missed and false cuts against a person's list. Open the same file in
  Chrome as many small paused `<video>` elements, one per shot.
  Go on when: a person can fix the wrong cuts in a few minutes, and the pictures load. If detection is poor, tune its
  threshold here before step 1. If playback is poor, use stills (spec D13) and change steps 3 and 9 first.

Part 1 and the pages do not depend on who makes the video, but A can cancel all of it, so A comes first.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/finished_video.py` (new) | pure: `pick_cuts`, `check_cuts` (D6–D8) | R4–R7, R16 |
| `mithril-backend/app/config.py` | `rc3_video_storyboard_enabled: bool = False` (D1) | R1, R2 |
| `mithril-backend/app/api/routes/rc3_approvals.py` | `videoStoryboard` in the page's config, only while on (D1) | R1, R25 |
| `mithril-backend/tests/contracts/switch_matrix/` | the switch's registry line and footprint | R1 |
| `mithril-backend/app/models/job.py` | `JobType.RC3_FINISHED_VIDEO`; submit and cuts request models, both with `rc3_run_id` and `rc3_direction_id` (the direction is `rc3Runs/{r}/directions/{d}`) | R4, R16 |
| `mithril-backend/app/services/firestore.py` | `create_rc3_finished_video_job`; write `finishedVideo` on the direction | R8, R17 |
| `mithril-backend/app/services/rc3_running_guard.py` | `"rc3_finished_video": ("rc3_direction_id",)` | D5 |
| `mithril-backend/app/api/routes/rc3_finished_video_jobs.py` (new) | submit, save cuts | R2, R16, R17, R24 |
| `mithril-backend/app/api/rc3_gate.py`, `app/api/routes/__init__.py` | register the router | R2 |
| `mithril-backend/app/workers/handlers/rc3_finished_video.py` (new) | download, probe, detect, pick, save | R4–R9 |
| `mithril-backend/app/workers/tasks.py` | the task, with `rc3_job_access.may_run` first | R2, R9 |
| `mithril-backend/tests/test_finished_video.py` (new) | cut rules, routes, handler | R2, R4–R9, R16, R17 |
| `mithril-backend/tests/test_p0_4e_rc3_job_access.py`, `test_rc3_running_guard.py` | the new job in their lists | R2 |
| `src/app/api/video-splitter/orchestrator/presign/route.ts` | `canWriteProject`, 403 (D3) | R3 |
| `src/lib/s3Writers.test.ts` | the presign route's entry goes from `gated: false` to a gated entry, shaped like `mithril/s3/presign` | R3 |
| `src/app/api/rc3-finished-video/orchestrator/{submit,cuts}/route.ts` (new) | proxies, as `rc3-music/orchestrator/submit` | R2, R16 |
| `src/lib/rc3/rc3VideoStoryboard.ts` (new) | `isVideoStoryboardProject(project, config)`: both switches of D1 | R1 |
| `src/lib/rc3/useRc3Config.ts` | `videoStoryboard` on `Rc3ServerConfig` | R1, R25 |
| `src/components/Mithril/services/firestore/types.ts`, `projects.ts` | `videoStoryboard` on the project and in `updateProject` | R1, R25 |
| `src/components/Mithril/RenameProjectModal.tsx` | the project's switch, with the question of D20 | R25 |
| `src/components/Mithril/services/firestore/types.ts`, `jobQueue.ts` | `finishedVideo` on `Rc3Direction`; job listener as `subscribeToRc3DirectionJobs` | R9, R20 |
| `src/components/Mithril/Rc3Script/utils/finishedVideo.ts` (new) | pure: pieces from cuts, picture time, draft checks | R11, R12, R16 |
| `src/components/Mithril/Rc3Script/steps/FinishedVideoStep.tsx` (new) | title, the two pickers, and one of three pages (D2) | R10–R21 |
| `src/components/Mithril/Rc3Script/components/FinishedVideo{Upload,Clips,Storyboard,Board}.tsx` (new) | the three pages, and the layout two of them share | R10–R20 |
| `src/components/Mithril/Mithril.tsx` | where a step's component is chosen: the demo page for a listed project | R1 |
| `src/components/Mithril/storySetup/stepStatus.ts`, `useRc3StepOverview.ts` | the three steps from `finishedVideo` (D17) | R1, R22 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | new text, Korean and English | all |
| tests next to each new or changed frontend file | as below | all |

`Rc3StoryboardStep`, `Rc3VideoStep`, `Rc3FinalCutStep` and the video splitter's worker are not touched.

## Part 1: backend

1. **Cut rules.** `pick_cuts(scored, shots, duration)` takes the detected cuts strongest first, skipping any within
   0.5 s of a cut already taken or of either end, until it has N−1. If it runs out, it halves the longest piece and
   marks the cut as guessed. If the longest piece cannot be halved, it spaces all cuts evenly and marks them all.
   `check_cuts` checks the count, the order, the 0.5 s minimum and the length.
   Done when: tests pass for too many, exact, too few, none, one shot, cuts close together, a video of exactly
   N × 0.5 s, and one too short.
2. **Setting, job type and storage.** Add the setting, the job type, the create function and the running-guard target.
   The job stores `rc3_run_id` and `rc3_direction_id`, so the worker can find the direction.
   Done when: the setting is off by default, the page is told only while it is on, and saving
   `finishedVideo` changes no other field of the direction, its digest or its approval.
3. **Worker.** Check the source again with `check_source`, refuse over 512 MB from `Content-Length` and while
   streaming to disk, probe with ffprobe, detect with a `StatsManager` for scores, pick, then write `finishedVideo`
   once at the end.
   Done when: with a faked download and detector, a success writes the field once, and an unreadable, too large, too
   short or refused file leaves the old field as it was.
4. **Routes.** `submit` with the checks of D5 in order; project access is `accessible_project` (owner, or an admin
   by `mithrilUsers`, not by the forwarded role) and then the series check, as the other RC3 job routes. `PUT cuts`
   takes the `job_id` of the video being edited, the full list of cuts, the ones still guessed, and the optional
   chosen frames. It refuses with 409 when the video was replaced meanwhile, and 400 when `check_cuts` fails.
   Done when: each refusal is tested, no job is created on a refusal, and a switched-off service or project gets 404.
5. **Checks.** The touched tests, one real run of the worker's detection on the sample from B, then the full backend
   suite compared with `sandbox`.
   Done when: no test fails that passes on `sandbox`, and the sample gives the same cuts as B.

## Part 2: frontend (any order with Part 1)

6. **Access and proxies.** Add `canWriteProject` to the presign route, update its `s3Writers` entry, add the two
   proxies.
   Done when: the presign route answers 401, 403 and 200 in its test, and the existing upload page's tests pass.
7. **Switch and step bar.** Add `isVideoStoryboardProject` and the project's switch in its settings (D1, D20).
   In `Mithril.tsx`, choose `FinishedVideoStep` for stages 43, 44 and 45 of a listed project. In the step overview,
   give those three steps the rules of D17.
   Done when: the switch shows only while the service switch is on, asks first when there is work to hide, and is not
   carried to a copy; for a listed project the steps wait only for the direction and complete together, and
   `stepStatus.test.ts` and `useRc3StepOverview.test.ts` pass unchanged for every other project.
8. **Final cut page.** Upload with the presign route, then submit. Show progress from the job listener, the whole
   video, an "uploaded" label, and replace after a question.
   Done when: tests cover wrong type, too large, running after a reload, failed with its message, and replace.
9. **Storyboard page.** The normal step's layout (`FinishedVideoBoard`, shared with step 10): a tile per shot, its
   picture a lazily loaded paused `<video>`, and beside them the open shot's text and dialogue, read with `shotBeats`. Show the notice in D11.
   Done when: tests cover the order, a shot with no dialogue, the picture's time, and a direction edited later.
10. **Video page.** The same layout: a tile per clip, and the open clip's player, which stops at its end. Also the counts, the guessed marks, and move, add, remove and
    confirm. The draft is kept in `sessionStorage` under the job ID, so changing steps does not lose it.
    Done when: tests cover each action, Save disabled with its reason, a 409, and the draft after leaving the step.
11. **Frame picker (optional).** Five positions per shot on the storyboard page, saved through `PUT cuts`. Drop it if
    time is short.
    Done when: a chosen frame shows after a reload and still fits after its cut moves.
12. **Checks.** `npm run i18n:generate`, `npm run i18n:check`, `npm run lint`, `npx tsc --noEmit`, `npm run test`.
    Done when: all pass, apart from failures that also fail on `sandbox`.

## On sandbox

13. **Turn it on.** Set `RC3_VIDEO_STORYBOARD_ENABLED=true` on the backend and deploy, once. Then the PD turns it on in
    the demo project's settings.
14. **Rehearse.** Upload the finished video, check every row against its clip, fix the cuts, and go from Direction to
    Final cut with Next. Open a normal RC3 project and check its three steps are as before.
    Done when: a person has checked every shot (intent, Done when). From then on, do not change the demo project's
    script, characters or places.

To undo it for one project: turn its switch off. For every project: set the service switch to false and
deploy. The `finishedVideo` field stays on the demo direction and the uploads stay in S3, unused; nothing else is
affected.

## Risks

| Risk | Mitigation |
|------|------------|
| **Riskiest: B.** Cuts are found badly on this style, so most rows are wrong at first | Known before any code. Every cut can be set by hand (step 10) |
| Step 7 changes the step bar every RC3 project uses | The new rules sit behind the project check. The existing tests must pass unchanged |
| A PD turns it on for a real project | It asks first when there is work to hide, deletes nothing, and turning it off brings the steps back (D20) |
| A worker dies in the middle | The page would show it running. The running guard stops blocking a new upload after 2 hours, or 30 minutes if it never started. Restarting the job by itself is left out for a demo |
| The presigned link has no size limit, so a file over 512 MB still lands in S3 | The page refuses it before upload and the worker before download. Left as is for a demo: the file is stored, never used |
| A 5-minute upload link is too short for a big file on a slow line | Test with the real file in step 14. A smaller H.264 export is the first fix |

## Rejected alternatives

- **A new project type:** RC3 types are named in many files on both sides (spec fact 1).
- **New stages in the step list:** `RC3_STAGES` is shared, and the audience should see the usual steps.
- **Changing the three existing step pages:** they need a storyboard, a plan and clips that a demo project does not
  have.
- **Reusing the video splitter's job:** it changes shot lengths, and its result is not saved on the direction.
- **Cutting the video into files:** every fixed cut would need another job.
