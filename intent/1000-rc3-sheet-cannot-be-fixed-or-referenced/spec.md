# Spec: Let the PD edit RC3 sheet text and draw character/item sheets from reference images

- **Issue:** #1000 (child 7 of epic #979, beside #999)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-03

Sandbox only, behind the RC3 kill-switch (`RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`). Additive:
A's stages, RC3 prompt text and the RC3 package (`app/prompts/rc3/`) don't change.

---

## 1. Summary

Each sheets-step row gets an edit area: a description box, a prompt box that shows exactly what
the next draw sends, and (characters and items only) a reference-image strip. Edits are saved on
the existing prop / background doc fields that PropDesigner and BgSheetGenerator already read.
Reference images are uploaded to S3 and sent inline to the existing prop sheet route. Each RC3
draw stamps the doc. The direction job pins each sheet it uses (stamp + description), and a
direction whose pinned sheets have changed is stale, the same way a script edit makes it stale
today.

What the code showed:

1. **The row ignores the doc's own text.** `buildRc3SheetRows` takes the description from the
   glossary, else story-pack `facts` (`utils/sheets.ts:160,178,195`). Create entries copies that
   text into the new doc (`useRc3Sheets.ts:131-146`), and nothing writes it again.
2. **Direction reads the doc's `description` for every kind.** `build_assets` passes
   `prop.description` for characters and items and `background.description` for backgrounds into
   `_asset(...)` (`rc3_direction.py:103,120,154`), and copies `imageRef` into `assetSources`. It
   never reads a prompt or reference images.
3. **The draw always rebuilds the prompt.** Characters and items:
   `get{Character,Object}DesignSheetPrompt({name, description}, 'Modern', style)` plus
   `" Style: " + style` (`useRc3Sheets.ts:181-185`). Backgrounds:
   `buildBgImagePrompt(style, description)` (`:210`). The sent prompt is stored afterwards
   (`updatePropDesignSheetImage` / `updateBackgroundAngleImage`), so a stored prompt can't tell
   "default" from "edited".
4. **The fields already exist.** Props: `description`, `designSheetPrompt`,
   `designSheetPromptSourceKo`, `referenceImageRefs` (`types.ts:1231-1258`), with writers
   `updateProp` and `updatePropDesignSheetPrompt` (#803). Backgrounds: `description`,
   `descriptionSourceKo`, and per angle `prompt` + `promptSourceKo` (`types.ts:1162-1203`), with
   writers `updateBackground` and `updateBackgroundAnglePrompts`. KO→EN on save is
   `useTranslateOnSave` (`hooks/useTranslateOnSave.ts:49`).
5. **The sheet route takes inline images only.** `/api/generate_prop_sheet/generate-image`
   accepts `referenceImages` and treats each one as base64 or a data URL; an `http` URL would
   be sent as broken base64 (`route.ts:62-90`). Browser-side URL fetches fail on CloudFront CORS
   (`PropListView.tsx:983-988`); `/api/image-proxy` returns `{base64, contentType}`
   same-origin.
6. **PropDesigner never saves uploaded references.** Uploads stay in memory as data URLs, and
   only `http` refs are written to `referenceImageRefs` (`PropDesigner/index.tsx:2017-2020`), so
   they are lost on reload. `uploadPropReferenceImage` exists but has no caller, and it writes one
   fixed key per prop (`props/{propId}/reference.webp`, `s3/types.ts:319`).
7. **A redraw keeps the same URL.** Sheets use fixed keys (`props/{propId}/designsheet.webp`,
   `backgrounds/{bgId}/{angle}.webp`, `s3/types.ts:184,312`), and the upload route sets
   `no-cache` only for `imagegen` (`api/mithril/s3/image/route.ts:345-350`). So comparing
   `imageRef` can't detect a redraw. A direction's `assetSources` URL points at the file the
   redraw overwrote.
8. **Staleness is checked on both sides.** Frontend `isRc3DirectionCurrent(direction, run)`
   hides stale directions from downstream pickers (`useRc3Upstream.ts:91`) and shows a banner
   (`DirectionSection.tsx:557`). On the backend, `_refuse_stale_direction` (`firestore.py:263`)
   refuses a downstream job (storyboard submit `:2272`, and the others that call it) with reason
   `script_changed` (409). The edit paths check `direction_is_current` themselves
   (`rc3_direction_jobs.py:129`, `rc3_storyboard_jobs.py:141`,
   `rc3_video_request_jobs.py:145`, `firestore.py:5271,5471`).
9. **The person guard.** `findPersonAssoc` returns the first keyword hit,
   `stripPersonAssoc` drops the sentences that hit, and `personAssocMessage` is the
   user-facing text (`lib/ai/personExclusion.ts:53-95`).

---

## 2. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Confirmed by Rafi 2026-11-03, with D12 added. Intent decisions of 2026-11-03 are restated as D1, D3, D8, D9. D6/D7 are new: fact 7 rules out an image-URL check.* | | |
| D1 | Row description | When the row has a doc and its `description` is non-empty, the row shows the doc's text. Otherwise it shows the glossary / `facts` text, as today. The glossary text is shown under the box as "original" only when it differs. Never written to the glossary. | Intent outcome 1. Fact 1: created docs already hold the glossary text, so nothing moves on rows nobody edited. |
| D2 | Description edit | One textarea per row, saved verbatim on blur to `description` (`updateProp` / `updateBackground`). No KO→EN translation. Enabled only once the entry exists (`docId`). | Direction reads this text (fact 2) and RC3's prompts are Korean, so translating it would change what direction sees. The image prompt gets the #803 treatment instead (D4). |
| D3 | Edited marker | New optional field `promptBasis`: the description the PD's prompt edit was made against. Props: `designSheetPromptBasis`. Backgrounds: on the `medium` angle entry, `promptBasis`. Absent = not edited. | Fact 3: the stored prompt alone can't tell default from edited. One field gives both "edited" (present) and "older than the description" (≠ current description). |
| D4 | Prompt box | Unedited: the box shows the default prompt built live from the current description and style, exactly as the draw builds it today (fact 3). Typing and blurring saves it as edited: KO→EN through `useTranslateOnSave` (Korean kept in `designSheetPromptSourceKo` / `promptSourceKo` for redisplay), `promptBasis` = current description. Edited: the box shows the stored prompt. If `promptBasis` ≠ description, a note says the prompt is older than the description, with **Rebuild from description** (clears `promptBasis` and the Korean source; the box goes back to the default). | Intent outcome 2 and the #803 lesson. The box is always exactly what the next draw sends. |
| D5 | Draw | Sends the edited prompt as stored, or the default when unedited. Character/item draws add `referenceImages` (D6). Stored-prompt writes on success are unchanged, and `promptBasis` is kept. | One source of truth for what was sent. |
| D6 | Reference images | Characters and items only. **Upload** (multi-file, `image/*`, at most 4 per row): each file goes to S3 under its own key `props/{propId}/reference-{nanoid}.{ext}`. This needs an optional `referenceId` on the upload request for `propSubtype: 'reference'`; without it, the old fixed key still applies. URLs are appended to `referenceImageRefs`. **Remove** drops the URL from the array; the S3 object stays. At draw time each URL is fetched through `/api/image-proxy` and sent as a data URL in `referenceImages`. | Fact 6: the fixed key would overwrite, and in-memory data URLs don't survive a reload (intent outcome 5). Fact 5: the route needs inline data. Using `referenceImageRefs` means PropDesigner shows the same references (`PropDesigner/index.tsx:715`). The cap of 4 keeps the request small; Gemini allows more. |
| D7 | Draw stamp | Every successful RC3 draw writes `sheetDrawnAt` (epoch ms): on the prop doc, and on the background's `medium` angle entry. | Fact 7: the URL never changes, so a redraw needs its own marker. |
| D8 | Sheet pin | `create_rc3_direction_job` writes `sheetPin: { [asset_id]: { description, drawnAt } }` for every asset in `assetSources`, from the same docs `build_assets` read. `description` is the raw doc text (before `_asset`'s fallback); `drawnAt` is the stamp or `null`. | Intent outcome 6: only image and description count. Prompts and references are not pinned. |
| D9 | Sheet currency | `direction_sheets_current(direction, props, backgrounds)` / `isRc3DirectionSheetsCurrent(...)`, pure and mirrored. No `sheetPin` → current (fail open: directions made before this change). For each pinned asset: the doc is found by `assetSources[id].docId`. It is stale if the doc is gone, its description differs, or its stamp differs (`null` vs a number counts). Returns the changed asset ids. | Intent decision 4 (old fail open) and outcome 6. A sheet drawn for an entity that was missing doesn't make the direction stale; the missing list already covers that. |
| D10 | Where staleness applies | Wherever `direction_is_current` / `isRc3DirectionCurrent` gates today (fact 8), the sheet check gates too. The direction page shows "sheets changed since this direction: <labels>" next to the script-stale banner. Downstream pickers hide such directions. The backend refuses with a new reason `sheets_changed` (409, added to each route's 409 map), raised next to every `script_changed` check. | Same treatment as a script edit (#995 D5): visible, never auto-rerun. Its own reason so the page can say which sheets changed instead of "the script changed". |
| D11 | Person guard (backgrounds) | Unedited prompt: today's strip-and-retry is kept (`useRc3Sheets.ts:213-219`). Edited prompt: checked on the client before sending. If `findPersonAssoc` hits, nothing is sent. The row shows `personAssocMessage` and the hitting sentences (new pure `personAssocSentences(text)`), with **Remove and draw**. That saves `stripPersonAssoc(prompt)` as the edited prompt, so the box shows it, then draws. A 400 from the route on an edited prompt is shown the same way, never retried. | Intent outcome 4: the PD sees exactly what was sent. |
| D12 | Cache on fixed keys | The image upload route sets `CacheControl: no-cache` for `imageType` `prop` (design sheet and reference) and `background`, as it already does for `imagegen`. Applies to new uploads from every tool (shared route). Objects already in S3 keep their old header until rewritten. | Fact 7: a redraw overwrites the same key, and sandbox CloudFront ignores `?t=`, so the old image could keep being served to the page and to the providers. `no-cache` costs a 304 revalidation when nothing changed. |

---

## 3. Requirements

- R1. Rows with a doc show the doc's description; differing glossary text is shown as original
  (D1).
- R2. Editing a description persists on blur, survives reload, and is what the next direction's
  assets carry (D2, fact 2).
- R3. The prompt box always equals the prompt the next draw sends (D4, D5); an edited prompt
  survives a description edit and is flagged as older (D3, D4); Rebuild restores the default.
- R4. Korean typed in the prompt box is sent as English; the Korean is shown again on reload
  (D4).
- R5. A character/item row accepts up to 4 uploaded references, which persist across reload, show
  in PropDesigner, and are sent with the draw (D6). A row with no references draws as today.
- R6. Background rows have description and prompt editing but no reference upload.
- R7. An edited background prompt that mentions a person is never sent unseen (D11).
- R8. A direction made after this change is stale once a sheet it used is redrawn in RC3 or its
  description changes (D7–D9). A prompt or reference edit alone doesn't make it stale.
- R9. Directions made before this change, and props/backgrounds without the new fields, load and
  read as current (D9).
- R10. Stale-by-sheet directions are blocked in the same places as stale-by-script ones,
  frontend and backend (D10).
- R11. No prompt text, `app/prompts/rc3/` file or A stage behavior changes. PropDesigner and
  BgSheetGenerator ignore the new fields.

---

## 4. Data

| Where | Field | Content |
|---|---|---|
| `projects/{id}/propDesigner/settings/props/{propId}` | `description` (existing) | PD-edited text |
| | `designSheetPrompt`, `designSheetPromptSourceKo` (existing) | edited prompt / its Korean |
| | `designSheetPromptBasis` (new, optional) | description the edit was made against |
| | `referenceImageRefs` (existing) | S3 URLs, at most 4 from RC3 |
| | `sheetDrawnAt` (new, optional) | epoch ms of the last RC3 draw |
| background doc | `description` (existing) | PD-edited text |
| | `angles[angle=="medium"].prompt`, `.promptSourceKo` (existing) | edited prompt / its Korean |
| | `angles[angle=="medium"].promptBasis`, `.sheetDrawnAt` (new, optional) | as for props |
| `.../rc3Runs/{runId}/directions/{directionId}` | `sheetPin` (new, optional) | `{ "CHAR:A_KIM": { description, drawnAt } , ... }` |
| S3 | `props/{propId}/reference-{nanoid}.{ext}` (new key) | uploaded reference |

Types: `PropDocument` / `UpdatePropInput` gain `designSheetPromptBasis?`, `sheetDrawnAt?`;
`BackgroundAngleImage` gains `promptBasis?`, `sheetDrawnAt?`; `Rc3Direction` gains
`sheetPin?: Record<string, { description: string; drawnAt: number | null }>`;
`UploadImageRequest` gains `referenceId?`.

---

## 5. Design

### 5.1 Backend

- `app/core/rc3_direction.py`:
  - `build_assets(...)` also returns `sheetPin` (D8), built where it already picks each doc. Pure;
    existing keys unchanged.
  - `direction_sheets_current(direction, props, backgrounds) -> list[str]` (D9): changed asset
    ids; empty = current.
- `firestore.py` `create_rc3_direction_job`: writes `sheetPin` next to `assets` /
  `assetSources`.
- Every `script_changed` site in fact 8 (`_refuse_stale_direction` and the edit paths): after the
  script check, load props (character + object) and backgrounds and refuse on a non-empty
  `direction_sheets_current` with `sheets_changed`, naming the changed ids. The plan lists the
  exact call sites.
- No new job type, handler or prompt.

### 5.2 Frontend

- `services/firestore/types.ts`: fields from §4.
- `services/firestore/rc3Runs.ts`: `rc3DirectionSheetChanges(direction, props, backgrounds):
  string[]` mirroring the backend (D9).
- `api/mithril/s3/image/route.ts` + `s3/types.ts`: optional `referenceId` → per-reference key
  (D6); `no-cache` for `prop` and `background` uploads (D12). `uploadPropReferenceImage` takes an optional `referenceId` and the file's mime type.
- `lib/ai/personExclusion.ts`: `personAssocSentences(text): string[]` (pure, same split as
  `stripPersonAssoc`).
- `Rc3Script/utils/sheets.ts`: `Rc3SheetRow` gains `glossaryDescription`, `prompt`
  (stored, or null), `promptSourceKo`, `promptBasis`, `referenceImageRefs`. `description` follows
  D1.
- `Rc3Script/hooks/useRc3Sheets.ts`: `saveDescription(row, text)`, `savePrompt(row, text)`
  (translate, D4), `rebuildPrompt(row)`, `addReferences(row, files)`, `removeReference(row,
  url)`, `defaultPrompt(row)` (the current builders, moved out of `drawCharacter` /
  `drawBackground` unchanged). `draw` uses D5, resolves references through `/api/image-proxy`,
  applies D11, and writes `sheetDrawnAt` (D7).
- `Rc3Script/steps/Rc3SheetsStep.tsx`: per row, an expandable edit area with the description box
  (+ original), the prompt box (+ older note + Rebuild), the reference strip (character/item:
  thumbnails, remove, upload, "n / 4"), and the person-guard message (background).
- `useRc3Upstream.ts`, `DirectionSection.tsx` and the `utils/{direction,storyboard,video}.ts`
  gates: also require `rc3DirectionSheetChanges(...)` to be empty. Props and backgrounds are read
  once per load (`getProps`, `getBackgrounds`).
- New copy goes through `translations.csv` (Korean first) and typed `t()`.

---

## 6. Risks and proof

| Risk | Proof / handling |
|---|---|
| A redraw in PropDesigner or BgSheetGenerator doesn't write `sheetDrawnAt`, so it doesn't make an RC3 direction stale | Accepted for this child: RC3 sheets are named by glossary ID and drawn in RC3. A description edit there is still caught (D9). Listed as a follow-up. |
| Cached old sheet image after a redraw (fixed key; sandbox CloudFront ignores `?t=`) | D12. Proof: after a redraw on sandbox, the object's `Cache-Control` is `no-cache` and the page shows the new image without a hard reload. Older objects are fixed only once rewritten. |
| A redraw after storyboard approval blocks everything downstream until direction reruns (LLM cost) | That is the decided behavior (intent outcome 6). Follow-up candidate: "refresh sheets in this direction" without a rerun. |
| Large references push the route body up | Cap of 4 (D6). The plan measures one request with 4 phone photos; it downsizes before upload if needed. |
| Gemini 400s on long image-to-image prompts (CLAUDE.md gotcha) | Same prompts as today plus references. A 400 is shown on the row; the PD shortens the prompt. |
| Fail-open hides real changes on old directions | Accepted (intent decision 4). The PD can rerun direction. |

Unit tests:
- `buildRc3SheetRows`: doc text wins, glossary shown as original only when different, no doc →
  glossary (D1).
- `build_assets` `sheetPin`: raw description, `drawnAt` null/number, every `assetSources` id.
- `direction_sheets_current` / `rc3DirectionSheetChanges` on one shared fixture: no pin, same,
  description changed, stamp changed, `null` → number, doc deleted, prompt-only change
  (current).
- Backend: a sheet-stale direction is refused with `sheets_changed` by storyboard submit and
  by each edit path.
- Hook: description save, prompt save with Korean (translation mocked), Rebuild, reference
  add/remove with the cap, draw sends the stored prompt and data-URL references, writes
  `sheetDrawnAt`, edited background prompt with a person keyword is not sent.
- `personAssocSentences`; the upload route with and without `referenceId`.
- Gates: tsc, `npm run lint` exit code, vitest, pytest, `i18n:generate -- --check`.

Done (intent measurement), on sandbox `mJAIrIoSgLEMrrXw3yvl`:
- edit one background prompt and draw it; the request body carries the edited text;
- edit one character's description and prompt, upload one reference, draw; the request carries
  the reference; after reload the edits and reference are still there, and PropDesigner shows
  them;
- the next direction's assets carry the edited description, and its `sheetPin` is written;
- redraw that character: the direction shows as stale, and the storyboard route refuses it.

---

## 7. Open questions

None. D1–D11 confirmed and D12 (`no-cache`) added by Rafi, 2026-11-03.
