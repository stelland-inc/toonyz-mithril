# Spec: Give RC3 shots the item sheets their source paragraphs tag

- **Issue:** #999 (child 6 of epic #979, follow-up to #991)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (revised 2026-11-03, see §8)
- **Date:** 2026-11-03

Sandbox only, behind the RC3 kill-switch (`RC3_ENABLED` / `NEXT_PUBLIC_RC3_ENABLED`). Additive:
A's stages, RC3 prompt text and the RC3 package (`app/prompts/rc3/`) don't change.

---

## 1. Summary

The sheets step lists every glossary item, the way A's Prop Designer lists every glossary ID,
creates object props named by the item ID and draws them with A's object-sheet prompt. The
direction job adds every drawn item to its asset snapshot as a `kind: "prop"` asset. When the
RC3 script job finishes, the server records which glossary item IDs each source paragraph
tags; the direction job links each shot to the items its beats' paragraphs tag. Any other
item the PD adds to a shot by hand in #996's shot editor, which already accepts any snapshot
asset id. Clips carry items because the video plan already copies a shot's `asset_ids`;
frames carry them when prompt 05 keeps them, as it does for characters today.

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
8. **Prop Designer lists every glossary ID and finds clips by the ID only**
   (`PropDesigner/index.tsx:860-939`). Every glossary variant ID (plus manual IDs) is a row,
   even with 0 occurrences. An occurrence is `combinedText.includes(id)` over A's own
   LLM-written clip text, never the novel. It works because A's prompts write IDs into clip
   text.
9. **Plain-word mentions are the common case, not the exception.** Sandbox
   `lsDXsBDtsNpV0HLEfMuB` part 2 (run `c7f96147`): `I_CAKE_HOMEMADE` is tagged only in the
   part's synopsis header (P0159: `제목: … 줄거리: …`), which no beat cites. The story text says
   `케이크` untagged in 8 paragraphs; beats S02_B01/B02/B04 cite 4 of them and write `케이크` in
   their text. RC3 beats have no item field. So neither the source nor RC3's output carries
   the ID there, and the glossary has no alias field to match plain words with.

---

## 2. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Confirmed by Rafi 2026-11-03. D5 differs from the first draft (items before the background, not after). D7 and D8 restate intent answers from 2026-11-02.* | | |
| D1 | Where the match lives | The script job writes `sourceItemRefs: { [paragraphId]: string[] }` on the run doc right after it splits the text: for each paragraph, the glossary `ITEM` variant IDs it tags, in order of first occurrence. Paragraphs with none are left out. Written on every script job, including `blocked` runs. | Fact 1: the job already holds the paragraphs and glossary; storing the match once means the frontend never re-splits (intent outcome 3). It's per paragraph, so script edits that change `source_refs` stay valid. |
| D2 | Match rule | An item ID matches where it is not preceded or followed by `[A-Za-z0-9_]`. IDs tried longest first, so `I_SWORD_BROKEN` never also counts as `I_SWORD`. Glossary item IDs only; no names, no story-pack `entities`. | Intent: tags are followed by Korean particles, so `\b` fails. The extra "not preceded" guard costs nothing. |
| D3 | A beat's items | The union of `sourceItemRefs[p]` over the beat's `source_refs`, in `source_refs` order, then each paragraph's order, de-duplicated. | Intent: paragraph-level, coarse on purpose. |
| D4 | Item sheets | *Revised 2026-11-03.* An object prop (`category: "object"`) whose `name` is a glossary `ITEM` variant ID and which has a `designSheetImageRef`. Every such item counts, whether or not a beat reaches it; object props named by anything else are ignored. The direction submit reads the project glossary for the ID set. Asset: `{asset_id: "ITEM:" + id, entity_ref: id, state_ref: id, kind: "prop", description, design_origin: "test_design", source_refs: []}`; `assetSources[...]` `sheetType: "prop"`. | Fact 9: an item the tags don't reach must still be in the snapshot, or the PD can't add it to a shot. The glossary filter keeps A's display-named objects out, as before. `test_design` matches characters (#981). |
| D5 | Shot linking | `link_asset_ids` order: characters (as today), then the item assets of the shot's `primary_beat_ids` (D3 order), then the scene background. De-duplicated. | Rafi 2026-11-03: groups held objects next to their holders. The background moves one reference slot later per item. The plan checks whether anything in the RC3 clip path (06's prompt, `clip_request`) depends on slot position. `acting` and the scene have no paragraph link. |
| D6 | Frames | 05's frame `asset_ids` are not overridden. A frame gets an item reference when 05 keeps it. The storyboard page already lists each frame's references. | Same as characters today (fact 5). Forcing them in would rewrite 05's output, and the package rule is to use RC3 as delivered. **Changes intent outcome 2 for frames:** the clip side is guaranteed, the frame side is measured. |
| D7 | Over the limit | No change. Clips: `check_plan` `REFERENCE_LIMIT` (8). Frames: 05 returns `review`, and `check_frames` reports `REFERENCE_LIMIT` (10). Nothing is trimmed. | Intent outcome 4. |
| D8 | Missing list | `missing` gains `items`: script items (D3, over all beats) with no item asset, first-seen order. Shown with the other missing lists; never blocks. Frontend reads `missing.items ?? []`. | Intent outcome 5; old directions have no key. |
| D9 | Sheets step | *Revised 2026-11-03.* One row per glossary `ITEM` variant ID, kind `item`, listed after backgrounds, as Prop Designer lists every glossary ID (fact 8). Order: items the script's beats reach (D3 over all beats, first-seen order) first, then the other glossary items in glossary order. Each row shows whether the script reaches it. No manual IDs. Label and description come from the glossary variant, else the ID / "". **Create entries** writes `{name: id, category: 'object', description}` for every listed item without a prop. **Draw** uses `getObjectDesignSheetPrompt({name: label, description}, DEFAULT_GENRE, style)` with the same route, upload and writer as character rows. | Fact 9: the reach filter hid the cake. Reached-first keeps the likely items on top. Fact 7: A's item prompt unchanged, same keys `build_assets` reads. |
| D10 | Old runs and directions | *Revised 2026-11-03.* Item rows come from the glossary, so every run lists them. A run with no `sourceItemRefs` marks none as reached and links no items automatically; its drawn items still enter a new direction's snapshot (D4), so the PD can add them by hand. A direction made before this change keeps its snapshot. No backfill. | Same rule for old and new runs; only automatic linking needs the stored match. |
| D11 | Items no tag reaches | *Added 2026-11-03.* No automatic linking beyond D3/D5: no plain-word or name matching, no prompt change. The PD adds the item to the shots that show it in #996's shot editor (`apply_shot_edit` already allows any snapshot asset id, `rc3_direction_jobs.py:151`). | Fact 9: the glossary has no aliases and RC3 writes no item IDs. Prop Designer also links only by exact ID (fact 8). A name rule would be a guess. |

---

## 3. Requirements

- R1. A new RC3 script job stores `sourceItemRefs` (D1, D2) on the run. Run digests,
  `views.scriptDigest` and approvals are unaffected.
- R2. On an approved run, the sheets step lists one item row per glossary item (D9), after
  character and background rows, reached items first, with drawn / not drawn and reached /
  not reached.
- R3. Create entries makes the missing item props without duplicating existing ones. Draw
  writes `designSheetImageRef` and `designSheetPrompt` the way character rows do.
- R4. A direction submitted after that has an `ITEM:` asset and an `assetSources` entry for
  every drawn object prop named by a glossary item (D4), and no others.
- R5. Every shot's `asset_ids` = characters, then its items, then background (D5). `check_direction`
  passes on them.
- R6. The video plan's `reference_ids` for a shot include its item assets. The clip request
  sends their sheets after the start frame, as for characters.
- R7. Frame requests include an item sheet whenever the frame's `asset_ids` hold the item (no
  new code, fact 6).
- R8. Direction's missing list shows items with no sheet (D8).
- R9. Runs without `sourceItemRefs` list item rows with none reached (D10) and link no items
  automatically; directions without `missing.items` load and render as today.
- R10. Nothing changes in A's Prop Designer, IdConverter, any prompt text or `app/prompts/rc3/`.
- R11. The PD can add any snapshot item to a shot in #996's shot editor, and the clip plan then
  carries it (D11; no new code expected, a test proves it).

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
  - `build_assets(props, backgrounds, items=())`: the new third argument is the glossary's item
    IDs (revised: was the script's). Object props whose `name` is in it and that have an image
    become `ITEM:` assets (D4). `items` defaults to empty, so current calls and tests behave as
    before.
  - `link_asset_ids(direction, script, assets, item_refs=None)` inserts items between
    characters and the background (D5). With `item_refs=None` the output is unchanged.
  - `missing_entities(script, assets, item_refs=None)` adds `items` only when `item_refs` is
    given (D8).
- `firestore.py`: `list_object_props(project_id)` (`category == "object"`, read only).
  `create_rc3_direction_job` reads the project glossary (`load_id_converter_doc`, as the script
  job does) for its `ITEM` IDs; when there are any, it reads object props and passes both to
  `build_assets`. It passes the run's `sourceItemRefs` to `missing_entities`. The direction
  handler passes `run.get("sourceItemRefs")` to `link_asset_ids`. A glossary with no items
  means no object read and the snapshot exactly as before #999.
- No new job type, route or prompt.

### 5.2 Frontend

- `utils/sheets.ts`: `Rc3SheetKind` gains `'item'`; `scriptRefs(script, sourceItemRefs)`
  returns the reached `items` too; `buildRc3SheetRows` takes `sourceItemRefs` and the glossary
  and adds one item row per glossary `ITEM` variant (reached first, then glossary order),
  matched against `category === 'object'` props by `name` (same pick rule as characters).
  `Rc3SheetRow` gains `reached?: boolean` for item rows.
- `Rc3SheetsStep.tsx`: item rows show a "not in script" mark when `reached` is false.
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
| Most items reach no shot automatically (fact 9) | Accepted (D11). The sheets step marks them "not in script"; the PD adds them per shot. Measured in Done: items linked automatically vs by hand. A follow-up can fix tagging upstream (IdConverter tags story text, not only the synopsis) or add item refs to RC3's output. |
| Many drawn glossary items in every snapshot | 05 sees more assets. Only drawn ones enter, and 05 may only use a shot's own ids in frames (`FRAME_ASSET_NOT_IN_SHOT`), so an unlinked item can't leak into a frame. |
| A's object prompt draws poorly for RC3 | Same prompt A uses; PD redraws. Not a prompt change here. |
| Glossary changes after the script job | `sourceItemRefs` is a snapshot of the glossary at script time, the same as RC3 01's input. A new run picks up changes. |

Unit tests:
- `item_refs_by_paragraph`: particle-following tag, prefix collision (`I_SWORD` vs
  `I_SWORD_BROKEN`), ID inside a longer token, no items, non-item IDs ignored.
- `beat_items` ordering.
- `build_assets` with items: an object prop named by an item, an unrelated object prop, an
  undrawn item, the `items=()` default unchanged.
- Direction submit: a drawn glossary item no beat reaches is in the snapshot; a glossary with
  no items reads no object props.
- Shot edit adds an unreached `ITEM:` id to a shot; `build_plan` then carries it (R11).
- `link_asset_ids` order and dedupe; `missing_entities` with and without `item_refs`.
- `check_direction` still passes on the package fixtures.
- Handler test: the script job writes `sourceItemRefs`.
- TS: `buildRc3SheetRows` lists every glossary item, reached first, `reached` set; without
  `sourceItemRefs` all rows are unreached; the hook
  creates an `object` prop for an item row; `DirectionSection` with and without
  `missing.items`.
- Gates: tsc, `npm run lint` exit code, vitest, pytest, `i18n:generate -- --check`.

Done (intent measurement), on sandbox `mJAIrIoSgLEMrrXw3yvl`, a new script run:
- the run has `sourceItemRefs` with its tagged items;
- the sheets step lists them, and they are created and drawn;
- the direction snapshot holds their `ITEM:` assets, and the shots whose beats reach those
  paragraphs have them in `asset_ids`;
- the video plan's `reference_ids` carry them;
- frame coverage is reported as a number (shots with an item vs frames that kept it);
- on `lsDXsBDtsNpV0HLEfMuB` part 2 (run `c7f96147`, no new script run needed): the cake row
  is listed, drawn, in the snapshot, and added by hand to the shots of S02_B01/B02/B04; the
  plan carries it. Report items linked automatically vs by hand.

Clip generation itself is not needed for Done: `reference_ids` and the clip request show the
references before spend.

---

## 7. Open questions

- ~~D1–D10~~ Confirmed 2026-11-03. D6 narrows intent outcome 2 for frames to "when 05 keeps
  it"; the intent is updated to match.
- Follow-up, not here: tag items in story text, not only the synopsis (IdConverter), or give
  RC3 beats item refs (prompt change). Either would make D11's hand step rare.

---

## 8. Revision 2026-11-03 (Rafi: "Prop Designer-style")

The first sandbox runs showed the tag-only reach rule hides most items (fact 9: the cake is
tagged only in the synopsis). Plain-word matching was rejected: the glossary has no aliases and
a name rule would guess. Changed: D4 (snapshot holds every drawn glossary item), D9 (sheets list
every glossary item, reached first), D10 (old runs list items too), new D11 (PD links unreached
items by hand), R2, R4, R9, new R11. Unchanged: D1–D3, D5–D8 (automatic linking and the missing
list still come only from tags). Already-built code from the first version stays; the plan
gets new steps for the deltas.
