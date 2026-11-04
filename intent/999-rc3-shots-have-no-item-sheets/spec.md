# Spec: Give RC3 shots the item sheets their source paragraphs tag

- **Issue:** #999 (child 6 of epic #979, follow-up to #991)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-03

Sandbox only, behind the RC3 kill-switch (`RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`). Additive:
A's stages, RC3 prompt text and the RC3 package (`app/prompts/rc3/`) don't change.

---

## 1. Summary

When the RC3 script job finishes, the server records which glossary item IDs each source
paragraph tags. The sheets step turns the items the approved script's beats reach into rows,
creates object props named by the item ID and draws them with A's object-sheet prompt. The
direction job adds those props to its asset snapshot as `kind: "prop"` assets and links each
shot to the items its beats' paragraphs tag. Clips carry them because the video plan already
copies a shot's `asset_ids`; frames carry them when prompt 05 keeps them, as it does for
characters today.

What the code showed:

1. **The script job splits paragraphs and throws them away.** `rc3_script_generation.py:95`
   calls `split_paragraphs(text)` (blank-line split, ids `P0001`…, `rc3_script.py:26`) and
   loads the glossary (`:97`); the run keeps only `source.s3Key` / `paragraphCount`. The edit
   route re-downloads and re-splits (`rc3_script_jobs.py:154`).
2. **Beats point at paragraphs.** Each beat has required `source_refs`
   (`adaptation.schema.json:128,151`); a shot claims beats through `primary_beat_ids`.
3. **The asset snapshot is taken at direction submit.** `create_rc3_direction_job` calls
   `build_assets(list_character_props, list_backgrounds)` and `missing_entities(script,
   assets)` (`firestore.py:2135-2139`); the handler links `asset_ids` with `link_asset_ids`
   (`rc3_direction_generation.py:115`). `list_character_props` filters
   `category == "character"` in the query (`firestore.py:5702`).
4. **RC3 already has a kind for items.** `assets.schema.json` `kind` is `character` / `prop` /
   `background`. `check_direction` only checks shot ids against the asset id list.
5. **Clips copy shot asset IDs; frames don't.** `build_plan` sets `reference_ids =
   shot.asset_ids` (`rc3_video.py:114`), checked against limit 8 by `check_plan`. A frame's
   `asset_ids` are 05's own choice, checked as a subset of the shot's
   (`FRAME_ASSET_NOT_IN_SHOT`) and against limit 10 (`REFERENCE_LIMIT`,
   `rc3_storyboard.py:104-108`). 05 is told to tie appearance to the approved assets and keep
   needed references, and to return `review` rather than drop any over the limit
   (`05_storyboard.txt`). The PD can't edit frame `asset_ids` (#997 is text only).
6. **References need no new code.** `frame_request` and `clip_request` read `assetSources[id]`
   for any asset id; `_ROLE_BY_SHEET_TYPE["prop"]` is `"sheet"`. #996's shot editor allows any
   id from the snapshot (`apply_shot_edit`, `asset_ids_allowed`).
7. **A's object prompt exists.** `getObjectDesignSheetPrompt({name, description}, genre,
   style)` (`PropDesigner/types.ts:260`), used by Prop Designer for `category: "object"`. The
   sheets step already draws characters through `/api/generate_prop_sheet/generate-image`
   and `updatePropDesignSheetImage` (`useRc3Sheets.ts`).

---

## 2. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Confirmed by Rafi 2026-11-03. D5 differs from the first draft (items before the background, not after). D7 and D8 restate intent answers from 2026-11-02.* | | |
| D1 | Where the match lives | The script job writes `sourceItemRefs: { [paragraphId]: string[] }` on the run doc right after it splits the text: for each paragraph, the glossary `ITEM` variant IDs it tags, in order of first occurrence. Paragraphs with none are left out. Written on every script job, including `blocked` runs. | Fact 1: the job already holds the paragraphs and glossary; storing the match once means the frontend never re-splits (intent outcome 3). It's per paragraph, so script edits that change `source_refs` stay valid. |
| D2 | Match rule | An item ID matches where it is not preceded or followed by `[A-Za-z0-9_]`. IDs tried longest first, so `I_SWORD_BROKEN` never also counts as `I_SWORD`. Glossary item IDs only; no names, no story-pack `entities`. | Intent: tags are followed by Korean particles, so `\b` fails. The extra "not preceded" guard costs nothing. |
| D3 | A beat's items | The union of `sourceItemRefs[p]` over the beat's `source_refs`, in `source_refs` order, then each paragraph's order, de-duplicated. | Intent: paragraph-level, coarse on purpose. |
| D4 | Item sheets | An object prop (`category: "object"`) whose `name` is the item ID and which has a `designSheetImageRef`. Only items some approved-script beat reaches count; other object props are ignored. Asset: `{asset_id: "ITEM:" + id, entity_ref: id, state_ref: id, kind: "prop", description, design_origin: "test_design", source_refs: []}`; `assetSources[...]` `sheetType: "prop"`. | Intent: A's display-named props don't match. Restricting to the script's items keeps unrelated A objects out of the asset list 05 sees. `test_design` matches characters (#981). |
| D5 | Shot linking | `link_asset_ids` order: characters (as today), then the item assets of the shot's `primary_beat_ids` (D3 order), then the scene background. De-duplicated. | Rafi 2026-11-03: groups held objects next to their holders. The background moves one reference slot later per item. The plan checks whether anything in the RC3 clip path (06's prompt, `clip_request`) depends on slot position. `acting` and the scene have no paragraph link. |
| D6 | Frames | 05's frame `asset_ids` are not overridden. A frame gets an item reference when 05 keeps it. The storyboard page already lists each frame's references. | Same as characters today (fact 5). Forcing them in would rewrite 05's output, and the package rule is to use RC3 as delivered. **Changes intent outcome 2 for frames:** the clip side is guaranteed, the frame side is measured. |
| D7 | Over the limit | No change. Clips: `check_plan` `REFERENCE_LIMIT` (8). Frames: 05 returns `review`, and `check_frames` reports `REFERENCE_LIMIT` (10). Nothing is trimmed. | Intent outcome 4. |
| D8 | Missing list | `missing` gains `items`: script items (D3, over all beats) with no item asset, first-seen order. Shown with the other missing lists; never blocks. Frontend reads `missing.items ?? []`. | Intent outcome 5; old directions have no key. |
| D9 | Sheets step | `scriptRefs` also returns items (D3 over all beats, first-seen order) when the run has `sourceItemRefs`. One row per item ID, kind `item`, listed after backgrounds. Label and description come from the glossary variant, else the ID / "". **Create entries** writes `{name: id, category: 'object', description}`. **Draw** uses `getObjectDesignSheetPrompt({name: label, description}, DEFAULT_GENRE, style)` with the same route, upload and writer as character rows. | Fact 7: A's item prompt unchanged, same keys `build_assets` reads. |
| D10 | Old runs and directions | A run with no `sourceItemRefs` lists no item rows and links no items. A direction made before this change keeps its snapshot. No backfill. | Intent constraints. To get items, make a new script run. |

---

## 3. Requirements

- R1. A new RC3 script job stores `sourceItemRefs` (D1, D2) on the run. Run digests,
  `views.scriptDigest` and approvals are unaffected.
- R2. On an approved run that has `sourceItemRefs`, the sheets step lists one item row per
  item its beats reach (D9), after character and background rows, with drawn / not drawn.
- R3. Create entries makes the missing item props without duplicating existing ones. Draw
  writes `designSheetImageRef` and `designSheetPrompt` the way character rows do.
- R4. A direction submitted after that has an `ITEM:` asset and an `assetSources` entry for
  every drawn item prop the script reaches (D4), and no others.
- R5. Every shot's `asset_ids` = characters, then its items, then background (D5). `check_direction`
  passes on them.
- R6. The video plan's `reference_ids` for a shot include its item assets. The clip request
  sends their sheets after the start frame, as for characters.
- R7. Frame requests include an item sheet whenever the frame's `asset_ids` hold the item (no
  new code, fact 6).
- R8. Direction's missing list shows items with no sheet (D8).
- R9. Runs without `sourceItemRefs` and directions without `missing.items` load and render as
  today.
- R10. Nothing changes in A's Prop Designer, IdConverter, any prompt text or `app/prompts/rc3/`.

---

## 4. Data

| Where | Field | Content |
|---|---|---|
| `projects/{id}/rc3Runs/{runId}` | `sourceItemRefs` (new, optional) | `{ "P0007": ["I_DRAGON_HEART_PRESENT"], ... }` |
| `.../directions/{directionId}` | `assets[]` | may hold `kind: "prop"` entries with `asset_id` `ITEM:<id>` |
| | `assetSources` | `ITEM:<id>` → `{ sheetType: "prop", docId, name, imageRef }` |
| | `missing.items` (new, optional) | `[id]` |
| `projects/{id}/propDesigner/settings/props/{propId}` | (existing) | item entries: `category: "object"`, `name` = item ID |

`Rc3Run.sourceItemRefs?: Record<string, string[]>` and `Rc3Direction.missing.items?: string[]`
in `types.ts`.

---

## 5. Design

### 5.1 Backend

- `app/core/rc3_script.py`: `item_refs_by_paragraph(paragraphs, glossary) -> dict[str,
  list[str]]` (D1, D2), using `glossary_entries` with `type == "ITEM"`. Pure.
- `rc3_script_generation.py`: compute it after `split_paragraphs` and write it with the
  existing first `recorder.update`.
- `app/core/rc3_direction.py`:
  - `beat_items(script, item_refs) -> dict[beat_id, list[str]]` (D3).
  - `build_assets(props, backgrounds, items=())`: the new third argument is the script's item
    IDs. Object props whose `name` is in it and that have an image become `ITEM:` assets (D4).
    `items` defaults to empty, so current calls and tests behave as before.
  - `link_asset_ids(direction, script, assets, item_refs=None)` inserts items between
    characters and the background (D5). With `item_refs=None` the output is unchanged.
  - `missing_entities(script, assets, item_refs=None)` adds `items` only when `item_refs` is
    given (D8).
- `firestore.py`: `list_object_props(project_id)` (`category == "object"`, read only).
  `create_rc3_direction_job` passes object props and the run's `sourceItemRefs` (or `{}`). The
  direction handler passes `run.get("sourceItemRefs")` to `link_asset_ids`.
- No new job type, route or prompt.

### 5.2 Frontend

- `utils/sheets.ts`: `Rc3SheetKind` gains `'item'`; `scriptRefs(script, sourceItemRefs)`
  returns `items` too; `buildRc3SheetRows` takes `sourceItemRefs` and adds item rows matched
  against `category === 'object'` props by `name` (same pick rule as characters).
- `hooks/useRc3Sheets.ts`: pass `run.sourceItemRefs`; create entries makes `object` props for
  item rows; `drawItem` uses `getObjectDesignSheetPrompt`, otherwise the same as
  `drawCharacter`.
- `DirectionSection.tsx`: the missing block also shows `missing.items ?? []`.
- `Rc3SheetsStep.tsx`: item rows with an item label. New copy goes through `translations.csv`
  (Korean first) and typed `t()`.

---

## 6. Risks and proof

| Risk | Proof / handling |
|---|---|
| 05 drops item IDs from frames | D6: measured on the sandbox run (frames with an item in the shot vs in the frame). Clips are unaffected. If 05 drops them often, a follow-up decides whether to override. |
| Too many items push a shot over 8 (clip) | `check_plan` reports `REFERENCE_LIMIT` before any spend. Expected to be rare: the RC3 runs measured have 2–3 item tags over 18–29 beats. |
| Paragraph-level match tags items a beat doesn't show | Accepted (intent). The PD can remove the id in #996's shot editor. |
| A's object prompt draws poorly for RC3 | Same prompt A uses; PD redraws. Not a prompt change here. |
| Glossary changes after the script job | `sourceItemRefs` is a snapshot of the glossary at script time, the same as RC3 01's input. A new run picks up changes. |

Unit tests:
- `item_refs_by_paragraph`: particle-following tag, prefix collision (`I_SWORD` vs
  `I_SWORD_BROKEN`), ID inside a longer token, no items, non-item IDs ignored.
- `beat_items` ordering.
- `build_assets` with items: an object prop named by an item, an unrelated object prop, an
  undrawn item, the `items=()` default unchanged.
- `link_asset_ids` order and dedupe; `missing_entities` with and without `item_refs`.
- `check_direction` still passes on the package fixtures.
- Handler test: the script job writes `sourceItemRefs`.
- TS: `scriptRefs` and `buildRc3SheetRows` with items, and without `sourceItemRefs`; the hook
  creates an `object` prop for an item row; `DirectionSection` with and without
  `missing.items`.
- Gates: tsc, `npm run lint` exit code, vitest, pytest, `i18n:generate -- --check`.

Done (intent measurement), on sandbox `mJAIrIoSgLEMrrXw3yvl`, a new script run:
- the run has `sourceItemRefs` with its tagged items;
- the sheets step lists them, and they are created and drawn;
- the direction snapshot holds their `ITEM:` assets, and the shots whose beats reach those
  paragraphs have them in `asset_ids`;
- the video plan's `reference_ids` carry them;
- frame coverage is reported as a number (shots with an item vs frames that kept it).

Clip generation itself is not needed for Done: `reference_ids` and the clip request show the
references before spend.

---

## 7. Open questions

- ~~D1–D10~~ Confirmed 2026-11-03. D6 narrows intent outcome 2 for frames to "when 05 keeps
  it"; the intent is updated to match.
