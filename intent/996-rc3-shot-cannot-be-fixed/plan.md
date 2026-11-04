# Plan: Let the PD edit an RC3 direction shot's fields and assets in the page

Source: intent/996-rc3-shot-cannot-be-fixed/intent.md, spec.md
Issue: #996 (child 2 of #994)
Status: accepted
Date: 2026-11-02

## Context
RC3's direction step is read-only, so fixing one shot means a paid 03 rerun, and since #995 every
script fix forces one too. A hand edit is unsafe: `directionDigest` is computed only by the job,
downstream reads the live `direction`, and only the video-request creator compares the
storyboard's pinned `directionDigest`. Frame and clip creators, the four handlers and the page
don't.

This plan adds a synchronous, checked direction edit route and a shot editor (mirroring #995), and
enforces "storyboard must match the current direction" on the page, in the frame / video-request /
clip creators, and in the four handlers.

**Requirement IDs.** Spec decisions D1-D11; intent outcomes O1-O9. #995's carried-over rules
(reject failing edit, lock, approval untouched, session editor) are cited as D1/D2 here.

## Files that change

**Backend** (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/rc3_direction.py` | `Rc3DirectionEditError`; `apply_shot_edit`, `reset_shot`, `reset_all`, `storyboard_is_current`. Pure, no I/O. | D2-D4 D6 D7 D11 O1-O3 O7 |
| `app/models/job.py` | `Rc3ShotEditFields` (`extra="forbid"`; 7 optional strings, `acting?`, `asset_ids?`), `Rc3DirectionEditRequest`, `Rc3DirectionEditResponse` next to `Rc3ScriptEditRequest` (:1763) | D2 |
| `app/services/firestore.py` | `Rc3RunService.list_storyboards(project_id, run_id, direction_id)` (none exists today); `apply_direction_edit` transaction modelled on `apply_script_edit` (:5090): re-read, D1 + lock, `modelDirection` once, write `direction`/`directionDigest`/`checkErrors`/`edited`, `ArrayUnion` `edits`, 500-record cap (`edit_limit`), never `approval`. `_refuse_stale_storyboard` helper beside `_refuse_stale_direction` (:212); called in `create_rc3_frame_job`, `create_rc3_video_request_job` (replaces the inline compare at :2351, which today raises `storyboard_not_approved`) and `create_rc3_clip_job`. | D1 D6 D8 D10 O5 |
| `app/api/routes/rc3_direction_jobs.py` | `POST /edit`: read run + direction, D1, D10 via `list_storyboards`, core edit, `validate("direction", contracts.wrap(...))` + `run_check_direction(new, run.script, direction.assets)`, `direction_digest`, service write. `_edit_error` code→status map like `rc3_script_jobs.py:89`. | D1 D2 D10 O4 O5 |
| `app/api/routes/rc3_{frame,video_request,clip}_jobs.py` | Add `direction_changed` to each 409 reason set (e.g. `rc3_frame_jobs.py:64`) | D8 |
| `app/workers/handlers/rc3_calls.py` | `direction_changed_since(runs, project_id, run_id, direction_id, pinned)`, beside `script_changed_since` (:87), same fail-open rule | D9 |
| `app/workers/handlers/rc3_{storyboard,frame,video_request,clip}_generation.py` | Call it next to the existing `script_changed_since` (:124, :145, :155, :294); fail `direction_changed`, write nothing | D9 |
| `tests/test_rc3_direction_core.py` | Core cases | D2-D4 D6 D7 D11 |
| `tests/test_rc3_direction_route.py` | Edit route + service cases | D1 D2 D10 |
| `tests/test_rc3_storyboard_route.py`, `test_rc3_video_route.py` (frame / video-request / clip creator cases live here today) | Stale-storyboard refusal per creator | D8 |
| `tests/test_rc3_{storyboard,frame,video_request,clip}_handler.py` | Direction digest moves mid-job → fail `direction_changed`, nothing written | D9 |

**Frontend** (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3ShotTextField`, `Rc3DirectionEdit`; `Rc3Direction` gets optional `modelDirection`, `edited`, `edits` | O7 O9 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `toRc3Direction` defaults; `isRc3StoryboardCurrent(storyboard, direction)`; `isRc3DirectionApprovedEarlier(direction)` | D7 O5 O9 |
| `components/Mithril/Rc3Script/utils/direction.ts` | `autoLinkedAssetIds(direction, shotId)` reading `modelDirection ?? direction`; `isRc3DirectionEditable(direction, run, storyboards)` (D1 + D10 on the page) | D1 D5 D10 |
| `.../firestore/__tests__/rc3Runs.test.ts`, `Rc3Script/utils/direction.test.ts` (new) | Helper + default cases | D1 D5 D7 O9 |
| `app/api/rc3-direction/orchestrator/edit/route.ts` (new) | Proxy, same shape as `app/api/rc3-script/orchestrator/edit/route.ts`; `editor` from the session only | D2 |
| `app/api/rc3-direction/orchestrator/routes.test.ts` | Edit proxy: kill-switch 404, no session 401, forwarding, editor from session | D2 |
| `components/Mithril/Rc3Script/hooks/useRc3DirectionEdit.ts` (new) + test | Copy of `useRc3ScriptEdit` shape: `save(shotId, fields, reason)`, `reset(shotId?)`, `pending`, `errorCodes`, `conflict` | D1 D2 |
| `components/Mithril/Rc3Script/components/DirectionShotEditor.tsx` (new) + test | Per-shot form: 7 textareas, one textarea per `acting` entry (refs read-only), asset checklist with thumbnails + "auto" marks + "Use auto-link", locked fields read-only, reason, Save/Cancel, edited badge, original disclosure, reset shot / reset all (confirm), codes on the shot, 409 notice, edit log. Sends only changed fields. | O1-O3 O7 D4 D5 |
| `components/Mithril/Rc3Script/components/DirectionSection.tsx` (+ test) | Mount the editor when `isRc3DirectionEditable`; "approved an earlier version, approve again" state | O1 O5 |
| `components/Mithril/Rc3Script/components/StoryboardSection.tsx` (+ test) | Label a storyboard that isn't `isRc3StoryboardCurrent` "Stale, direction changed"; hide frame draw / frame approve / video section for it | D7 O6 |
| `components/Mithril/Rc3Script/hooks/useRc3Upstream.ts` (+ test) | Storyboard predicate (:108) becomes approved AND current against the selected direction | D7 O6 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_direction_edit_*` keys (ko + en), regenerated | — |

## Order of work
Backend first (additive route + guards), then frontend. Each step leaves the tree green.

1. **Measure direction doc size (read-only, sandbox).** Scratchpad script over every
   `projects/*/rc3Runs/*/directions/*`: largest encoded size and the `direction` / `assets` /
   `calls` share. Record it here. Done when: number recorded; under ~400 KiB keeps
   `modelDirection` inline, over adds an S3 sub-step to step 3 (spec §3).
2. **Core helpers** (D2-D4, D6, D7, D11). Done when `pytest tests/test_rc3_direction_core.py`
   passes with:
   - each of the 7 text fields changes only that field on that shot, one record each;
   - `acting` instruction change → one record with `actingKey`; added / removed / reordered /
     re-pointed entry → `acting_locked`;
   - `asset_ids` override keeps PD order; duplicate or not in `assets` → `asset_unknown`; `[]` ok;
   - whitespace text or instruction → `empty_text`; no change → `nothing_to_change`;
   - an override survives a later text edit (D11);
   - `reset_shot` / `reset_all` restore `modelDirection`; no model copy → `no_model_direction`;
   - `storyboard_is_current`: match, mismatch, missing digest (fails open).
3. **Models + `list_storyboards` + `apply_direction_edit`** (D1, D2, D6). Done when service tests
   in `test_rc3_direction_route.py` (fake Firestore) show: `modelDirection` set once; `approval`
   untouched; stale `base_digest` → `direction_changed`; `review` / `failed` / with `checkErrors`
   → `direction_not_editable`; stale against script → `script_changed`; 501st record →
   `edit_limit`.
4. **`POST /rc3-direction-jobs/edit`** (D1, D2, D10, O4, O5). Done when route tests show: 200
   with the new digest and `checkErrors: []`; 422 `check_failed` with codes (empty string fails
   the schema `minLength: 1`) and nothing written; 422 `unknown_field` for `shot_id` /
   `scene_id` / `primary_beat_ids`; 409 for each D1 case and `direction_busy` with a running
   storyboard; 404 `direction_not_found` / `shot_not_found`.
5. **Creator guards** (D8). `_refuse_stale_storyboard` in frame, video-request, clip creators;
   `direction_changed` in the three routes' 409 sets. Done when each creator's route test refuses
   a stale storyboard with 409 `direction_changed`, and existing RC3 route tests pass unchanged
   (update the one video-request test that expected `storyboard_not_approved` for a digest
   mismatch, if any).
6. **Handler guards** (D9). Done when each of the four handler tests shows a direction digest
   changed between job start and final write fails the job `direction_changed` with no output,
   then full `pytest` passes. **Backend PR-able here.**
7. **Frontend types + helpers** (D1, D5, D7, O9). Done when `npx tsc --noEmit` passes and tests
   cover: an old direction without new fields loads; `isRc3StoryboardCurrent`;
   `isRc3DirectionApprovedEarlier`; `autoLinkedAssetIds` prefers `modelDirection`;
   `isRc3DirectionEditable` false for non-ready, failing, stale, or running-storyboard cases.
8. **Edit proxy** (D2). Done when `routes.test.ts` edit cases pass and `editor` comes from the
   session even when the client sends one.
9. **`useRc3DirectionEdit` hook** (D1, D2). Done when the hook test covers success, 422 codes,
   409 conflict, network error.
10. **Copy** (i18n). Done when `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
11. **`DirectionShotEditor` + `DirectionSection` wiring + approve-again** (O1-O3, O5, O7, D4, D5).
    Done when component tests cover: save sends `baseDigest` and only changed fields; locked
    fields not editable; acting refs read-only; picker marks auto IDs and "Use auto-link"
    restores them; codes on the shot; 409 notice; badge + original only when differing from
    `modelDirection`; reset all needs confirmation; editor absent when not editable;
    approve-again renders.
12. **Stale storyboard on the page** (D7, O6). `StoryboardSection` label + hidden actions;
    `useRc3Upstream` predicate. Done when `StoryboardSection.test.tsx` shows the label with no
    draw / approve / video actions, `useRc3Upstream.test.ts` and `Rc3Steps.test.tsx` show a stale
    storyboard absent from the video step picker, `npm run lint` exits 0, `npm run test` passes.
13. **Sandbox check** (intent Measurement 1-7). Deploy backend then frontend to sandbox. On one
    approved direction with a storyboard that has ≥1 frame: edit `camera_movement` and one acting
    instruction; swap one asset via the picker; digest changes and approval reads "approve
    again"; an invalid edit is blocked with its code; re-approve; the old storyboard shows stale;
    a frame draw and a video request against it via `curl` to the proxies get 409
    `direction_changed`; original + edit log visible. No paid call needed. Done when all 7 are
    recorded here with the direction ID.

**Step 1 result (2026-11-03, sandbox, read-only):** 5 direction docs; largest 32.1 KiB, of which
`direction` is 96%. With `modelDirection` it is about 63 KiB, far under 400 KiB, so
`modelDirection` stays inline and step 3 needs no S3 sub-step.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: handler guards (step 6)** | Four paid job paths; a false "changed" fails a good job and wastes the call | `direction_changed_since` is false unless both digests exist and differ; the storyboard handler compares against the digest it pinned at submit, the others against `storyboard.directionDigest`, both always set since #982. Step 2 tests the missing case; step 6 keeps old handler tests green. |
| Video-request refusal code changes from `storyboard_not_approved` to `direction_changed` for a digest mismatch | The page may key copy off the old code | Grep the frontend for `storyboard_not_approved` in step 5; both codes are 409 so the proxy status is unchanged. |
| Direction doc size | `modelDirection` doubles the shots | Step 1 measures first; S3 fallback pre-designed; `edits` capped at 500. |
| D10 race: a storyboard submit lands between the route's busy check and the transaction | Its 05 call then fails closed via D9 | Accepted: narrow window, D9 still prevents a wrong write. |
| Editing a direction with approved frames stales them all | PD loses approved frames | Intended (spec §7); stale label says why. Child 3 softens it. |

## Rejected alternatives
- **TS port of `link_asset_ids` for the "auto" marks.** The stored model copy is already exactly
  its output (spec D5); a port needs a parity test for nothing.
- **Re-run `link_asset_ids` after every edit.** Would wipe the PD's override (D11).
- **Allow edits on `review` / failing directions.** Their check failures sit on locked fields;
  an edit can't fix them.
- **Port `check_direction` to TS / page writes Firestore directly.** Same reasons as #995: the
  package must stay as delivered, and the digest must be server-computed.
- **Taskiq job for the edit.** No model call; orchestrator plumbing is overhead.
- **Block edits while any frame or clip job runs.** Per-shot jobs are cheap and frequent; D9
  covers them. Only the storyboard run is blocked (D10).

## Proof
- D1 (editable only when ready/clean/current): route 409 tests; `isRc3DirectionEditable` test; editor-absent test
- D2 (one shot per save, lock, session editor): core, route, hook, proxy tests
- D3 (`empty_text`): core test
- D4 (asset override): core + picker tests
- D5 (auto marks from model copy): `autoLinkedAssetIds` + picker tests
- D6 (`modelDirection` once): service test
- D7 (storyboard current rule): `storyboard_is_current` + `isRc3StoryboardCurrent` tests
- D8 (creators): three route refusal tests
- D9 (handlers): four handler mid-job tests
- D10 (busy): route `direction_busy` test; editable helper test
- D11 (override survives text edit): core test
- O1-O9: sandbox check, step 13; O9 also `toRc3Direction` default test + unchanged existing tests
- Gates: `npx tsc --noEmit`, `npm run lint` (exit code), `npm run test`,
  `npm run i18n:generate -- --check`, `cd mithril-backend && pytest`
- Baseline: none; today 0 RC3 shots can be edited. Doc-size baseline from step 1.

## Out of scope
From intent and spec: adding / removing / reordering / splitting shots; adding or removing
`acting` entries or changing their refs; editing or relinking the `assets` snapshot; rebasing a
stale direction; storyboard and video editing (children 3-4); prod.

Deferred by this plan: S3 overflow for `edits` beyond 500 (the 501st is refused); S3 storage for
`modelDirection` unless step 1 shows it's needed.
