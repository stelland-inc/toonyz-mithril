# Spec: Run RC3 direction on the approved script, link shots to the project's sheets, and approve it

- **Issue:** #981 (child 2 of epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-29

Branch `rc3-test` only. Additive: no existing stage, prompt or document changes behavior.

---

## 1. Summary

From an RC3 run whose script the PD approved (#980), an admin runs RC3 prompt 03 (direction).
The server builds an RC3 asset list from the project's character and background sheets, fills
each shot's `asset_ids` from it, checks the result with the package's schema and
`check_direction`, and shows the shots. The PD approves the direction.

What the code showed:

1. **Child 1 left everything 03 needs on the run doc.** `projects/{id}/rc3Runs/{runId}` holds
   `brief`, `storyPack`, `script`, `views.story`, `views.scriptDigest`, `model` and `approval`
   (`Rc3RunService`, `app/services/firestore.py`; `Rc3Run`, `rc3Runs.ts`). An approval counts
   only while `approval.scriptDigest == views.scriptDigest` (`isRc3ScriptApproved`,
   `rc3Runs.ts:69`). The page writes the approval; the backend refuses to
   (`Rc3RunService.update_run`).
2. **03's inputs carry no asset list.** RC3's stage table gives 03 the script, the story view,
   the brief, the story pack and allowed preset candidates (`rc3/IMPLEMENTATION.md:9`). Step 4
   links `asset_ids` after assets are fixed (`IMPLEMENTATION.md:34`). `check_direction(d, s,
   asset_ids)` fails any shot asset outside the list (`UNKNOWN_ASSET`, `contracts.py:62`) and
   needs every beat claimed once, in order (`BEAT_COVERAGE_OR_ORDER`).
3. **What links a shot to an entity.** A scene has `location_ref`; a beat has `actor_refs`
   (`adaptation.schema.json`); a shot has `scene_id`, `primary_beat_ids` and `acting[].actor_ref`
   (`direction.schema.json`). The story pack's entities and locations carry no kind
   (`story.schema.json`); the glossary does (`CHARACTER` / `ITEM` / `LOCATION`).
4. **Character sheets are keyed by glossary ID.** Props live in
   `projects/{id}/propDesigner/settings/props/{propId}`; `name` is the ID the storyboard used,
   e.g. `C_ELISA`, and a variant (young, future) is its own prop with its own ID and
   `isVariant: true` (`PropListView.test.ts:27`, `types.ts:1255`). Characters are
   `category == "character"`; the sheet is `designSheetImageRef`.
5. **Backgrounds are keyed by a Firestore doc ID, linked to a place only sometimes.**
   `projects/{id}/bgSheet/settings/backgrounds/{bgId}` has `name`, `description`, `angles[]`,
   `partIndex`, and an optional `matchedLocationId` (glossary `L_` ID, `types.ts:1177`), set by
   `resolveMatchedLocationId` on save (`BgSheetGenerator/index.tsx:1008`). Older backgrounds may
   have none. The backend already reads this collection (`BackgroundAngleService`,
   `firestore.py:3079`).
6. **`copyProject` copies both sheet collections** (`projects.ts:580-593`), so the B project has
   A's sheets if A reached PropDesigner and BgSheet before the copy.
7. **RC3's asset shape:** `{asset_id, entity_ref, state_ref, kind, description, design_origin,
   source_refs}`, `kind` in `character` / `prop` / `background` (`assets.schema.json`).

---

## 2. Decisions

Confirmed by Rafi 2026-10-29.

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | Model | The provider and model recorded on the run (`run.model`), i.e. what 01 and 02 used. Same structured-output path as child 1 D1 (Gemini `response_json_schema` with `allOf` / `$schema` removed; Anthropic tool schema unchanged; full-schema validation after). OpenAI cannot occur (child 1 refuses it). | One model for the whole B chain. A's defaults put Storyboard and Direction Analysis on `gemini-2.5-pro` too (`config.py`), so the comparison stays prompt vs prompt. Answers the intent's model question. |
| D2 | Job | New job type `RC3_DIRECTION`, one 03 call per job, submitted with `project_id` + `run_id`. The backend refuses unless the run's script is approved (the `isRc3ScriptApproved` rule, §1 fact 1, re-checked server side). | 03 runs after a human step; it can't be a third call in child 1's job. |
| D3 | Where results live | Subcollection `projects/{id}/rc3Runs/{runId}/directions/{directionId}`, one doc per 03 run, with its own approval. | Rerunning 03 on the same approved script keeps earlier directions; approval stays per direction. |
| D4 | Asset list | Built by the server at submit time from the sheets, stored on the direction doc as a snapshot (§5.2). One asset per character prop (`entity_ref` = prop `name`) and one per glossary place that has a background (`entity_ref` = `matchedLocationId`). | Sheets can change later; the snapshot is what was checked. |
| D5 | Linking `asset_ids` | After 03 replies and passes the schema, the server replaces every shot's `asset_ids`: the character assets for the shot's beat `actor_refs` and `acting[].actor_ref`, plus the background for its scene's `location_ref`, in that order, de-duplicated. The model's own `asset_ids` are kept only in the raw reply. Then `check_direction` runs. | Intent answer: server links. 03 never saw IDs, so whatever it wrote is invented. |
| D6 | Page | A Direction section on the existing RC3 Script page, shown under a run once its script is approved. No new stage. | Same run, same admin gate; no stepper or stage ID change. |

---

## 3. Requirements

- R1. On the RC3 Script page, a run with an approved script shows a Direction section with a
  Run button. Runs without an approval show no button; the backend also refuses (403-style job
  error) if the approval doesn't match the script.
- R2. 03 runs on the run's recorded provider and model, recorded again on the direction.
- R3. The prompt is 00_common once + `03_direction.txt` once; the schema is sent once as the
  structured-output schema. No other instruction text is added.
- R4. The user payload holds exactly: `script` (the approved one), `story_view` (`views.story`),
  `brief`, `StoryPack`, `preset_candidates: []`.
- R5. The reply is validated against the full `direction` schema. A reply that fails is stored
  with its errors and the direction is `failed`, never shown as shots. `blocked` / `review`
  replies are shown with their issues and `repair_owner`.
- R6. On `ready`, the server fills `asset_ids` (D5) and runs `check_direction(direction, script,
  asset IDs)`. Errors are shown.
- R7. The page lists script entities with no sheet: every `actor_refs` ID with no character
  asset, every `location_ref` with no background asset. Listed, never blocking.
- R8. The page shows each shot: shot ID, scene, beats covered (with their text), purpose,
  entry → exit state, camera movement, focus, composition, acting, audio intent, linked assets
  (name + sheet thumbnail).
- R9. The PD can approve a `ready` direction. The approval records the direction digest, the
  approver and the time, written by the page with the session user. A new direction starts
  unapproved.
- R10. 03's full request (system text, user payload, schema sent) and full reply are saved to S3
  and listed on the page.
- R11. Nothing in Direction Analysis, PropDesigner, BgSheet, child 1's script job or
  `copyProject` changes. Sheets are read only.

---

## 4. Data

`projects/{projectId}/rc3Runs/{runId}/directions/{directionId}` (`directionId` = job ID):

| Field | Content |
|---|---|
| `status` | `running` / `blocked` / `review` / `failed` / `ready` |
| `scriptDigest` | the approved script's digest at submit |
| `model` | `{ provider, model }` |
| `assets` | asset list snapshot (§5.2), `assets.schema.json` `payload.assets` shape |
| `assetSources` | `{ [asset_id]: { sheetType: 'prop' \| 'background', docId, name, imageRef } }` |
| `missing` | `{ characters: [id], locations: [id] }` (R7) |
| `direction` | 03 payload with server-filled `asset_ids`, or null |
| `issues` | 03 issues |
| `checkErrors` | `check_direction` result |
| `directionDigest` | `contracts.digest(direction)` |
| `approval` | `{ directionDigest, approvedBy, approvedAt } \| null` |
| `calls` | `[{ stage: '03', s3Key, promptVersion, usage, latencyMs, status }]` |
| `error`, `jobId`, `createdBy`, `createdAt` | |

Raw request and reply go to S3 at `rc3/{projectId}/{runId}/direction/{directionId}/...`.
Nothing else reads this subcollection; `copyProject` doesn't copy it.

---

## 5. Design

### 5.1 Inputs per call

| Call | User payload (JSON) |
|---|---|
| 03 | `brief` (the run's); `script`; `story_view` = `views.story`; `StoryPack`; `preset_candidates` = `[]` (`preset_mode` off) |

System instruction = `00_common.txt` + `03_direction.txt`, joined by a blank line (as child 1).

### 5.2 Asset list from sheets

Pure function in `app/core/rc3_direction.py`, input: props, backgrounds, glossary, story pack,
script.

- **Characters:** each prop with `category == "character"` and a `designSheetImageRef` →
  `{asset_id: "CHAR:" + name, entity_ref: name, state_ref: name, kind: "character",
  description, design_origin: "test_design", source_refs: []}`. A variant prop is its own asset
  (its `name` is the variant's glossary ID, so `state_ref` = that ID). Objects are skipped
  (intent: characters and backgrounds only).
- **Backgrounds:** backgrounds with a `matchedLocationId` and at least one angle image, grouped by
  it. One asset per place: `asset_id: "BG:" + matchedLocationId`, `entity_ref` =
  `state_ref` = the place ID, `kind: "background"`. Several backgrounds for one place: the one
  with the lowest `partIndex`, then `name`; the others are listed on the page as unused.
  Backgrounds without `matchedLocationId` are listed as unlinked, not guessed from `name`.
- `assetSources` keeps the doc ID and image for the page and for child 3.

`design_origin` is `test_design` provisionally; the PD's answer (intent open question) only
matters when 05 reads assets in child 3.

### 5.3 Prompt template

`rc3_direction`, `version="v1"`, added to `app/prompts/rc3_templates.py` the same way as 01/02
(`_hash_extra` = `COMMON_TEXT`, `DIRECTION_TEXT`), registered in `ALL_PROMPT_TEMPLATES`,
locked with `python -m scripts.prompts lock`.

### 5.4 Backend job

- `JobType.RC3_DIRECTION`, route `/api/v1/rc3-direction-jobs/{submit,status,cancel}`, Taskiq
  task, handler `app/workers/handlers/rc3_direction_generation.py`, per the CLAUDE.md job-type
  list.
- Submit: read the run; refuse if `approval.scriptDigest != views.scriptDigest`; read props and
  backgrounds; build the asset list; create the direction doc `running`.
- Handler: 03 call with the run's model → upload request/reply → validate → on `ready`: fill
  `asset_ids` (D5), `check_direction`, digest → write the direction doc. Schema failure or a
  truncated reply → `failed` with the raw reply kept. No credit calls.
- Pure logic (asset list, linking, missing list) in `app/core/rc3_direction.py`; the package's
  `contracts.py` used as is.
- A direction-doc writer on `Rc3RunService` that, like `update_run`, refuses to write
  `approval`.

### 5.5 Frontend

- `Rc3Direction` type and `subscribeToRc3Directions(projectId, runId)` /
  `markRc3DirectionApproved` in `rc3Runs.ts` (same `merge: true`, one-key pattern as
  `markRc3ScriptApproved`).
- Proxies `/api/rc3-direction/orchestrator/{submit,status,cancel}` copying child 1's
  (admin gate, `X-Internal-Secret`).
- `useRc3DirectionOrchestrator` with the four standard refs/state.
- Direction section under an approved run (D6): Run button, direction list, per direction:
  status, model, issues, `checkErrors`, missing / unused / unlinked sheets, shot table (R8),
  Approve, raw call links.
- Copy through `translations.csv` and typed `t()`, Korean first.

---

## 6. Security

- Same as child 1: admin-only proxies, `X-Internal-Secret`, approval written with the session
  user only, never by the backend or the model.
- The backend re-checks the script approval before running 03, so a direct API call can't run
  direction on an unapproved script.
- Sheet descriptions go to S3 and the page, not into the 03 prompt.

---

## 7. Risks and proof

| Risk | Proof |
|---|---|
| Gemini / Anthropic reject the direction schema | Same path as child 1; first sandbox run shows it. Rejection → `failed` with the provider error and raw request kept. |
| 03 doesn't claim every beat once in order | `check_direction` reports `BEAT_COVERAGE_OR_ORDER`; shown, not fixed by code. |
| 01 invents character/place IDs not in the glossary, so nothing links | `missing` lists them; the admin makes or renames sheets on the B project before child 3. |
| A prop was renamed so `name` is no longer an ID | It simply doesn't match; that entity shows as missing. |
| Backgrounds lack `matchedLocationId` | Listed as unlinked. Fix is re-saving in BgSheet, which resolves it. |
| A's sheets were made from A's storyboard, so RC3 shots may want places A never drew | Expected for this test; shows up in `missing`. |

Unit tests on the pure core: asset list from fixture props/backgrounds (variant, object skipped,
duplicate place, unlinked background), linking (primary shot, auxiliary shot with only `acting`,
scene background), missing list, and `check_direction` passing on the package's
`direction_fixture.json` / `script_fixture.json` after linking. Handler test with a fake
provider: ready, review, blocked, schema failure, unapproved script refused.

Done (intent measurement): one sandbox run on child 1's approved script ends `ready`, passes the
full schema and `check_direction` with server-linked `asset_ids`, the page shows the shots and
any missing sheets, and an approval is recorded.

---

## 8. Open questions

- ~~D1–D6~~ Confirmed 2026-10-29.
- `design_origin` for existing sheets (PD). Provisional `test_design`; needed by child 3.
