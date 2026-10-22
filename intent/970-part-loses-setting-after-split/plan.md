# Plan: Every scene's place comes from the source

Source: intent/970-part-loses-setting-after-split/intent.md, spec.md
Issue: #970
Status: accepted
Date: 2026-10-22

## Context

A user reported that "the scene in front of Suwan's house became a gallery." Sandbox project
`noK2wo54HnGMAfqTWnXA` reproduces it. Part 2 starts in the middle of a scene that Part 1 placed in
`L_SUWAN_YARD`, and names no place for 15 lines. The model then wrote
`backgroundContext: "조용한 갤러리 혹은 전시회 공간."`, which the storyboard copies verbatim into the
background. The same Part 2 tags Taeseob's own kitchen as `L_SUWAN_KITCHEN`.

Goal: each part knows the place it starts in, every scene carries a place from the source, and a scene
whose place isn't in the source is flagged at stage 35 before approval. The tagger stops using another
character's place.

## Decisions (2026-10-22)

| Q | Answer | Effect |
|---|---|---|
| Q1 | Warn only. Approval is not blocked. | Badge + tooltip only; no #901 gate change. |
| Q3 | Carried place shows as a quiet line in the part header, always, when it applies. | New `CarriedPlaceNote`, neutral styling, not inside the amber `PartSeamSummary`. |
| Q4 | Glossary place rule only in a sibling of the #968 source-facts template. | One new glossary template, not two. Takes effect only with both `ID_CONVERTER_GLOSSARY_SOURCE_FACTS_ENABLED` and the new gate ON. |
| — | Place picker goes in the scene header row (`ScriptTable`, via the existing `onUpdateScene`), like `DirectionGoalPatternControl`, **not** in `SceneDetailPanel`. That panel's `onSave` saves clips only. | Departs from spec §5.4; spec is updated in step 1. |

Still open: Q2 (storyboard follow-up), Q5 (stop after baseline), Q6 (eval waiver), Q7 (granularity).
Q5 is decided at the step 2 checkpoint.

## Requirement map (from spec.md §3)

FR1 carried place · FR2 prompt rule · FR3 `placeId` + `placeSource` · FR4 `backgroundContext` agrees ·
FR5 badge + seam note · FR6 PD picks place · FR7 tagger place rule · FR8 edits keep `placeContext` ·
NFR1 gates OFF · NFR2 no LLM call / latency · NFR3 old docs · NFR4 i18n · NFR5 prompt versions ·
NFR6 warn-only · NFR7 text-to-video only · NFR8 no text in logs.

## Files that change

### Backend (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `scripts/audit_adaptation_places.py` (new) | Read-only audit M1–M5, `--env-file`/`--days`/`--project-id`/`--csv`, modelled on `scripts/audit_adaptation_order.py` | baseline |
| `tests/test_audit_adaptation_places.py` (new) | Pure helpers of the audit | baseline |
| `app/core/place_continuity.py` (new) | `carried_place`, `part_place_ids`, `classify_place`, `location_names(glossary)`; reuse `_GLOSSARY_ID` from `app/core/original_dialogue.py` | FR1, FR3 |
| `tests/test_place_continuity.py` (new) | Unit tests | FR1, FR3 |
| `app/workers/handlers/original_dialogue.py` | `load_original_text` takes an optional pre-read IdConverter doc, so the handler reads it once | NFR2 |
| `app/workers/handlers/story_adaptation_generation.py` | Before `_build_prompt`: load split (reuse `_load_other_parts`, now also returns the previous part) + glossary; build `placeContext`; pass carried place to the prompt; stamp `placeSource`; persist `placeContext` in `_persist_adaptation_result`; map `place_id` in `_to_camel_case_result` | FR1–FR3, NFR8 |
| `app/prompts/story_adaptation.py` | Gated `_PLACE_CONTINUITY_INSTRUCTION` (+ carried-place line) in both builders; add to `_hash_extra`; `build_story_adaptation_schema(..., place_continuity_enabled)` adds scene `place_id`; version **v19 → v20** | FR2, FR4, NFR5 |
| `app/config.py` | `story_adaptation_place_continuity_enabled: bool = False`, `id_converter_place_tags_enabled: bool = False` | NFR1 |
| `app/models/job.py` | `AdaptedScene.place_id`, `place_source` (optional) | FR3 |
| `app/prompts/id_converter.py` | Sibling `ACTIVE_ID_CONVERTER_CHUNK_TAG_ONLY_PLACES_PROMPT` (`id_converter_chunk_tag_only_places` v1) and `ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PLACES_PROMPT` (`id_converter_glossary_source_facts_places` v1), built with the existing `_swap` helper | FR7 |
| `app/prompts/registry.py` | Register both new templates in `ALL_PROMPT_TEMPLATES` | NFR5 |
| `app/workers/handlers/id_converter_generation.py` | Pick the places siblings when the gate is ON (template selection at `:223`/`:457` and `:788`/`:849`) | FR7 |
| `app/core/id_converter_qa.py` | Warn-only `evaluate_location_owner_qa` item | FR7, NFR6 |
| `prompts.lock.json` | Relock after the bumps (`python -m scripts.prompts lock`) | NFR5 |
| Tests | `test_story_adaptation_place_prompt.py` (new), additions to `test_id_converter_glossary_source_facts.py`, `test_id_converter_chunks.py`, `test_id_converter_qa.py`, `test_story_adaptation_chain.py` (handler path) | FR1–FR3, FR7 |

### Frontend (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `AdaptedScene.placeId?`, `placeSource?`; `StoryAdaptationDocument.placeContext?` (`AdaptationPlaceContext`) | FR3, NFR3 |
| `components/Mithril/services/firestore/storyAdaptation.ts` | `resolvePlaceContext`, same shape as `resolveHookCheck`; wired into `saveStoryAdaptation` | FR8 |
| `components/Mithril/StoryAdaptation/utils/scenePlace.ts` (new) | Pure: `scenePlaceState(scene, placeContext)` → `text`/`carried`/`outside`/`none`/`unknown` (old doc); `placeOptions(placeContext)`; recomputed live so an edit clears the badge | FR5, FR6 |
| `components/Mithril/StoryAdaptation/components/ScenePlaceBadge.tsx` (new) | Amber badge in the `OutOfPartBadge` style, for `outside`/`none` | FR5 |
| `components/Mithril/StoryAdaptation/components/ScenePlaceControl.tsx` (new) | Native `<select>` with a label, in the `DirectionGoalPatternControl` style; writes `placeId` + `placeSource` via `onUpdateScene` | FR6 |
| `components/Mithril/StoryAdaptation/components/CarriedPlaceNote.tsx` (new) | Quiet line in the part header (Q3) | FR5 |
| `components/Mithril/StoryAdaptation/components/ScriptTable.tsx`, `AdaptationOverview.tsx` | Render badge (+ control in `ScriptTable`) next to `OutOfPartBadge` | FR5, FR6 |
| `components/Mithril/StoryAdaptation/index.tsx` | Render `CarriedPlaceNote` beside `PartSeamSummary` (`:1656`) | FR5 |
| `public/translations.csv` → `src/lib/i18n/translations.generated.ts` | ~8 keys `story_adaptation_place_*`, ko first | NFR4 |
| Tests | `utils/__tests__/scenePlace.test.ts` (new), `components/__tests__/ScenePlace.test.tsx` (new), additions to `ScriptTable.test.tsx`, `AdaptationOverview.test.tsx`, `services/firestore/__tests__/storyAdaptation.test.ts` | FR5, FR6, FR8 |

### Docs

| File | Change |
|---|---|
| `intent/970-.../spec.md` | Record Q1/Q3/Q4; move the picker to the scene header row; one glossary sibling |
| `CLAUDE.md` | Add both gates to the feature-gate list (untracked file, local only) |

## Order of work

Each step is its own commit and leaves the tree green. One child issue per phase (memory rule: one at a
time). Verify on sandbox; no prod writes; paid runs only where marked, with the user's go-ahead.

**Child 1: Baseline**
1. Update spec.md with the decisions above. Done when: the spec has no reference to a picker in `SceneDetailPanel` or to two glossary siblings.
2. Write `audit_adaptation_places.py` + tests (baseline). M1 parts without a place in the first 15%; M2 a hand-check list (60 scenes); M3 untagged projects; M4 a list of 40 location tags with context; M5 latency from the perf log. Done when: `pytest tests/test_audit_adaptation_places.py` passes; the sandbox run prints counts; the hand-check lists go to a local CSV outside the repo.
3. **Paid:** rerun Part 2 of `noK2wo54HnGMAfqTWnXA` 3× on v19 (sandbox). Done when: the result plus M1–M5 are posted on #970. **Checkpoint Q5:** if invented places are rare, stop after children 2 and 4.

**Child 2: Carried place record** (always on, no prompt change)
4. `app/core/place_continuity.py` + `test_place_continuity.py` (FR1, FR3). Done when: tests pass, covering a particle glued to the ID, no tags, part 1, a `C_` ID, an unknown `L_`.
5. `load_original_text` accepts a pre-read doc (NFR2). Done when: `test_original_dialogue_loader.py` passes, with a new case for the pre-read path.
6. Handler: build and persist `placeContext`; fail-open to null; log counts only (FR1, NFR8). Done when: handler tests assert `placeContext` with the gate OFF, `null` on a load error, and an unchanged prompt.

**Child 3: Place in the adaptation** (gate OFF)
7. Config gate + `AdaptedScene` fields (NFR1, FR3). Done when: `pytest` is green and the model accepts old docs.
8. Prompt: gated section in both builders, schema flag, `_hash_extra`, v20, relock (FR2, FR4, NFR5). Done when: `test_story_adaptation_place_prompt.py` passes. Gate OFF renders byte-identical to a v19 fixture; gate ON, with and without a carried place, in animation and trailer. `test_prompt_lockfile.py` and `test_prompt_version_guard.py` pass.
9. Merge `place_id` → `placeId`, stamp `placeSource` with `classify_place`, no retry (FR3, NFR6). Done when: handler tests cover each `placeSource` value.

**Child 4: Stage 35 display + fix** (frontend; backend from children 2–3 deployed first)
10. Types + `resolvePlaceContext` (FR8, NFR3). Done when: the `storyAdaptation.test.ts` contract keeps `placeContext` for the same `jobId` and drops it for a new job; `npx tsc --noEmit` passes.
11. `scenePlace.ts` + tests (FR5, FR6). Done when: unit tests cover all five states and old docs (`unknown` → no badge).
12. i18n keys, ko first; `npm run i18n:generate` (NFR4). Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.
13. `ScenePlaceBadge`, `ScenePlaceControl`, `CarriedPlaceNote`; wire into `ScriptTable`, `AdaptationOverview`, `index.tsx` (FR5, FR6). Done when: component tests pass (badge for `outside`/`none` only; picking a place clears it; the note renders only with a carried place); `npx tsc --noEmit` and `npm run lint` exit 0.
14. `/security-review` on the branch (new client write). Done when: its findings are resolved or recorded on #970.

**Child 5: Place tags** (gate OFF)
15. Two sibling templates via `_swap`, registered, relocked (FR7, NFR5). Done when: render tests show the LOCATION section, and the live `id_converter_chunk_tag_only` v1 / `id_converter_glossary_source_facts` v2 stay byte-identical.
16. Template selection under the gate in `id_converter_generation.py`; warn-only QA item (FR7, NFR6). Done when: `test_id_converter_chunks.py` and `test_id_converter_glossary_source_facts.py` cover gate ON/OFF, and `test_id_converter_qa.py` warns on the repro glossary.

**Child 6: Sandbox ON, measure, prod**
17. Sandbox gates ON (both + source-facts). **Paid:** rerun the repro end to end, plus 5 new 2+-part projects. Done when: Part 2 scene 2 has `placeId = L_SUWAN_YARD`; line 150 is `L_TAESEOB_HOUSE` or untagged; M1–M5 re-measured and posted; thresholds from step 3 met (`outside` < 5%, latency within noise).
18. Prod flip, by the user's decision; re-measure after 2 weeks.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 8, the live main prompt** (v20). | Stage 35 is on the client's critical path, and a mistake hits every adaptation. | Gate OFF is byte-identical (fixture test); the gated text is a separate constant; sandbox first; revert = flag OFF. |
| Frontend `setDoc` drops `placeContext` on edit. | The badge and note vanish after any PD edit. | `resolvePlaceContext` + contract test (step 10), the pattern from #944/#950. |
| The carried place is wrong (a place only mentioned, or a time skip). | The model could anchor to a wrong place. | A hint, not a constraint; "until the text names another place"; shown on screen; M2 re-measured (spec C3). |
| Loading the split before generation adds latency or a failure point. | NFR2. | One cached read; fail-open to `null`; M5 compared. |
| The check sees `placeId`, not the free text. | "gallery" can survive with a correct ID (spec C4). | FR4 prompt line; §5.6 hand-check; judge only if needed later. |
| The place sibling needs the source-facts gate ON too (Q4). | Two flags to coordinate; source facts apply only on first conversion (`id_converter_generation.py:223`). | Documented in config comments and CLAUDE.md; step 17 turns both on. |
| Untagged places (FR7) leave nothing to carry. | Trades wrong tags for missing ones (spec C8). | M4 counts untagged too. |
| Repro project tags stay wrong (new projects only). | The PD sees the old tag. | The step 13 picker fixes the scene place without re-converting (spec C7). |

## Rejected alternatives

- **Move split points to scene boundaries.** Cliffhanger cuts are deliberate (`core/story_splitter.py`). Constraint in the intent.
- **Carry the place from Part N-1's adaptation output.** Breaks when parts run out of order or alone, and copies a model guess forward. The split text is deterministic.
- **Rewrite `backgroundContext` in code to the carried place.** Overwrites model output silently, and wrong when the carry is wrong. Against warn-only.
- **Block approval on `none`/`outside`.** Rejected by Q1.
- **Picker in `SceneDetailPanel`.** Its save path is clip-only; the scene header row already has `onUpdateScene`.
- **Place rule in both glossary templates.** Four variants; rejected by Q4.
- **Fuzzy text check of `backgroundContext` against glossary names.** Unreliable on Korean free text; false alarms would train PDs to ignore the badge.
- **Pass `placeId` to the storyboard now.** Out of the intent's scope (Q2 follow-up).

## Proof

- Baseline: `audit_adaptation_places.py` on sandbox, M1–M5 + 3× repro rerun posted on #970 (step 3). Thresholds for step 17 set from these.
- FR1, FR3: `tests/test_place_continuity.py`; handler tests (step 6, step 9).
- FR2, FR4, NFR5: `tests/test_story_adaptation_place_prompt.py`; `test_prompt_lockfile.py`, `test_prompt_version_guard.py` (CI-blocking).
- FR5, FR6: `utils/__tests__/scenePlace.test.ts`, `components/__tests__/ScenePlace.test.tsx`, `ScriptTable.test.tsx`, `AdaptationOverview.test.tsx`.
- FR7: `test_id_converter_chunks.py`, `test_id_converter_glossary_source_facts.py`, `test_id_converter_qa.py`; M4 re-sample at step 17.
- FR8: `services/firestore/__tests__/storyAdaptation.test.ts`.
- NFR1: gate-OFF byte-identity tests (prompt, schema, tagger, glossary).
- NFR2: M5 before and after; no new provider call in handler tests.
- NFR3: old-doc cases in `scenePlace.test.ts` and the loader tests.
- NFR4: `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul`.
- NFR6: handler tests (no retry, no rewrite); QA item `status` only.
- NFR7: handler skips `_IMAGE_TO_VIDEO_PROJECT_TYPES` (test).
- NFR8: log assertions in the handler tests (IDs and counts only).
- Every frontend step: `npx tsc --noEmit`; `npm run lint` reported by exit code; `npm run test`.
- Backend: `pytest` from `mithril-backend/`.
- End to end: step 17 on sandbox.

## Out of scope

- The Part 1 hook report (PD upload mistake).
- Background sheet generation and matching; storyboard reading `placeId` (Q2 follow-up).
- Moving split points.
- Re-tagging existing projects.
- Loosely rendered settings the source does describe.
- Blocking approval (Q1).
- An LLM judge for `backgroundContext` agreement.

