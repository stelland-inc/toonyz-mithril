# Spec: RC3 sheet redraw after an edit keeps the original art style

- **Issue:** #1071
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (Rafi, 2026-11-30)
- **Date:** 2026-11-30

Characters and items only (intent D3). Backgrounds are unchanged. Everything new sits behind one
backend switch, default off.

---

## 1. Summary

When a character or item sheet already has a picture and the PD has changed its description or its
drawing instructions since that picture was drawn, Draw sends the current picture to the backend as
an **edit base**, together with the text before and after the change. The worker renders a short,
registered edit instruction ("change only what differs, keep the rest and the art style") and calls
Gemini with the base picture as `edit_image`, the same way the RC3 state sheets already do.

A second button, `새로 그리기` (Draw new), draws from scratch as today (D1).

With the switch on, every character and item draw also carries the project style, whether it is an
edit or a fresh draw, and whether the prompt is the default or the PD's own. No "not a photograph"
wording is added (intent D6). When no style is set, the card suggests
choosing one but does not block the draw (D4).

## 2. Facts (from code, sandbox `d4b82e046`)

1. **Draw path.** `Rc3SheetsStep.tsx:489` calls `sheets.draw(row, …)`. For characters and items,
   `draw` (`useRc3Sheets.ts:1026`) calls `submitSheetJob` (`:839`), which posts `projectId, propId,
   propName, category, prompt, aspectRatio, apiKey` plus `referenceUrls` (items) or
   `identityAnchorImages` (characters) to `/api/prop-design/orchestrator/submit`. The current picture
   is never sent.
2. **Prompt.** `nextDrawing` → `rc3NextDrawing` (`utils/nextDrawing.ts:65`). With
   `row.promptBasis && row.prompt` the PD's prompt is sent exactly as typed (plus the identity
   sentence when there is an anchor). Otherwise `defaultPrompt` → `rc3PropSheetPrompt`
   (`utils/sheetPrompt.ts:22`), which appends `Style: {style}` only when `stylePrompt()` is non-empty.
   `stylePrompt()` (`useRc3Sheets.ts:769`) is `getProjectStylePrompt(project)`, else
   `run.brief.style`, else `''`. The default prompt is pinned byte-for-byte by the S3-008 golden test.
3. **What the current picture was drawn from.** `row.currentDraw: Rc3SheetDraw | null`
   (`utils/sheets.ts:79`, type in `services/firestore/types.ts:1202`) holds `imageRef`, `prompt` (the
   job's submitted prompt), `promptBasis`, `description` and `references`. It is non-null only while
   it still matches the doc's image.
4. **Next.js route.** `src/app/api/prop-design/orchestrator/submit/route.ts` reads the style profile
   (`anchors`, `styleRules`) on the server and forwards `reference_urls` (style anchors + identity
   anchors + uploads), `style_anchor_urls`, `identity_anchor_urls`, `style_rules`,
   `max_style_retries: 2` to `POST /api/v1/prop-design-jobs/submit`.
5. **Job creation.** `firestore.py:880-905` builds the `PROP_DESIGN_SHEET` `JobDocument` from the
   request. `job.prompt` is what `applyPropSheetDraw` later records as `currentDraw.prompt`.
6. **Worker.** `handlers/prop_design_sheet_generation.py`: `_stage_prepare` splits references into
   style anchors, identity anchors and prop references, and fetches earlier failed attempts as
   negative references. `_generate_with_gemini` (`:380`) adds a blank layout page for character
   sheets and calls `gemini_image_provider` with `style_prompt=None`. `_stage_score` scores style,
   and a failed score queues a retry whose `job.prompt` becomes `_build_corrective_prompt(job.prompt,
   drift)`. `_stage_head_crop` runs once after scoring.
7. **Image edit already exists.** `ImageGenerateRequest.edit_image` (`providers/image/base.py:37`)
   is sent unlabelled, straight after the text (`providers/image/gemini.py:175`). It is used by the
   head-crop pass (`prompts/prop_head_crop.py`, a registered `PromptTemplate`) and by RC3 state
   sheets (`api/routes/rc3_world.py:448`, wording in `core/rc3_state_refs.py:_EDIT`, including an
   outfit-change edit that keeps "face, hair, eye colour, body, proportions, poses, layout and art
   style").
8. **No negative prompt for characters.** Gemini takes no negative prompt.
   `buildBgNegativePrompt` (`Studio/hooks/useGuidedPropBgDesign.ts:118`) is sent only on the
   background route. It is empty for the `live-action` style.
9. **Switches reach the page** through `GET /config` in `api/routes/rc3_approvals.py:343`, read as
   `configRef.current` in `useRc3Sheets`.
10. **Rebuild button.** `설명으로 다시 만들기` only drops the edited instructions
    (`rebuildPromptImpl`) and never draws (intent D2). Nothing here changes it.

## 3. Decisions

From the intent: D1 (edit by default after a text change, plus "draw new"), D2 (rebuild button
unchanged), D3 (characters and items only), D4 (no style: suggest, don't block), D5 (short change
instruction with a separately labelled base; measured on sandbox, no spike).

New here:

- **S1: One switch.** `rc3_sheet_edit_redraw_enabled` (`RC3_SHEET_EDIT_REDRAW_ENABLED`), default
  off, in no quality profile. Exposed as `sheetEditRedraw` in `/config`. Off means every request and
  every byte of every prompt is as today.
- **S2: When a draw is an edit.** All of: the switch is on; the row is a character or item;
  `row.currentDraw` is non-null; and the text changed since that draw (§4.1). Otherwise Draw is a
  fresh draw, as today. Nothing changed means the PD wants another take, which is a fresh draw.
- **S3: What "before" and "after" are.** If the PD's own instructions are in force
  (`row.promptBasis && row.prompt`), before = `currentDraw.prompt`, after = `row.prompt`. Otherwise
  before = `currentDraw.description`, after = `row.description`. If before is null (an entry drawn
  before #1020 history), the draw is fresh.
- **S4: The edit instruction is backend text.** A new registered template
  `app/prompts/rc3_sheet_edit.py`, `ACTIVE_RC3_SHEET_EDIT_PROMPT`, version `v1`, rendered in the
  worker from `kind`, `before`, `after` and `style`. The wording starts from the
  `rc3_state_refs._EDIT` character/outfit/prop sentences, which are already in use. The frontend
  sends no instruction text.
- **S5: `job.prompt` stays the sheet prompt** (what a fresh draw would have sent), so
  `currentDraw.prompt` keeps meaning "the instructions this picture follows" and the next edit's
  "before" is right. The edit fields are stored separately on the job.
- **S6: What goes with the base.** The base is `edit_image`. Style anchors, identity anchors and the
  PD's references are sent as today, under their existing labels. The blank layout page is **not**
  sent with an edit, because the base already has the layout.
- **S7: Style text in every draw.** With the switch on, a character or item draw whose prompt does
  not already contain the style text gets ` Style: {style}` added after the prompt, and the box shows
  it under the prompt, as it does for the identity sentence (M0 CP1.2: the box never shows less than
  the draw sends). No "not a photograph" sentence (intent D6).
- **S8: Labels.** The main button keeps today's labels (`그리기` / `다시 그리기`), with no hint about
  the edit: a PD who changed the text and presses Redraw already expects the change applied. A
  secondary `새로 그리기` / "Draw new" appears beside it only when the next Draw would be an edit.

## 4. Requirements

### 4.1 Frontend (`useRc3Sheets`, `nextDrawing`, `Rc3SheetsStep`)

- **F1.** `rc3NextDrawing` returns an `edit: { baseUrl, before, after } | null` per S2/S3. "Changed"
  is `before.trim() !== after.trim()`. A pure function with unit tests.
- **F2.** `submitSheetJob` sends `editBase: { url, before, after }` when `edit` is non-null and the
  draw was not started with "draw new". It also sends `styleText` (`stylePrompt()`) whenever the switch is
  on.
- **F3.** `draw(row, identity, { fresh })`: `fresh: true` (the Draw new button) never sends
  `editBase`.
- **F4.** S7 applies in `rc3NextDrawing`, so the box and the request use the same builder. With the
  switch off, the output is byte-identical to today (the S3-008 golden test stays as it is, and a new
  case covers switch on).
- **F5.** D4: when `stylePrompt()` is `''` and the row has no picture yet, the card shows one line
  (new key `rc3_sheets_no_style_hint`) that points to the style profile panel on this step. It never
  disables Draw.
- **F6.** The Draw new label is a new key in `public/translations.csv` (KO and EN), followed by
  `npm run i18n:generate`.
- **F7.** `markPropSheetDrawPending` is unchanged: the history entry records `row.description` and
  the references, as today.

### 4.2 Next.js route (`/api/prop-design/orchestrator/submit`)

- **R1.** It accepts optional `editBase` and `styleText`, and forwards them as
  `edit_base_url`, `edit_before`, `edit_after` and `style_text`. `editBase.url` must be
  an `http(s)` URL on the project's S3 bucket; anything else is a 400.
- **R2.** With no `editBase`, the body sent on is exactly today's.

### 4.3 Backend

- **B1.** `app/config.py`: `rc3_sheet_edit_redraw_enabled: bool = False`, with a comment citing
  #1071. Added to `/config` as `sheetEditRedraw`.
- **B2.** The prop-design submit request model and `JobDocument` get optional `edit_base_url`,
  `edit_before`, `edit_after` and `style_text`. They are stored on the job doc.
  `JobType` is unchanged. Old jobs without these fields still load.
- **B3.** The route ignores the edit fields (and logs that it did) when the switch is off.
- **B4.** The worker, for a job with `edit_base_url`: it downloads the base in `_stage_prepare`.
  Failing to fetch it fails the job with a clear error and never falls back to a fresh draw. It then
  renders `ACTIVE_RC3_SHEET_EDIT_PROMPT` and calls Gemini with `edit_image=base`, no layout page,
  and the other image inputs as in S6. The call carries `prompt_version` of the edit template.
- **B5.** Style retries of an edit job add the drift correction to the rendered edit instruction and
  leave `job.prompt` as the sheet prompt (S5). The edit fields survive the retry.
- **B6.** Scoring and head-crop are unchanged. Credits book one image call, as today.
- **B7.** `app/prompts/rc3_sheet_edit.py` is added to `registry.py` and the lockfile
  (`python -m scripts.prompts lock`). `app/prompts/rc3/` is not touched.
- **B8.** WaveSpeed path: an edit job is refused with a clear error if `GENERATION_PROVIDER` is not
  Gemini. Today it is always Gemini.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| Switch off changes something | Golden test of `rc3NextDrawing` and route body with the switch off; backend test that a job without edit fields renders and calls exactly as before |
| Edit draws from a stale base (picture changed under the card) | F1 uses `currentDraw`, which is null once it no longer matches the doc's image; unit test |
| Base mistaken for a style or identity reference | B4 test: `edit_image` set, base not in `anchor_images`, `identity_anchor_images` or `reference_images`, no layout page |
| Style retry loses the edit or rewrites `job.prompt` | B5 test over `_queue_style_retry` |
| A large rewrite still drifts | Measurement in the intent, on sandbox with the switch on; the PD can always press Draw new |
| Box and request disagree after S7 | F4 test: box text plus the sentences shown under it equals the prompt sent, both switch states, KO and EN |
| Arbitrary URL fetched by the worker | R1 validation; backend re-checks the bucket host |

Backend tests to run locally: the new handler and prompt tests, plus `tests/test_prompt_lockfile.py`
and `tests/test_prompt_version_guard.py` (CI).

## 6. Open questions

None. Q1 (labels) and Q2 (no "not a photograph" wording) were settled on 2026-11-30: S8 and S7.
