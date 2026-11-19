# Spec: RC3 sends an item as a character sheet

- **Issue:** #1039 (sub-issue of #979)
- **Intent:** `intent.md` (accepted 2026-11-19)
- **Status:** accepted
- **Date:** 2026-11-19

## 1. Summary

One rule, applied everywhere RC3 reads a beat's `actor_refs` or a character prop: **an ID that
starts with `I_` is an item, never a character.** The sheets step lists it as an item row,
"missing" lists it as a missing item, the direction links it to its `ITEM:` asset, `build_assets`
never makes a `CHAR:I_…` asset, and a dialogue line spoken by an item is not voiced. No prompt
change, no gate, no data cleanup.

Facts this rests on (code read 2026-11-19):

1. The script model does put items in `actor_refs`: in project `nlfRNvVcy4gqz2V8fUke` beat
   `S05_B02` lists `I_PAPER_NOTE` there (#1037 spec, fact 1), and `rc3_scene_text.item_for`
   (`rc3_scene_text.py:79`) relies on it.
2. Frontend `scriptRefs` (`Rc3Script/utils/sheets.ts:166`) puts every actor ref in `characters`;
   `buildRc3SheetRows` makes a character row for each, and "create entries"
   (`useRc3Sheets.ts:232`) writes `category: 'character'` for a character row. This is the only
   RC3 writer of a `category: character` prop with a glossary ID as its name.
3. `build_assets` (`rc3_direction.py:144`) makes `CHAR:{name}` from any drawn
   `category: character` prop. Item assets are built from glossary item IDs
   (`firestore.py:2290`), so `ITEM:I_PAPER_NOTE` also exists.
4. `link_asset_ids` (`rc3_direction.py:408`) looks every actor ref (beat `actor_refs` + shot
   `acting[].actor_ref`) up only in the character index; items are linked only through
   `sourceItemRefs`. So an item named only in `actor_refs` today links as `CHAR:` or not at all.
5. `missing_entities` (`rc3_direction.py:446`) and its frontend mirror `rc3MissingSheets`
   (`rc3Runs.ts:330`) report an actor ref with no character sheet as a missing **character**,
   and missing characters hold an automatic Direction start (`auto_start_blockers`, #1025).
6. `shot_lines` (`rc3_dialogue.py:70`) treats a dialogue beat's single actor ref as its speaker,
   whatever its prefix; an item would be voiced from the gender hash and could take the lip-sync
   path. Frontend mirror: `shotSpeakers` (`DialogueFitPanel.tsx:22`).
7. A direction pins each sheet by doc ID (`sheetPin`). The old `character` doc stays (intent Q3),
   so its pin does not change and no existing direction goes stale (`direction_sheets_current`,
   `rc3_direction.py:262`).

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **One rule, one helper per side.** Backend `rc3_direction.is_item_ref(ref)`: `str(ref).strip().startswith("I_")`. Frontend `isRc3ItemRef` in a new `src/lib/rc3/refs.ts`. `rc3_scene_text` and `src/lib/rc3/sceneText.ts` reuse them instead of their own prefix checks. | Glossary prefixes are the only kind signal (intent constraint). One definition so the sides cannot drift. |
| D2 | **`build_assets` never makes `CHAR:I_…`.** `_is_character_sheet` is false for an item name, so `sheet_exists("character", "I_…")` is false too. Frontend `sheetExists` mirror gets the same check. | Fact 3. Fixes old projects on their next Direction run with no cleanup (intent outcome). |
| D3 | **Linking.** In `link_asset_ids` an item actor ref (beat or `acting`) is looked up in the prop (`ITEM:`) index; other refs stay on the character index. Order of `asset_ids` unchanged: characters and items as met, then the background. | Fact 4: the note reaches the shot as its one `ITEM:` asset even when only `actor_refs` names it. |
| D4 | **Missing.** `missing_entities` puts an item actor ref with no item sheet under `items` (when `item_refs` is given; else it is dropped), never under `characters`. So it never holds an automatic start (#1025 D1: items never do). `rc3MissingSheets` drops item refs from `characters`. | Fact 5. |
| D5 | **Sheets step.** `scriptRefs` sends item actor refs to `items` (reached, first-seen order with the `sourceItemRefs` items), not `characters`. Rows, glossary gaps and "create entries" follow, so a missing item doc is created as `category: 'object'`. | Fact 2: removes the only writer of the wrong doc. |
| D6 | **Item speaker = not heard.** `shot_lines` skips a dialogue beat whose speaker is an item: no TTS, no lip-sync, no mux, not measured for fit. A shot whose only line is an item's has mode `None` (silent, as a no-dialogue shot). `shotSpeakers` skips it too. `spoken_line` / `rc3SpokenLine` are **unchanged**, so no clip goes stale from this change. | Intent Q2. Keeping the recorded spoken line identical avoids staling every clip of such a shot for no visible reason. |
| D7 | **No gate.** Runs with no `I_` actor ref give byte-identical assets, links, missing lists and lines. | A bug fix whose only effect is on the broken case; a default-OFF gate would keep the bug in prod. |
| D8 | **Old data untouched.** `category: character` docs with `I_` names stay and are ignored (D2, D5). Directions made before the fix keep their `CHAR:I_…` asset until the PD runs Direction again; they are not staled (fact 7). | Intent Q3 and outcome ("on their next Direction run"). |

## 3. Requirements

- R1 `build_assets` with a drawn `category: character` prop named `I_PAPER_NOTE` gives no `CHAR:I_PAPER_NOTE`; the object prop still gives `ITEM:I_PAPER_NOTE`.
- R2 A shot whose beat lists `I_PAPER_NOTE` in `actor_refs` (or `acting`) gets `ITEM:I_PAPER_NOTE` in `asset_ids`, and no `CHAR:` for it.
- R3 `missing_entities` / `rc3MissingSheets` never list an `I_` ID under characters; an automatic start is not held by one.
- R4 The sheets step shows `I_PAPER_NOTE` as an item row (reached), no character row; "create entries" writes `category: 'object'` for it.
- R5 A dialogue beat spoken by an item produces no line in `shot_lines`; `spoken_line` is unchanged.
- R6 Runs with no `I_` actor ref: all of the above byte-identical to today.

## 4. Data

No new fields, no migration, no writes to existing docs. Old runs, directions, prop docs load
unchanged.

## 5. Design

### 5.1 Backend
- `app/core/rc3_direction.py`: `is_item_ref`; `_is_character_sheet` (D2); `link_asset_ids` (D3); `missing_entities` (D4).
- `app/core/rc3_dialogue.py`: `shot_lines` skip (D6).
- `app/core/rc3_scene_text.py`: use `is_item_ref` (no behavior change).

### 5.2 Frontend
- New `src/lib/rc3/refs.ts`: `isRc3ItemRef`.
- `Rc3Script/utils/sheets.ts`: `scriptRefs` (D5).
- `services/firestore/rc3Runs.ts`: `sheetExists` (D2), `rc3MissingSheets` (D4).
- `Rc3Script/components/DialogueFitPanel.tsx`: `shotSpeakers` (D6).
- `src/lib/rc3/sceneText.ts`: use `isRc3ItemRef`.

## 6. Tests

- `test_rc3_direction_core.py`: R1 (two docs, one each category), R2 (beat and `acting` ref), R3, R6 (fixture with no `I_` ref unchanged).
- `test_rc3_dialogue.py`: R5 (item-only shot → mode `None`; item line beside a character line → lipsync for the character, item line absent; `spoken_line` equal before/after).
- Shared fixture `rc3_missing_sheet_cases.json` gains an `I_` actor case, run by pytest and vitest (backend/frontend parity).
- `sheets.test.ts`: R4 (item actor ref → item row, no character row, existing `I_` character doc ignored).
- `DialogueFitPanel` / `rc3Runs` tests: `shotSpeakers` skips the item; `rc3MissingSheets` R3.

## 7. Risks and proof

| Risk | Mitigation |
|---|---|
| A real character glossary ID starting with `I_` | Glossary IDs are typed by prefix (`C_`, `I_`, `L_`); a character never gets `I_` |
| Old directions keep sending `CHAR:I_…` | Intended (D8); a new Direction run fixes it, PD decides when |
| An item shot loses its only line silently | Intended (intent Q2); #1037 shows the written text on screen |
| Item linked by D3 pushes a shot over `REFERENCE_LIMIT` | It replaces the `CHAR:` it had, so the count does not grow; a shot that had none gains one and goes through the existing limit handling |

Proof on sandbox: copy of project `nlfRNvVcy4gqz2V8fUke`, run `9b6e09e4`: sheets step shows no
character row for `I_PAPER_NOTE`; a new Direction run has no `CHAR:I_PAPER_NOTE` asset and
`S04_SH05` / `S05_SH01` use `ITEM:I_PAPER_NOTE`; the clip prompt says `(item sheet)`.

## 8. Out of scope

Prompt changes, deleting or hiding the old docs, staling existing directions, other prefixes
(`L_` in `actor_refs`), the storyboard per-shot missing check (`rc3_storyboard.py:192`, already
keyed on `entity_ref`, correct once D2 holds).

## 9. Open questions

None.
