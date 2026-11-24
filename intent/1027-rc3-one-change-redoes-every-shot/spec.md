# Spec: One upstream change only redoes the shots it touched

- **Issue:** #1027 (#1022 Phase 2a; RC3 test lane, epic #979; builds on #1026)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-16

Behind the RC3 kill-switch (`isRc3Enabled` / `rc3_enabled`). This change is additive. A direction
made before it ships keeps today's whole-digest rules, and so does everything downstream of it.
There is no prompt change, no new job type and no new user setting.

New fields:
- `shotBeats` on the direction;
- `shotDirections` on the storyboard;
- `shotContexts` on the video plan;
- `spokenLine` and `carriedFrom` on clips;
- `carriedFrom` on frames.

Each pin follows the `framePrompts` pattern from #1026: the text the doc read for each shot,
compared per shot. Each note is cleared by an edit, a reset or a `keep` action.

---

## 1. Summary

#1026 made the plan and the clips per shot for frame text edits. This spec applies the same rule
one level up, to script beat edits, direction shot edits and sheet redraws. It also adds
carry-over when a storyboard or plan is made again.

- A direction pins the beat text of each shot (`shotBeats`). A script beat edit leaves it current.
  Only the shots that read the edited beat show a note (intent D1).
- A storyboard pins the direction text of each shot (`shotDirections`). A direction shot edit
  leaves it current. Only that frame shows a note (D2).
- A plan pins the 06 context of each shot (`shotContexts`), beside `framePrompts`. Either kind of
  edit shows a note on the same shot's prompt.
- A sheet redraw with an unchanged description no longer stales the direction. Frames and clips
  read the sheet's current image. Only the frames and clips that used the old image go stale (Q1).
- A new storyboard or plan copies over every frame or clip whose inputs are byte-identical to an
  approved one in the same run (outcome 5).

What the code showed:

1. **A run is one script.** `create_rc3_script_job` makes a new run, with run id = job id. Inside
   a run, the script only changes by #995 edits: beat text and speaker, plus reset and reset-all
   (`rc3_script.apply_beat_edit`). These never add, remove or move a beat. So beat IDs are stable
   inside a run (Q2).
2. **Twelve places compare whole digests for script, direction or storyboard:**
   - Routes: direction `/edit` (`rc3_direction_jobs.py:140`), storyboard submit and `/edit`
     (`rc3_storyboard_jobs.py:151,156`), plan submit and `/edit`
     (`rc3_video_request_jobs.py:151,156`).
   - Firestore helpers `_refuse_stale_direction` and `_refuse_stale_storyboard`
     (`firestore.py:311-327`), used by frame submit and clip submit, plus the edit transactions
     (`:5752`, `:6000-6007`).
   - Handler final checks `script_changed_since` / `direction_changed_since` (`rc3_calls.py`) in
     the frame, storyboard, 06 and clip handlers.
   - Frontend `isRc3DirectionCurrent` / `isRc3StoryboardCurrent` (`rc3Runs.ts:199,435`), read by
     `useRc3Upstream`, `utils/direction.ts`, `utils/storyboard.ts` and `utils/video.ts`.
3. **The direction snapshots sheet images.** `build_assets` writes `assetSources[id].imageRef`
   when the direction is created. `frame_request` and `clip_request` read that snapshot. A
   redraw writes a new `imageRef` and `sheetDrawnAt` (`rc3Sheets.ts:148,152`). Today the redraw
   reaches frames only through a new direction, which is why `sheetPin` stales the whole
   direction. `directionDigest` covers only `direction` (the shots), not the assets.
4. **Frames and clips record their references.** `Rc3Frame.references[]` and
   `Rc3Clip.references[]` each hold `{assetId, imageRef}`. That is enough to tell, per frame or
   clip, whether a sheet it used was redrawn.
5. **The clip's spoken line is read from the live script at render time**
   (`rc3_lipsync.prepare` uses `rc3_dialogue.job_line(plan_job, direction, script)`). The clip doc
   does not record it. So a beat edit changes the clip's Seedance input with no trace on the clip.
6. **Prompt 06 builds each shot from `job_context`** (`contracts.make_context`): that shot's
   direction entry, its beats, and the neighbours' exit and entry states. `build_plan` sets
   `reference_ids` from the shot's `asset_ids`, and a #996 edit can change those.
7. **The storyboard handler queues every frame draw** as soon as 05 is ready
   (`rc3_storyboard_generation.py:163-176`). So carry-over must happen there, before frame jobs
   are created.
8. **The #1023 locks for the direction and storyboard stages are digest-keyed**, through
   `blocking_doc` digest equality. After an edit and re-approval, a second direction or
   storyboard would auto-start. #1026 S10 fixed the same problem for the plan stage.

---

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| S1 | **Direction pins `shotBeats: {shotId: text}`** when it is created. The value is `beats_text(script, shot)`, which joins the shot's `primary_beat_ids` in order, one `beat_id`, speaker and text per line. Shots with no beats pin `""`. | A pin of the exact text the shot read, compared without hashing, the same as #1026 S1. Fact 1 means the keys stay valid for the whole run. |
| S2 | **Direction current (new rule):** with `shotBeats` present, the direction is current. A beat edit never stales it. Without `shotBeats` (an old direction), today's `scriptDigest` rule applies. | Intent D1. The constraint that old docs keep their state. |
| S3 | **Direction shot note:** shot S shows "script changed after this shot was written" while `shotBeats[S]` differs from the current `beats_text`. It clears when the PD edits shot S (#996), resets it, or presses a new `keep` on it. Each of those refreshes `shotBeats[S]`. Reset-all refreshes every shot. | Outcome 1. `keep` is needed because `apply_shot_edit` refuses `nothing_to_change`. |
| S4 | **Storyboard pins `shotDirections: {shotId: text}`** when it is created. The value is `shot_text(direction, shotId)`, the canonical JSON of the shot's `SHOT_TEXT_FIELDS`, `acting` and `asset_ids`. With the field present, the storyboard is current while its keys are exactly the direction's shot IDs. Without it, today's `directionDigest` rule applies. | Intent D2. #996 edits cannot add, remove or reorder shots, so the keys hold. |
| S5 | **Frame note:** frame N shows "direction shot changed after this frame was written" while `shotDirections[N]` differs. It clears through a #997 frame edit, a frame reset, or a new `keep` on the storyboard `/edit` route. Each refreshes `shotDirections[N]`. | Outcome 2. |
| S6 | **Plan pins `shotContexts: {shotId: text}`** beside `framePrompts`, at create. The value is the canonical JSON of the shot's `job_context` minus `script_hash`, `direction_hash` and `story_view` (the whole story, repeated in every shot's context; keeping it would note every shot on one beat edit; step 2 measured). The #1026 note becomes one note per shot that names its cause: frame text, direction shot, or script. The existing #998 edit, reset and `keep` actions refresh both pins. When `asset_ids` moved, `keep` also rebuilds the job's `reference_ids` from the direction. This is deterministic and uses `build_plan`'s rule. | Fact 6: 06 is built from this context, so a change to it touches the prompt. |
| S7 | **Plan current:** #1026 S2 plus the S2 and S4 currency of its direction and storyboard. A plan note blocks that shot's render with `shot_input_changed`, the same weight #1026 measured (45.4%). This replaces `frame_text_changed` for new plans and keeps its message for frame-only causes. | 06 reads `job_context` by its instructions (fact 6), and #1026 already measured frame echo above 30%. A second measurement of a prompt that builds on its context adds nothing. |
| S8 | **D4 weights for the S3 and S5 notes come from the audit (§7).** If 30% of shots or fewer echo, the note warns only. Above 30%: an S3 note refuses the storyboard run with `shot_input_changed` while any shot shows it. An S5 note refuses frame N's draw, and the page puts the note in place of the redraw button. Each note is decided on its own result. | Intent D4. The rest of the design is the same either way. |
| S9 | **Sheets resolve live.** The new `live_asset_sources(direction, props, backgrounds)` returns `assetSources` with each `imageRef` taken from the sheet doc now, using `build_assets`' image rule. It only does this when that asset is pinned and its description is unchanged. Frame draw, clip submit and both handlers use it in place of the snapshot. | Fact 3. Intent outcome 3, with no write to the direction. |
| S10 | **`direction_sheets_current` ignores a stamp-only change.** A pinned sheet counts as changed only when its doc is gone or its trimmed description differs. #1024 appeared sheets still count. The `drawnAt` pin is kept for the record. | Q1, D3. |
| S11 | **Frame current adds references:** `isRc3FrameImageCurrent` / `frame_image_current` also require that the frame's recorded `references` (assetId, imageRef) equal `frame_request(frame, live sources).references`. A frame with no `references` field is not compared. | Outcome 3. A redraw stales only frames that drew that sheet. Old frames keep their state. |
| S12 | **Clip current adds references and the line:** the recorded `references` must equal `clip_request(...)` on live sources, and a recorded `spokenLine` (new field, the `job_line` text or `null`) must equal the current `job_line`. When either field is absent it is not compared. | Fact 5 and the intent's Seedance-input rule. |
| S13 | **Gates use the per-shot rules.** Every place in fact 2 calls one `direction_is_current` (S2), `storyboard_is_current` (S4) and `plan_is_current` (S7). Handler final checks go per shot, the same way #1026 S8 did for frames. The frame handler fails only if its own frame text or references moved. The clip handler fails only if its own frame, prompt, references or line moved. The storyboard and 06 handlers keep their whole checks, because edits are refused while they run and the check only catches a race. | Outcome 7. Paid work on shot M survives an edit to shot N. |
| S14 | **Frame carry-over** happens in the storyboard handler before frame jobs are queued (fact 7). It applies to each new frame whose `frame_prompt`, live references, `stylePrompt` and `aspectRatio` equal those of an **approved, current** frame on any earlier storyboard in the same run. Ties go to the newest. The match is copied into the new storyboard with its image, approval and history, plus `carriedFrom: {storyboardId}`. No job is queued for it. If the shot order or set differs from the source storyboard's direction, nothing carries over. | Outcome 5. Q2: "all" changes carry nothing. |
| S15 | **Clip carry-over** happens when a plan turns ready. It applies to each shot whose current frame is approved and whose `providerPrompt`, `durationSec`, live references, `spokenLine`, `aspectRatio` and `frameImageKey` equal those of a current clip on an earlier plan in the run. That clip is copied with `carriedFrom: {planId}`. | Outcome 5. Until 2b, 06 rewrites every prompt, so this rarely fires. The audit measures how often. |
| S16 | **Preview counts.** Where the count is known before the money is spent, the page states it. A sheet redraw shows "N frames, N clips will need redoing" (from S11/S12 on current docs). Generate on `rc3-video` shows "N clips to render, K kept". The storyboard start control shows "frames are drawn only for shots that changed". Its exact count is known only once 05 returns, and it is shown in the run log. | Outcome 6, stated honestly: before 05 returns, its result can't be known. |
| S17 | **Auto-start uses the per-shot rules.** For the direction and storyboard stages, `blocking_doc` takes `covers` (#1026 S10). It is `direction_is_current` for the direction stage and `storyboard_is_current` for the storyboard stage. The approve labels show the plain text when such a doc exists. | Fact 8. |

---

## 3. Requirements

- R1. Editing beat B on a run with a new direction: the direction, storyboard, plan, frames and clips
  stay current, except as follows.
  - Shots whose `primary_beat_ids` include B show the S3 note.
  - Their plan shots show the S6 note.
  - Their clips are stale when B is spoken in them (S12).
- R2. Editing direction shot N: the storyboard and every other frame stay current. Frame N shows
  the S5 note. Plan shot N shows the S6 note, and so do N-1 and N+1 if the edit moved N's
  `entry_state` or `exit_state`. Other clips stay current.
- R3. Redrawing a sheet without changing its description: the direction, storyboard and plan stay
  current. Exactly the frames whose references used the sheet are stale, plus the clips whose
  references used it or whose frame is redrawn. The redraw control showed that count beforehand.
- R4. Changing a sheet description stales the whole direction, as today.
- R5. Edit, reset or `keep` clears its own note and nothing else. Editing back to the pinned text
  clears it too.
- R6. A paid frame or clip for shot M finishes and is saved when shot N's script, direction or frame
  changes while it runs. It fails as today when its own inputs move.
- R7. A storyboard re-run on the same direction keeps every approved frame whose inputs are
  byte-identical, with no draw job and no cost. A plan re-run keeps every matching clip.
- R8. Re-approving after an edit never auto-starts a second direction, storyboard or plan while a
  current one exists.
- R9. A direction, storyboard or plan without the new pins behaves exactly as today in every gate
  and badge. A frame or clip without `references` / `spokenLine` keeps the state it has today.
- R10. Frontend and backend agree on every case in §6 (shared fixture).

---

## 4. Data

All new fields are optional. Old docs lack them (R9). No migration.

- Direction doc: `shotBeats`. `edits` gains `kind: "keep"`.
- Storyboard doc: `shotDirections`. `edits` gains `kind: "keep"`.
- Plan doc: `shotContexts`. #998 `edits` records refresh it with `framePrompts`.
- Frame doc: `carriedFrom: {storyboardId} | null`.
- Clip doc: `spokenLine: string | null`, `carriedFrom: {planId} | null`.

---

## 5. Design

### 5.1 Backend

- `app/core/rc3_direction.py`: `beats_text`, `shot_beats`, `beats_changed(direction, script)`,
  `shot_text`, `keep_shot`, `live_asset_sources`. Also the S10 change to
  `direction_sheets_current` and `storyboard_is_current` per S4.
- `app/core/rc3_script.py`: `direction_is_current` per S2.
- `app/core/rc3_storyboard.py`: `shot_directions`, `direction_changed_shots`, `keep_frame`.
  `frame_request` takes the live sources.
- `app/core/rc3_video.py`: `shot_contexts`, the per-cause `shot_input_changed`, the S6 refresh and
  rebuild of `reference_ids` on `keep`, `plan_is_current` per S7, and `frame_image_current` /
  `clip_is_current` per S11 and S12.
- New `app/core/rc3_carry.py`: pure `frame_carry(new_frames, candidates)` and
  `clip_carry(new_plan, candidates)`, which return the docs to copy (S14, S15).
- `app/core/rc3_auto_start.py`: `covers` for the direction and storyboard stages (S17).
- `app/services/firestore.py`: write the pins at create (`:2336`, `:2516`, `:2683`), the refreshes
  inside the edit transactions, and the S7/S8 refusals in frame and clip submit. The helpers read
  live sheets once per request.
- Routes: direction and storyboard `/edit` accept `reset: "keep"`. The video `/edit` `keep`
  refreshes both pins.
- Handlers: frame and clip final checks per shot (S13). The storyboard handler runs
  `frame_carry` before queuing (S14). The 06 handler runs `clip_carry` on ready (S15). The clip
  handler writes `spokenLine`.

### 5.2 Frontend

- `rc3Runs.ts`: mirrors of S2, S4, S7, S10, S11 and S12, plus note helpers
  `rc3BeatsChanged`, `rc3DirectionChangedShots` and `rc3ShotInputChanged` with their causes.
  Mappers default the new fields to null. Types go in `types.ts`.
- `useRc3Upstream` and `utils/{direction,storyboard,video}.ts`: switch to the new currency
  functions, and pass live sheet docs (`useRc3SheetDocs`) into frame and clip currency.
- `DirectionSection` (shot note + Keep), `StoryboardSection` (frame note + Keep, S8 block,
  "carried" chip), `VideoSection` (note cause, Generate count, "carried" chip), sheets page
  (redraw count, S16).
- Hooks and proxies: `keep` on the direction and storyboard `/edit` proxies.
- i18n: notes, Keep, counts, carried chip and `shot_input_changed`, in `public/translations.csv`,
  then `npm run i18n:generate`.

### 5.3 Shared fixture

New `mithril-backend/tests/fixtures/rc3_shot_currency_cases.json`, read by pytest and vitest. It
holds the currency and note results for directions, storyboards and plans, frame and clip currency
with live sheets, and the carry-over picks.

---

## 6. Tests

Fixture cases (backend and frontend):
- New direction:
  - beat B edited: current, note on exactly the shots with B;
  - edited back: no note;
  - after `keep`: no note.
- Old direction (no `shotBeats`): edited means stale, as today.
- New storyboard:
  - shot N edited: current, note `[N]`;
  - shot IDs differ: not current.
- Old storyboard: digest rule.
- Plan: note cause per shot (frame / direction / script); old plan follows #1026.
- Sheet stamp-only change:
  - direction current;
  - a frame with that reference is stale, a frame without it is current;
  - a clip with that reference is stale;
  - a frame or clip with no `references` is current.
- Sheet description change: direction stale.
- Clip `spokenLine`: equal means current, differs means stale, absent is not compared.
- Carry:
  - byte-identical approved frame: carried;
  - one byte different: not carried;
  - unapproved: not carried;
  - shot order changed: none carried;
  - newest source wins.

Backend: core tests for each helper, `rc3_carry`, and route and transaction tests for `keep`, the
pins at create, S7/S8 refusals and S17. Handler tests: R6 both ways for frame and clip, the
storyboard handler queuing no job for carried frames, and the 06 handler copying matching clips.

Frontend (Vitest): `rc3Runs.test.ts` reads the fixture. Section tests for notes, Keep, counts and
the carried chip. `autoStart.test.ts` covers labels with a current doc.

Run `npm run lint` (check the exit code), `npm run test`, `npm run i18n:generate -- --check` and
backend `pytest`.

---

## 7. Risks and proof

| Risk | Mitigation / proof |
|---|---|
| A direction or frame keeps text that no longer fits the edited beat or shot. | S3/S5 notes, weighted by the audit (S8). The PD sees only the touched shots. |
| Neighbours' text saw the old beat or shot as context. | Direction and frame notes (S3, S5): accepted, as in #1026, so only the touched shot gets a note. Plan notes (S6): 06 context holds the neighbours' entry and exit states, so an edit to shot N's `entry_state` or `exit_state` also notes N-1 or N+1. That is correct, because their prompts read the old state. |
| Live sheet resolution changes what a frame draws without the PD seeing a stale badge. | S11 makes every affected frame stale, and S16 shows the count before the redraw. |
| A carried frame or clip is wrong for its new storyboard or plan. | Only byte-identical inputs and approved, current sources carry over. Any change of shot set or order carries nothing. A carried doc has a visible chip and `carriedFrom`. |
| Twelve gates move at once and drift between frontend and backend. | One function per rule on each side, a shared fixture, and the old rule kept for docs without pins (R9). |
| **Audit, before any code.** | A read-only `mithril-backend/scripts/audit_rc3_shot_touch.py` over sandbox and prod runs: (a) shots touched per #995 beat edit (via `primary_beat_ids`), per #996 shot edit, and per sheet redraw (frames whose `references` held the asset); (b) how often a later storyboard or plan in the same run had a byte-identical frame or prompt for a shot; (c) the D4 shares: the content-word share of a shot's beat text found in its direction text (S3), and of a direction shot's text found in its frame text (S5). The word rule is #1026's (`audit_rc3_prompt_frame_echo.py`, ≥0.5 = echo), with the same 20-pair hand read if the languages differ. Results and the S8 branch go on #1027 before plan step 1. |
| Proof | On sandbox, on a finished run made after the deploy: (1) edit one beat. Only its shots show notes and only clips speaking it go stale. Keep clears the note. (2) Edit one direction shot. Only frame N and plan shot N show notes. (3) Redraw one sheet. The shown count matches the stale frames and clips. Redraw and approve those, re-render those clips. Play-all plays every clip. (4) Re-run the storyboard on the same direction. Unchanged approved frames carry over with no draw job and no ledger rows. (5) Re-approve after each edit; no second doc auto-starts. (6) Open a run from before the deploy; it behaves as today. |

---

## 8. Out of scope

As in the intent:
- the model rewriting only touched shots (#1022 Phase 2b);
- auto redraw or re-render (Phase 3);
- per-shot handling of a sheet description change;
- full script re-runs (they are new runs, fact 1).

Also out of scope: rendering clips while any frame is unapproved (#1026 S7 stays), and the
whole-doc race checks in the storyboard and 06 handlers (S13).

## 9. Open questions

None. S8's branches are set by the audit, not by a decision.
