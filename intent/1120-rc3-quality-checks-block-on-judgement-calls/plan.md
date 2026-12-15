# Plan: RC3 quality checks warn on judgement calls, and the director can go on

Source: intent/1120-rc3-quality-checks-block-on-judgement-calls/intent.md, spec.md
Issue: #1120
Status: draft
Date: 2026-12-14

## Context

The CD-109 keyframe gate blocks the video plan on model judgements with no way through, and it reports them as raw
codes. A clean background that failed only on doubled items was reported as "people". The page shows frames as
approved while the server refuses them.

The spec (D1–D16):
- **What blocks:** only facts (no picture, failed draw). Judgements become review reasons the director accepts by
  approving ("Approve anyway").
- **Where approvals happen:** through a server route that records which reasons were accepted. The page reads each
  frame's reasons from the server.
- **People and doubles:** the people check reports people apart from doubled items. Frames already drawn on a
  doubles-only picture lose the people reason, through a lookup by image.

Everything is behind `rc3_keyframe_gate_warn_enabled`, off by default, and it only matters while the CD-109 gate is
on. With the switch off, every path is byte for byte as today.

## Files that change

Backend (`mithril-backend/`)

| File | Change | Req |
|------|--------|-----|
| `app/config.py` | `rc3_keyframe_gate_warn_enabled: bool = False` (D1) | — |
| `sandbox/.env.example` | `RC3_KEYFRAME_GATE_WARN_ENABLED=true` next to `RC3_STEP45_CONSISTENCY_ENABLED` (D1) | — |
| `app/core/rc3_keyframe_acceptance.py` | `FACT_CODES`; `evaluate(…, warn, doubles_only)`; `unacknowledged(…, warn)`; `kind` on visual-QA reasons (D2, D3, D11, D16) | R1–R3, R9 |
| `app/core/rc3_places.py` | `people_status(check)` (D12) | R7 |
| `app/services/rc3_places.py` | `people_status` at the background choice and R0.4 fallback; `doubles_only_images(runs, project_id, frames)` (D12, D16) | R8, R10 |
| `app/services/rc3_background_views.py`, `app/api/routes/rc3_places.py` | `people_status` at the view write, the re-check and `_view`; `_view` and the re-check return `duplicates` (D12–D14) | R7, R8, R16 |
| `app/services/firestore.py` | `people_checks_by_image(project_id, refs)`; the video-plan and clip-plan gates pass `warn` and `doubles_only`; `_storyboard_not_approved` message and lists (D9, D16) | R10, R11 |
| `app/core/rc3_video.py` | `warn` and `doubles_only` threaded through `keyframe_blockers`, `frame_approved`, `storyboard_approved`, `storyboard_not_ready`, `storyboard_review_summary`, `approved_keyframes`, `clip_is_current`; `_warn_gate()` (D2, D3, D16) | R2, R10 |
| `app/workers/handlers/rc3_video_request_generation.py`, `rc3_clip_generation.py`, `rc3_calls.py`, `app/services/rc3_video_keyframes.py`, `app/services/rc3_neighbours.py` | Load `doubles_only` and pass it to the gate (D16) | R10 |
| `app/api/routes/rc3_video_request_jobs.py`, `rc3_clip_jobs.py` | `refusal_detail(…, extra={"notReady", "review"})` (D9) | R11 |
| `app/api/routes/rc3_approvals.py` | `POST /frames` (approve, D4, D15); `POST /frames/reasons` (read, D7); `keyframeWarn` in `/config` (D1) | R4–R6, R10 |
| `tests/test_cd109_keyframe_acceptance.py` | R1–R3, R9 | R1–R3, R9 |
| `tests/test_rc3_places.py` | R7, R8 | R7, R8 |
| `tests/test_rc3_frame_approval.py` (new) | R4–R6, R10 | R4–R6, R10 |
| `tests/test_rc3_gate_callers.py` (new) | Every caller of the gate functions passes `doubles_only` (step 6) | R10 |
| `tests/test_cd109_off_baseline.py` | Still byte-identical with the new switch off | R17 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 26 new keys (spec §4) | R18 |
| `src/app/api/rc3-approvals/forward.ts` | `kind` adds `"frames"` and `"frames/reasons"`; `respond` passes the body through for both | — |
| `src/app/api/rc3-approvals/frames/route.ts`, `frames/reasons/route.ts` (new) + tests | Proxies, snake_case bodies | R4, R5 |
| `src/app/api/rc3-config/route.ts` and the config type | `keyframeWarn` | R17 |
| `src/components/Mithril/Rc3Script/utils/frameReasons.ts` (new) + test | Code (and `kind`) to string key; `needsLook(frame, reasons)` | R12, R14 |
| `src/components/Mithril/Rc3Script/hooks/useRc3FrameReasons.ts` (new) + test | Fetch on open and on frame change, debounced 1 s (D7) | R13, R14 |
| `src/components/Mithril/Rc3Script/components/FrameReasonsList.tsx` (new) + test | Sentences, Details toggle, cost line (D10) | R12 |
| `src/components/Mithril/Rc3Script/components/StoryboardSection.tsx` | Card list, "Approve anyway", approve through the route, "needs a look", banner and bulk action (D6–D8) | R12–R14, R17 |
| `src/components/Mithril/Rc3Script/hooks/useRc3VideoRequestOrchestrator.ts`, `useRc3ClipOrchestrator.ts` | Keep `notReady` and `review` from the refusal | R15 |
| `src/components/Mithril/Rc3Script/steps/Rc3VideoStep.tsx` | Render `notReady` with sentences and the bulk action (D9) | R15 |
| `src/components/Mithril/Rc3Script/components/PlaceSetPanel.tsx` | People-only pill and doubled note (D14) | R16 |

`isRc3FrameApproved` and `markRc3FrameApproved` in `rc3Runs.ts` are not changed. They remain the switch-off path, and
the "approved" read that the reasons layer adds to (D7).

## Order of work

Backend first; each step leaves the tree green.
- After each backend step: `cd mithril-backend && pytest` on the touched tests, plus `tests/test_cd109_off_baseline.py`.
- After each frontend step: `npx tsc --noEmit` and the touched vitest files. On local Node 26, run vitest with
  `NODE_OPTIONS=--no-experimental-webstorage`.

One commit per step, as `feat(rc3): … (gate-warn step N)`.

1. **Switch** (D1). Add the setting next to `rc3_step45_consistency_enabled` (`config.py:1294`), with a comment in
   the style of its neighbours. Add `_warn_gate()` to `rc3_video.py` beside `_acceptance_gate` (`:555`): True only
   when `_acceptance_gate()[0]` and the switch are both on. `_acceptance_gate`'s return shape is unchanged, so its
   callers don't move. Add `"keyframeWarn": _warn_gate()` to `/config` (`rc3_approvals.py:345-352`), and the line to
   `sandbox/.env.example`.
   Done when: a config test reads `keyframeWarn` true only with all four switches on.

2. **Acceptance, pure** (D2, D3, D11, D16; R1–R3, R9). In `rc3_keyframe_acceptance.py`:
   - `FACT_CODES = (NOT_DRAWN, DRAW_ERROR)` and `JUDGEMENT_CODES` (the other six of `FAILED_CODES`).
     `FAILED_CODES` and `REVIEW_CODES` keep their names and contents, so the switch-off path reads them unchanged.
   - `evaluate(frame, *, qa_expected=False, warn=False, doubles_only=frozenset())`:
     - `warn` picks the failed set: `FACT_CODES` instead of `FAILED_CODES`.
     - `doubles_only` is applied in `_env_trace`. `BACKGROUND_PEOPLE_CHECK_FAILED` is skipped when `warn`, and every
       entry of `trace["backgrounds"]` whose `picture.peopleCheck == "fail"` has its `picture.imageRef` in
       `doubles_only`. An empty failing list never skips.
   - `_ORDER` is unchanged, so the order of every golden is unchanged.
   - `unacknowledged(acceptance, approval, *, warn=False)`: blocks `FACT_CODES` (warn) or `FAILED_CODES`; review
     reasons block when `warn or REVIEW_BLOCKS_STEP6`. `to_review` with `warn` lists judgement codes too.
   - `_visual_qa` adds `"kind": finding.get("kind") or ""` to each reason it makes. `_reason` gets an optional
     `kind`; other reasons carry none. The sort key stays `(order, detail, source)`.
   - Check first: `grep -rn "\"reasons\"\]\|reasons\b.*==" tests/` for tests comparing whole reason dicts. They gain
     `kind` and need the key added, not a new expectation.
   Done when: R1–R3 and R9 pass, and every existing test in the file passes with defaults.

3. **People status** (D12, D13; R7, R8). `rc3_places.people_status(check, *, warn)` returns `None` for no check. With
   `warn` it is `FAIL` iff `check["people"] > 0`; without, `check["status"]`. Use it at all four readers of spec
   fact 7:
   - `services/rc3_places.py:157` (`entry["people"]`, which drives the R0.4 fallback at `:159`, and the master's
     status at `:166`);
   - `rc3_background_views.py:108`;
   - `routes/rc3_places.py:174` (re-check);
   - `routes/rc3_places.py:75` (`mediumPeopleCheck`).

   `warn` comes from `_warn_gate()`, read at call time. `_view` and the re-check also return
   `mediumDuplicates` / `check.duplicates` (D14).
   Done when: R7 and R8 pass. The existing place tests pass unchanged with the switch off.

4. **Doubles-only lookup** (D16; R10, first part).
   - `firestore.py`: `people_checks_by_image(project_id, refs) -> dict[str, list[dict]]`. It queries
     `rc3PeopleChecks` with `where("imageRef", "in", chunk)`, 30 refs per chunk, de-duplicating refs first; a
     single-field index is automatic.
   - `services/rc3_places.py`: `async doubles_only_images(runs, project_id, frames) -> frozenset[str]`. It collects
     every `envTrace.backgrounds[].picture.imageRef` with `peopleCheck == "fail"`, reads their checks, and keeps the
     refs that have at least one check, all with `people == 0`. It returns `frozenset()` without a read when
     `_warn_gate()` is off or nothing fails. A read error logs a warning and returns `frozenset()`: missing evidence
     keeps the reason.
   Done when: the lookup cases of R10 pass on a fake store: both 0, one 3, none, one query for two frames, two
   queries for 31 images, error returns empty.

5. **Gate threading** (D2, D3, D16; R2, R10, second part). In `rc3_video.py`, add `doubles_only:
   frozenset[str] = frozenset()` to:
   - `keyframe_blockers` (it also reads `_warn_gate()` and passes `warn` to `evaluate` and `unacknowledged`);
   - `frame_approved`, `storyboard_approved`, `storyboard_not_ready`, `storyboard_review_summary`,
     `approved_keyframes` and `clip_is_current`.

   Each async caller loads the set once with `doubles_only_images(runs, project_id, frames)` and passes it:
   - `firestore.py:3156` and `:3271`, before the gate, outside any transaction (the cache only grows);
   - `firestore.py:397-398`, where `_storyboard_not_approved` takes `doubles_only`;
   - `rc3_video_request_generation.py:224-227` and `rc3_clip_generation.py:748-753`;
   - `rc3_video_keyframes.py:53` (`approved_keyframes`);
   - `rc3_calls.py:632` (carry) and `:721` (`clip_is_current`), and `rc3_neighbours.py:105`.

   A caller that forgets the set fails closed: the frame is held, never wrongly passed.
   New `tests/test_rc3_gate_callers.py`: an AST walk over `app/` asserts that every call to these seven functions
   outside `rc3_video.py` passes `doubles_only=`. Inside `rc3_video.py`, calls forward it.
   Done when: the guard test passes; R2 passes through `frame_approved`; the existing video, clip and carry tests
   pass unchanged with the switch off.

6. **Refusal** (D9; R11). `_storyboard_not_approved`, with `_warn_gate()` on:
   - the message is `f"{n} frames need a look before video"`, where n is the shots in `not_ready`; no codes;
   - `Rc3StoryboardRefused` keeps `not_ready` and `review`.

   In `rc3_video_request_jobs.py:92` and the clip route (`rc3_clip_jobs.py`), pass
   `extra={"notReady": refused.not_ready, "review": refused.review}` when the reason is `storyboard_not_approved` and
   the lists are set. With the switch off, the message is today's (assert byte for byte). The workers' own refusals
   (`rc3_video_request_generation.py:228`, `rc3_clip_generation.py:754`) keep codes in the job error for logs.
   Done when: R11 passes for both routes.

7. **Frame routes** (D4, D7, D15; R4–R6, R10, last part). In `rc3_approvals.py`, both routes are refused with 404
   `not_enabled` unless `_warn_gate()`, and are open to the owner or an admin only, as the script route is.
   - **`POST /frames/reasons`**, body `{project_id, run_id, direction_id, storyboard_id}`: reads the storyboard,
     its frames and `doubles_only_images`. It answers, per shot in storyboard order: `{shotId, imageKey, status,
     reasons, acknowledged}`, where `reasons = to_review(evaluate(…), approval, warn=True)` plus any fact reasons
     (status `failed`), and `acknowledged = approval.acknowledgedReasons or []`.
   - **`POST /frames`**, body `{…ids, approver_name, frames: [{shot_id, image_key, seen: [code]}]}`:
     1. reads `doubles_only_images` first;
     2. in one transaction, for every frame: the frame exists, `image_key` is the frame's and current
        (`frame_image_current`), and there are no fact reasons;
     3. if `set(seen) != {r.code for r in to_review(…)}` for any frame, it raises 409 `reasons_changed` with
        `{frames: [{shotId, reasons}]}` and writes nothing;
     4. otherwise it sets each frame's `approval` with `merge`: `{imageKey, storyboardDigest, approvedBy,
        approvedAt: SERVER_TIMESTAMP, via: "server", reasonsAtApproval, acknowledgedReasons}`;
     5. after the commit it logs `[RC3-FRAME-ACK] {project_id} {shot_id} {codes}` for each frame with codes.
   - The refusal codes match P0.3's (`approval_refused`, 403 for role), passed through by `forwardApproval`.
   Done when: R4–R6 pass. The agreement case of R10 passes: for the same frames, `/frames/reasons` and
   `storyboard_not_ready` list the same codes, and the cafe doubles-only frame lists no background reason in either.

8. **i18n** (R18). Add the 26 keys of spec §4 to `public/translations.csv`, then run `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

9. **Proxies and config** (R4, R5). Widen `forwardApproval`'s `kind` to `"frames" | "frames/reasons"`.
   - The two new `route.ts` files map camelCase to snake_case, like `script/route.ts`, and use
     `respond: (data) => data`.
   - `rc3-config` passes `keyframeWarn` through, and the page's config type adds `keyframeWarn?: boolean`; absent
     reads false.
   Done when: proxy tests (body mapping, a 409 passed through with `frames`) and tsc pass.

10. **Reasons on the page** (D7, D10; R12, R14 in part).
    - `utils/frameReasons.ts`:
      - `reasonKey(reason)` maps a code to its key: `VISUAL_QA_HARD_FINDING` with `kind === "crowd"` maps to
        `rc3_frame_reason_crowd`, and an unknown code maps to `rc3_frame_reason_record`;
      - `needsLook(frameReasons)` is true when there are reasons not in `acknowledged`.
    - `hooks/useRc3FrameReasons.ts`: with `keyframeWarn`, it posts to `/api/rc3-approvals/frames/reasons` on mount,
      and again 1 s after the last change to any frame's `imageKey`, `visualQa.checkedAt` or `approval`. Changes come
      from the frames the section already subscribes to. It keeps the last good answer when a fetch fails.
    - `FrameReasonsList.tsx` renders one line per distinct key, the Details toggle (`detail` text, muted mono) and
      `rc3_frame_reasons_cost`. It uses `src/ui` tokens, `cn`, and the `AlertTriangle` style of
      `RoomWarningsLine.tsx`.
    Done when: unit tests for the mapping (every code in both Python tables has a key; a test lists them by hand),
    the debounce, and the list render.

11. **Storyboard card and approve** (D6, D8; R12–R14, R17). In `StoryboardSection.tsx`, only when `keyframeWarn`:
    - **Card.** Under `RoomWarningsLine` (`:301`), render `FrameReasonsList` for the frame's reasons. With reasons,
      the Approve button reads `rc3_frame_approve_anyway`; the existing Redraw stays beside it.
    - **Approve.** `handleApprove` (`:658`) posts to `/api/rc3-approvals/frames` with one frame and its shown codes
      as `seen`, instead of `markRc3FrameApproved`. On a 409 `reasons_changed` it updates the hook's state from the
      answer, shows `rc3_frame_reasons_changed` on the card, and returns false. The plan auto-start (`startsPlan`)
      also requires that no other frame `needsLook`, so it never starts a plan the server will refuse.
    - **Approved state.** For a frame that `isRc3FrameApproved` but `needsLook`, the approved line reads
      `rc3_frame_needs_look`, and `allApproved` (`:686`) is false.
    - **Banner.** Above the grid, when any approved frame `needsLook`: `rc3_frames_need_look_banner` with **Review**
      (scrolls to the first such card) and **Use these frames anyway**, which posts all of them in one call.
    - **Switch off.** Today's code path is untouched (R17).
    Done when: R12–R14 and R17 pass in `StoryboardSection.test.tsx`. The existing cases pass unchanged with
    `keyframeWarn` absent.

12. **Video step refusal** (D9; R15). The two orchestrator hooks return `notReady` and `review` from the refusal
    body next to `error`. `Rc3VideoStep.tsx` renders `rc3_video_frames_need_look`, then one row per shot: the shot id
    and its sentences from `reasonKey` (`NOT_APPROVED` uses the existing "not approved" key). It adds **Use these
    frames anyway** for shots whose reasons are all review codes (the same post as step 11), and a link to the
    Storyboard step. Without `notReady` it shows `error` as today.
    Done when: R15 passes.

13. **Place panel** (D14; R16). `PlaceSetPanel.tsx:34-38`, with `keyframeWarn`:
    - the pill is `rc3_place_people_none` or `rc3_place_people_found`;
    - below it, when duplicates are returned, `rc3_place_doubled_note` in `text-ink-muted`, with items formatted
      "{element} {count} ({expected})" and joined with ", ".

    Plates (`:229`) use the same component, with each plate's `duplicates` when returned.
    Done when: R16 passes. The panel's existing tests pass with the switch off.

14. **Full checks and sandbox.**
    - Backend: `pytest` (whole suite) and `ruff check`.
    - Frontend: `npm run lint` (check the exit code, including `mithril/no-raw-hangul`), `npx tsc --noEmit`,
      `npm test`, and both i18n checks.
    - Then the walk below.
    Done when: all pass and the walk matches the spec's sandbox check.

## Sandbox walk

On `H4hKO0TN2a3sPHknxfpW`, with `RC3_KEYFRAME_GATE_WARN_ENABLED=true` set in the sandbox's `sandbox/.env`.

These steps write approvals, the PD's own action, on the PD's test project. Confirm with the PD before the walk.

1. Open the storyboard. All six frames show sentences instead of codes, and "Approved, needs a look". The banner
   counts 6.
2. The S02 cards show the crowd sentence and the background-people sentence, and none shows a doubled-item sentence.
3. **Use these frames anyway**, then start the video plan. It starts. In Firestore each frame's approval has
   `via: "server"` and `acknowledgedReasons`.
4. Place panel, cafe: the current picture (`medium_xjD6HCv0c8`) shows "No people" and the doubled note (window 12,
   record 2).
5. Redraw one S01 frame on the clean cafe picture. The card shows no background reason, and the gate agrees: start
   a plan with only that frame changed.
6. Switch off and reload: the page and the refusal are as they were before the change.

## Proof

- **Pure gate:** `test_cd109_keyframe_acceptance.py` (R1–R3, R9).
- **People:** `test_rc3_places.py` (R7, R8).
- **Lookup, routes and agreement:** `test_rc3_frame_approval.py` (R4–R6, R10). The caller guard is
  `test_rc3_gate_callers.py`.
- **Refusal:** the route tests of step 6 (R11).
- **Screens:** the tests of steps 10–13 (R12–R16).
- **Switch off unchanged:** `test_cd109_off_baseline.py`, the existing suites, and R17.
- **Strings and lint:** step 14 (R18).

## Risks

- **Many gate callers.** Seven functions and nine call sites take `doubles_only`. A miss fails closed (the frame is
  held), and the AST guard of step 5 catches misses in review.
- **A page and a server that disagree.** The page reads reasons from the server and never computes them, and the
  approval route re-checks `seen`. The remaining gap is a check finishing between the page's read and the click,
  which is the 409 path (R13).
- **Old tabs still write approvals from the browser.** A tab open from before the deploy writes approvals without
  `acknowledgedReasons`. Those frames show "needs a look" and are held, which is the safe side. Firestore rules don't
  deny these writes (P0.3 note); the server gate is the guard.
- **Doubles-only by image, not by record.** A picture judged doubles-only under one place record stays doubles-only
  under a later record, because people counts don't depend on the record. Accepted.
- **Lookup cost.** One query per 30 distinct failing images, on gate reads only. A storyboard has a few backgrounds,
  so this is normally one query.
- **More strings for the PD to check.** 26 KO drafts in spec §4.
