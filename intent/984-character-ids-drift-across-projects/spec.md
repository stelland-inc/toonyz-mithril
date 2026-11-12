# Spec: One character ID per person across a series

- **Issue:** #984 (child of #979; related #832, #968, #985)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-06

Backend glossary job; a PD panel only if measurement calls for it. Behind a new gate, default OFF. RC3 needs no
change of its own: it copies whatever IDs the glossary holds.

---

## 1. Summary

After the glossary LLM call and before anything is saved or tagged, the glossary job looks up each
named character of a project that belongs to a series in a new **series character registry**, keyed
on the Korean name. On a hit it rewrites the **name part** of every variant ID of that character to
the registry's canonical name part; the variant suffix (`_PRESENT`, `_CHILD`…) stays as the model
wrote it under #968's rule. On a miss it registers the character with the name part the model wrote.
The first project of a series therefore fixes each named character's spelling; every later project
reuses it. Every join is logged on the glossary job. A PD panel to undo a join or confirm a
short/full-name pair is built only if the sandbox numbers call for it (D8).

The **identity ID** is `C_<NAME>`, the ID without its variant suffix. Variant sets may differ per
episode (a flashback episode adds `_CHILD`); that is per-project appearance, which the intent keeps
free.

## 2. Facts (from code, 2026-11-06)

1. IDs are made only by the glossary LLM call (`_analyze_glossary_with_gemini`,
   `id_converter_generation.py:584`); the prompt says `CAPITALIZED_SNAKE_CASE` with a type prefix
   and a life-stage suffix (`app/prompts/id_converter.py:96-118`). Nothing reads earlier projects.
2. Order in `process_glossary_analysis`: LLM → `validate_id_converter_glossary_output` → save
   (`update_glossary`, `:274`) → `repair_tag_prefixes` (`:290`) → chain batch conversion (`:305`) →
   QA. **The glossary is saved before the prefix repair**, so a repaired prefix reaches the batch
   tags but not the stored glossary. A rewrite for #984 must run before the save.
3. Batch conversion tags the source text with glossary IDs and is told never to invent one
   (`id_converter.py:301-305`). Whatever IDs the saved glossary holds are the ones the text, RC3
   prompt 01 and every later stage see.
4. A glossary entity is `{ name (Korean), type CHARACTER|ITEM|LOCATION, role main|supporting|extra,
   variants[{ id, description, ageCategory?, gender? }] }` (`_glossary_response_schema`, `:503`).
5. #968's rule (`_SOURCE_FACTS_ID_RULE`, `id_converter.py:175`): `_PRESENT` for the present
   timeline at any age, never `_YOUNG`; gated by `ID_CONVERTER_GLOSSARY_SOURCE_FACTS_ENABLED`
   (default OFF, **ON on sandbox**), first conversion of a project only.
6. `job.series_id` reaches the glossary job and is stored (`update_glossary(series_id=…)`). Since
   #986 a project picks its series at creation; RC3 types share their base type's series
   (`fromRc3ProjectType`).
7. The series location registry lives at `series/{seriesId}/locationRegistry/map`
   (`LocationRegistryService`, `firestore.py:4308`), transactional, with `nameAliases` and
   `nameSplits` designed in #985 §5.3 and a PD answers route that takes a `kind` (#985 §5.4).
8. RC3 reads only the asset prefix of an ID (`asset_kind`, `app/core/rc3_binding.py:48`); no RC3
   code parses the name or age part.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| | *Accepted by Rafi 2026-11-06 as recommended (D8 made conditional).* | | |
| D1 | How IDs become equal | **Rewrite after the LLM** (deterministic, in code). Not: telling the model the cast (it may ignore it, #985 C3), nor romanising Korean in code (breaks foreign names, `JE_IKOP`; changes every standalone project too). | Fact 1/3: one choke point before anything is tagged. Keeps the model's spelling the first time, so foreign names stay readable. |
| D2 | What is rewritten | The **name part** only. Name part = the entity's variant IDs' longest common `_`-token prefix after `C_`; for a single variant, the ID with trailing suffix tokens removed (closed list: `PRESENT PAST CHILD PRETEEN TEEN YOUNG ADULT ELDER ELDERLY BEFORE AFTER` + digits; a variant ID with no `_`, e.g. the model echoing `"id"`, is ignored). Rewritten ID = `C_` + canonical + the model's suffix. | Intent: identity, not look. The suffix carries #968's age rule (fact 5) and stays per project. |
| D3 | Where | New pure `app/core/character_registry.py` (name key, name-part split, rewrite) and `CharacterRegistryService` in `firestore.py`. Called in `process_glossary_analysis` **after validate, before `update_glossary`** (fact 2). Fails open: any error logs and keeps the model's IDs. | Backend refactor pattern. A registry outage must never fail a glossary. |
| D4 | Registry doc | `series/{seriesId}/characterRegistry/map`: `names {nameKey: canonical}`, `nameAliases {nameKey: nameKey}` (PD, append-only), `nameSplits {projectId: [nameKey]}` (PD "different person"), `nameOrigins {nameKey: projectId}`. Same shape and transaction pattern as #985 §5.3, minus numbers. | Intent constraint: one registry design for characters and places. A separate doc keeps the location numbering untouched. |
| D5 | Name key | Korean `name`, NFC, spaces and `·` removed. Lookup `nameAliases` first, then `names`. | Intent Q4: an exact name joins automatically. |
| D6 | Which characters join | `type == CHARACTER`. `main` and `supporting` characters **read and write** the registry; `extra` characters **read only** (they join a spelling the series already holds, never set one). A bare role name (`할머니`, `의사`, `엄마`) is never joined; a possessive (`수아의 엄마`) or named prefix is. *(Amended 2026-11-10, see plan.md.)* | Intent Q3: named characters only. Child 1 (10 of 16 role-only names were `role != extra`) showed `role` alone does not separate named from role-only people, so a generic-name guard was added. Sandbox showed `role` flipping between runs (supporting in one project, extra in the next) and leaving one person with two IDs, so extras may join; a descriptive extra name (`금발머리 남자`) can be two people, so they may not register. |
| D7 | Unsure pairs | One name contained in the other (수완 / 이수완) is **not** joined. It is recorded on the glossary job as a "same person?" candidate; only a PD "yes" (child 5 panel, if built) writes `nameAliases` for the next glossary run. | Intent Q4: PD confirms only when unsure. For characters, containment is a short/full name, unlike places (#985 found part-of). |
| D8 | PD panel (**conditional, child 4**) | Built only if child 3's sandbox numbers justify it (short/full pairs left unjoined, wrong merges found). If built: in the IdConverter glossary view, for a project in a series, "Joined: 유라 → `C_YURA` (from episode …)" with **different person**, and "Same person?" pairs with **yes** / **no**; writes through the #985 answers route with `kind: "character"`; answers apply to the next glossary run; all copy via `t()`. Until then, joins and "same person?" candidates are logged on the glossary job, and a wrong join is fixed by hand. | The automatic join (D1–D6) needs no UI. The panel only adds coverage (short/full names, 19 pairs in the audit) and an undo; measure before building, as #985 §5.4. |
| D9 | Series already in progress | When a series has no registry doc, seed it once, in the same transaction, from the series' existing glossaries, oldest project first; first name wins. Existing projects are read, never rewritten. | Without seeding, a series made before the gate would start over at its next episode. |
| D10 | Gate | `CHARACTER_REGISTRY_ENABLED`, default OFF, `app/config.py`. Off, or no `series_id`: the glossary job is byte-identical to today. | CLAUDE.md gate rule; intent constraint. |
| D11 | Not changed | The glossary prompt and its version; batch conversion; RC3 package; `character_canon.py` (it maps tokens many-to-one already). | Fact 8, intent constraints. |

## 4. Requirements

- R1. Gate on, project in a series: a named character whose Korean name is in the registry gets the
  registry's name part on every variant; the suffixes are the model's.
- R2. A named character not in the registry is registered with the model's name part, in a
  transaction safe against two episodes of one series running at once.
- R3. Extras, items and places are never rewritten and never registered.
- R4. Names where one contains the other are not joined. They are recorded as "same person?"
  candidates on the glossary job. If child 4 is built, they appear in the panel and a "yes" makes
  the next glossary run join them.
- R5. Every join is recorded on the glossary job (name, canonical, origin project). If child 4 is
  built, "different person" on a join makes the next glossary run of that project register the name
  apart. The `nameAliases` / `nameSplits` fields are read by the service from child 2 on, so the
  panel adds writes only.
- R6. The rewrite happens before the glossary is saved and before batch conversion, so the stored
  glossary, the tagged text and RC3 prompt 01 all hold the same IDs.
- R7. Gate off, no series, or any registry error: glossary output identical to today.
- R8. A series with existing projects and no registry is seeded from them before the first lookup.
- R9. RC3: on two new sandbox projects of one series from the same source, each named character has
  the same identity ID in both glossaries and both RC3 story packs; 0 wrong merges by hand review.

## 5. Risks and proof

- **Name-part split is wrong** for an unusual ID (`C_HANYEOREUM_IN_HANGYEOUL_BODY_PRESENT`: the
  common prefix of 한여름's variants is `HANYEOREUM`, which is right; a single odd variant could
  keep extra tokens). Mitigation: unit tests on the 97 audit cases; a split that leaves an empty
  name part keeps the model's ID.
- **`role` misclassifies** a named character as extra (no join, a miss) or a role-only one as
  supporting (a possible wrong merge). Child 1 counts both on sandbox before the gate goes on.
- **Homonyms**: two different people with one Korean name in one series. Rare; "different person"
  fixes the next run.
- **First project's spelling becomes canon**, even a bad one (`id_C_JUYEON_PRESENT`). The existing
  validator/repair runs first; renaming canon is out of scope (alias later).
- **Body swap** stays a PD question: the two sandbox projects file the swapped variant under
  different people. #984 never merges two people; it does not decide whose variant it is.

Proof:

1. Unit (`tests/test_character_registry.py`): name key; name-part split and rewrite over the audit
   IDs; containment → no join; extras join a registered spelling but never register; bare role names skipped; empty split → unchanged.
2. Service (`tests/test_character_registry_service.py`): lookup/register, aliases, splits, seeding,
   concurrent registration.
3. Handler (`tests/test_id_converter_character_registry.py`): gate on/off, no series, registry
   error → today's output (R7); saved glossary and chained batch entities hold the rewritten IDs
   (R6).
4. Frontend (child 5 only): panel tests; `tsc`, `test`, `lint` exit 0, `i18n:generate -- --check`.
5. Sandbox (needs your go, paid IdConverter + RC3 runs): two new projects in one series from the
   same source; audit glossaries and RC3 story packs (R9). Baseline: 6/97 identical sets; RC3 pairs
   in the intent.

## 6. Delivery (child issues, one at a time)

1. **Measure** (free, read-only): tracked audit script over sandbox glossaries and RC3 story packs;
   name-part split accuracy on the 97 cases; how `role` separates named from role-only.
2. **Core + registry service** (D2–D5, D9; gate off): pure module, service, tests.
3. **Glossary wiring** (D3, D6, D10): rewrite before save; handler tests.
4. **Sandbox check** (R9, needs your go): two new projects of one series; count joins, unjoined
   short/full pairs and wrong merges. Decides child 5.
5. **PD panel, only if child 4 justifies it** (D7, D8): answers route `kind: "character"`, proxy,
   panel, i18n. Then a prod decision. If it is not built, the intent outcome "a joined pair can be
   undone as different person" is amended to "fixed by hand", as #985 did for its merge outcome.

## 7. Open questions

Answered 2026-11-06 (Rafi):

1. D1: rewrite in code only, after the LLM call. No prompt change.
2. D6: `role != extra` is the named test; child 1 measures it. *(Amended 2026-11-10: extras read the registry but never write it; bare role names are never joined.)*
3. D9: seed the registry from the series' existing projects, oldest first.
4. D8: the panel is conditional (child 5), decided from child 4's sandbox numbers. A join is the
   automatic rewrite itself and needs no UI; the panel only adds short/full-name pairs and an undo.

None open.
