# Intent: RC3 sheets are drawn without the images Prop Designer sends

- **Author:** Rafi Ramadhan
- **Issue:** #1001 (part of #979; follows #1000 sheet edit + references, #999 item sheets)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-04

## Problem

The RC3 sheets step (`rc3-sheets`) builds character and item prompts from the same templates as
A's Prop Designer (`getCharacterDesignSheetPrompt` / `getObjectDesignSheetPrompt`). But it sends
them to the legacy synchronous route `/api/generate_prop_sheet/generate-image`
(`Rc3Script/hooks/useRc3Sheets.ts`, `drawCharacter`). Prop Designer submits a job
(`/api/prop-design/orchestrator/submit`), and the worker (`prop_design_sheet_generation.py`,
`providers/image/gemini.py`) assembles the request. The text is the same; what goes with it is not:

- **No layout page.** For characters the worker attaches `make_blank_page`, labelled
  `LAYOUT TEMPLATE`. The character prompt opens with "The first image is the page to draw on: one
  clean, unbroken neutral mid-grey page". In stage 41 that image is never sent. With PD
  references attached, the "first image" is the PD's reference. The page and the prompt were
  measured together (#547 grid probe; text alone "recovers little").
- **No style anchors.** Prop Designer sends the project's style profile images
  (`propDesigner/settings.styleProfile.anchors`) labelled `STYLE ANCHORS — visual style ONLY`.
  Stage 41 sends none. Style is only the text `Style: <style>`, appended by the RC3 hook after the
  roughly 2,000-character layout block.
- **References carry contradictory labels.** The legacy route prepends `STRICT VISUAL CONTINUITY …
  absolute source for the visual appearance … and art style`. The template says appearance comes
  "only from the character description below".
- **Genre is hardcoded.** `DEFAULT_GENRE = 'Modern'` (`useRc3Sheets.ts:51`). A regression or
  imperial-court story gets "Modern." in every character prompt.
- **Items say `Style:` twice.** The item template already ends in `Style: <style>`, and the hook
  appends it again.

Example (sandbox RC3 character 엘리사 오베른, unedited prompt): "…The first image is the page to draw
on… 회귀 후, 은빛 머리카락에 하늘색 눈동자, 아들 레온을 지키려는 2황비의 모습. Modern. Style: 2D 한국 웹툰풍".
Only a text part is sent; no page image goes with it.

## Proposed outcome

On sandbox, in an RC3 project, Draw / Redraw on a character or item row in `rc3-sheets`:

1. Characters get the same layout page that Prop Designer sends, so the prompt's first sentence
   is true.
2. When the project has style anchors in its style profile, they are sent with the same
   style-only label Prop Designer uses. When it has none, the draw works as today, with style as
   text only. Stage 41 does not add a way to set anchors.
3. PD reference images (#1000) are sent with Prop Designer's reference labelling, not "strict
   visual continuity".
4. Genre in the prompt is the work genre picked at project creation or in `id-converter`
   (`pipelineSettings.genreHint`, a `WORK_GENRES` id such as `romance_fantasy`), written as English
   words. When it is unset, it falls back to `Modern`.
5. An item prompt contains `Style:` once. A character prompt carries the style text when no
   anchors are sent.
6. Everything from #1000 still holds: an edited prompt is sent as typed, an unedited prompt follows
   description edits, references are sent, and `sheetDrawnAt` is stamped so direction sees the
   redraw.
7. A draw survives a reload: if the PD starts a draw and refreshes, the sheet still lands on the
   row.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video, both RC3 project types (the shared `RC3_STAGES`).
- Stages: `rc3-sheets`. `rc3-direction` reads the sheet and `sheetDrawnAt`, but its behaviour does
  not change.
- Backend: `prop_design_sheet` job type and its handler, route `/prop-design-jobs`. Note: on
  completion the worker updates `projects/{id}/mithril/propDesignerResult.props[]`, a legacy
  array. The live prop doc (`projects/{id}/propDesigner/settings/props/{propId}`, which RC3 reads)
  is written by Prop Designer's frontend (`PropListView`) when it sees the job finish. RC3 cannot
  rely on Prop Designer being mounted.
- Data: reads `projects/{id}/settings/pipeline.genreHint`; prop docs under `propDesigner/settings/props`. Existing RC3 sheets must still load; no
  migration.
- Prompts: none expected. Template text is unchanged; only the genre value and the appended
  `Style:` change at the call site.

## Constraints

- Cost per draw must not change silently. The worker's head-crop pass is gated by
  `head_crop_pass_enabled`, default OFF; the style-consistency score runs only when anchors are
  sent.
- Must follow the orchestrator hook pattern (initial snapshot race, jobs lost on navigation).
- Must not change Prop Designer's behaviour for A projects.
- Sandbox first.

## Out of scope

- Background sheets (`/api/generate_bg_sheet/generate-image`, z-image-turbo).
- A way to set style anchors in RC3 (follow-up #1002).
- Rewording the character or item templates.

## Measurement

- Before/after on one sandbox RC3 character: the worker log shows `Adding layout page` and, where
  the project has anchors, `Adding N style anchor(s)`. The legacy route logs neither.
- Style anchors: no sandbox RC3 project has any so far (Rafi, 2026-11-04). Outcome 2 therefore
  changes nothing today; it only keeps RC3 in step with Prop Designer if a project gets a style
  profile later. Style in RC3 stays text only in practice.
- No baseline for sheet quality (grid rate, style match) on RC3. Not a gate for this change.

## Open questions

- Is the plain English form of the work genre id good enough as the prompt word, or does it need
  its own wording per genre? (Prop Designer's genre picker is a separate vocabulary.) (Owner: PD)
- Should RC3 keep the head-crop pass when the deploy flag is on? (Owner: PD)
