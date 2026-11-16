# Plan: A frame text edit only touches its own shot's clip

Source: intent/1026-rc3-frame-edit-stales-every-clip/intent.md, spec.md
Issue: #1026
Status: done (sandbox-verified 2026-11-16)
Date: 2026-11-16

## Context

A #997 in-page edit to one frame's text writes a new whole-storyboard `storyboardDigest`. The
video plan and every clip pin that digest, so one edit makes the plan and all clips stale and the
PD re-renders every clip (sample: ~$13.46 instead of ~$0.75). The spec (accepted, 2cbdd8c7)
moves plan and clip currency to per shot: the plan pins each shot's frame text
(`framePrompts`), clips stop comparing the digest, and an audit decides if shot N's note warns or
blocks (S9). Revisits #997 D9.

Behind the RC3 kill-switch. No prompt change, no new job type, no new gate. Project types
`text-to-video-rc3`, `webnovel-trailer-rc3`; stages `rc3-storyboard`, `rc3-video`,
`rc3-final-cut`.

## Files that change

Backend

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/audit_rc3_prompt_frame_echo.py` (new) | Read-only S9 audit, modelled on `audit_rc3_missing_sheets.py`: per sandbox plan with `generation`, per shot, share of frame content words (start_state + visual_instruction) found in `provider_prompt`; echo at ≥0.5; per-plan + overall share; language of each text. | S9 |
| `mithril-backend/app/core/rc3_video.py` | `plan_frame_prompts(storyboard_doc)` (reuses `rc3_storyboard.frame_prompt`); `plan_is_current(plan_doc, storyboard_doc)` (S2/S3); `frame_text_changed(plan_doc, storyboard_doc) -> list[str]`; `refresh_frame_prompts(plan_doc, storyboard_doc, shot_ids)`; `keep_prompt(generation, plan, shot_id)` (no-op, one `keep` record); `clip_is_current` drops the digest term. | R1, R2, R5, R8 |
| `mithril-backend/app/models/job.py:2009` | `Rc3PromptEditRequest.reset` adds `"keep"` (shot only). Contract change, frontend proxy mirrors it. | R5 |
| `mithril-backend/app/services/firestore.py` | `create_rc3_video_request_job` (~2666) writes `framePrompts`; clip submit (~2739) uses `plan_is_current`, keeps `storyboard_approved`; S9-branch only: `frame_text_changed` refusal; `apply_prompt_edit` (~6092) writes the `framePrompts` refresh with the generation in the same transaction. | R1, R3, R4, R5 |
| `mithril-backend/app/api/routes/rc3_video_request_jobs.py` `/edit` (~149) | `plan_is_current` replaces the digest check; `reset="keep"` path; edit/reset/keep pass the shot IDs to refresh. | R3, R5 |
| `mithril-backend/app/core/rc3_auto_start.py` `blocking_doc` + caller in `firestore.py` (~2644) | Plan stage: a running/ready plan blocks when `plan_is_current` holds (caller passes a predicate; direction/storyboard stages keep digest equality). | R7 |
| `mithril-backend/app/workers/handlers/rc3_calls.py` + `rc3_clip_generation.py:542` | `shot_frame_changed_since(runs, ids, frame)` re-reads the storyboard and checks `frame_image_current` for the clip's frame; replaces `storyboard_changed_since` in the clip handler only. 06 handler untouched (S11). | R6 |
| `mithril-backend/tests/fixtures/rc3_plan_current_cases.json` (new) | Shared cases (spec §6). | R9 |
| `mithril-backend/tests/test_rc3_video_core.py`, `test_rc3_video_route.py`, `test_rc3_clip_handler.py`, `test_rc3_auto_start_stages.py`, `test_rc3_auto_start_core.py` | Fixture + new cases; existing digest-based clip cases updated to the new rule. | R1–R9 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/types.ts` | `Rc3VideoPlan.framePrompts: Record<string, string> \| null`. | R8 |
| `src/components/Mithril/services/firestore/rc3Runs.ts` | `toRc3VideoPlan` default null; `isRc3VideoPlanCurrent` per S2/S3 (reuses `rc3FramePrompt`); `rc3FrameTextChanged(plan, storyboard)`; `isRc3ClipCurrent` drops the digest term. | R1, R2, R8, R9 |
| `src/app/api/rc3-video-request/orchestrator/edit/route.ts` | `reset?: "shot" \| "all" \| "keep"`. | R5 |
| `src/components/Mithril/Rc3Script/hooks/useRc3PromptEdit.ts` | `keep(shotId)` sends `{ reset: 'keep' }`. | R5 |
| `src/components/Mithril/Rc3Script/components/VideoSection.tsx` | Inline stale badge (~244) uses `isRc3ClipCurrent`; shot note + Keep button on the shot row; S9 branch: render button replaced by the note. | R1, R2, R4, R5 |
| `src/components/Mithril/Rc3Script/utils/autoStart.ts` + `components/StoryboardSection.tsx` | `rc3HasCurrentPlan(plans, storyboard)`; approve label and auto-plan skipped when true (plans already subscribed, ~410). | R7 |
| `public/translations.csv` → `src/lib/i18n/translations.generated.ts` | Note, Keep, (S9 only) `frame_text_changed` message. | R1, R4, R5 |
| Tests: `rc3Runs.test.ts`, `VideoSection.test.tsx`, `finalCut.test.ts`, `autoStart.test.ts`, `StoryboardSection.test.tsx`, `video.test.ts`, `useRc3PromptEdit.test.ts`, `rc3-video-request/orchestrator/routes.test.ts` | Fixture + cases. | R1–R9 |

Untouched: `rc3_video_request_generation.py` (S11), prompt templates and lockfiles, clip doc writes
(`storyboardDigest` still recorded).

## Order of work

1. **Audit (S9), before any code.** Write and run `audit_rc3_prompt_frame_echo.py` on sandbox.
   Done when it prints per-plan and overall echo shares plus languages; if languages mostly
   differ, Rafi hand-marks 20 random pairs. Result + chosen branch (warn / block) posted on #1026
   and written into this plan.
2. **Backend core** (R1, R2, R5, R8, R9): the `rc3_video.py` helpers, `clip_is_current` change,
   shared fixture. Done when `test_rc3_video_core.py` passes on the fixture and updated clip cases.
3. **Plan create + gates** (R1, R3): `framePrompts` on create; clip submit and `/edit` use
   `plan_is_current`. Done when route tests show a plan accepted after a frame edit with frame B
   re-approved, and an old plan (no pins) still refused after an edit.
4. **Keep + refresh** (R5): `job.py` `"keep"`, route path, `apply_prompt_edit` refresh in one
   transaction; reset-all refreshes every shot. Done when route tests show each action clears
   the note and writes one record.
5. **S9 branch** (R4), only if step 1 says block: `frame_text_changed` refusal on clip submit.
   Done when shot N is refused and other shots submit.
6. **Clip handler per-shot check** (R6). Done when `test_rc3_clip_handler.py` saves clip A after
   frame C is edited mid-render and fails clip A on its own frame edit.
7. **Auto-start** (R7). Done when `test_rc3_auto_start_stages.py` shows a current ready plan
   returns `already_exists` after re-approval and an old plan with a moved digest does not block.
   Full `pytest` green (except the 2 known `test_id_converter_s3_895` failures).
8. **Frontend data layer** (R8, R9): types, `rc3Runs.ts` on the same fixture. Done when
   `rc3Runs.test.ts` passes and `npx tsc --noEmit` is clean.
9. **Frontend proxy + hook** (R5): `"keep"` in the edit proxy and `useRc3PromptEdit`. Done when
   their tests pass.
10. **Frontend UI** (R1, R2, R4, R5, R7): `VideoSection` badge/note/Keep (and S9 branch),
    `autoStart.ts` + `StoryboardSection` label, i18n rows. Done when `npm run test` is green,
    `npm run lint` exits 0, `npm run i18n:generate -- --check` passes.
11. **Sandbox proof by Rafi** (all R): spec §7 Proof script.

Deploy: backend first. New frontend on old backend would show a current plan the backend still
refuses; the reverse only shows today's stale badges. Sandbox, then prod (intent constraint).

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: steps 2–3, the plan/clip current rule.** | Gates every paid clip on both sides; wrong rule either blocks a fine plan or renders on a stale one. | One `plan_is_current` / `isRc3VideoPlanCurrent` pair on one shared fixture; old-plan cases (S3) in the fixture; existing clip tests kept, only the digest-only cases flipped. |
| Old clips flip to current. | R8: an old clip whose only failure was the digest becomes current. | Intended (that is the bug). Frame approval + image key + prompt still gate it. |
| Auto-start predicate change leaks into direction/storyboard stages. | Would break #1023 dedup. | Predicate only for `stage == "plan"`; #1023 tests for the other stages unchanged. |
| `framePrompts` size. | 1 MiB doc limit. | One frame prompt per shot (~0.5 KB × ~20); negligible next to `generation`. |
| Audit word-overlap misleads across languages. | Wrong branch for S9. | Language check in the audit; hand-marked fallback (step 1). |

## Rejected alternatives

- **Hash per frame instead of the text.** Frontend would need async Web Crypto inside sync
  predicates; text is small and already the #997 comparison.
- **Make the plan stale per shot (block prompt edits on N).** More states, and the job list
  never depends on frame text (spec fact 1).
- **Let other clips render while frame N is unapproved.** New partial state on the Generate
  chain; the PD redraws N first anyway (spec S7).
- **Drop the 06 handler digest check too.** Edits are refused while 06 runs (#997 D7); the
  check only guards a race (S11).

## Proof

- R1, R2: fixture cases in `rc3Runs.test.ts` + `test_rc3_video_core.py`; `VideoSection.test.tsx`
  (note on B only), `finalCut.test.ts` (no stale note on A, C).
- R3: `test_rc3_video_route.py` edit + clip submit after a frame edit; `video.test.ts`
  `isRc3PlanPromptEditable`.
- R4 (S9 block branch only): `test_rc3_video_route.py` `frame_text_changed`; `VideoSection.test.tsx`.
- R5: `test_rc3_video_route.py` edit/reset/reset-all/keep; `useRc3PromptEdit.test.ts`;
  proxy `routes.test.ts`; fixture case "edited back".
- R6: `test_rc3_clip_handler.py`.
- R7: `test_rc3_auto_start_stages.py`, `autoStart.test.ts`, `StoryboardSection.test.tsx`.
- R8: fixture old-plan cases; `toRc3VideoPlan` default test.
- R9: one fixture read by pytest and vitest.
- Measurement: step 1 audit; threshold 30% of shots (intent D2). Baseline: a one-frame edit
  stales 19 of 19 clips (sample); target 1 of 19, checked in step 11.
- `npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, `pytest`.

## Result

Commits: backend `90375a6a`, frontend `79f499ac` (both on `sandbox`, pushed). Steps 1–10 done;
step 11 (spec §7 proof script) run by Rafi on sandbox, all checks passed.

**Step 1 audit (S9), sandbox, 12 plans, 205 shots.** 93 shots (45.4%) echo their frame text
(share of frame content words in `provider_prompt` ≥ 0.5). Language pairs (frame text → prompt):
en→en 81, ko→en 91, ko→ko 33. The 91 ko→en pairs cannot share words, so they count as no echo
and the true rate is higher; Korean particles also hurt the ko→ko count. The 20 hand-marked
pairs were not done. 45.4% is above the 30% line, so **S9 = block**: clip submit refuses
`frame_text_changed` for a noted shot, and the page replaces the render button with the note.
If real use shows prompts rarely restate the frame text, warn-only is a small change (drop the
refusal in `create_rc3_clip_job` and the `frameTextChanged` disable in `VideoSection`).

**Decisions made while building, not in the spec**
- Clip B (the edited shot) is not current as soon as its frame text moves, because
  `frame_approved` needs the image drawn from the current text. Spec §6 said "current until
  redrawn"; the code follows the existing #997 rule. The fixture encodes the code's answer.
- A Generate chain skips noted shots instead of refusing the whole chain. The page's Generate
  starts at the first unfinished shot without a note.
- Reset-all refreshes every shot's pin but still refuses `nothing_to_change` when no prompt was
  edited; Keep is the way to clear a note then.
- The clip route returns `frame_text_changed` as a plain message (409); the page reads the note
  from plan and storyboard data, not from the error body.
- Frontend old-plan rule requires a non-empty digest; the backend compares equal values. Stricter
  on the page, no fixture case covers it.
- `VideoSection` keeps its inline stale condition (frame approved and image key) and drops only
  the digest term, so it does not double up with the separate "older prompt" badge.

**Verification run**: backend `pytest` 3732 passed (the 5 tests of
`test_id_converter_s3_895.py` deselected; 2 of them are the known failures); frontend `npm run test` 2548 passed, `tsc` clean,
`npm run lint` exit 0, `i18n:generate -- --check` clean.

**Sandbox notes (project YDZRdOBlc4tzjnOSHCpq)**: after a frame edit and re-approval the run's
saved cap (set by a manual plan build) auto-started a new plan because no running or ready
*current* plan existed (the by-hand plan was in `review`, the old plan on an older digest).
That is #1023 plus S10 as designed. The follow-up re-approval started nothing.

## Out of scope

As in the intent and spec §8: #1022 Phase 2a (per-shot staleness from script/direction/sheets,
carry-over), Phase 2b (model rewrites shot N's prompt), Phase 3 (auto re-render); rendering
other shots while a frame is unapproved; the 06 handler race check.
