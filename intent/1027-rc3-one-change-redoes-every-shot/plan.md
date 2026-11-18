# Plan: One upstream change only redoes the shots it touched

Source: intent/1027-rc3-one-change-redoes-every-shot/intent.md, spec.md (accepted 4b3d47df)
Issue: #1027 (#1022 Phase 2a)
Status: accepted
Date: 2026-11-16

## Context

On RC3 today, staleness compares whole-doc digests. One script beat edit (#995), one direction
shot edit (#996) or one sheet redraw makes every downstream shot stale. A new storyboard or plan
also starts empty. Measured on `e0b77176`: about $12.50 of rework per change, against $0.76–$5.42
per shot. #1026 fixed this for frame text edits.

The spec carries #1026's per-shot text-pin pattern up the pipeline:
- new pins: `shotBeats` on the direction, `shotDirections` on the storyboard, `shotContexts` on
  the plan;
- sheets are read live, and frame and clip `references` are compared;
- clips record `spokenLine`;
- frames and clips with byte-identical inputs carry over into a new storyboard or plan;
- preview counts and auto-start `covers`.

Scope: behind the RC3 kill-switch, project types `text-to-video-rc3` / `webnovel-trailer-rc3`,
stages `rc3-script`, `rc3-sheets`, `rc3-storyboard`, `rc3-video`, `rc3-final-cut`. No prompt
change, no new job type, no new gate. Docs without the new pins keep today's rules (R9).

## Files that change

Backend

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/audit_rc3_shot_touch.py` (new) | Read-only audit (spec §7). It reuses the word rule from `audit_rc3_prompt_frame_echo.py` by importing its helpers. | S8, baseline |
| `app/core/rc3_direction.py` | New: `beats_text`, `shot_beats`, `beats_changed`, `shot_text`, `keep_shot`, `live_asset_sources`. Changed: `direction_sheets_current` ignores a stamp-only change (S10); `storyboard_is_current` uses `shotDirections` keys (S4). | R1–R5, R9 |
| `app/core/rc3_script.py` `direction_is_current` | `shotBeats` present means current. Otherwise the digest rule (S2). | R1, R9 |
| `app/core/rc3_storyboard.py` | New: `shot_directions`, `direction_changed_shots`, `keep_frame`. `frame_request` is unchanged, and callers pass live sources. | R2, R5 |
| `app/core/rc3_video.py` | New: `shot_contexts`, `shot_input_changed` (per-shot causes). Changed: `refresh_frame_prompts` also refreshes `shotContexts` and rebuilds `reference_ids` on keep (S6); `plan_is_current` (S7); `frame_image_current` / `clip_is_current` compare references and `spokenLine` when recorded (S11/S12). | R1–R3, R5, R9 |
| `app/core/rc3_carry.py` (new) | Pure `frame_carry`, `clip_carry` (S14/S15). | R7 |
| `app/core/rc3_auto_start.py` + callers in `firestore.py` (~2302, ~2445) | `covers` for the direction and storyboard stages (S17). | R8 |
| `app/models/job.py` | `Rc3DirectionEditRequest.reset` (1827) and `Rc3StoryboardEditRequest.reset` (1854) add `"keep"`. This is a contract change. | R5 |
| `app/services/firestore.py` | Refreshes in `apply_direction_edit` / `apply_storyboard_edit` / `apply_prompt_edit`. `_refuse_stale_*` and `changed_sheets` use the new rules. Frame and clip submit use live sources and add the S7/S8 refusals (`shot_input_changed`). | R1–R5, R9 |
| Routes: `rc3_direction_jobs.py`, `rc3_storyboard_jobs.py`, `rc3_video_request_jobs.py`, `rc3_frame_jobs.py`, `rc3_clip_jobs.py` | Gate calls switch to the new functions. `keep` paths. `shot_input_changed` is mapped to 409. | R1–R5 |
| `app/workers/handlers/rc3_calls.py` | New per-shot `shot_upstream_changed_since(...)` for the frame and clip handlers. The whole-doc helpers stay for the storyboard and 06 handlers. | R6 |
| `rc3_frame_generation.py`, `rc3_clip_generation.py` | Per-shot final checks. Live sources. The clip writes `spokenLine`. | R6, R12 |
| `rc3_direction_generation.py`, `rc3_storyboard_generation.py`, `rc3_video_request_generation.py` | **Write the pins** (`shotBeats`, `shotDirections`, `shotContexts`) in the same update that stores the direction, storyboard or plan. The `create_*` jobs make those docs empty (`direction: None`), so the pin cannot be written there. | R1–R3 |
| `rc3_storyboard_generation.py` (~163) | `frame_carry` before queuing frame jobs. Carried frames are written as copies, and no job is queued for them. | R7 |
| `rc3_video_request_generation.py` | `clip_carry` on ready. Its whole-doc race check stays. | R7 |
| `tests/fixtures/rc3_shot_currency_cases.json` (new) | Spec §6 cases. | R10 |
| Tests: `test_rc3_direction_core/route/handler`, `test_rc3_script_core`, `test_rc3_storyboard_core/route/handler`, `test_rc3_video_core/route`, `test_rc3_frame_handler`, `test_rc3_clip_handler`, `test_rc3_video_request_handler`, `test_rc3_auto_start_core/stages`, `test_rc3_carry` (new) | Fixture and cases. Existing whole-digest cases are kept for old docs (R9). | all |

Frontend

| File | Change | Req |
|------|--------|-----|
| `services/firestore/types.ts` | Optional `shotBeats`, `shotDirections`, `shotContexts`, `spokenLine`, `carriedFrom`. | R9 |
| `services/firestore/rc3Runs.ts` | Mappers default to null. Mirrors of S2, S4, S7, S10, S11, S12. Note helpers `rc3BeatsChanged`, `rc3DirectionChangedShots`, `rc3ShotInputChanged`, plus `rc3LiveAssetSources`. | R1–R5, R9, R10 |
| `hooks/useRc3Upstream.ts`, `utils/{direction,storyboard,video,finalCut}.ts` | Switch to the new currency functions. Pass sheet docs into frame and clip currency. | R1–R4 |
| `api/rc3-direction`, `api/rc3-storyboard` `/edit` proxies; `useRc3DirectionEdit.ts`, `useRc3StoryboardEdit.ts` | `reset: 'keep'` and `keep(shotId)`. | R5 |
| `DirectionSection.tsx` | Shot note and Keep (S3). | R1, R5 |
| `StoryboardSection.tsx` | Frame note and Keep, the S8 block branch, a "carried" chip, and the start-control line (S16). | R2, R5, R7 |
| `VideoSection.tsx` | Note cause, Generate "N to render, K kept", "carried" chip. | R1, R2, R7 |
| `steps/Rc3SheetsStep.tsx` | Redraw count (S16). `useRc3Upstream` depth rises from 1 to 3, and it also subscribes to plans and clips. | R3 |
| `utils/autoStart.ts` | Plain approve label when a current direction or storyboard exists (S17). | R8 |
| `public/translations.csv` → `translations.generated.ts` | Notes, Keep, counts, carried chip, `shot_input_changed`. | R1–R3, R7 |
| Tests: `rc3Runs.test.ts`, `DirectionSection.test.tsx`, `StoryboardSection.test.tsx`, `VideoSection.test.tsx`, `finalCut.test.ts`, `autoStart.test.ts`, `video.test.ts`, edit-hook and proxy tests | Fixture and cases. | all |

Untouched: prompt templates and lockfiles, `contracts.py`, the 05/06 whole-doc race checks (S13),
#995 script edit rules.

## Order of work

Backend first, as in #1023 and #1026. Each step leaves `pytest` / `npm run test` green.

1. **Audit (spec §7) before any code. DONE 2026-11-17, see Measured.** Write and run `audit_rc3_shot_touch.py` on sandbox and
   prod. Prod is read-only, so ask first. Done when it prints (a) shots touched per edit type,
   (b) the byte-identical re-run share, and (c) the S3 and S5 echo shares with their languages.
   The results and both S8 branches go on #1027 and into this plan.
2. **Shared fixture and backend pins** (R10, S1, S4, S6). Add the core helpers `beats_text`,
   `shot_beats`, `shot_text`, `shot_directions` and `shot_contexts`, and write each pin in the
   handler that stores the doc's content. Done when core tests pass and handler tests show the
   pins on new docs. *(Done 2026-11-17. Corrected: the pins are written in the handlers, not at
   create; `shotContexts` leaves out `story_view`, see Measured.)*
3. **Currency rules** (R1, R2, R9; S2, S4, S7). Change `direction_is_current`,
   `storyboard_is_current` and `plan_is_current`, with old-doc fallbacks. Done when the fixture
   passes, including the old-doc cases, and existing whole-digest tests still pass for docs
   without pins.
4. **Notes and keep** (R5; S3, S5, S6). Note helpers, `keep_shot` / `keep_frame`, `job.py`
   `"keep"`, and refreshes inside the three edit transactions. Done when route tests show that
   edit, reset, reset-all and keep each clear only their own note and write one `edits` record.
5. **Live sheets** (R3, R4; S9–S11). `live_asset_sources`, the S10 change, frame currency with
   references, and frame submit and handler on live sources. Done when the fixture shows a
   stamp-only change keeps the direction current and stales only frames with that reference, and
   a description change still stales the direction.
6. **Clip rule** (R1, R3; S12). The clip records `spokenLine` and compares references and line.
   Done when clip core and handler tests cover a line edit and a sheet redraw.
   *Note (2026-11-17):* the dialogue fix (`intent/rc3-clips-ship-without-dialogue/`, e3dd04c4 +
   4efbf9a7) lands before this plan starts. It changes what a shot's spoken line is: every
   speaker's line in script order, the narrator for an unknown speaker, and the line's length
   measured when the plan is built. It adds one function that returns a shot's full spoken line.
   `spokenLine` must come from that function, not straight from `job_line`, so a shot with several
   speakers is compared on all its lines. S12's "the `job_line` text" reads as that function's
   text. A shot lengthened at plan time for its dialogue already counts as a Seedance input change
   through `durationSec` (S15); no new rule is needed.
7. **Gate sweep** (R1–R3, R6; S13). Every fact-2 site switches to the step 3 functions. The
   frame and clip handlers get per-shot final checks. Done when `grep` shows no remaining
   `scriptDigest` / `directionDigest` equality outside the old-doc fallbacks, and the handler
   tests show R6 both ways.
8. **Refusals** (S7, S8). Plan note means clip submit refuses `shot_input_changed`. The S3 and S5
   branches follow step 1. Done when each block refuses only the noted shot (or the storyboard
   run for S3), and warn branches submit.
9. **Carry-over** (R7; S14, S15). `rc3_carry.py`, the storyboard handler before queuing, and the
   06 handler on ready. Done when the handler tests show no frame job and no ledger row for
   carried frames, a copied approval and `carriedFrom`, and nothing carried after a shot-order
   change.
   *(Done 2026-11-17. `rc3_carry.py` is pure; `carry_frames` / `carry_clips` in `rc3_calls.py` read
   the candidates (every earlier storyboard and plan in the run, newest first) and write the
   copies. `write_carried_frame` is the one backend write of a frame `approval`. A copied frame
   drops `costUsd`, `jobId` and `latencyMs`, so nothing is booked twice. A carry error is logged
   and the shot is drawn or rendered as before. Clips carry no approval; `chosenVideoKey` and
   history copy with the clip.)*
10. **Auto-start** (R8; S17). Done when `test_rc3_auto_start_stages.py` shows `already_exists`
    for a current direction or storyboard after re-approval, and #1023's cases are unchanged.
    Full `pytest` is green, apart from the known `test_id_converter_s3_895` failures. Commit the
    backend.
    *(Done 2026-11-17. `covers` = `direction_is_current` / `storyboard_is_current`. Full pytest: 3940
    passed, only the 2 known failures.)*
11. **Frontend data layer** (R9, R10). Types, mappers, mirrors and note helpers on the fixture.
    Done when `rc3Runs.test.ts` passes and `npx tsc --noEmit` is clean.
    *(Done 2026-11-18, uncommitted. Mirrors in `rc3Runs.ts`: S2, S4, S10, S9 `rc3LiveAssetSources`,
    S11/S12 via optional `assetSources` / `Rc3ClipLiveInputs` args (callers unchanged until step
    12), `rc3SpokenLine`, `rc3BeatsChanged`, `rc3DirectionChangedShots`, and `rc3ShotContexts` /
    `rc3ShotInputChanged`. The plan-context mirror is exact because `make_context` is simple, so
    the shared fixture got a `contexts` section (generated from Python, pytest reads it too).
    `spokenLine` and the pins stay `undefined` when absent in the mappers: `null` is a recorded "no
    line", so defaulting to null would break R9. Two #1020 tests flipped: a restored sheet now
    leaves the direction current. tsc 0, eslint 0, 693 + 451 Mithril vitest pass.)*
12. **Frontend gates and hooks** (R1–R5, R8). `useRc3Upstream`, utils, edit hooks and proxies
    with `keep`, `autoStart.ts`. Done when util, hook and proxy tests pass and tsc is clean.
    *(Done 2026-11-18, uncommitted. The gate utils already used the step 11 mirrors, so the work
    was plumbing: both edit proxies accept `reset: 'keep'`; `useRc3DirectionEdit` and
    `useRc3StoryboardEdit` gain `keep(shotId)`; `useRc3Upstream` returns `assetSources`
    (`rc3LiveAssetSources` of the picked direction) and judges storyboard approval on them once the
    sheet docs load; `rc3TimelineClips` takes `assetSources` and passes sources, direction and
    script to `isRc3ClipCurrent`, and `Rc3FinalCutStep` supplies them; `autoStart.ts` adds
    `rc3HasCurrentDirection` / `rc3HasCurrentStoryboard`, the `hasCurrentDirection` /
    `hasCurrentStoryboard` label options (plain `rc3_script_approve` / `rc3_direction_approve`),
    and an `assetSources` arg on `completesRc3Storyboard`. Section components still call the old
    arities: StoryboardSection / VideoSection / DirectionSection / RunDetail pick these up in
    step 13. tsc 0, eslint 0, 745 Rc3Script + proxy tests pass.)*
13. **Frontend UI** (R1–R3, R5, R7). Notes, Keep, S8 branches, chips, counts, sheets-step
    subscription and i18n rows. Done when `npm run test` is green, `npm run lint` exits 0 and
    `npm run i18n:generate -- --check` passes. Commit the frontend.
    *(Done 2026-11-18, uncommitted. `DirectionSection`: beat note + Keep per shot (S3), plain
    direction label when a live storyboard covers it. `RunDetail`: subscribes to the run's
    directions for the plain script label (S17). `StoryboardSection`: frame direction note + Keep,
    Redraw hidden while the note shows (S5 blocks, per step 1), Run disabled with a block line
    while any shot shows a beat note (S3 blocks), carry line, "carried" chip, live sheet sources
    through new `useRc3LiveAssetSources`. `VideoSection`: per-cause notes (frame, direction,
    script), "N to render, K kept", clip "carried" chip, live inputs on clip currency.
    `Rc3SheetsStep`: depth 3 plus newest plan and its clips, and `rc3RedrawImpact` shows "redoing N
    frames and N clips" per drawn sheet. 11 CSV rows. Full `npm run test` 2638 pass, lint exit 0,
    tsc 0, i18n check up to date. Listener count in the sheets step is not measured.)*
14. **Sandbox proof by Rafi** (all R). Spec §7 Proof script, on a run made after the deploy,
    plus one run from before it.
    *(Done 2026-11-18, sandbox, project `OFfO2U7z0zypHCxTz8sG`, new run `281197c4` (13 shots), old
    run `6d308808`. Every check read back from Firestore with a read-only script.
    - **1 beat edit** (`S01_B04`, twice): only `S01_SH03` showed the Direction note and the plan
      note; only its clip went stale; Keep cleared each note alone; Storyboard Run was blocked
      while the note was open. **Pass.**
    - **2 direction edit** (`S01_SH02` camera movement): only frame and plan shot `S01_SH02` showed
      notes (cause `direction`); the storyboard stayed current; both Keeps cleared their own note.
      The neighbour rule (entry/exit state moves N-1 / N+1) was not run on sandbox. **Pass.**
    - **3 sheet redraw** (`CHAR:C_TAEWOOK_PRESENT`): direction, storyboard and plan stayed current;
      exactly the 3 frames whose references held it went stale, matching the count shown before
      (3). Clips: `S01_SH03` by its own references and `S01_SH02` through its stale frame, 2 in
      all; the page showed 1. Fixed after the proof (`rc3RedrawImpact` now counts a clip whose
      frame will be redrawn), covered by a unit test, not re-seen on sandbox. After redraw and
      re-approval all frames and clips were current. **Pass.**
    - **4 storyboard re-run**: nothing carried. Prompt 05 rewrote all 13 frame texts, so no frame
      was byte-identical and all 13 drew again (the same $0.507 as the first storyboard). Carry-over
      cannot fire on a plain re-run until #1022 Phase 2b (the model rewriting only touched shots),
      as step 1 measured (0/22). A read-only dry run of `carry_frames` on the real docs, with the
      old storyboard's text and live sheet sources, carried 13 of 13; with the direction's old
      snapshot sources it carried 10, leaving the 3 redrawn frames (S11). The storyboard handler
      end to end (no job, no ledger row) is covered by handler tests only. **Pass with that
      limit.**
    - **5 re-approval**: after each edit the script and direction were re-approved; the auto-start
      locks read `skipped` (3 direction, 1 storyboard) and the run still holds one direction and
      one storyboard. Approving the last redrawn frame started no plan. The failed plan
      `f477f23c` has no `autoStart`, so it was not an auto-start. **Pass.**
    - **6 old run** (`6d308808`): behaves as today. **Pass.**
    - **Not done:** listener count on the sheets step; "N to render, K kept" and play-all were not
      read back by me; unrelated #1009 finding: a reworded line failed `ref_transcript_mismatch`
      (STT word count differs from the text's), cached by text, so a retry repeats; changing the
      text fixed it. Storyboard `e3105cc5` from check 4 is left unapproved.)*

Deploy: backend first. An old frontend on the new backend shows today's stale badges, which is
safe. A new frontend on the old backend would show current docs that the backend refuses.
Sandbox first, then prod.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 7, the gate sweep.** Twelve sites, both sides. | A missed site either refuses good work or lets stale work through. Both cost money. | One function per rule, imported everywhere. The step 7 grep check. The shared fixture. Old-doc fallback tests kept. |
| Live sheet reads change what a paid frame or clip sends. | A redraw now reaches new frames without a new direction. | S11/S12 stale exactly the old users, the redraw count shows it first, and the description change still stales the whole direction. |
| Carry-over copies something wrong. | A wrong approved frame or clip reaches the cut. | Byte-identical inputs only, approved and current sources only, nothing carried on an order change, and a visible chip. |
| Sheets step reads grow (depth 1 → 3, plus plans and clips). | More Firestore listeners on a page that had few. | Subscribe only for the selected run. Measure the listener count in the step 13 test. |
| Doc size: `shotContexts` holds the 06 context per shot. | 1 MiB limit on the plan doc. | Measured on sandbox in step 2: 1.6 KB per shot, worst plan 7.6% of 1 MiB with the pins. |
| The S10 change hides a real change. | A redraw that also changed what a sheet means, without a description edit. | Accepted per Q1. S11 still makes those frames stale. |

## Measured (step 1 and 2, 2026-11-17)

Audit, `scripts/audit_rc3_shot_touch.py`; posted on #1027.

| | Sandbox | Prod |
|---|---|---|
| Beat edit touches | 5.9% of shots | 5.3% |
| Direction edit touches | 9.1% | no edits |
| Sheet redraw touches | 36.2% of frames | 37.7% |
| Identical frames / clips on re-run | 0/22, 0/139 | 0/0, 0/37 |
| S3 echo | 52.8% | 65.5% |
| S5 echo | hand read of 20 pairs: all follow the direction | not hand-read |

S8 branches: **S3 blocks** the storyboard run, **S5 blocks** the frame's redraw. Carry-over matched
nothing, so step 14 needs a deliberate setup to show a carry.

Step 2 findings:
- `make_context` puts `story_view` (the whole story) into every shot's context. Pinning it made one
  beat edit note every shot, so `shotContexts` drops `story_view` as well as the two hashes. The
  shot's own `beats` stay. Without it a pin is 1.6 KB per shot (4.6 KB with it).
- Spec S6 says "minus `script_hash` / `direction_hash`". Read it as also minus `story_view`.

## Rejected alternatives

- **Write the redrawn image into the direction (`refresh-sheets` route).** It needs a write
  trigger and a race with frame draws. Live resolution needs neither.
- **Hash pins instead of text.** The frontend predicates are sync. The text is small and
  matches #1026.
- **Pin the `scriptDigest` per shot.** Beat text is what a shot reads. The digest would stale
  every shot again.
- **Measure the plan-note weight again.** #1026 measured 45.4% on frame text alone, and 06 is
  built from `job_context` (spec S7).
- **Carry plans' `generation` per shot (copy prompts).** That is a partial-rewrite mode and
  belongs to 2b.

## Proof

- R1: fixture beat cases; `test_rc3_direction_core.py`, `test_rc3_video_core.py`,
  `test_rc3_clip_handler.py` (line edit); `DirectionSection.test.tsx`, `VideoSection.test.tsx`.
- R2: fixture storyboard cases; `test_rc3_storyboard_core.py` / `_route.py`;
  `StoryboardSection.test.tsx`.
- R3, R4: fixture sheet cases; `test_rc3_direction_core.py`, `test_rc3_frame_handler.py`;
  `Rc3SheetsStep` count test.
- R5: route tests for keep, reset and reset-all on three routes; the edit-hook tests.
- R6: `test_rc3_frame_handler.py`, `test_rc3_clip_handler.py`.
- R7: `test_rc3_carry.py`, `test_rc3_storyboard_handler.py`, `test_rc3_video_request_handler.py`.
- R8: `test_rc3_auto_start_stages.py`, `autoStart.test.ts`.
- R9: the fixture's old-doc cases, and existing whole-digest tests kept.
- R10: one fixture read by pytest and vitest.
- Measurement:
  - Step 1 sets the S8 branches with the 30% rule.
  - Baseline: one change stales 19 of 19 shots on `e0b77176`.
  - Target: the touched shots only, checked in step 14.
- `npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, `pytest`.

## Out of scope

As in the intent and spec §8:
- the model rewriting only touched shots (2b);
- auto redraw or re-render (Phase 3);
- per-shot handling of a sheet description change;
- full script re-runs (new runs);
- rendering while any frame is unapproved;
- the 05/06 race checks.
