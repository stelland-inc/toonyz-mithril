# Spec: Let the PD edit an RC3 direction shot's fields and assets in the page

- **Issue:** #996 (child 2 of epic #994)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-02

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled`). Additive: directions that are never
edited behave exactly as today. Reuses #995's mechanics (checked synchronous route, optimistic
lock, frozen model copy, append-only log) on the direction doc instead of the run doc.

---

## 1. Summary

On the direction step, the PD edits one shot's text fields, one `acting` instruction, or the
shot's `asset_ids`. The page sends the change to a new synchronous backend route. The route:

1. applies the change to a copy of `direction`;
2. runs the schema check and `run_check_direction` against the run's current script and the
   direction's own `assets` snapshot;
3. refuses the change if either fails;
4. otherwise writes the new direction, `directionDigest`, and an edit record.

The old direction approval stops counting on its own: it is pinned to the old digest. Storyboards
made from the old digest become stale, and every downstream route refuses them.

What the code showed:

1. **Direction approval already goes invalid when the digest changes.**
   `isRc3DirectionApproved` needs `approval.directionDigest == directionDigest`
   (`rc3Runs.ts:187`). `Rc3RunService.update_direction` refuses to write `approval`
   (`firestore.py:5173`). So an edit only has to recompute `directionDigest`.
2. **The check is Python only.** `run_check_direction(direction, script, assets)`
   (`app/core/rc3_direction.py:168`) wraps `contracts.check_direction`. Unlike the script check
   it needs no S3 read: the script is `run.script` and the assets are `direction.assets`.
3. **No editable field can trip a package check except `asset_ids`.**
   `check_direction` (`contracts.py:49-69`) tests IDs, beat coverage and order, scene match,
   `UNKNOWN_ASSET` and `ACTING_SCOPE`/`DUPLICATE_ACTING`. All of those read locked fields
   except `UNKNOWN_ASSET`. The text fields only meet the schema (`minLength: 1`).
4. **Downstream reads the live direction.** The storyboard (`rc3_storyboard.py:49`,
   `rc3_storyboard_generation.py:135`) and video (`rc3_video.py:126`,
   `rc3_video_request_generation.py:102`) code read `direction_doc["direction"]`.
5. **Only one creator compares the direction digest.**
   - The storyboard creator pins `directionDigest` on the storyboard (`firestore.py:2221`).
   - The video-request creator compares `storyboard.directionDigest` to the direction's
     (`firestore.py:2351`) and pins it on the plan (`firestore.py:2381`).
   - The frame creator (`firestore.py:2243`) and clip creator (`firestore.py:2403`) don't.
   - The handlers re-check only the script digest (`script_changed_since`, `rc3_calls.py:87`).
6. **The page never compares a storyboard to its direction.** `isRc3StoryboardApproved`
   checks frames against `storyboardDigest` only (`rc3Runs.ts:359`); `useRc3Upstream` filters
   storyboards by that alone.
7. **Asset IDs drive frame references.** The storyboard check refuses a frame whose `asset_ids`
   aren't in its shot's (`rc3_storyboard.py:103-104`), and frame references follow the frame's
   `asset_ids` (`rc3_storyboard.py:119`). So an asset change must make the old storyboard stale,
   not just flag it.
8. **`asset_ids` are code-built.** `link_asset_ids` (`rc3_direction.py:120`) rebuilds them from
   the sheets and drops the model's. The model's reply isn't stored separately on the doc
   (it is in the S3 call log, `03_direction.json`).

---

## 2. Decisions

Intent decisions (#994, #996) and #995's D1-D4 and D10 carry over unchanged: reject a failing
edit (422, nothing written); one shot per save; optimistic lock on the digest (409
`direction_changed`); the backend never writes `approval`; same access rule as approve
(`requireRc3Session()`). These are new.

| # | Decision | Why |
|---|---|---|
| D1 | **Editable only when ready, clean and current.** The route refuses with 409 `direction_not_editable` unless `status == "ready"`, `direction` is set, `checkErrors == []`, and `direction_is_current(run, direction)` (#995 D5). A stale direction refuses with 409 `script_changed`. | The checks a failed or `review` direction trips sit on locked fields, so an edit can't fix them; that's a rerun. A stale direction would be checked against a script it wasn't made from. |
| D2 | **A save names one shot and any of its editable fields.** `fields` may hold `purpose`, `entry_state`, `exit_state`, `camera_movement`, `focus`, `composition`, `audio_intent` (strings), `acting` (a list of `{beat_id, actor_ref, instruction}` that must match the current entries' keys exactly, in order, with only `instruction` changed), and `asset_ids`. Reset sends `reset: "shot"` with a shot ID, or `reset: "all"`. | Batching one shot's fields keeps the editor a per-shot form, as the PD sees it. `acting` is matched by key so the route can refuse an added, removed, reordered or re-pointed entry with 422 `acting_locked`. |
| D3 | **Whitespace-only text is refused.** Any text field or instruction that is empty after trim gets 422 `empty_text`. | Same gap as #995: the schema's `minLength: 1` passes `" "`. |
| D4 | **`asset_ids` are a plain override.** The list must be unique and a subset of `direction.assets[].asset_id` (else 422 `asset_unknown`); order is the PD's. It can be empty. | Intent decision. `UNKNOWN_ASSET` would catch an unknown ID too; the route checks first for a clearer code. The schema allows `minItems: 0`. |
| D5 | **The auto-link is read from the model copy.** The picker marks a shot's IDs in `(modelDirection ?? direction).shots[shot].asset_ids`. | That list is exactly `link_asset_ids`'s output: it's frozen before the first edit, and D1 means the script and `assets` it was linked from haven't changed. No new field, no TS port of the linker, and it works on old directions. |
| D6 | **Model copy is `modelDirection`.** On the first accepted edit, the current `direction` (the linked 03 output) is copied to `modelDirection`, never written again. Reset restores from it. | Mirrors #995 `modelScript`. "As generated" means after linking, which is what the PD approved before edits existed. |
| D7 | **Storyboard stale means `storyboard.directionDigest != direction.directionDigest`.** One helper per side: `rc3_direction.storyboard_is_current(direction, storyboard)` and `isRc3StoryboardCurrent(storyboard, direction)`. A storyboard needs both approved and current to count anywhere. | One rule, page and server. Plans and clips pin the storyboard digest, so they go stale with it. |
| D8 | **Every downstream creator checks D7.** `create_rc3_frame_job`, `create_rc3_video_request_job` (already does, keep) and `create_rc3_clip_job` refuse a stale storyboard with `direction_changed`. The storyboard creator needs no change: it pins the current digest and requires an approved direction. | These are the only entry points that read a storyboard built on a direction. |
| D9 | **In-flight jobs fail closed.** Storyboard, frame, video-request and clip handlers re-check the direction digest just before their final write, next to the existing `script_changed_since`. On a mismatch they fail with `direction_changed` and don't write output. | Same reasoning as #995 D7. Paid calls already made are lost; the PD started the edit. |
| D10 | **Editing is refused while a storyboard job on this direction is running.** 409 `direction_busy`. | A storyboard run takes one 05 call; failing it closed (D9) wastes it for nothing the PD wants. Frames and clips are per-shot and cheaper; D9 covers them. |
| D11 | **An edit never re-runs `link_asset_ids`.** Text edits leave `asset_ids` alone; only an explicit `asset_ids` save or a reset changes them. | The PD's override must survive later text edits. |

---

## 3. Data

`projects/{p}/rc3Runs/{r}/directions/{d}` gets new optional fields. Old directions don't have them
and load as today.

| Field | Type | Written |
|---|---|---|
| `direction` | as today | replaced by every accepted edit |
| `directionDigest` | string | recomputed by every accepted edit |
| `checkErrors` | `string[]` | `[]` (D1 guarantees it was already `[]`) |
| `modelDirection` | 03 direction, same shape | once, on the first accepted edit (D6) |
| `edited` | `true` | on the first accepted edit |
| `edits` | `Rc3DirectionEdit[]` | appended on every accepted edit (`ArrayUnion`) |

```ts
type Rc3ShotTextField =
  | 'purpose' | 'entry_state' | 'exit_state' | 'camera_movement'
  | 'focus' | 'composition' | 'audio_intent';

interface Rc3DirectionEdit {
  kind: 'edit' | 'reset_shot' | 'reset_all';
  shotId: string | null;                  // null for reset_all
  field: Rc3ShotTextField | 'acting' | 'asset_ids' | null;  // null for resets
  /** For `acting`: the `beat_id|actor_ref` key of the entry. */
  actingKey: string | null;
  before: string | string[] | null;       // text, or the asset_ids list
  after: string | string[] | null;
  reason: string | null;
  baseDigest: string;
  newDigest: string;
  by: { id: string; name: string };
  at: Timestamp;
}
```

One record per changed field (and per changed `acting` entry); a save that changes three fields
appends three records with the same `newDigest`. An unchanged field appends nothing; a save that
changes nothing gets 422 `nothing_to_change`.

**Size.** A direction doc holds `assets`, `direction` and `calls`, no story pack or script, so it
is smaller than a run doc. `modelDirection` roughly doubles the shots. Plan step 1 measures the
largest sandbox direction doc; same guard as #995 (S3 above ~400 KiB, cap `edits` at 500).

Storyboard, frame, plan and clip docs don't change.

---

## 4. Backend

**Route** (in `app/api/routes/rc3_direction_jobs.py`): `POST /api/v1/rc3-direction-jobs/edit`

```
request:  { project_id, run_id, direction_id, base_digest,
            shot_id?, fields?: { <text field>?, acting?, asset_ids? },
            reason?, reset?: "shot" | "all", editor: { id, name } }
200:      { direction_digest, edits_appended }
404:      direction_not_found | shot_not_found
409:      direction_changed | direction_not_editable | script_changed | direction_busy
422:      { code: "check_failed", errors: [...] } | empty_text | acting_locked
          | asset_unknown | unknown_field | nothing_to_change | no_model_direction
```

`unknown_field` covers a locked field (`shot_id`, `scene_id`, `primary_beat_ids`) or any key not
in D2. Pydantic forbids extra keys on `fields`.

**Pure core** (`app/core/rc3_direction.py`, no I/O):
- `Rc3DirectionEditError(code)`.
- `apply_shot_edit(direction, shot_id, fields, asset_ids_allowed) -> (new_direction, records)`:
  copies, enforces D2-D4, returns one record per changed field.
- `reset_shot(direction, model_direction, shot_id)` and `reset_all(direction, model_direction)`.
- `storyboard_is_current(direction, storyboard) -> bool` (D7). Fails open when either digest
  is missing, like `direction_is_current`.

**Service** (`Rc3RunService.apply_direction_edit(project_id, run_id, direction_id, base_digest,
new_direction, records, editor, reason)`): a Firestore transaction that re-reads the direction,
checks D1 and the lock, sets `modelDirection` only if missing, writes `direction` /
`directionDigest` / `checkErrors` / `edited`, appends `edits`. It never touches `approval`.

**Route flow:**
1. Read the run and the direction. Refuse D1 and the lock.
2. Refuse D10 if any storyboard under the direction is `running`.
3. Apply the change in core.
4. `validate("direction", wrap(new))`, then `run_check_direction(new, run.script, direction.assets)`.
   Refuse with `check_failed`.
5. `direction_digest(new)`; write through the service transaction.

No Taskiq job, credits or model call; no S3 read.

**Downstream guards (D8, D9):**
- `_refuse_stale_storyboard(direction, storyboard)` next to `_refuse_stale_direction`, raising
  `Rc3StoryboardRefused("direction_changed", ...)`; called in the frame, video-request (replacing
  its inline compare) and clip creators.
- `direction_changed_since(runs, project_id, run_id, direction_id, pinned_digest)` in
  `rc3_calls.py`: re-reads the direction and compares. Storyboard handler passes the digest it
  pinned at submit; frame, video-request and clip handlers pass `storyboard.directionDigest`.
- Routes map `direction_changed` to 409, like `script_changed`.

---

## 5. Frontend

- **Proxy:** `src/app/api/rc3-direction/orchestrator/edit/route.ts`, the same shape as the
  #995 script edit proxy (`requireRc3Session()`, forward body + editor, pass status and body
  through).
- **Types and helpers** (`types.ts`, `rc3Runs.ts`):
  - `Rc3Direction` gains `modelDirection?`, `edited?`, `edits?`; `toRc3Direction` defaults them.
  - `isRc3StoryboardCurrent(storyboard, direction)` (D7).
  - `autoLinkedAssetIds(direction, shotId)`: reads the model copy (D5).
- **Hook:** `useRc3DirectionEdit` beside `useRc3ScriptEdit`: save, reset, error codes, 409 reload.
- **Shot editor** (`DirectionShotEditor`, inside `DirectionSection`'s shot list):
  - Shown only when D1 holds on the page (ready, clean, current) and no storyboard is running.
  - Each shot gets an "Edit" toggle. Editing shows textareas for the seven text fields, one
    textarea per `acting` entry labelled with its actor and beat (refs read-only), and the asset
    picker. Locked fields (`shot_id`, `scene_id`, beats) stay as read-only text.
  - **Asset picker:** a checklist over `direction.assets` with each asset's thumbnail and kind,
    in the shot's current order with checked items first. An "auto" mark on the IDs
    `autoLinkedAssetIds` returns; "Use auto-link" restores that set (an ordinary logged edit).
  - Optional reason, Save / Cancel. A 422 shows its codes on the shot; a 409 reloads and notices.
  - A shot whose fields differ from `modelDirection` shows an "edited" badge, an "original"
    disclosure, and "Reset shot". "Reset whole direction" at the bottom, with a confirm step.
  - The edit log below the shot list, newest first.
- **Approval state:** when `direction.approval` exists but `isRc3DirectionApproved` is false,
  show "Approved an earlier version — approve again", as #995 does for the script.
- **Stale storyboard:**
  - `StoryboardSection` labels a storyboard whose `directionDigest` isn't the direction's
    "Stale, direction changed" and hides frame drawing, frame approval and the video section
    for it.
  - `useRc3Upstream` passes only storyboards that are approved and current, so the video step
    never picks a stale one.
- **Copy:** new `rc3_direction_edit_*` keys in `public/translations.csv` (ko + en), then
  `npm run i18n:generate`. Typed `t()` only.

---

## 6. Tests

**Backend (pytest):**
- Core:
  - each text field changes only that field on that shot;
  - an `acting` instruction change; an added, removed, reordered or re-pointed entry gets
    `acting_locked`;
  - `asset_ids` override in the PD's order; a duplicate or unknown ID gets `asset_unknown`;
    an empty list is accepted;
  - whitespace text gets `empty_text`; a locked field gets `unknown_field`;
  - an unchanged save gets `nothing_to_change`;
  - `reset_shot` / `reset_all` restore `modelDirection`;
  - `storyboard_is_current`: match, mismatch, missing digest.
- Route:
  - an accepted edit writes `direction`, the new digest, `checkErrors: []`, `edited` and the
    records; `approval` untouched; `modelDirection` set once;
  - a later text edit keeps an overridden `asset_ids` (D11);
  - 409 on a stale `base_digest`, a `review`/`failed` direction, a direction with
    `checkErrors`, a stale direction (`script_changed`), and a running storyboard;
  - reset before any edit gets `no_model_direction`.
- Guards: frame, video-request and clip creators refuse a stale storyboard with
  `direction_changed`; the four handlers fail `direction_changed` when the digest moves
  mid-job (fake Firestore).
- Regression: existing RC3 tests pass unchanged on unedited directions.

**Frontend (Vitest):**
- `isRc3StoryboardCurrent`; `autoLinkedAssetIds` reads `modelDirection` when present, else
  `direction`; `toRc3Direction` defaults.
- Editor: save sends `baseDigest` and only changed fields; 422 codes on the shot; 409 reloads;
  locked fields not editable; picker marks auto IDs and "Use auto-link" restores them; edited
  badge, original disclosure and reset; hidden on a non-ready, failing, stale or busy direction.
- Approve area: "approve again" on an earlier approval.
- `StoryboardSection`: a stale storyboard is labelled and its actions are hidden.
  `useRc3Upstream`: a stale storyboard is absent.
- Proxy: kill-switch off 404, no session 401, body and editor forwarded.

**Gates:** `npx tsc --noEmit`, `npm run lint` (exit code), `npm run test`,
`npm run i18n:generate -- --check`, backend `pytest`.

**Sandbox check:** the intent's Measurement steps 1-7 on one approved direction that has a
storyboard with at least one frame.

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| An edit lands under a running frame or clip job | D9 fails it closed. One image or one clip call lost, accepted. Storyboard runs are blocked up front (D10). |
| A PD edits a direction whose storyboard is half-approved, losing the frame approvals | The approve area and the stale label say why. Frames must be redrawn from a new 05 run; that's the intended cost of changing direction. Child 3 lets them edit frames instead. |
| A picked-off character asset leaves a beat's speaker with no reference image | Allowed: it's the PD's override, and the package check accepts it. The picker's "auto" marks show what was dropped. |
| Direction doc size | Measured in plan step 1 (§3). |

---

## 8. Out of scope

As in the intent: adding, removing, splitting, merging or reordering shots; adding or removing
`acting` entries or changing their refs; editing or relinking the `assets` snapshot; rebasing a
stale direction; children 3-4; prod.
