# Spec: Draw RC3 character and item sheets through the Prop Designer job

- **Issue:** #1001 (part of epic #979; follows #1000 and #999; follow-up #1002)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-04

Sandbox only, behind the RC3 kill-switch (`RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`). This is a
frontend-only change. A's Prop Designer, the prop design job, the worker and every prompt template
stay as they are.

---

## 1. Summary

In `rc3-sheets`, Draw / Redraw on a character or item row stops calling the legacy synchronous
route. Instead it submits a `prop_design_sheet` job through `/api/prop-design/orchestrator/submit`,
the same route Prop Designer uses. The RC3 sheets hook subscribes to the project's prop design
jobs with the standard orchestrator guards and writes each finished sheet onto the RC3 prop doc
itself. The worker then adds the layout page for characters, the project's style anchors when
there are any, and its own reference labels. The genre in the prompt comes from the work genre
instead of the hardcoded `Modern`. Backgrounds are unchanged.

What the code showed:

1. **The legacy route** (`api/generate_prop_sheet/generate-image/route.ts`) calls
   `gemini-3-pro-image-preview` directly. It appends `", No vfx or visual effects, no dust
   particles"`. With references, it puts a `STRICT VISUAL CONTINUITY … absolute source for the
   visual appearance … and art style` block plus the images before `Final Request: <prompt>`.
   There is no layout page and there are no style anchors.
2. **The submit route** (`api/prop-design/orchestrator/submit/route.ts`):
   - Loads `getStyleProfile(projectId)` and sends `anchors` as `style_anchor_urls` and
     `styleRules` as `style_rules`, with `max_style_retries: 2`.
   - Uploads base64 `referenceImages` to a new S3 key on every submit
     (`props/{projectId}/{propId}/ref_{i}_{ts}`). It passes `referenceUrls` through as they are.
     `identityAnchorImages` that are `http` URLs also pass through.
   - **Prefixes the prompt with `Genre: <genre>. Style: <styleKeyword>.\n\n`** when either is
     given. Prop Designer always gives both (`PropListView.tsx:1028-1031`). So a Prop Designer
     character prompt *does* carry the style as text. #1002's Q4 decision was made on the wrong
     premise that it doesn't (see §7).
   - `aspectRatio` defaults to `1:1`; Prop Designer sends `16:9`.
3. **The worker** (`prop_design_sheet_generation.py` → `providers/image/gemini.py`):
   - Gemini is forced (`provider_id = "gemini"`, line ~319, "temporarily until we switch over
     from WaveSpeed"). The WaveSpeed path sends none of the images below.
   - Part order: the text prompt first, then the `LAYOUT TEMPLATE` page (characters only,
     `make_blank_page`), then `STYLE ANCHORS`, then `IDENTITY ANCHOR`, then the references. So
     "the first image is the page" is true for characters.
   - **Reference labels depend on the subject.** Character references get `POSE REFERENCE IMAGES
     — … Do not copy their face, hairstyle, hair color, eye color, or clothing`. Item references
     get `PROP REFERENCE IMAGES — … Reproduce the subject faithfully`. Identity anchors get
     `IDENTITY ANCHOR — canonical appearance … PRIMARY reference for facial features, hair style,
     and hair color`.
   - The style score runs only with anchors (`_stage_score`: no anchors → `pass`,
     `reason="no_anchors"`). With anchors, a failed score queues up to 2 retries and then fails
     the job with `STYLE_DRIFT`.
   - The head-crop pass is gated by `head_crop_pass_enabled` (default OFF).
   - The worker adds no "No vfx" suffix.
4. **Completion lands in the wrong place for RC3.** The worker writes `image_url` on the job doc,
   and `update_prop_design_sheet` edits the legacy array `projects/{id}/mithril/propDesignerResult.props[]`.
   The live doc `projects/{id}/propDesigner/settings/props/{propId}`, which RC3 reads, is written
   only by Prop Designer's frontend (`PropListView` → `updatePropDesignSheetImage`) when it sees
   the job finish.
5. **Prop Designer's job hook has no guards.** `usePropImageOrchestrator` replays the latest job
   of every prop on every mount (comment at `PropListView.tsx:494-510`). That replay caused the
   "ghost prop" bug.
6. **The job query is per project.** `subscribeToProjectPropDesignJobs(projectId)` returns every
   `prop_design_sheet` job for the project. A style retry is a new job for the same `prop_id`.
7. **RC3 today** (`Rc3Script/hooks/useRc3Sheets.ts`):
   - `drawCharacter` sends `promptToSend(row)` and the references as data URLs fetched through
     `/api/image-proxy`. On success it calls `updatePropDesignSheetImage(…, prompt)`, writes
     `sheetDrawnAt = Date.now()` and patches the row.
   - Direction pins `sheetDrawnAt` (#1000 D7–D9), so any write to it makes a direction stale.
   - `DEFAULT_GENRE = 'Modern'`, and `defaultPrompt` appends `" Style: " + style` for characters
     *and* items. Items already have a `Style:` slot in their template.
8. **The work genre** is `projects/{id}/settings/pipeline.genreHint`, a `WORK_GENRES` id
   (`config/workGenres.ts`). It is picked at creation or in `id-converter`, and `MithrilContext`
   exposes it as `pipelineSettings`. Each id has an English label in `translations.csv` (for
   example `genre_romance_fantasy` → "Romance Fantasy").

---

## 2. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Accepted by Rafi 2026-11-04 as recommended; D2 and D9 explicitly confirmed.* | | |
| D1 | Route | Character and item draws call `/api/prop-design/orchestrator/submit` with `category` `character` / `object` (item → `object`), `aspectRatio: '16:9'` and `apiKey: customApiKey`. No `genre` or `styleKeyword` field is sent, so the route adds no prefix. `/api/generate_prop_sheet/generate-image` is no longer called from RC3. | Intent outcomes 1–3. Fact 2: RC3's prompt already holds genre and style, and a second prefix would say them twice. The prompt box keeps showing exactly the text the model gets after the worker labels. |
| D2 | PD references on a **character** | Sent as `identityAnchorImages` (the stored S3 URLs, passed through as they are), so they get the `IDENTITY ANCHOR` label. The template is built with `identityAnchor: true` when the row has references, which adds its own "PRIMARY reference for facial features…" sentence. | Fact 3: as plain references they'd be labelled "pose guide, do not copy face/hair/clothing". That defeats #1000, where the PD uploads a picture to say what the character looks like. Identity anchor is Prop Designer's existing "this is who it is" path. Gap: its wording covers face and hair, not outfit, and the outfit stays text-led. |
| D3 | PD references on an **item** | Sent as `referenceUrls` (the stored URLs), so they get the `PROP REFERENCE … reproduce the subject faithfully` label. | Fact 3: that label already means "draw this object". Passing URLs avoids re-uploading a copy to S3 on every draw (fact 2) and drops the browser-side `/api/image-proxy` fetch. |
| D4 | Completion | The RC3 sheets hook subscribes to `subscribeToProjectPropDesignJobs(projectId)` while the step is mounted. It keeps only jobs whose `prop_id` is an RC3 row `docId`, and for each prop only the newest by `created_at`. Standard guards: `initialSnapshotRef`, `processedJobIdsRef`, all reset on `projectId` change. A completed job is applied only if the prop doc still exists **and** the job is newer than the prop's `sheetDrawnAt`. Applying writes `updatePropDesignSheetImage(…, image_url, submitted prompt)` and `sheetDrawnAt = Date.parse(completed_at)`, then patches the row. | Facts 4–7. Stamping from `completed_at` makes a replay idempotent: the same job writes the same value, and it's skipped once applied. So a reload or a remount never makes a direction stale on its own (that was the D7 risk). "Doc still exists" avoids the ghost-prop write (fact 5). |
| D5 | Row state from the job | Row status comes from the newest job for that prop. `pending` … `uploading` shows "drawing" and disables Draw. `failed` shows `error_message`; `STYLE_DRIFT` gets its own message. `cancelled` goes back to idle. A job already running when the page loads shows as drawing. | Intent outcome 7: a draw survives a reload. Re-tracking on the initial snapshot is the "jobs lost on navigation" fix. |
| D6 | Prompt stored | The prompt saved on completion is the job's `prompt` field: the exact text submitted, since D1 sends no prefix. The stored-prompt and `promptBasis` rules from #1000 D5 are unchanged. | One source of truth, and it survives a reload between submit and completion, unlike a ref in memory. |
| D7 | Genre | `defaultPrompt` uses the English label of `pipelineSettings.genreHint` (`translate(WORK_GENRES[id].labelKey, 'en')`), falling back to `Modern` when it's unset or unknown. | Intent outcome 4, fact 8. The label is reviewed copy, already in the CSV, so there's no new vocabulary. |
| D8 | Style text | Characters: `" Style: " + style` stays appended, as today. Items: the hook stops appending it, so the template's own `Style:` slot is the only one. Anchors don't change this here; #1002 owns the rule for when anchors exist. | Intent outcome 5. Fact 2: Prop Designer also carries style as text, so keeping it is parity, not a gap. |
| D9 | "No vfx" suffix | Not added. Character prompts lose the legacy route's `No vfx or visual effects, no dust particles`; item templates already contain it. | Parity with Prop Designer, which the worker serves without it (fact 3). Listed as a risk. |
| D10 | Edited prompts and drafts | An edited prompt is sent as stored. The genre change (D7) and the item style change (D8) apply only to unedited (default) prompts. Edits saved before this change are not rewritten. | #1000 D4/D5: the PD's text is never rewritten. |
| D11 | Credits, scoring, head crop | Whatever the job does today. With no anchors (every sandbox RC3 project so far) there's no score and no retry. The head crop stays behind its deploy flag; RC3 ignores `headlessSheetImageRef`. | Intent constraint: no silent cost change. Fact 3. |

---

## 3. Requirements

- R1. RC3 character and item draws submit a `prop_design_sheet` job. No RC3 code calls
  `/api/generate_prop_sheet/generate-image` (D1).
- R2. A character draw's worker log shows `Adding layout page` (fact 3).
- R3. A project with a style profile sends its anchors; a project without one draws as today
  (fact 2, fact 3).
- R4. Character references are sent as identity anchors and item references as prop references.
  A row with no references sends none (D2, D3).
- R5. A finished job lands on the RC3 prop doc and row: image, prompt and `sheetDrawnAt`. This
  happens once per job, and a reload or remount never re-stamps it (D4).
- R6. A draw started before a reload still shows as drawing after it and lands when done; a
  failure shows its error (D5).
- R7. Default prompts carry the work genre's English label, or `Modern`, and items say `Style:`
  once (D7, D8).
- R8. Edited prompts are sent unchanged (D10).
- R9. Background rows, Prop Designer, the submit route, the worker and all prompt templates are
  unchanged.

---

## 4. Data

No new fields. Read: `projects/{id}/settings/pipeline.genreHint`, `job_queue/*` (`type ==
'prop_design_sheet'`, this project). Written as today on
`propDesigner/settings/props/{propId}`: `designSheetImageRef`, `designSheetPrompt`,
`pushedToAssets`, `identitySheetSource`, `sheetDrawnAt`. The worker's legacy
`propDesignerResult` write is untouched (on an RC3 project it logs "prop not found").

---

## 5. Design (frontend only)

- `Rc3Script/hooks/useRc3Sheets.ts`:
  - `drawCharacter` becomes `submitSheetJob(row)`. It submits per D1–D3, marks the row as drawing
    and returns. It no longer writes the image.
  - A new subscription effect implements D4/D5.
  - `defaultPrompt` takes the genre (D7) and drops the item `Style:` append (D8).
  - `referenceData` / `/api/image-proxy` stays only if a background ever needs it; for
    characters and items it's removed.
- `Rc3Script/utils/sheets.ts` (or a new pure `utils/sheetJobs.ts`): pure helpers
  `latestJobByProp(jobs, propIds)`, `shouldApplyCompletion(job, prop)` and `rc3GenreLabel(genreHint)`,
  unit-tested.
- `Rc3SheetsStep.tsx` / `SheetEditArea.tsx`: the status text for queued vs drawing, and the
  `STYLE_DRIFT` message. New copy goes through `translations.csv` (Korean first) and typed `t()`.
- Prop Designer's `usePropImageOrchestrator` isn't reused (fact 5: no guards, and its callback
  writes Prop Designer state). RC3 calls `subscribeToProjectPropDesignJobs` directly.

---

## 6. Risks and proof

| Risk | Handling |
|---|---|
| A Prop Designer page and RC3 open on the same project both apply one completion | RC3 projects have no Prop Designer stage. If both run anyway, both write the same image and prompt, and RC3's `completed_at` stamp is idempotent. |
| Someone flips the worker back to WaveSpeed (fact 3) and the page and labels disappear | Out of scope; noted in the plan's risks. Proof R2 catches it. |
| Losing "No vfx" brings back dust/VFX on character sheets | Parity with Prop Designer (D9). The sandbox comparison looks for it; if it shows up, it goes in the template with a version bump, not at the call site. |
| Identity-anchor wording covers face and hair but not outfit (D2) | The outfit stays text-led, as in Prop Designer. The sandbox check draws one character with an outfit reference and records the result. |
| Style retries triple the cost once a project has anchors (#1002) | Not reachable today: no RC3 project has anchors. #1002's spec owns it. |
| Large job query on busy projects | The query is already per project; filtering to RC3 row ids happens on the client. Same cost as Prop Designer. |

Unit tests:
- `latestJobByProp`, `shouldApplyCompletion`: newer/older/equal `completed_at`, doc missing,
  non-RC3 prop ids, a style-retry job pair.
- `rc3GenreLabel`: known id, unknown, unset.
- Hook (`useRc3Sheets.test.ts`, rewritten for the job path):
  - a submit body for a character with references (identity anchors, `identityAnchor` prompt)
    and for an item (`referenceUrls`, `category: object`), with no `genre`/`styleKeyword`;
  - a completion applies once; an initial snapshot replay of an applied job writes nothing; a job
    in flight on mount shows as drawing;
  - a failure and `STYLE_DRIFT` show their messages;
  - an edited prompt is sent unchanged.
- Gates: tsc, `npm run lint` exit code, vitest, `i18n:generate -- --check`.

Done (intent measurement), on one sandbox RC3 project:
- draw one character; the worker log shows `Adding layout page` and no `STRICT VISUAL CONTINUITY`;
- draw one character with a reference; the log shows `Adding 1 identity anchor(s)`;
- draw one item with a reference; the log shows `Adding 1 prop reference(s)`;
- reload during a draw; the sheet still lands; the direction made before the draw goes stale
  once, and a further reload doesn't change it again;
- the default prompt shows the project's genre label.

---

## 7. Open questions

- **#1002 Q4 premise is wrong.** Prop Designer *does* send the style as text (the route's `Style:`
  prefix, fact 2). "Drop it, matching Prop Designer" therefore isn't parity. Revisit #1002 Q4
  before its spec. It doesn't block #1001: D8 keeps the style text either way. (Rafi)

D2 (character references as identity anchors, replacing #1000's "strict visual continuity"
label) and D9 (drop the "No vfx" suffix for Prop Designer parity) confirmed by Rafi, 2026-11-04.
