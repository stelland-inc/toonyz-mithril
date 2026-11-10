# Plan: One character ID per person across a series

Source: intent/984-character-ids-drift-across-projects/intent.md, spec.md (090cea2b, accepted)
Issue: #984
Status: accepted
Date: 2026-11-06

## Context

The IdConverter glossary job mints character IDs from scratch per project, so the same person gets
`C_YOORA_PRESENT` in one episode and `C_YURA_PRESENT` in the next (sandbox: 6/97 identical sets).
RC3 (now the main pipeline) copies glossary IDs into prompt 01 and keys sheets, reference images and
style anchors on them, so it inherits the drift. Spec: after the glossary LLM call and before the
save, rewrite the **name part** of named characters' variant IDs from a series character registry
keyed on the Korean name; first project of a series fixes the spelling. This plan covers children
1–3 (measure, core + service, glossary wiring). Child 4 (paid sandbox check) and child 5 (PD panel,
conditional) are outlined only. Backend only, behind `CHARACTER_REGISTRY_ENABLED` (default OFF). No
prompt, RC3 or frontend change.

## Files that change

Backend only (`mithril-backend/`).

| File | Change | Req |
|------|--------|-----|
| `scripts/audit_character_ids.py` (new) | read-only audit: glossaries + `rc3Runs` story packs per series / inferred IP group; name-part split check; `role` vs role-only names | R9 baseline, D6 |
| `app/core/character_registry.py` (new) | pure: `name_key`, `name_part`, `rewrite_entity`, `apply_registry` (data, entities, project_id) → (rewrites, doc update, report) | R1–R5 |
| `tests/test_character_registry.py` (new) | pure-module tests over the audit's ID shapes | R1–R5 |
| `app/services/firestore.py` | `CharacterRegistryService` (`series/{id}/characterRegistry/map`): `resolve()` transactional, `_seed_from_series()`; `get_character_registry_service()` | R2, R8 |
| `tests/test_character_registry_service.py` (new) | resolve/register, aliases, splits, seeding, concurrent register, unique name part | R2, R5, R8 |
| `app/config.py` | `character_registry_enabled: bool = False` | R7 |
| `app/models/job.py` | `JobDocument.character_registry_report: dict \| None = None` (additive; frontend does not read it) | R4, R5 |
| `app/workers/handlers/id_converter_generation.py` | call the service after validate/lint, **before** `update_glossary`; rewrite `entities` in place; store report on COMPLETED; fail open | R1, R6, R7 |
| `tests/test_id_converter_character_registry.py` (new) | handler: gate on/off, no series, registry error, saved glossary + chained batch hold rewritten IDs | R6, R7 |

Reused: the pure-`_apply` + `@firestore.async_transactional` pattern of
`LocationRegistryService.allocate` (`firestore.py:4409`); `IdConverterService.get_data`
(`firestore.py:4107`) for seeding; `validate_id_converter_glossary_output`
(`app/core/validators.py:56`) and `lint_present_variant` (`app/core/character_facts_lint.py:94`) run
first, unchanged. `repair_tag_prefixes` keeps its current place (after the save — an existing
mismatch, separate bug).

## Order of work

Each step one commit, tree green: `pytest` (backend), prompt lock guard unchanged (no prompt edit).

**Child 1 — measure (free, read-only)**

1. `scripts/audit_character_ids.py` (R9 baseline, D2, D6). `--env-file sandbox/.env`; credential
   setup in try/except printing only `type(exc).__name__`. Groups projects by `seriesId`, else by
   the existing inferred-IP rule (≥2 shared character names). Reports: (a) identical variant-ID sets
   per character across projects (baseline 6/97); (b) identical **name part** after the D2 split;
   (c) name-part split failures (empty, or variants of one entity disagreeing); (d) for every
   cross-project same-name character, its `role`, plus a list of names that look role-only for hand
   review; (e) RC3 story-pack character IDs per series. Done when: the report runs on sandbox and its
   numbers are posted on #984, including how many role-only names are `extra` (D6) — **stop and ask
   if `role != extra` lets role-only names through often**.

**Child 2 — core + registry service (gate OFF, nothing calls it yet)**

2. Pure module `app/core/character_registry.py` (R1–R5; D2, D5–D7).
   - `name_key(name)`: NFC, strip whitespace and `·`.
   - `name_part(entity)`: `C_` stripped; multi-variant → longest common `_`-token prefix; single →
     strip trailing tokens from the closed list (`PRESENT PAST CHILD PRETEEN TEEN YOUNG ADULT ELDER
     BEFORE AFTER`, digits); empty → `None`.
   - `apply_registry(data, entities, project_id)` → `(rewrites {old_id: new_id}, update | None,
     report)`: for `CHARACTER` and `role != "extra"` only; skip names in `nameSplits[project_id]`
     (register apart); lookup `nameAliases` → `names`; hit → rewrite name part, keep suffix; miss →
     register the model's name part, made **unique in the series** (`_2`, `_3` if another name key
     already holds it); containment pairs (one key inside another) → report `candidates`, no join;
     `name_part` `None` → unchanged, reported. Report: `joins`, `registered`, `candidates`,
     `skipped`.
   Done when: `tests/test_character_registry.py` covers the audit shapes (`C_YOORA_PRESENT` →
   `C_YURA_PRESENT`; `C_HANYEOREUM_BEFORE_ACCIDENT` + `…_IN_HANGYEOUL_BODY_PRESENT` split to
   `HANYEOREUM`; 수완/이수완 candidate only; extra/ITEM/LOCATION untouched; alias and split honoured;
   name-part collision gets `_2`).
3. `CharacterRegistryService` in `firestore.py` (R2, R5, R8; D4, D9). `resolve(series_id,
   project_id, entities)`: no series → `({}, empty report)`. Seed: if the doc is missing, read the
   series' projects (`projects` where `seriesId == id`, sorted by `createdAt` in Python, current
   project excluded) and their glossaries via `IdConverterService.get_data`, fold them through
   `apply_registry` oldest first — outside the transaction; inside it, write the seed only if the doc
   is still missing. Then one transaction: read, `apply_registry`, `set(merge=True)`. Done when:
   `tests/test_character_registry_service.py` (fake db, same style as `test_location_registry.py`)
   covers register, hit, alias, split, seed oldest-first, seed skipped when doc exists, two
   concurrent resolves never give one name part to two names.

**Child 3 — glossary wiring (gate)**

4. Gate + job field (R7). `character_registry_enabled` in `app/config.py` next to the IdConverter
   gates; `JobDocument.character_registry_report`. Done when: config and model tests pass; gate
   default False.
5. Wire into `process_glossary_analysis` (R1, R6, R7). After `validate…` / `lint_present_variant`,
   before `update_glossary`: if gate and `job.series_id`, `try: rewrites, report = await
   get_character_registry_service().resolve(...)`; apply `rewrites` to `entities` in place; `except`
   → log warning, report `{"error": type}`, IDs untouched. Pass `character_registry_report` to the
   COMPLETED `update_job_status`. Done when: `tests/test_id_converter_character_registry.py` shows
   gate off / no series → `update_glossary` and `_chain_batch_conversion` receive today's entities;
   gate on → both receive the rewritten IDs (R6); service raising → today's entities and the job
   still completes (R7). Existing `test_id_converter_*` suites unchanged.

**Child 4 — sandbox check (outline; paid, needs your go)**

6. Deploy backend to sandbox, set `CHARACTER_REGISTRY_ENABLED=true`. Two new `text-to-video-rc3`
   projects in one new series from the same source; IdConverter on both; one RC3 run each. Rerun
   step 1's audit. Done when: named characters share the identity ID in both glossaries and both
   story packs (R9), wrong merges = 0 by hand review, unjoined short/full pairs counted. Decides
   child 5; numbers posted on #984.

**Child 5 — PD panel (outline; only if child 4 justifies it)**

7. Plan update only: answers route `kind: "character"` (shared with #985 §5.4), proxy, IdConverter
   panel, i18n. Written here before building. If not built, amend the intent outcome "can be undone"
   to "fixed by hand".

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Step 5 (riskiest): rewrite on the live glossary path** | Every later stage and the tagged text take these IDs; a bad rewrite corrupts a whole project | Gate OFF; fail open; rewrite only the name part; handler tests assert gate-off output is identical; sandbox only until child 4 |
| Name-part split wrong on odd IDs | Wrong canonical joins or a garbled ID | Step 1 measures split failures on real IDs first; `None` split → unchanged |
| Two names, one name part | Intent: two people never share an ID | Uniqueness suffix in `apply_registry`; concurrency test |
| `role` misclassifies | Role-only joins (wrong merge) or named misses | Step 1 counts it; stop-and-ask point |
| Seeding cost on a big series | Reads every member glossary once (docs up to ~1 MiB, #895) | Only when the registry doc is missing, once per series |
| Glossary job re-run on a project | Joins to its own earlier spelling | Intended: the registry already holds this project's names |

## Amendments after implementation (2026-11-10)

Found by the step 1 audit and the first sandbox runs; code in `7b6accc0` and earlier.

- **Generic role names are never joined** (step 1 stop-and-ask: 10 of 16 role-only names were
  `role != extra`). A bare role word (`할머니`, `의사`) is skipped; a possessive (`수완의 할머니`)
  or named prefix still joins. `ELDERLY` joined the closed suffix list.
- **The glossary job had no `series_id`.** The submit request carries none, so step 5's gate never
  fired in the real flow. `create_id_converter_glossary_job` now reads `projects/{id}.seriesId`,
  behind `CHARACTER_REGISTRY_ENABLED`. Step 5's tests had set `series_id` on the job by hand.
- **`extra` characters read the registry but never write it.** Role drifts between runs
  (supporting in one project, extra in the next) and left one person with two IDs. A descriptive
  extra name (`금발머리 남자`) can be two people, so extras still cannot set a spelling. Covered:
  supporting then extra. Not covered: extra then supporting, and extra then extra.
- **A variant ID with no `_`** (the model echoing `"id"`) is ignored by the name-part split.

Step 6 first result (sandbox, new series): 수아, 최윤재 and 민희 carry one ID in both RC3 story
packs, 0 wrong merges. Locations differ (#985). The glossary's item list varies between runs (#1015).

## Rejected alternatives

- Cast in the prompt (spec D1): model may ignore it (#985 C3); prompt + lock change.
- Romanising Korean in code (D1): breaks foreign names, changes standalone projects.
- Seeding inside the transaction: Firestore transactions can't run the `seriesId` query cleanly and
  would hold the lock across many reads; seed outside, write only if still missing.
- Storing the report on the idConverter doc: that doc is near the 1 MiB limit on long novels (#895);
  the job doc is per run.
- Fixing the save-before-repair order here: separate bug; changing it alters today's stored
  glossaries.

## Proof

- R1, R3, R4: `tests/test_character_registry.py`.
- R2, R5, R8: `tests/test_character_registry_service.py`.
- R6, R7: `tests/test_id_converter_character_registry.py`; existing `tests/test_id_converter_*`.
- R9: step 6 (sandbox, paid) vs step 1's baseline (6/97 identical sets; RC3 pairs in the intent);
  threshold: every named character same identity ID, 0 wrong merges.
- D6: step 1 report.
- Always: backend `pytest`, `ruff` on touched files, prompt lock guard green.

## Out of scope

From the intent: rewriting existing projects' IDs; appearance consistency; reusing earlier RC3
sheets/refs/anchors; RC3 reading canon; characters the glossary misses (#1013); location IDs
(#985); I2V/V2V. Deferred by this plan: child 5 panel details; the save-before-repair ordering bug;
renaming a canonical spelling.
