# Spec: A frame text edit only touches its own shot's clip

- **Issue:** #1026 (bug; related to #1022, not a child; RC3 test lane, epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-16

Behind the RC3 kill-switch (`isRc3Enabled` / `rc3_enabled`). Additive: plans and clips written
before this ships load and behave as today. No prompt change, no new job type, no new user
setting. One new field on the video plan doc (`framePrompts`), one new prompt-edit action
(`keep`), and, only if the measurement says so (S9), one new refusal code.

This revisits #997 D9 ("plan and clip staleness stay as today ... accepted cost").

---

## 1. Summary

Frames already went per shot in #997: a frame is current while its `prompt` equals the
storyboard's current text for that shot, and the approval's `storyboardDigest` is recorded but
not compared. This spec makes the plan and the clips follow the same rule.

- A plan records the frame text of every shot when it is made (`framePrompts`). It stays current
  after a frame text edit; the shots whose text moved since show a per-shot note.
- A clip is current from its own frame, image and prompt. The whole `storyboardDigest` is
  recorded on the clip but no longer compared.
- Every gate that compared `plan.storyboardDigest` (prompt edit, clip submit, clip handler,
  plan auto-start) uses the new rule instead.

What the code showed:

1. **The plan's job list never reads frame text.** `build_plan` (`core/rc3_video.py:102`) uses
   only the script and the direction. A #997 edit changes only `start_state` /
   `visual_instruction` (`FRAME_TEXT_FIELDS`) and cannot add, remove or reorder shots.
2. **Prompt 06 receives the whole storyboard** (`video_payload`, `:162`) but its instructions
   point at `job_context` (script + direction). How much a shot's `provider_prompt` repeats its
   frame text is unmeasured (S9).
3. **Five places compare the whole digest:**
   - `isRc3VideoPlanCurrent` (`rc3Runs.ts:1073`), used by the plan badge, Generate and
     `isRc3PlanPromptEditable`;
   - the prompt-edit route (`rc3_video_request_jobs.py:149`, `storyboard_changed`);
   - clip submit (`firestore.py:2739`, `storyboard_not_approved`);
   - the clip handler's final check (`rc3_clip_generation.py:542`). It runs after the video is
     uploaded, so an edit to any other frame mid-render throws away a paid clip;
   - `clip_is_current` / `isRc3ClipCurrent` (`rc3_video.py:294`, `rc3Runs.ts:1115`) and the
     inline stale badge in `VideoSection.tsx:244`.
4. **Plan auto-start dedups by digest.** `blocking_doc` (`core/rc3_auto_start.py:56`) only sees
   a plan whose `storyboardDigest` equals the current one. After a frame edit and re-approval,
   the existing plan no longer matches and a second plan auto-starts.
5. **Frame edits are refused while a plan is running** (#997 D7, `storyboard_busy`). So the 06
   handler's own digest check (#997 D8) only catches a race. It can stay as it is.

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| S1 | **The plan pins `framePrompts: {shotId: prompt}`** when it is created. The prompt is `frame_prompt(frame)` for each storyboard frame, the same string a frame records as `prompt`. Text, not a hash, so the frontend can compare without async hashing. | Same comparison #997 uses for frames (one rule, shared fixture). About one paragraph per shot; fine for the doc size. |
| S2 | **Plan current (new plans):** `framePrompts` is present and its keys are exactly the storyboard's shot IDs. Frame text differences do not make it stale. | Fact 1: the job list still fits. Outcome 2. |
| S3 | **Plan current (old plans, no `framePrompts`):** today's rule, `plan.storyboardDigest == storyboard.storyboardDigest`. | Constraint: an old plan must not look current after an edit we cannot see. Unedited storyboards stay current. |
| S4 | **Shot note:** shot N of a current new plan shows "frame text changed after this prompt was written" while `framePrompts[N]` differs from the shot's current frame text. Warn only (intent D1). | Outcome 2. |
| S5 | **The note clears when the PD acts on shot N's prompt.** A prompt edit, a shot reset, or a new `keep` action (no prompt change) on shot N sets `framePrompts[N]` to the current frame text. A reset-all refreshes every shot. Each writes an `edits` record like #998. | The PD has looked at the prompt. `keep` is needed because `apply_prompt_edit` refuses `nothing_to_change`. |
| S6 | **Clip current:** frame approved, `clip.frameImageKey == frame.imageKey`, clip prompt current. The clip still records `storyboardDigest`; it is not compared. | Outcome 3. Same move as #997 D3. A redrawn frame N still stales clip N through `frameImageKey`. |
| S7 | **Gates use the new plan rule.** Prompt edit and clip submit call one `plan_is_current(plan_doc, storyboard_doc)`. Clip submit still requires every frame approved (`storyboard_approved`). | Outcome 5. Keeping "every frame approved" means after editing frame 7 the PD redraws and approves it before any clip renders. That is the existing flow; no new partial state. |
| S8 | **The clip handler checks its own shot only.** Its final check passes while the frame it used is still drawn from the current text for that shot (`frame_image_current` on a re-read storyboard). Otherwise it fails as today with `storyboard_changed`. | Fact 3: a fix to frame 3 must not throw away clip 9. |
| S9 | **The measurement decides the note's weight (intent D2).** Before any code, a read-only audit counts, across sandbox plans, the shots whose `provider_prompt` repeats their frame text (rule in §7). **30% of shots or fewer:** S4 stays warn only. **Above 30%:** clip submit for shot N refuses with `frame_text_changed` while the note shows, and the page hides that shot's render button with the note's text in its place. The rest of the design is the same. | Fixed rule, decided by data, not by taste. |
| S10 | **Auto-start skips when a current plan exists.** For the plan stage, `blocking_doc` treats a running or ready plan as blocking when `plan_is_current` holds, not only on digest equality. The page's approve label (`rc3ApproveLabel`) shows the plain label when the storyboard already has such a plan. | Fact 4, outcome 4. Silent `already_exists`, as #1023. |
| S11 | **The 06 handler's digest check stays** (#997 D8). | Fact 5: edits are refused while 06 runs; the check only catches a race and costs one LLM call. |

---

## 3. Requirements

- R1. After a frame text edit on shot N of a storyboard with a new plan: the plan shows current;
  clips of every other shot show current on `rc3-video` and `rc3-final-cut`; shot N shows the
  note (S4).
- R2. Frame N then reads "drawn from older text" (as today). After a redraw and approval, clip N
  shows stale until it is re-rendered, and every other clip stays current.
- R3. Prompt edit and clip submit accept the plan after the edit (R1). Clip submit still refuses
  while any frame is unapproved.
- R4. Under S9's "above 30%" outcome only: clip submit for shot N refuses with
  `frame_text_changed` until S5 clears the note, and other shots render normally.
- R5. Editing, resetting or keeping shot N's prompt clears its note; nothing else does.
  Editing the frame text back to what the plan pinned clears it too.
- R6. A clip rendering for shot M finishes and is saved when a different frame is edited while
  it renders. It fails with `storyboard_changed` when shot M's own frame text is edited.
- R7. Re-approving a redrawn frame does not start a second plan while a running or ready current
  plan exists on that storyboard, and the approve button does not say it will.
- R8. A plan with no `framePrompts` behaves exactly as today in every gate and badge (S3). A
  clip made before this ships is current exactly when today's rule would say so, except that
  the digest is no longer required: an unedited storyboard keeps it current, and an edit to
  another frame no longer stales it.
- R9. Frontend and backend return the same plan, clip and note results for the same inputs
  (shared fixture).

---

## 4. Data

- Video plan doc (`.../storyboards/{storyboardId}/videoPlans/{planId}`): new optional
  `framePrompts: {[shotId]: string}`, written at create. Old docs lack it (S3).
- Plan `edits` records: new `kind: "keep"`; prompt edits and resets also refresh
  `framePrompts[shotId]` in the same transaction.
- Clip doc: unchanged; `storyboardDigest` still written, no longer read by the current rule.
- No migration.

---

## 5. Design

### 5.1 Backend

- `app/core/rc3_video.py`:
  - `plan_frame_prompts(storyboard_doc) -> dict[str, str]` (S1), from `frame_prompt`.
  - `plan_is_current(plan_doc, storyboard_doc) -> bool` (S2, S3).
  - `frame_text_changed(plan_doc, storyboard_doc) -> list[str]` shot IDs for the note (S4), empty
    for an old plan.
  - `clip_is_current`: drop the digest term (S6).
  - `keep_prompt(...)`: no-op on `generation`, one `keep` record; the refresh of
    `framePrompts` is a separate pure helper used by edit, reset and keep (S5).
- `app/services/firestore.py`: `create_rc3_video_request_job` writes `framePrompts`
  (`:2666`); clip submit uses `plan_is_current` (`:2739`) and, under S9 "above 30%", refuses
  `frame_text_changed`; `apply_prompt_edit` writes the `framePrompts` refresh with the
  generation.
- `app/api/routes/rc3_video_request_jobs.py` `/edit`: `plan_is_current` replaces the digest
  check (`:149`); `reset` accepts `"keep"` (shot only).
- `app/core/rc3_auto_start.py`: plan-stage blocking uses `plan_is_current` (S10); direction and
  storyboard stages unchanged.
- `app/workers/handlers/rc3_clip_generation.py:542`: per-shot check (S8), helper beside
  `storyboard_changed_since` in `rc3_calls.py`.
- `rc3_video_request_generation.py`: unchanged (S11).

### 5.2 Frontend

- `services/firestore/rc3Runs.ts`: `toRc3VideoPlan` defaults `framePrompts` to null;
  `isRc3VideoPlanCurrent` per S2/S3; `rc3FrameTextChanged(plan, storyboard)`; `isRc3ClipCurrent`
  drops the digest term. Types in `types.ts`.
- `VideoSection.tsx`: the inline stale badge (`:244`) uses `isRc3ClipCurrent`; shot note and a
  Keep button on the shot row (S4, S5); under S9 "above 30%", the render button for that shot
  is replaced by the note.
- `useRc3PromptEdit` (or the existing #998 hook) and the `/edit` proxy pass `reset: "keep"`.
- `StoryboardSection.tsx` / `utils/autoStart.ts`: plain approve label when a running or ready
  current plan exists (S10); it already subscribes to the storyboard's plans (`:410`).
- i18n: note text, Keep button, and (S9 only) the `frame_text_changed` message, in
  `public/translations.csv`, then `npm run i18n:generate`.

### 5.3 Shared fixture

New `mithril-backend/tests/fixtures/rc3_plan_current_cases.json`, read by pytest and vitest:
plan current, note shot IDs and clip current for each case in §6.

---

## 6. Tests

Fixture cases (backend and frontend):
- New plan, unedited storyboard: current, no note, clips current.
- New plan, shot B text edited: plan current, note `["B"]`, clips A and C current, clip B
  current until frame B is redrawn (then stale by `frameImageKey`).
- Shot B edited and edited back: no note.
- Shot B edited, then `framePrompts.B` refreshed: no note.
- New plan whose `framePrompts` keys differ from the storyboard's shot IDs: not current.
- Old plan (no `framePrompts`), unedited: current; edited: not current; its clips current while
  frame, image and prompt hold, regardless of digest (R8).

Backend:
- `test_rc3_video_core.py`: the fixture; `plan_frame_prompts`; `keep_prompt`; the refresh
  helper; `clip_is_current` digest-free.
- `test_rc3_video_route.py`: create writes `framePrompts`; `/edit` accepts a plan after a frame
  edit; `keep` writes a record and refreshes the pin; reset-all refreshes every pin; clip submit
  after an edit with frame B re-approved is accepted; (S9) `frame_text_changed` case.
- `test_rc3_clip_handler.py`: R6 both ways.
- `test_rc3_auto_start_stages.py`: a current ready plan blocks a second auto plan after
  re-approval (R7); an old plan with a moved digest does not block (today's behaviour).

Frontend (Vitest): `rc3Runs.test.ts` reads the fixture; `VideoSection.test.tsx` badge, note,
Keep; `finalCut.test.ts` no stale note on untouched shots; `autoStart.test.ts` /
`StoryboardSection.test.tsx` approve label with an existing current plan; `video.test.ts`
`isRc3PlanPromptEditable` after an edit.

`npm run lint` (exit code), `npm run test`, `npm run i18n:generate -- --check`, backend `pytest`.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| Shot N's prompt still describes the old frame text and reaches a paid render. | The note (S4); S9 turns it into a refusal if the data says prompts usually echo frame text. |
| Neighbouring shots' prompts saw the old text of frame N as context. | Accepted: only shot N gets the note. Prompt 06 builds each shot from `job_context` (fact 2). |
| An old plan and a new plan disagree on the same storyboard. | Each follows its own rule (S2/S3); the fixture covers both. |
| Auto-start rule change hides a needed plan. | Only a running or ready plan that is current blocks; failed or stale plans do not (R7 tests). |
| **Measurement (S9), before any code.** | Read-only `mithril-backend/scripts/audit_rc3_prompt_frame_echo.py` over every sandbox plan with a `generation`: for each shot, the frame's content words (start_state + visual_instruction, lowercased, words of 2+ characters, stop words removed) and the share found in its `provider_prompt`. A shot **echoes** when that share is 0.5 or more. Prints per plan and overall: shots, echoing shots, share, and the language of each text. If the frame text and the prompt are in different languages for most shots, word overlap is meaningless: then Rafi reads 20 random shot pairs and marks each echo / no echo, and that share is the result. Result and the chosen branch go into #1026 before step 1 of the plan. |
| Proof | Sandbox, on a run with a ready plan and rendered clips: edit shot B's frame text. See the plan current, only B with the note, other clips current on `rc3-video` and `rc3-final-cut`. Redraw and approve B; no second plan starts. Re-render B only; play-all plays every clip. Press Keep on B; the note clears. Edit frame C while clip A renders; clip A saves. Open an old plan from before the deploy; it behaves as today. |

---

## 8. Out of scope

As in the intent: per-shot staleness from script, direction or sheets and carry-over into a new
storyboard or plan (#1022 Phase 2a); the model rewriting only shot N's prompt (#1022 Phase 2b);
auto redraw or re-render (#1022 Phase 3). Also: rendering other shots while one frame is
unapproved (S7), and the 06 handler's race check (S11).

## 9. Open questions

None. S9's branch is set by the measurement, not by a decision.
