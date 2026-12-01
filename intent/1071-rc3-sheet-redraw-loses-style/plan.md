# Plan: RC3 sheet redraw edits the current picture and keeps its style

Source: intent/1071-rc3-sheet-redraw-loses-style/intent.md, spec.md
Issue: #1071
Status: accepted (Rafi, 2026-11-30)
Date: 2026-11-30

## Context

On the RC3 Sheets step (`rc3-sheets`), a character or item redraw after a text change is a fresh
text-to-image draw, so the art style can drift to a photo. The accepted spec makes that redraw an
image edit of the current picture. It reuses the `edit_image` path that the head-crop pass and the
RC3 state sheets already use, renders a new registered edit template in the worker, and adds the
project style text to every character and item draw. Labels stay `그리기` / `다시 그리기`, and
`새로 그리기` (Draw new) appears only when the next draw would be an edit. Everything sits behind
`RC3_SHEET_EDIT_REDRAW_ENABLED` (default off). Backgrounds are not touched.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/config.py` | `rc3_sheet_edit_redraw_enabled: bool = False` (comment cites #1071) | S1, B1 |
| `mithril-backend/app/api/routes/rc3_approvals.py` | `/config` returns `sheetEditRedraw` | S1, B1 |
| `src/lib/rc3/useRc3Config.ts` | `sheetEditRedraw?: boolean` on the config type | S1 |
| `mithril-backend/app/models/job.py` | optional `edit_base_url`, `edit_before`, `edit_after`, `style_text` on `PropDesignSheetJobSubmitRequest` and `JobDocument` | B2 |
| `mithril-backend/app/services/firestore.py` | `create_prop_design_sheet_job` (~`:880`) copies the four fields; drops the edit fields with a log line when the switch is off | B2, B3 |
| `mithril-backend/app/prompts/rc3_sheet_edit.py` (new) | `ACTIVE_RC3_SHEET_EDIT_PROMPT` `v1`: `render(kind, before, after, style, correction="")` | S4, B5 |
| `mithril-backend/app/prompts/registry.py` + lockfile | register the template; `python -m scripts.prompts lock` | B7 |
| `mithril-backend/app/workers/handlers/prop_design_sheet_generation.py` | edit path in `_stage_prepare`, `_generate_with_gemini`, `_queue_style_retry`; WaveSpeed refusal | B4, B5, B6, B8 |
| `mithril-backend/tests/test_rc3_sheet_edit_prompt.py` (new) | template render and version | B7 |
| `mithril-backend/tests/test_prop_design_sheet_edit.py` (new) | job creation, worker request, retry, refusal | B2–B6, B8 |
| `src/app/api/prop-design/orchestrator/submit/route.ts` | accept `editBase`, `styleText`; validate URL; forward snake_case | R1, R2 |
| `src/app/api/prop-design/orchestrator/submit/route.test.ts` (new) | body passthrough, validation | R1, R2 |
| `src/components/Mithril/Rc3Script/utils/nextDrawing.ts` + `.test.ts` | `edit` and the style sentence on `Rc3NextDrawing`; context gets `editRedraw`, `style` | S2, S3, S7, F1, F4 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | pass the new context; `submitSheetJob` sends `editBase`, `styleText`; `draw(row, identity, { fresh })` | F2, F3 |
| `src/components/Mithril/Rc3Script/components/SheetEditArea.tsx` | show the style sentence under the box (as the identity sentence) | S7, F4 |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | `새로 그리기` button; no-style hint | S8, F5 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | `rc3_sheets_draw_new`, `rc3_sheets_no_style_hint` | F5, F6 |

## Order of work

Each step leaves the tree green and changes nothing while the switch is off. After each frontend step
run `npx tsc --noEmit` and the touched tests; after each backend step run the touched tests and
`.venv/bin/ruff check app tests`.

1. **Switch** (S1, B1). Add the setting and `sheetEditRedraw` in `/config`, and the field on the
   frontend config type. Done when: a backend test asserts `/config` carries
   `sheetEditRedraw: false` by default and `true` with the env set.

2. **Edit template** (S4, B7). `app/prompts/rc3_sheet_edit.py`. The `kind` is `character` or
   `item`. The text starts from the `rc3_state_refs._EDIT` character and prop sentences, made to
   take before and after:

   > Edit this {character|object} design sheet. It was drawn from: "{before}". It should now show:
   > "{after}". Change only what differs between the two. Keep the same {person: face, hair, eye
   > colour, body, proportions | object: shape, proportions}, poses, panel layout, colours of
   > everything not mentioned, and exactly the same art style, line work and colouring.
   > [Style: {style}.] [{correction}] No text or lettering.

   Empty `style` and `correction` leave their sentences out. Register the template and relock.
   Done when: `test_rc3_sheet_edit_prompt.py` covers both kinds, with and without style and
   correction, and `tests/test_prompt_lockfile.py` and `tests/test_prompt_version_guard.py` pass.

3. **Job fields** (B2, B3). Add the four optional fields to the request model and `JobDocument`, and
   copy them in job creation when the switch is on. With it off, drop them and log once. Done when:
   tests cover switch on (stored), switch off (dropped, job identical to today's) and an old job
   doc without the fields loading.

4. **Worker edit path** (B4, B6, B8).
   - `_stage_prepare` downloads `job.edit_base_url` with `download_image` (which already enforces
     the S3/CDN allowlist). A failed download raises `VideoJobError.invalid_request("edit base could
     not be read")`, with no fallback.
   - `_generate_with_gemini`, with a base: `prompt=ACTIVE_RC3_SHEET_EDIT_PROMPT.render(...)`,
     `edit_image=base`, `layout_page_image=None`; anchors, identity anchors, references and negative
     references are as today. The AI call log carries the edit template's `prompt_version`.
   - The WaveSpeed branch refuses a job with `edit_base_url`.
   - `job.prompt` is never rewritten by the edit path (S5).

   Done when: `test_prop_design_sheet_edit.py` asserts, with the provider mocked: `edit_image` is
   the base bytes; the base is in none of the other image lists; there is no layout page; the
   prompt equals the rendered template; a job without `edit_base_url` builds exactly today's
   request; a download failure fails the job; the WaveSpeed path refuses.

5. **Style retry of an edit** (B5). In `_queue_style_retry`, for an edit job, store the drift on a
   new optional `edit_correction` field and leave `prompt` alone. The next attempt renders the
   template with `correction`. A non-edit job is unchanged (`prompt=corrective_prompt`). Done when:
   a test runs one failed score on an edit job and checks `job.prompt` is unchanged, the edit
   fields survive, and the second request's prompt holds the correction.

6. **Next.js route** (R1, R2). Accept `editBase?: { url, before, after }` and `styleText?`.
   `editBase.url` must be `https:`, and `before` and `after` non-empty strings, else 400. Forward
   them as `edit_base_url`, `edit_before`, `edit_after`, `style_text`. The bucket allowlist stays
   on the backend (`download_image`). Done when: the route test shows the body without the new
   fields is byte-identical to today's, the new fields are forwarded, and a bad `editBase` is a 400
   that never reaches the backend.

7. **Next drawing, pure** (S2, S3, S7, F1, F4). `rc3NextDrawing` gets `editRedraw: boolean` and
   `style: string` on its context.
   - `edit` is non-null only when `editRedraw`, the row is a character or item, `currentDraw` is
     non-null, and before/after per S3 differ after `trim()`. Before null means `edit` is null.
   - `styleSentence`: with `editRedraw` on, a non-empty `style` and a `promptText` that does not
     contain it, ` Style: {style}` is added to `prompt` after the identity sentence.
   - With `editRedraw` off, the output is exactly today's.

   Done when: `nextDrawing.test.ts` covers description changed, instructions changed, nothing
   changed, `currentDraw` null, before null, background row, style present or absent or already in
   the prompt, and switch off; `step3Regression.test.ts` (S3-008 golden) is untouched and green.

8. **Draw wiring** (F2, F3, F7). `useRc3Sheets` passes `editRedraw: config.sheetEditRedraw` and
   `style: stylePrompt()`. `submitSheetJob` sends `editBase` from `nextDrawing(...).edit` unless
   `fresh`, and `styleText` when the switch is on. `draw` takes an optional third argument
   `{ fresh?: boolean }`. `markPropSheetDrawPending` is unchanged. Done when: tests in
   `useRc3Sheets.test.ts` / `Rc3SheetsStep.requests.test.ts` check the request body for edit,
   fresh, and switch off (identical to today).

9. **UI** (S7, S8, F5, F6).
   - `SheetEditArea` shows `styleSentence` under the box, where the identity sentence goes.
   - `Rc3SheetsStep` keeps the main button and its labels (`drawActionKey`). When
     `nextDrawing(row).edit` is non-null, it adds a secondary `새로 그리기` button that calls
     `draw(row, identity, { fresh: true })`, disabled while drawing.
   - With `stylePrompt() === ''` and no `row.imageRef`, it shows `rc3_sheets_no_style_hint` and
     never disables Draw.
   - Keys: `rc3_sheets_draw_new` (`새로 그리기` / "Draw new") and `rc3_sheets_no_style_hint`
     (`아트 스타일이 정해지지 않아 사진처럼 그려질 수 있습니다. 아래 스타일 설정에서 골라 주세요.` /
     "No art style is set, so drawings may look like photos. Choose one in the style settings
     below."). Then `npm run i18n:generate`.

   Done when: component tests show Draw new only for an edit, the hint only with no style and no
   picture, and the box plus the sentences under it equal the sent prompt (KO and EN);
   `npm run lint`, `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

10. **Sandbox check** (intent Measurement). Turn on `RC3_SHEET_EDIT_REDRAW_ENABLED` and
    `NEXT_PUBLIC_RC3_ENABLED` on sandbox. Run the hanbok example and one item, in a cartoon and an
    anime project, each with one detail changed. Compare with the same redraws with the switch off
    and record the style scores in the PR. Restart the worker after the handler changes; it does not
    reload.

## Risks

- **The edit prompt is long for Gemini.** Before and after are whole descriptions, and Gemini 400s
  on long image prompts. Cap each at the length the sheet prompt already allows, and test the
  render length.
- **Identity anchors fight the base.** A variant's base character sheet goes in as an identity
  anchor next to the base picture. If sandbox shows the edit pulled toward the base character, drop
  identity anchors from edits. That is a one-line change in step 4, recorded as a spec amendment.
- **Style text appended twice.** The step 7 "already contains" check is a plain substring test. A PD
  who wrote the style in other words gets it twice, which is harmless.
- **Worker not restarted on sandbox.** Old handler code would ignore the edit fields and draw fresh.
  Step 10 says to restart.

## Rejected alternatives

- **Send the base as a reference image.** The reference path captions images as style or subject
  references, which `base.py:34-36` says is the wrong instruction for an edit.
- **Build the edit instruction in the browser.** This breaks "no inline prompt literals" and the
  backend lockfile, and the worker needs the template anyway for retries.
- **Store the edit instruction in `job.prompt`.** It would become `currentDraw.prompt`, so the next
  edit's "before" would be an instruction, not a description (spec S5).

## Proof

- Backend: `.venv/bin/python -m pytest tests/test_rc3_sheet_edit_prompt.py
  tests/test_prop_design_sheet_edit.py tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py -q`,
  then the full suite locally.
- Frontend: `npm test` (including `step3Regression.test.ts` with no golden change), `npm run lint`,
  the i18n checks, `npm run build`.
- Sandbox: step 10, with the before and after pictures and scores in the PR.

## Out of scope

Backgrounds (D3), "not a photograph" wording for fresh draws (D6), and any change to
`설명으로 다시 만들기` (D2).
