# Intent: RC3 projects have no way to set style anchors

- **Author:** Rafi Ramadhan
- **Issue:** #1002 (part of #979; follows #1001 sheet draw path, depends on it)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-04

## Problem

A project's style anchors are 2–4 finished images that define its visual style (line weight,
colouring, shading, palette). They live in `projects/{id}/propDesigner/settings.styleProfile`
(`anchors`, `styleRules`, `styleKeyword`, `version`). The Prop Designer submit route reads them on
every character and item draw and sends them as `style_anchor_urls`
(`src/app/api/prop-design/orchestrator/submit/route.ts:100`). The worker labels them as style-only
references (`providers/image/gemini.py:190`, log line `Adding N style anchor(s)`) and scores the
result against them using `style_rules`.

The only place to set them is `StyleProfilePanel`, inside Prop Designer's advanced settings
(`PropDesigner/index.tsx`). Uploads go through `/api/prop-design/style-anchors/upload`.

RC3 projects (`text-to-video-rc3`, `webnovel-trailer-rc3`) have no Prop Designer stage
(`RC3_STAGES` in `projectTypes.ts`), so the PD can't set anchors. **No sandbox RC3 project has any
(2026-11-04, per the issue).** Since #1001, `rc3-sheets` draws go through the same route, so they
would send anchors if any existed. Until then, RC3 style is one line of text after a roughly
2,000-character layout prompt. The PD's per-row reference images (#1000) are the only image-level
style signal, and they also carry the character's look.

## Proposed outcome

On sandbox, in an RC3 project:

1. The PD can set, view and change the project's style anchors and style rules from the top of
   `rc3-sheets`, without opening Prop Designer.
2. RC3 and Prop Designer share one `styleProfile` per project. A change made in either place shows
   in the other.
3. Once anchors are set, every character and item draw in `rc3-sheets` sends them, and the worker
   log shows `Adding N style anchor(s)`.
4. With no anchors set, draws behave as they do today.
5. Style text is unchanged either way. Character prompts keep their `Style: <text>` line (#1001)
   and item prompts keep their template's own `Style:` slot. This matches Prop Designer, which
   always sends style text (`route.ts:155-161`), with or without anchors.

## Affected users and systems

- Users: PD.
- Pipelines and project types: text-to-video; `text-to-video-rc3`, `webnovel-trailer-rc3`.
- Stages: `rc3-sheets` only.
- Backend: none expected. The `prop_design_sheet` job already reads `style_anchor_urls` and
  `style_rules`.
- Data: `propDesigner/settings.styleProfile`, an existing field that RC3 starts writing too. No
  migration. Projects without a profile must keep loading and drawing.
- Prompts: none. Style text is unchanged.

## Constraints

- One store. RC3 does not get a copy of the profile.
- An anchor change raises no stale signal and no notice. Sheets already drawn keep their old style
  until the PD redraws them. A redraw stamps `sheetDrawnAt`, and direction goes stale through the
  existing #1000 path.
- Saving the profile from RC3 must not break Prop Designer's style. `saveStyleProfile`
  (`propDesigner.ts:91`) replaces the whole `styleProfile`. Prop Designer's working keyword lives in
  `settings.styleKeyword`, which a profile save doesn't touch, and nothing reads
  `styleProfile.styleKeyword` (grep, 2026-11-04).
- Sandbox first.

## Out of scope

- Frames. They inherit style through the sheet images (`rc3_frame_generation.py` loads them through
  the direction's `assetSources`). Measure frame drift before changing anything there.
- Backgrounds. They are drawn by `/api/generate_bg_sheet/generate-image`, which takes no anchors.
- Setting anchors at project creation or in the script step.
- Picking anchors from sheets or frames already drawn in the project.
- Marking sheets stale or auto-redrawing them when anchors change.
- Dropping style text when anchors are sent.
- The worker's negative-reference step reads `job.provider_id` (default WaveSpeed) while the
  provider is forced to Gemini, so failed style attempts are never sent back as negatives
  (`prop_design_sheet_generation.py:290`). Filed as #1003.

## Measurement

No baseline: no RC3 project has anchors. Proof is pass/fail:

- In a sandbox RC3 project, set anchors, then draw one character and one item. The worker log shows
  `Adding N style anchor(s)` for both, and the drawn sheets follow the anchor style (PD eyeball).
- Set anchors in RC3 and read the same project's `propDesigner/settings.styleProfile`: same
  document, version bumped. Change them through Prop Designer and see the change in RC3.
- Clear the anchors and draw again: the draw works as before #1002.

## Decisions (2026-11-04)

- **`styleProfile.styleKeyword` on an RC3 save:** write the RC3 style text, the same value the
  sheets step sends as `Style:` (project style, else the brief). The copy then says what RC3 draws
  with. Rafi.
- **Anchor source:** upload from disk only, through the existing `StyleProfilePanel` (max 4). No
  picking from drawn sheets: an anchor-less AI draw would become the style reference, and sheets are
  labelled layout pages. Revisit as a later child if the PD asks, once this shows whether anchors
  move sheet style. Rafi; PD may still push back.

## Open questions

None.
