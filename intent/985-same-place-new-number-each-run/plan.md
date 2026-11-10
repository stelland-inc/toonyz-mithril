# Plan: The same place keeps one location number across a series

Source: intent/985-same-place-new-number-each-run/intent.md, spec.md
Issue: #985
Status: accepted
Date: 2026-10-30 (re-scoped 2026-11-06: RC3 main pipeline; child 3 reuses #984)

## Context
The series location registry (#769) never gets to number the places clips use. The storyboard model numbers places itself (220/223 clip numbers on sandbox are outside the glossary range), the registry skips plain numbers, and when it does see a place it keys on an English slug that drifts per run (2/63 same-name cases match). The spec's fix: number glossary places from the registry *before* the model runs, show those numbers in a sibling template, treat any other number as a new place with a reserved number, and key single-variant places on their Korean name. Two gates, both default OFF. The `__SPLIT` conflict key is fixed ungated (Q3).

Requirement IDs below are the spec's FR1–FR12 and NFR1–NFR4.

## Files that change

**Backend**
| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/location_binding.py` (new) | Pure: `BoundPlace`, `number_places_locally(rows)`, `bind_clip_numbers(result, known, new_numbers)`, binding stats | FR1, FR3, FR4, FR9 |
| `mithril-backend/app/prompts/storyboard.py` | Move glossary block text from handler as `build_detected_locations_block(rows)` (same text); add `build_bound_locations_block(places, first_new)`; `_render_free_form(..., location_bound=False)`; bump `storyboard_free_form` v11→v12; new `ACTIVE_STORYBOARD_FREE_FORM_LOCATION_BOUND_PROMPT` (`storyboard_free_form_location_bound`, v1) whose `_hash_extra` carries `_render_free_form` source and both block builders | FR2, FR12 |
| `mithril-backend/app/prompts/registry.py` | Add sibling to `ALL_PROMPT_TEMPLATES` | FR2 |
| backend prompt lockfile | Relock after the bumps (`python -m scripts.prompts lock`) | FR2 |
| `mithril-backend/app/config.py` | `storyboard_location_binding_enabled: bool = False` (child 2, done); `place_registry_enabled: bool = False` (child 3, re-scoped) | FR12 |
| `mithril-backend/app/services/firestore.py` (`LocationRegistryService`) | `reserve(series_id, count)`; `_apply` skips `__NEW` keys (child 2, done). Child 3 (re-scoped): new `PlaceRegistryService` on `series/{id}/placeRegistry/map`, same shape as #984's `CharacterRegistryService` | FR1, FR4, FR5, FR6, FR7, FR11 |
| `mithril-backend/app/workers/handlers/storyboard_generation.py` | Split mints `__NEW_SPLIT<n>` (ungated); reserve numbers for `__NEW` keys; gate 1: pre-number before the call (single + batched), pass places to `_generate_storyboard_with_gemini`, pick the sibling template, `bind_clip_numbers` after, record `generation_prompt_version` from the template used, write `location_binding` stats on COMPLETED | FR1–FR5, FR9, FR12 |
| `mithril-backend/scripts/probe_location_binding.py` (new) | Paid A/B probe on sandbox job docs; writes no Firestore data | Child 1 |
| `mithril-backend/scripts/audit_location_names.py` | Add N7: clip places on glossary numbers, from `location_binding` stats, saved-number proxy for old jobs | FR9 |
| `mithril-backend/tests/test_location_binding.py` (new) | Pure helpers | FR1, FR3, FR4 |
| `mithril-backend/tests/test_location_registry.py` | `reserve`, `__NEW` skip, concurrency (child 2, done) | FR4 |
| `mithril-backend/app/core/character_registry.py` (#984) | `kind="location"` rules (child 3) | FR6, FR7 |
| `mithril-backend/app/workers/handlers/id_converter_generation.py` | place rewrite before `update_glossary`, fail open (child 3) | FR6, FR12 |
| `mithril-backend/app/models/job.py` | `JobDocument.place_registry_report` (additive) (child 3) | FR9 |
| `mithril-backend/tests/test_place_registry_service.py` (new) | place registry service (child 3) | FR6, FR7, FR11 |
| `mithril-backend/tests/test_background_id_normalization.py` | Split mints `__NEW_SPLIT`; gate-off numbering unchanged otherwise | FR5, FR12 |
| `mithril-backend/tests/test_storyboard_location_prompt.py` (new) | Gate-off prompt byte-identical to a fixture captured before the change; gate-on lists numbers and `first_new` | FR2, FR12 |

**Frontend**
None after the 2026-11-06 re-scope. The `numberIds` read (former step 9) is dropped: place slugs become stable in the glossary, so today's `resolveLocationSlug` slug inversion keeps working.

Child 4/5 files (panel or minimal undo, backend route + proxy, `public/translations.csv`) are deliberately not listed: planned after child 3 (Q2), in an update to this plan.

## Order of work
Each step is one commit, tree green (`pytest`, prompt lock guard; frontend steps also `npx tsc --noEmit`, `npm run test`, `npm run lint` exit code).

**Child 1 — probe (code lands gated, no behavior change)**
1. Pure helpers in `app/core/location_binding.py` (FR1, FR3, FR4, FR9). Done when: `test_location_binding.py` covers local numbering 1..N in glossary order, kept known numbers, `L_X-3` mapped to its number, one model value → one new number, previous-part numbers counted as known, stats counts.
2. Capture the current rendered free-form prompt for a fixture job into a test fixture, then move the glossary block into `app/prompts/storyboard.py`, add `location_bound`, the bound block, the sibling template, bump v12, register, relock (FR2, FR12). Done when: gate-off render equals the captured fixture byte for byte; lock guard green; handler still calls the moved builder with identical output.
3. `scripts/probe_location_binding.py` (Q4 approved). Picks ~6 sandbox storyboard job docs across 3 IP groups (`job_queue`, type `storyboard`, with `detected_locations`), rebuilds the `JobDocument`, runs `_generate_storyboard_with_gemini` once per arm (A: today's prompt; B: bound prompt with local numbers 1..N), applies `bind_clip_numbers`, and reports per arm: share of clip places on glossary numbers, new places, clip count vs `exact_clip_count`. Reads only. Done when: results JSON in the scratchpad and the numbers posted on #985. **Proposed go threshold: arm B ≥ 60% of clip places on glossary numbers, and no clip-count regression vs A.** Below it, switch to the C3 fallback (ask for `L_` IDs as the place key) and re-probe before child 2.

**Child 2 — bind clips (gate 1) + ungated split fix**
4. `reserve()` and `__NEW` skip in `LocationRegistryService` (FR4). Done when: tests show `nextNumber` climbs, reserved numbers are never reused, parallel `reserve` calls don't overlap.
5. Ungated split fix (FR5, Q3): `_fix_background_id_conflicts` mints `__NEW_SPLIT<n>`; the handler reserves numbers for `__NEW` keys when the job has a series, local next-free otherwise. Done when: `test_background_id_normalization.py` shows splits never reach `slugs`, and non-split numbering is unchanged.
6. Gate 1 wiring in the handler (FR1–FR4, FR9, FR12). With the gate on: series → registry numbers for glossary rows via `bind_places` in slug-only mode (today's `allocate` keys), no series → local; pass places + `first_new` into the prompt; sibling template; `bind_clip_numbers` with `reserve`; stats on COMPLETED. Both single-call and batched paths; batched binds once before the first batch. Done when: handler tests with the gate on and off; gate off leaves the prompt, registry writes and numbers as today.
7. ~~Sandbox check of child 2~~ **Deferred (2026-11-06).** RC3 is now the main pipeline and does not use this storyboard path. Child 2's code stays committed with `STORYBOARD_LOCATION_BINDING_ENABLED` OFF; run this check only if the old pipeline is used again. Original check: storyboard on the series project `BDm8pstSymssfFaUSRGj` and one standalone project; `location_binding` stats at or above the probe's arm-B share; series clip numbers are registry numbers.

**Child 3 — place IDs at the glossary step (re-scoped 2026-11-06, builds on #984)**

Replaces the former steps 8–10 (name key inside the location registry, frontend `numberIds` read). The #984 rewrite is extended to places: a single-variant LOCATION entity's slug is rewritten from a series place registry keyed on its Korean name, so the glossary itself holds a series-stable `L_` ID. RC3 copies it (same place, same `BG:` ID and sheet in every project); the old storyboard's slug-keyed numbering (child 2) becomes stable as a side effect. **Starts after #984 steps 2–5 are committed.**

8. Place rules in `app/core/character_registry.py` (FR6, FR7; spec §5.6). Add a `kind` argument to `apply_registry` (`"character"` default, unchanged). For `"location"`: `type == LOCATION` and exactly one variant; the slug after `L_` is the name part (no suffix split; `_PRESENT` is kept as written); multi-variant entities are never read or written (one entry can hold different places, e.g. 공항 = Da Nang + Seoul); containment is **never** a candidate (part-of, 82 sandbox pairs); a bare generic place name (`GENERIC_PLACE_NAMES`: 집, 카페, 식당, 공항, 거리, ...) is skipped as `generic_place`, like #984's generic roles, because two projects' cafés are not one café (added 2026-11-10; list not yet checked against PD data). Done when: `tests/test_character_registry.py` gains location cases — `L_DA_NANG_AIRPORT` → registry `L_DANANG_AIRPORT_PRESENT` on an exact 다낭 공항 match; multi-variant untouched; 수완의 집 / 수완의 집 주방 neither joined nor a candidate; character cases unchanged.
9. `PlaceRegistryService` in `firestore.py` (FR6, FR7, FR11 data side): same class shape as #984's `CharacterRegistryService` (seed from the series' glossaries outside the transaction, write only if missing; `nameAliases`, `nameSplits`), doc `series/{id}/placeRegistry/map`, calling `apply_registry(kind="location")`. The location **numbers** doc (`locationRegistry/map`) is not touched. Done when: `tests/test_place_registry_service.py` covers register, hit, alias, split, seed, concurrency, unique slug per series.
10. Gate + wiring (FR12): `place_registry_enabled: bool = False` in `app/config.py`; in `process_glossary_analysis`, right after the #984 character call and before `update_glossary`, the same fail-open call for places; report on the job as `place_registry_report` (additive `JobDocument` field). The glossary job reads the project's `seriesId` when either registry gate is on (it was #984's gate only), so the place gate works alone. Done when: `tests/test_id_converter_character_registry.py` (or a sibling) shows gate off → today's entities; gate on → saved glossary and chained batch hold the rewritten `L_` IDs; service error → today's IDs. `update_glossary`'s location-rename alias diff (#771) still sees the final IDs.
11. Sandbox check (paid, needs your go; can share #984 step 6's two projects): two new `text-to-video-rc3` projects in one series from the same source, IdConverter + one RC3 run each, then `scripts/audit_location_names.py` N1 on the glossaries plus RC3 story-pack `location_id`s. Done when: same-name single-variant places share one `L_` ID in both glossaries and both story packs, wrong merges = 0 by hand review, numbers posted on #985. Then decide the panel (step 12).

**Child 4/5 — panel, then prod**

12. Plan update only: decide the panel from step 11 (and #984 step 6). One panel and one answers route for both kinds (`kind: "character" | "location"`, #984 D8). Add route, proxy, i18n and component steps here before building (FR10, FR11). If not built, the "different place" undo is by hand and the intent outcome is amended as #984's.
13. Prod flip of `PLACE_REGISTRY_ENABLED` (and, if ever wanted, `STORYBOARD_LOCATION_BINDING_ENABLED`) after a PD heads-up. Not done without your explicit go.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Step 6 (riskiest): handler wiring on the live storyboard path** | Both single and batched paths, continuation between batches and parts, and post-processing order (split → bind → merge duplicates) all touch numbering every storyboard depends on | Gate default OFF; gate-off tests assert today's numbers; pure binding in `app/core/`; sandbox-only flip in step 7 |
| Model ignores the shown numbers | The whole design rests on it | Step 3 probe with a go threshold before any wiring; `L_X-3` already accepted as a fallback |
| Byte-identical gate-off prompt slips | A silent prompt change on a live stage | Fixture captured *before* the refactor in step 2; v12 bump anyway, since `_render_free_form` source changes the hash |
| Ungated split fix changes live numbers | Applies to every series job | Only split clips change, and only in jobs with a series (all new since #986); tests pin non-split numbering |
| Reserved numbers grow on reruns | Registry `nextNumber` climbs fast | Cosmetic; numbers are never reused by design (NFR2) |
| Concurrent parts of one series | Two transactions on one doc | Same Firestore transaction pattern as `allocate`; parallel test in step 4 |
| Place rewrite wrongly joins two places (re-scoped child 3) | One `L_` ID, one sheet for two rooms | Single-variant entities only, containment never joins, exact Korean name only; step 11 hand review; gate OFF |
| Re-rendered parts get new numbers (spec C2) | Plates regenerate once per project | PD heads-up before prod (step 12) |

## Rejected alternatives
- **Name key inside the location registry (former child 3, steps 8–9).** Replaced 2026-11-06: it fixed only the old storyboard's numbers; RC3 keys on the glossary slug, so the fix belongs at the glossary step (#984's mechanism), which also stabilises the slug-keyed numbers.
- **Ask the model to write glossary IDs (`L_X-3`) as the place key.** The template's schema, examples and `output_cuts` are numeric everywhere; it fights the model's habit. Kept as the probe fallback only.
- **Match clips to glossary places after the fact by `backgroundPrompt` vs description.** The audit showed descriptions are per-run paraphrases; text similarity flagged the same place, not different ones.
- **Register new places under project-scoped slug keys.** Pollutes `slugs`, and `resolveLocationSlug` would invent `L_` IDs for places not in the glossary. `reserve()` keeps them unresolved, which is the honest answer.
- **Fixing the split bug behind gate 1.** Rejected by Q3: it can merge rooms across projects today.
- **Building the PD panel up front.** Q2: decide from child 3's numbers.

## Proof
- FR1: `test_location_binding.py` (local), `test_location_registry.py` (series), step 7 stats.
- FR2: `test_storyboard_location_prompt.py` gate-on render; prompt lock guard.
- FR3, FR4: `test_location_binding.py`; `test_location_registry.py` `reserve` + parallel test.
- FR5: `test_background_id_normalization.py`.
- FR6, FR7: `test_character_registry.py` location cases + `test_place_registry_service.py` (child 3, re-scoped); step 11 sandbox.
- FR8: met without code after the re-scope — the glossary slug itself is stable, so `slugs` and `resolveLocationSlug` keep working; step 11 checks a resolved slug per joined place.
- FR9: handler test for the job-doc field; `audit_location_names.py` N7 on sandbox.
- FR10: panel plan update (step 12).
- FR11: data side in `test_place_registry_service.py` (`nameSplits`); UI in step 12.
- FR12: gate-off byte-identical fixture test; gate-off handler test.
- NFR1: no new LLM call (handler test asserts one generation per batch, as today).
- NFR2: parallel `reserve` / `bind_places` tests.
- NFR3: no script or migration writes storyboards or backgrounds; review.
- NFR4: trailer path and I2V/V2V untouched; handler test for trailer mode with gate on.
- Measured: baseline 3/223 clip places on glossary numbers and 2/63 same-name identical (sandbox, 2026-10-30). Child 1 threshold ≥ 60% (proposed). Child 3: same-name single-variant places share a number in both projects; wrong merges = 0.

## Out of scope
- Removing `_PRESENT` from location IDs (#984/#968).
- Projects created before #986; no backfill or renumbering of saved storyboards and backgrounds.
- New places joining the series (spec C4, #767 B1-c).
- Granularity drift such as 다낭 vs 다낭 공항 (spec C6).
- Cross-project plate reuse (#775).
- Item and character IDs (#984), trailer mode, image-to-video, video-to-video.
- Prod measurement (by decision).
- Child 4/5 implementation detail, until step 12.
- Sandbox check of child 2 (step 7): deferred; gate stays OFF (2026-11-06).
