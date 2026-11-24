# Plan: Give RC3 shots the item sheets their source paragraphs tag

Source: intent/999-rc3-shots-have-no-item-sheets/intent.md, spec.md
Issue: #999 (child 6 of #979)
Status: accepted (revised 2026-11-03 for spec §8: steps 10–16 replace the old 10–11)
Date: 2026-11-03

## Context
RC3 draws every recurring item (sword, orb, crown) from shot text alone, because `build_assets`
keeps only character props and the script has no item field. The item IDs are already in the
data: glossary `ITEM` variants, and bare `I_…` tags in the RC3 source text, which beats reach
through `source_refs`. The sandbox count shows 81 of 93 glossaries have items. The change: the
script job records which items each paragraph tags; the sheets step lists, creates and draws
them; the direction job puts them in the asset snapshot and in each shot's `asset_ids`
(characters → items → background). Clips get them through the existing plan. Frames get them
when 05 keeps them (D6). Sandbox only, no prompt change, no new job type.

Verified while planning: **nothing in the RC3 clip or frame path depends on reference
position.** `clip_request` sends `providerPrompt` as 06 wrote it, with no `{ID}` → "Image N"
binding. Seedance orders start frame + references through `ordered_references` (cap 9 =
1 + 8). `frame_request` order follows 05's frame `asset_ids`, and the frame prompt names no
slots. So D5's order is safe.

## Files that change

Backend (`mithril-backend/`)
| File | Change | Req |
|---|---|---|
| `app/core/rc3_script.py` | `item_refs_by_paragraph(paragraphs, glossary)` (D1, D2) | R1 |
| `app/workers/handlers/rc3_script_generation.py` | write `sourceItemRefs` in the first `recorder.update` (`:100`) | R1 |
| `app/core/rc3_direction.py` | `beat_items`; `build_assets(..., items=())` adds `ITEM:` / `kind:"prop"` assets; `link_asset_ids(..., item_refs=None)` inserts items between characters and background; `missing_entities(..., item_refs=None)` adds `items` | R4, R5, R8 |
| `app/services/firestore.py` | `Rc3RunService.list_object_props` (next to `list_character_props`, `:5694`); `create_rc3_direction_job` (`:2135`) passes object props + script items, and the run's `sourceItemRefs` to `missing_entities` | R4, R8 |
| `app/workers/handlers/rc3_direction_generation.py` | pass `run.get("sourceItemRefs")` to `link_asset_ids` (`:115`) | R5 |
| `tests/test_rc3_script_core.py`, `test_rc3_script_handler.py`, `test_rc3_direction_core.py`, `test_rc3_direction_handler.py`, `test_rc3_direction_route.py`, `test_rc3_video_core.py` | new cases (see Proof) | R1–R6 |

Frontend (`src/`)
| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3Run.sourceItemRefs?: Record<string,string[]>`; `Rc3Direction.missing.items?: string[]` | R9 |
| `components/Mithril/Rc3Script/utils/sheets.ts` | `Rc3SheetKind` + `'item'`; `scriptRefs(script, sourceItemRefs?)` returns `items`; `buildRc3SheetRows` adds item rows vs `category==='object'` props | R2 |
| `components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | pass `run.sourceItemRefs`; create `object` props; `drawItem` via `getObjectDesignSheetPrompt` (`PropDesigner/types.ts:260`), else as `drawCharacter` | R2, R3 |
| `components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | third `GROUPS` entry `item` / `rc3_sheets_items` | R2 |
| `components/Mithril/Rc3Script/components/DirectionSection.tsx` | `hasMissing` and an `IdList` for `missing.items ?? []` (`:280,314`) | R8, R9 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | `rc3_sheets_items` (아이템 / Items), `rc3_direction_missing_items` (아이템 / Items); `rc3_sheets_empty` copy mentions items | R2, R8 |
| `utils/sheets.test.ts`, `hooks/useRc3Sheets.test.ts`, `components/DirectionSection.test.tsx`, `steps/Rc3Steps.test.tsx` | new cases | R2, R3, R8, R9 |

No change: `app/prompts/rc3/`, `rc3_storyboard.py`, `rc3_video.py`, the clip / frame handlers, `job.py`
(no request-model change), A's Prop Designer, IdConverter.

### Revision delta (spec §8, steps 10–14)
| File | Change | Req |
|---|---|---|
| `app/core/rc3_script.py` | `glossary_item_ids(glossary) -> list[str]`: `ITEM` variant IDs in glossary order, de-duplicated. `item_refs_by_paragraph` reuses it | R4 |
| `app/services/firestore.py` | `create_rc3_direction_job` (`:2135`): `build_assets` items = glossary item IDs (read through `get_id_converter_service().get_data`), not `script_items`. Object props read only when that list is non-empty. `missing_entities` still gets `sourceItemRefs` | R4, R8, R9 |
| `tests/test_rc3_direction_route.py` | fake IdConverter service; unreached drawn item in snapshot; no-item glossary reads no object props; glossary read failure is fail-open (no items) | R4, R9 |
| `tests/test_rc3_direction_core.py` | `apply_shot_edit` adds an unreached `ITEM:` id; `build_plan` carries it | R11 |
| `src/.../Rc3Script/utils/sheets.ts` | `buildRc3SheetRows`: one item row per glossary `ITEM` variant, reached first (`scriptRefs` order) then glossary order; `Rc3SheetRow.reached?: boolean` | R2, R9 |
| `src/.../Rc3Script/steps/Rc3SheetsStep.tsx` | "not in script" badge on item rows with `reached === false` | R2 |
| `public/translations.csv` + generated | `rc3_sheets_item_not_in_script` (스크립트에 없음 / Not in script); `rc3_sheets_intro` mentions adding unreached items per shot | R2, D11 |
| `utils/sheets.test.ts`, `steps/Rc3Steps.test.tsx` | updated / new cases | R2, R9 |

Still no change: `DirectionShotEditor.tsx` already offers every `direction.assets` entry
(`:95-98`) and the route allows any snapshot id (`rc3_direction_jobs.py:151`); `link_asset_ids`
and `missing_entities` keep the tag-only rule (D5, D8); `useRc3Sheets.ts` needs no change (it
already passes the glossary and creates `object` props from `row.kind`).

## Order of work
Bottom-up. Each step is committable and leaves the tree green. Work on `sandbox`, where the RC3
children land; the dirty #998 files are not touched.

1. **Paragraph match, pure** (R1). `item_refs_by_paragraph`: item IDs from
   `glossary_entries` where `type=="ITEM"`, sorted longest first, matched with
   `(?<![A-Za-z0-9_])ID(?![A-Za-z0-9_])`. Output in first-occurrence order per paragraph,
   paragraphs with none left out. Done when: `pytest tests/test_rc3_script_core.py` passes with
   the new cases.
2. **Script job writes it** (R1). Compute it after `split_paragraphs`, add `sourceItemRefs` to the
   update at `:100` (before 01, so `blocked` runs have it too). Done when: the handler test
   asserts the field. `views.scriptDigest` unchanged (existing test still green).
3. **Direction core** (R4, R5, R8). `beat_items(script, item_refs)` (D3). `build_assets(props,
   backgrounds, items=())`: object props with `name in items` and an image → `ITEM:<id>`,
   `kind:"prop"`, `sheetType:"prop"`. Characters stay filtered by category in the loop, so the
   two prop lists can be passed together. `link_asset_ids` order: characters → items of
   `primary_beat_ids` → background, de-duplicated. `missing_entities` adds `items` only when
   `item_refs` is given. Done when: all existing `test_rc3_direction_core.py` cases pass
   unchanged (defaults), plus the new ones.
4. **Direction job wiring** (R4, R5, R8). `list_object_props`; `create_rc3_direction_job`
   computes `items` = ordered union of `beat_items` over the script, passes
   `character_props + object_props` and `items` to `build_assets`, and passes `sourceItemRefs`
   to `missing_entities`. The handler passes it to `link_asset_ids`. Done when: route + handler
   tests cover a run with `sourceItemRefs` (item asset + shot `asset_ids` order + `missing.items`)
   and one without (output identical to today).
5. **Clip plan check** (R6). Test only: `build_plan` on a direction whose shot holds an `ITEM:`
   id gives it in `reference_ids`; `clip_request` sends its sheet. Done when: the case passes.
   *(Implemented as `test_linked_items_reach_the_video_plan_and_clip_request` in
   `test_rc3_direction_core.py`, not `test_rc3_video_core.py`: it runs link → plan → clip
   request end to end, and `test_rc3_video_core.py` was dirty with #998 at the time.)*
6. **Frontend types** (R9). Optional fields in `types.ts`. Done when: `npx tsc --noEmit` is clean.
7. **Sheets rows, pure** (R2). `scriptRefs` and `buildRc3SheetRows` with items (D3/D9). Done when:
   `sheets.test.ts` covers item rows, ordering, reuse of an existing object prop, an unrelated
   object prop ignored, no `sourceItemRefs` → no item rows.
8. **Sheets hook + step + copy** (R2, R3). Create entries writes `{name:id, category:'object',
   description, descriptionKo:'', appearingClips:[]}`. `drawItem` builds the prompt with
   `getObjectDesignSheetPrompt({name: label, description}, DEFAULT_GENRE, style)`, then uses the
   same route / upload / `updatePropDesignSheetImage` as characters. Item group in the step.
   Add CSV keys, `npm run i18n:generate`. Done when: `useRc3Sheets.test.ts` (object prop
   created; item draw posts the object prompt) and `Rc3Steps.test.tsx` pass; tsc clean.
9. **Missing items on Direction** (R8, R9). Done when: `DirectionSection.test.tsx` renders the item
   list, and a direction without `missing.items` renders as today.
Steps 1–9 are done and committed (`e7cf0538` backend, `804b6c0c` frontend, on `origin/sandbox`).
The old steps 10 (gates) and 11 (sandbox) are replaced by 15 and 16 below.

10. **Glossary item IDs, pure** (R4). `rc3_script.glossary_item_ids(glossary)`; refactor
    `item_refs_by_paragraph` to use it. Done when: `test_rc3_script_core.py` has a case for
    order + dedupe + non-item types ignored, and the existing match cases are unchanged.
11. **Snapshot from the glossary** (R4, R9). In `create_rc3_direction_job`, read the IdConverter
    doc (fail-open: a read error or no doc means no items, logged), take
    `glossary_item_ids`, read object props only if non-empty, pass the IDs to `build_assets`.
    `missing_entities` unchanged (still `sourceItemRefs`). Done when:
    `test_rc3_direction_route.py` shows (a) a drawn glossary item no beat reaches is an `ITEM:`
    asset, (b) an object prop named by a non-glossary ID is not, (c) a glossary with no items
    makes no object read and the snapshot equals today's, (d) a glossary read error gives the
    no-item snapshot, not a refusal. The existing route cases (fake service now also returns a
    glossary) still pass.
12. **Hand-linked item reaches the clip** (R11). Test only: `apply_shot_edit` adds an unreached
    `ITEM:` id from the snapshot to a shot; `build_plan` gives it in `reference_ids`;
    `clip_request` sends its sheet. Done when: the case passes in `test_rc3_direction_core.py`.
13. **Sheet rows from the glossary, pure** (R2, R9). `buildRc3SheetRows` item rows: reached IDs
    first (`scriptRefs(...).items` order), then every other glossary `ITEM` variant in glossary
    order, each with `reached`. A reached ID missing from the glossary still gets a row (label =
    ID). Done when: `sheets.test.ts` covers reached-first order, unreached rows, no
    `sourceItemRefs` → all rows unreached, non-item glossary types ignored, prop reuse as before;
    the old "no `sourceItemRefs` → no item rows" case is rewritten to the new rule.
14. **Intro copy** (R2, D11). *Badge dropped 2026-11-03 (Rafi: confusing, the item is in the story, just untagged).* CSV
    key + intro copy; `npm run i18n:generate`. Done when: `Rc3Steps.test.tsx` renders the badge for
    an unreached item and not for a reached one; tsc clean; no raw Hangul.
15. **Gates** (all). `npx tsc --noEmit`, `npm run lint` (exit code), `npm run test`,
    `npm run i18n:generate -- --check`, `cd mithril-backend && pytest tests/test_rc3_*.py`.
16. **Sandbox verification** (Done). Deploy backend + frontend to sandbox. Paid steps confirmed with
    Rafi first; **no clip generation**.
    - `lsDXsBDtsNpV0HLEfMuB` part 2, run `c7f96147` (no new script run): stage 41 lists the
      cake, marked "not in script". Create + draw it (one image call). Direction (03) → snapshot
      holds `ITEM:I_CAKE_HOMEMADE`. PD adds it in the shot editor to the shots of S02_B01, B02
      and B04. Storyboard (05), video plan (06 request) → plan `reference_ids` carry it.
    - `mJAIrIoSgLEMrrXw3yvl`, only if Rafi wants the automatic path too: a new script run (01+02),
      to check items tags reach are linked without the editor.
    - Read-only check script in the scratchpad reports: item assets in the snapshot; shots with
      items, split automatic vs hand-added (`modelDirection` vs `direction`); plan
      `reference_ids`; frames-kept-item / shots-with-item.

## Risks
| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 4, the shared direction submit path** | `create_rc3_direction_job` runs every RC3 direction. A mistake breaks direction for all RC3 projects | All new parameters default to empty; a test asserts that a run without `sourceItemRefs` gives byte-identical `assets` / `missing` / `asset_ids` to today |
| `missing` gains a key the frontend didn't expect | Old UI on a new direction | Frontend reads `missing.items ?? []`. Ship backend and frontend in the same sandbox deploy; the key is additive either way |
| Prefix collisions between item IDs | `I_SWORD` matching inside `I_SWORD_BROKEN` gives wrong items | Lookarounds plus longest-first; unit case |
| A's object props with a name equal to an item ID but drawn for A | Would be picked up | Intended (same key as RC3 entries); it's still the right item. The reuse rule matches characters |
| 05 drops items from frames | Frame-side value lower | D6: measured in step 11, not fixed here |
| Many items push a clip over 8 references | Plan refused | `check_plan` reports `REFERENCE_LIMIT` before spend (D7); measured runs have 2–3 item tags per run |
| The 1 MiB run doc | New field size | Paragraph id → short ID list, a few KB at most |
| **Riskiest in the revision: step 11, a new read in the shared submit path** | A failed IdConverter read could refuse every RC3 direction | Fail-open: read error = no items, logged; route test (d) |
| Every drawn glossary item enters every snapshot | 05 sees more assets; prompt grows | Only drawn ones; 05 can use only the shot's ids in frames (`FRAME_ASSET_NOT_IN_SHOT`). Measured runs have ≤ a handful of items per glossary |
| Create entries makes a prop for every glossary item | Unused props in the project, prop list noise in A's Prop Designer | Same `{name: id, category: 'object'}` keys A would use for these IDs; drawing stays per row, so no image spend until the PD asks |
| Most items need the hand step (spec fact 9) | Item value depends on PD effort | Accepted (D11); step 16 reports automatic vs hand counts; follow-up on upstream tagging |

## Rejected alternatives
- **Frontend re-splits the S3 text.** Needs TS/Python parity on `split_paragraphs`, and old
  runs would gain items inconsistently with the backend snapshot. Lost to D1.
- **Separate `ITEM` query inside `build_assets` by glossary.** `build_assets` stays given props;
  passing the item set keeps it pure and testable.
- **Server forces items into frame `asset_ids`.** Rewrites 05's output; rejected in D6.
- **New feature flag.** The whole lane is already behind the RC3 kill-switch, and old runs and
  directions behave as today by construction (D10). A second gate adds nothing.
- **Plain-word / name matching for unreached items** (revision). The glossary has no aliases;
  the cake's name never occurs; a last-word rule guesses. Lost to D11.
- **Store the glossary item IDs on the run at script time** (revision). Would freeze the list
  before the PD's sheets step and miss later glossary edits; the submit-time read matches how
  props and backgrounds are read.
- **Create props only for reached items.** Then unreached items could not be drawn in stage 41,
  the exact gap this revision closes.

## Proof
- R1: `test_rc3_script_core.py` (particle-following tag, prefix collision, ID inside a longer
  token, non-item IDs ignored, no items → `{}`); `test_rc3_script_handler.py` (field written,
  digest unchanged).
- R2: `sheets.test.ts` (glossary rows, reached first), `Rc3Steps.test.tsx` (badge).
- R3: `useRc3Sheets.test.ts`.
- R4: `test_rc3_direction_core.py` (`build_assets` with items: matched, unrelated object, undrawn
  item, default unchanged); `test_rc3_direction_route.py` (step 11 cases a–d).
- R5: `test_rc3_direction_core.py` (order characters → items → background, dedupe);
  `check_direction` still passes on the package fixtures; `test_rc3_direction_handler.py`.
- R6: `test_rc3_video_core.py`.
- R7: no code; covered by the existing `frame_request` test plus the step 11 frame count.
- R8: `test_rc3_direction_core.py` (`missing_entities` with and without `item_refs`);
  `DirectionSection.test.tsx`.
- R9: the "without" cases in R4/R5/R8 tests, `sheets.test.ts` (no `sourceItemRefs` → all rows
  unreached), and `DirectionSection.test.tsx` without `missing.items`.
- R11: `test_rc3_direction_core.py` step 12 case; step 16 hand-added count.
- R10: `git diff --stat` shows no files under `app/prompts/`, `PropDesigner/`, `IdConverter/`;
  `python -m scripts.prompts check` and the frontend prompt lock guard are unchanged.
- Gates: tsc, `npm run lint` exit code, vitest, pytest, `i18n:generate -- --check`.
- Measurement (step 16). Baseline: 0 item references in any RC3 frame or clip. Done: the cake is an
  item asset in the `lsDXsBDtsNpV0HLEfMuB` snapshot and, after the hand edit, in the plan
  `reference_ids` of the S02_B01/B02/B04 shots; every shot whose beats reach a tagged item
  paragraph holds it automatically. Automatic vs hand-added counts and frame keep-rate reported
  as numbers, no threshold (D6, D11).

## Out of scope
From the intent: RC3 prompt 04, dialogue-only items, variants beyond the glossary's, changes to A's
Prop Designer / item prompts / IdConverter, backfilling `sourceItemRefs`. Deferred by this plan:
clip generation in the verification run (the plan and the clip request show the references
before spend); per-frame "dropped item" flag on the storyboard page (follow-up if the step 16
keep-rate is low). From the revision: manual item IDs outside the glossary; upstream tagging in
IdConverter story text; item refs in RC3 beats (prompt change).
