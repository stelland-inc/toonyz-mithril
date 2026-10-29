# Intent: Approved RC3 first frames can't be turned into silent per-shot video clips

- **Author:** Rafi Ramadhan
- **Issue:** #983 (child 4 of epic #979)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-10-29

## Problem
Child 3 (#982) ends with an approved RC3 storyboard: one PD-approved first-frame image per
shot, tied to the direction's shots and sheets. The last RC3 step can't run in Mithril, so
the PD still has no B video to watch next to A:
- **Nothing runs RC3 06 (video request).** Its inputs are script, direction, storyboard,
  assets, a server-made `job_context`, a server-made `generation_plan` and a verified
  `provider_profile`; its output is `generation.schema.json`: `jobs[{job_id, shot_ids,
  provider_prompt}]` (`app/prompts/rc3/prompts/06_video_request.txt`). It writes a prompt
  sentence per shot, nothing more. Model, resolution, length and price are the server's.
- **The plan is server work and nothing builds it.** `generation_plan` =
  `script_hash, direction_hash, jobs[{job_id, shot_ids, request_duration_sec,
  reference_ids}]`, one shot per job on this route (`IMPLEMENTATION.md`). `check_plan` in
  `contracts.py` rejects it unless the provider profile is verified (`PROVIDER_UNVERIFIED`),
  a budget is set (`BUDGET_UNSET`), every `request_duration_sec` is in the profile's list
  (`REQUEST_DURATION_UNSUPPORTED`), references fit the limit (`REFERENCE_LIMIT`) and total
  length reaches the brief target (`GENERATED_DURATION_INSUFFICIENT`).
- **The brief's Seedance facts are empty.** `brief.example.json` ships `provider_profile`
  unverified: no model, resolutions, durations, reference limit or evidence.
- **RC3's `silent` mode can't be used** (`SILENT_WITH_DIALOGUE`), and `external` demands
  measured audio (`AUDIO_MEASUREMENT_MISSING`). Epic #979 already decided: brief sets
  `external`, that check is waived, lengths come from the script's estimates, Seedance runs
  with `generate_audio=False`.
- **Today's Seedance path is clip-keyed.** `providers/seedance.py` accepts a start image and
  extra reference images and a duration mapped onto its own list (`[5, 8, 10, 12, 15]`);
  `video_generation.py` submits per scene/clip, which RC3 shots don't have.

## Proposed outcome
From an approved RC3 storyboard, an admin can:
- build the generation plan (one job per shot, in direction order) and see any `check_plan`
  error before anything is paid for;
- run RC3 06 and see its `blocked` / `review` issues when it returns them, instead of prompts;
- generate one silent clip per shot with Seedance, using the shot's approved first frame and
  sheet references and 06's `provider_prompt`;
- see, per shot: the clip, its first frame, prompt, requested length, references used, cost;
- redo one shot's clip without rerunning the others;
- watch the clips in direction order next to A's video.

Checkable:
- The saved 06 output passes the package's `generation` schema; its `job_id`s and `shot_ids`
  equal the server plan exactly (06 must not change them).
- The plan passes `check_plan` with the single documented waiver (audio measurement); no other
  error is skipped.
- Every clip is generated with audio off; the saved file has no audio track used for judging.
- No clip is submitted before the storyboard is approved or while a shot's frame approval is
  stale; a new frame approval makes that shot's clip stale.
- Every 06 call's raw request and response is saved; each Seedance submit (prompt, images,
  length, model) is recorded.
- A's video generation behaves exactly as before.

## Affected users and systems
- Users: admin runs it; PD watches. Regular creators see nothing.
- Pipelines and project types: text-to-video (same type as children 1-3).
- Stages: reads child 3's approved frames and child 2's asset snapshot; does not change
  `video-gen`, `webnovel-trailer` or `image-gen`.
- Backend: RC3 06 job (LLM) and a per-shot Seedance job reusing the existing provider and
  its polling; existing video jobs unchanged.
- Data: plan, 06 output, per-shot clips and call logs under the RC3 run data, apart from
  today's clip documents. Frames and sheets are read, not written.
- Prompts: RC3 `06_video_request` registered and locked (#979 exception), text as delivered.

## Constraints
- Everything from epic #979: branch `rc3-test`, additive only, admin only, RC3 text as
  delivered, typed `t()` for UI copy, silent video.
- Same video model as A, so the A/B difference is the RC3 chain, not the video model.
  (Confirm which Seedance tier A uses.)
- Paid generation: the cost cap and number of runs are set first (guide §6). `check_plan`
  needs a positive budget, so the cap is also a hard input.
- Shot lengths must be values Seedance supports. Rounding up an estimate may break the
  60 s target or `GENERATED_DURATION_INSUFFICIENT`; the result must be visible, not hidden.
- 06 schema uses `anyOf`, `allOf`, `if`/`then`, same handling as children 1-3.
- Resolution and aspect match A's project so the side-by-side is fair.

## Out of scope
- Audio of any kind: TTS, lip sync, measured speech lengths, native Seedance audio.
- Assembly into one video, transitions, music; clips are watched in order.
- RC3 07 (semantic review) and 08 (media review); PD reviews by eye.
- Editing 06's prompts in the page; a change means a 06 rerun.
- Retry/budget-reservation hardening from `IMPLEMENTATION.md`.
- A compare screen or scoring.

## Measurement
Done when one sandbox run on child 3's approved storyboard produces a `ready` 06 output that
passes schema and plan checks, one silent clip per shot is generated, and the PD plays them
in order beside A (at least one single-shot redo exercised). First run is one short scene,
then the target length. No baseline: 06 has never run on a real LLM or Seedance, so the first
run's check result, per-clip cost and generation time are the first measurement; any
`blocked` / `review` result is recorded, not hidden. Cost per clip feeds the epic's cap.

## Open questions
- Seedance facts for `provider_profile`: model id, resolutions, supported lengths, reference
  limit, and `evidence_ref`. The code lists 5/8/10/12/15 s with 12/15 gated to multi-shot;
  the account contract may differ. (Rafi)
- Is the approved first frame sent as the start image, or as one of the references? Start image
  fixes the opening state, which is what the 05 prompt promises. (Rafi, probe)
- A shot whose estimate falls between supported lengths: round up, round down, or `review`?
  (PD / Rafi)
- Cost cap and number of runs. (PO / test lead)
- Which LLM runs 06: the run's model like 01-05? (Rafi)
- Brief confirmation still open from the epic: 60 s, art style, resolution. (PD)
- Where the A project's video aspect and resolution are read from. (Rafi, in code)
- Does the PD approve the generation plan in the app, or in the test log? (PD)
