# Spec: Let the PD edit an RC3 script beat's text and speaker in the page

- **Issue:** #995 (child 1 of epic #994)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-11-02

Sandbox only, behind the RC3 kill-switch (`isRc3Enabled`). Additive: runs that are never edited
behave exactly as today.

---

## 1. Summary

On the script step, the PD edits a beat's `text`, or a dialogue beat's speaker. The page sends
the change to a new synchronous backend route. The route:

1. applies the change to a copy of `run.script`;
2. runs the full schema check and `run_check_script`;
3. refuses the change if either check fails;
4. otherwise writes the new script, views, digest and an edit record.

The old approval stops counting on its own, because it is pinned to the old digest.
Directions made from the old digest are marked stale, and every downstream submit route
refuses them.

What the code showed:

1. **Approval already goes invalid when the digest changes.**
   - `isRc3ScriptApproved` is true only while `approval.scriptDigest == views.scriptDigest`
     (`rc3Runs.ts:71`).
   - The backend never writes `approval` (`Rc3RunService.update_run`, `firestore.py:5044`).
   - So an edit doesn't have to clear approval. Recomputing `views.scriptDigest` is enough.
2. **The checks and the digest are Python only.**
   - `run_check_script(script, paragraphs, story_pack)` and `render_views` live in
     `app/core/rc3_script.py:104,127`, on top of the package's `contracts.py`.
   - `paragraphs` come from `split_paragraphs(text)`, and the text is in S3 at
     `run.source.s3Key` (`rc3_script_generation.py:65,95,103`).
   - So the check has to run in the backend. The page can't run it.
3. **Downstream reads the live script.**
   - The direction (`rc3_direction_generation.py:115`), storyboard (`rc3_storyboard.py:48`)
     and video (`rc3_video.py:128`, `rc3_video_request_generation.py:99`) code all read
     `run["script"]`.
   - A direction pins the `scriptDigest` it was made from (`firestore.py:2097`), but no later
     step compares it.
   - The storyboard, frame, video-request and clip creators check only direction, storyboard
     and plan digests (`firestore.py:2146-2420`).
4. **The direction section hides when the script isn't approved.** It renders only if
   `nested && approved` (`RunDetail.tsx:170`). After an edit and before re-approval, it
   disappears. After re-approval, old directions show again and have to read as stale.
5. **Run status.** `Rc3RunStatus` is `running | blocked | failed | ready` (`types.ts:2906`).
   Approve needs `ready` and `views` (`RunDetail.tsx:74`).

---

## 2. Decisions

Intent decisions (#994, #995) apply. These are new at design.

| # | Decision | Why |
|---|---|---|
| D1 | **Reject a failing edit; don't save it.** A change whose schema check or `run_check_script` fails returns 422 with the codes. Nothing is written, and the page shows the codes on the beat. | `run.script` is never left invalid, and "a failure blocks approval" holds by construction. Downstream never has to handle a half-valid script. |
| D2 | **One beat per save.** A save sends one beat ID and one or both of `text` and `speaker`, plus an optional reason. Reset sends `reset: "beat"` with a beat ID, or `reset: "all"`. | Each save is a small check (no model call). One record per save keeps the log readable. |
| D3 | **Optimistic lock on the digest.** The request carries `baseDigest`. If it isn't the run's current `views.scriptDigest`, the route returns 409 `script_changed` and the page reloads. | Two tabs or two PDs can't overwrite each other without noticing. |
| D4 | **Approval isn't written.** The route leaves `approval` as it is. It stops matching the new digest, so `isRc3ScriptApproved` turns false. | Keeps the "backend never writes approval" rule (`firestore.py:5044`). |
| D5 | **Stale means `direction.scriptDigest != run.views.scriptDigest`.** One helper per side: `rc3_script.direction_is_current(run, direction)` and `isRc3DirectionCurrent(direction, run)`. A direction needs both approved and current to count anywhere. | One rule, used on both the page and the server. |
| D6 | **Every downstream creator checks D5.** `create_rc3_storyboard_job`, `create_rc3_frame_job`, `create_rc3_video_request_job` and `create_rc3_clip_job` refuse a stale direction with `script_changed`. | These are the only entry points that read `run.script` downstream. |
| D7 | **In-flight jobs fail closed.** Storyboard, frame, video-request and clip handlers re-check D5 just before their final write. On a mismatch they fail with `script_changed`. Their outputs aren't written. | An edit can't land under a running job's result. Paid calls already made are lost, which is accepted; the PD started the edit. |
| D8 | **Edits are allowed only on `ready` runs.** `running`, `blocked` and `failed` runs refuse with 409 `run_not_editable`. | Matches the approve rule. A blocked or failed run has no valid script to edit. |
| D9 | **A speaker must be one of the story-pack entities.** It applies to `kind == "dialogue"` beats only, sets `actor_refs = [entityId]`, and `delivery` is unchanged. Any other kind refuses with 422 `speaker_not_editable`. | `check_script` needs exactly one actor on a dialogue beat (`DIALOGUE_SPEAKER_COUNT`). Action and reaction beats have no speaker in the views. |
| D10 | **Same access rule as approve.** The proxy uses `requireRc3Session()` (any signed-in role while the kill-switch is on). The backend gets the user ID and name for the edit record. | Matches the #991 D8 gate. Approve is open to the same users. |

---

## 3. Data

`projects/{projectId}/rc3Runs/{runId}` gets new optional fields. Old runs don't have them and
load as today.

| Field | Type | Written |
|---|---|---|
| `script` | as today | replaced by every accepted edit |
| `views` | `{ story, screenplay, scriptDigest }` | recomputed by every accepted edit |
| `checkErrors` | `string[]` | set to `[]` by an accepted edit (D1) |
| `modelScript` | 02 script, the same shape as `script` | once, on the first accepted edit; never again |
| `edited` | `true` | on the first accepted edit |
| `edits` | `Rc3ScriptEdit[]` | appended on every accepted edit (`ArrayUnion`) |

```ts
interface Rc3ScriptEdit {
  kind: 'edit' | 'reset_beat' | 'reset_all';
  beatId: string | null;             // null for reset_all
  field: 'text' | 'speaker' | null;  // null for resets
  before: string | null;             // text, or the speaker entity ID
  after: string | null;
  reason: string | null;
  baseDigest: string;
  newDigest: string;
  by: { id: string; name: string };
  at: Timestamp;
}
```

A save that changes both `text` and `speaker` appends two records with the same `newDigest`.

**Size.** The run doc already holds `storyPack` and `script` (1 MiB limit, `Rc3RunService`
docstring). `modelScript` roughly doubles the script part. An edit record is about 300 B plus
the text. Section 7 covers the risk and the guard.

Direction docs don't change. They keep `scriptDigest` from submit.

---

## 4. Backend

**Route** (in `app/api/routes/rc3_script_jobs.py`, which already holds this run family):
`POST /api/v1/rc3-script-jobs/edit`

```
request:  { project_id, run_id, base_digest,
            beat_id?, text?, speaker?, reason?,
            reset?: "beat" | "all" }
200:      { script_digest, views, edits_appended }
404:      run_not_found | beat_not_found
409:      script_changed | run_not_editable
422:      { code: "check_failed", errors: [...] } | speaker_not_editable | speaker_unknown
          | nothing_to_change | no_model_script (reset before any edit)
```

**Pure core** (`app/core/rc3_script.py`, no I/O):
- `apply_beat_edit(script, beat_id, text, speaker) -> (new_script, records)`: copies the
  script, changes only the named fields, and enforces D9.
- `reset_beat(script, model_script, beat_id)` and `reset_all(model_script)`.
- `direction_is_current(run, direction) -> bool` (D5).

**Service** (`Rc3RunService`): `apply_script_edit(project_id, run_id, base_digest, fields,
records)`. It runs in a Firestore transaction: it re-reads the run, checks D3 and D8, sets
`modelScript` only if it's missing, writes `script` / `views` / `checkErrors` / `edited`, and
appends `edits`. It never touches `approval`.

**Route flow:**
1. Read the run and refuse D8.
2. Download the source text from `source.s3Key` and run `split_paragraphs`.
3. Apply the change in core.
4. Run `validate("adaptation", wrap(new_script))` and `run_check_script`, then refuse D1.
5. Run `render_views`.
6. Write through the service transaction (D3).

There's no Taskiq job, credit charge or model call. The route takes about one S3 read plus one
transaction.

**Downstream guards (D6 and D7):**
- The four `create_rc3_*_job` creators named in D6 load the run and the direction and call
  `direction_is_current`. A stale direction raises `Rc3StoryboardRefused("script_changed", ...)`.
- The four matching handlers re-check it before their final write.

---

## 5. Frontend

- **Proxy:** `src/app/api/rc3-script/orchestrator/edit/route.ts`. It calls
  `requireRc3Session()`, forwards the body plus `{ user_id, user_name }` with
  `X-Internal-Secret`, and passes the status and body through.
- **Types and helpers** (`types.ts`, `rc3Runs.ts`):
  - `Rc3Run` gains `modelScript?`, `edited?` and `edits?`; `toRc3Run` defaults them.
  - `isRc3DirectionCurrent(direction, run)` (D5).
  - `useRc3Upstream.pickApproved` and `DirectionSection` require approved and current for a
    direction.
- **Script editor** (`RunDetail`, inside the existing view section):
  - A third tab, "Edit beats", next to "Story" and "Screenplay". It shows only when
    `run.status === 'ready'`.
  - The beats are listed by scene. Each beat has a textarea for `text`; dialogue beats also
    get a speaker `<select>` over `storyPack.entities`, showing `display_name`.
  - Each beat has an optional reason field and Save / Cancel.
  - A beat whose current value differs from `modelScript` shows an "edited" badge, an
    "original" disclosure with the model's text and speaker, and "Reset to original".
  - "Reset whole script" sits at the bottom with a confirm step.
  - A 422 shows the check codes under the beat. A 409 `script_changed` reloads the run and
    shows a notice.
  - Below the editor: the edit log (newest first: who, when, beat, field, before → after,
    reason).
- **Approval state:** when `run.approval` exists but `isRc3ScriptApproved(run)` is false, the
  approve area shows "Approved an earlier version — approve again" (it names the approver and
  the time) and the approve button.
- **Stale direction:**
  - `DirectionSection` labels a non-current direction "Stale, script changed" and hides its
    approve button and the storyboard section that would use it.
  - The stepper pickers (storyboard and video steps) don't list it at all: `useRc3Upstream`
    only passes directions that are approved and current. (Amended in step 12 of the plan: the
    pickers filter rather than label, because `pickApproved` filters by predicate.)
  - A rerun from the current approved script stays available.
- **Copy:** new `rc3_script_edit_*` keys in `public/translations.csv` (ko + en), then
  `npm run i18n:generate`. Use typed `t()` only; no raw Hangul (`mithril/no-raw-hangul`).

---

## 6. Tests

**Backend (pytest):**
- Core:
  - a text edit changes only that beat;
  - the speaker on dialogue sets one actor;
  - the speaker on action is refused;
  - an unknown entity is refused;
  - `reset_beat` and `reset_all` restore the `modelScript` values;
  - `direction_is_current` handles a match, a mismatch, and a missing digest.
- Route:
  - an accepted edit writes the script, views, new digest, `checkErrors: []`, `edited`, and an
    appended record;
  - `modelScript` is set once and is unchanged after a second edit;
  - `approval` is untouched;
  - an edit that breaks the check gets 422 and nothing is written: empty `text` fails the
    schema (`minLength: 1`), whitespace-only `text` gets `empty_text`, and a forced
    `DIALOGUE_SPEAKER_COUNT` fails the check;
  - a stale `base_digest` gets 409;
  - a `blocked` run gets 409;
  - reset before any edit gets 422 `no_model_script`.
- Guards:
  - each of the four creators refuses a stale direction with `script_changed`;
  - each handler fails `script_changed` when the digest moves mid-job (fake Firestore).
- Regression: a run that is never edited passes the existing RC3 tests unchanged.

**Frontend (Vitest):**
- `isRc3DirectionCurrent`, plus `toRc3Run` defaults for an old run.
- Editor:
  - a save calls the proxy with `baseDigest`;
  - 422 codes render under the beat;
  - 409 reloads;
  - the "edited" badge and the original disclosure appear when the value differs from
    `modelScript`;
  - reset sends `reset`;
  - the editor is hidden on a non-ready run.
- Approve area: an earlier approval shows "approve again".
- `DirectionSection`: a stale direction is labelled and can't be approved or used. Pickers
  (`useRc3Upstream`): a stale direction is absent.
- Proxy: kill-switch off gives 404, no session gives 401, and the body and user are forwarded.

**Gates:** `npx tsc --noEmit`, `npm run lint` (check the exit code), `npm run test`,
`npm run i18n:generate -- --check`, and backend `pytest`.

**Sandbox check** (the intent's Measurement steps 1-7) on one existing approved run with a
direction.

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| The run doc nears 1 MiB once `modelScript` and `edits` are added | Measure the largest sandbox run doc first (plan step 1). If it's over about 400 KiB, store `modelScript` in S3 next to the call logs and keep only its key. Cap `edits` at 500 records; older ones go to S3. |
| An edit lands while a downstream job runs | D7 fails the job closed. That costs the in-flight call, which is accepted. |
| A PD edits but forgets to re-approve | The approve area shows "approve again", and the direction section stays hidden until they do (`RunDetail.tsx:170`). |
| Whitespace-only `text` passes the schema (`minLength: 1` only checks length) | Core refuses whitespace-only `text` with 422 `empty_text`. That's a page rule, not a package rule. |
| The 1-7 sandbox check needs a paid 03 rerun | Accepted (intent decision). One rerun. |

---

## 8. Out of scope

As in the intent: adding, removing or reordering beats or scenes; scene fields; the story pack;
`adaptation_changes`; children 2-4; carrying edits into a new run; prod.
