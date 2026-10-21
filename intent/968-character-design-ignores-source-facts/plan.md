# Plan: Character design follows source facts (gender, lasting look, present-day IDs)

Source: intent/968-character-design-ignores-source-facts/intent.md, spec.md
Issue: #968
Status: accepted; amended 2026-10-21 (child 7 added: stage 3 is the reporter's screen)
Date: 2026-10-20

## Context

A user reported that character design ignores the source: gender doesn't follow 그녀/그, one-scene
wounds and sweat get into the permanent look, and present-day characters get `_YOUNG` IDs. The spec
traced the causes. The glossary (the only stage that reads the novel) has no gender field. Detect's
gender never reaches the sheet prompt, and its protagonist-opposite rule rarely fires. The glossary
prompt's examples model the scene-state leak, and its suffix rule maps `_PRESENT` to ages 30-55. The
fix: the glossary records per-variant gender with a source quote, keeps descriptions to the lasting
look and uses `_PRESENT` for present day. Detect takes gender only from the glossary (unset when the
source has no cue) and gets the lasting-look rule. The card marks source-backed gender. Everything
sits behind two default-OFF gates, applies to new projects only, and goes sandbox first.

Requirement IDs below are the spec's: FR1-FR10, NFR1-NFR7.

**Amendment 2026-10-21.** The PD confirmed she means stage 3 "Character Design", not stage 5 PropDesigner,
and sandbox showed stage 3's input (the IdConverter chapter) has almost no pronouns left. Children 1-6
shipped as planned (children 3-5 serve stage 5, which the PD does not see). Child 7 is the stage 3 fix,
driven by the glossary's gender. See the spec's §1 amendment and §5.7.

## Files that change

**Backend**

| File | Change | Req |
|---|---|---|
| `mithril-backend/scripts/audit_character_source_facts.py` (new) | Read-only audit: `_YOUNG` count, transient-term count, gender distribution, evidence check | FR1, FR5-FR7 |
| `mithril-backend/app/core/character_facts_lint.py` (new) | Pure: `find_transient_state_terms`, `lint_present_variant`, `check_gender_evidence` | FR2, FR5-FR7 |
| `mithril-backend/app/prompts/id_converter.py` | Add `GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT` + `ACTIVE_ID_CONVERTER_GLOSSARY_SOURCE_FACTS_PROMPT` (`id_converter_glossary_source_facts`, `v1`); v1 template untouched | FR1, FR2, FR5, FR7, NFR1, NFR6 |
| `mithril-backend/app/prompts/registry.py` | Add the template to `ALL_PROMPT_TEMPLATES` | NFR6 |
| `mithril-backend/prompts.lock.json` | Relock (new entry only) | NFR6 |
| `mithril-backend/app/config.py` | `id_converter_glossary_source_facts_enabled: bool = False`, next to `id_converter_tag_only_enabled` (`:93`) | NFR1 |
| `mithril-backend/app/workers/handlers/id_converter_generation.py` | `_analyze_glossary_with_gemini` takes `source_facts: bool`, picks template + schema; post-process gender fields; first-conversion check in the glossary job before the call (`:217-226`); `record_prompt_call` uses the template actually used (`:245`); warn-only `lint_present_variant` log | FR1, FR7, NFR1, NFR4, NFR7 |
| `mithril-backend/tests/test_id_converter_glossary_source_facts.py` (new) | Gate/selection/schema/post-processing tests | FR1, NFR1, NFR4 |
| `mithril-backend/tests/test_character_facts_lint.py` (new) | Lint + evidence-check tests | FR2, FR5, FR7 |
| `eval/fixtures/character_source_facts/` (new) + `mithril-backend/scripts/probe_character_source_facts.py` (new) | 20 synthetic passages + runner (spec §5.1 B). Written now, **run only after budget approval** | FR2, FR5-FR7 |

**Frontend**

| File | Change | Req |
|---|---|---|
| `src/lib/ai/prompts/prop-detect.ts` (new) | `propDetectObjectsV1`, `propDetectCharactersV1` (`1.0.0`, byte-identical to today); later `propDetectCharactersV2` (`1.1.0`) | NFR6, FR3, FR6 |
| `src/lib/ai/prompts/lockRegistry.ts` | Add `prop-detect.ts` to `PROMPT_MODULE_FILES` | NFR6 |
| `prompts.lock.json` | Relock | NFR6 |
| `src/lib/ai/prompts/__tests__/promptVersionGuard.test.ts` | Remove `generate_prop_sheet/detect/route.ts` from `BYPASSING_ROUTES` | NFR6 |
| `src/app/api/generate_prop_sheet/detect/route.ts` | Render from templates; `callGeminiText` from `@/lib/ai/gemini` with `meta.promptVersion`; return `promptProvenance`; later accept and validate `characterSourceFacts`, pick V2, apply override | NFR6, FR3, FR6 |
| `src/app/api/generate_prop_sheet/detect/sourceFacts.ts` (new) | Pure `sanitizeSourceFacts`, `applySourceGender` | FR3 |
| `src/components/Mithril/services/firestore/types.ts` | `IdConverterVariant.gender?`, `genderEvidence?` | FR1, NFR3 |
| `src/lib/ai/validators/idConverter.ts` | Same two fields, optional, on `VariantSchema` | FR1, NFR3 |
| `src/components/Mithril/IdConverter/hooks/useIdConverterOrchestrator.ts` | Local variant type (`:24`) gets the two fields | FR1 |
| `src/components/Mithril/PropDesigner/types.ts` | `Prop.genderSource?: 'source' \| 'unset'`, `genderEvidence?`; pure `withSourceGender`; apply in `getCharacterDesignSheetPrompt` and the `csvDescription` branch of `getEasyModeCharacterPrompt` | FR3, FR4, NFR3 |
| `src/components/Mithril/PropDesigner/index.tsx` | Build `characterSourceFacts` from `idConverterGlossary` (next to `idDescriptions`, `:432`) when gated; send in `handleDetectCharacters` (`:1334`); map new response fields; carry them through the merge (`:1510`) and the save paths (`:709`, `:751`, `:977`, `:1036`); record `promptProvenance` | FR3, FR4 |
| `src/components/Mithril/PropDesigner/PropListView.tsx` | Gender chip (`:1781`): "from source" qualifier + quote line when `genderSource === 'source'`; unset stays empty | FR8 |
| `public/translations.csv` → `src/lib/i18n/translations.generated.ts` | `propdesigner_gender_from_source`, `propdesigner_gender_evidence` | FR8, NFR5 |
| Tests (new): `src/lib/ai/prompts/__tests__/propDetect.test.ts`, `src/app/api/generate_prop_sheet/detect/sourceFacts.test.ts`, `src/components/Mithril/PropDesigner/withSourceGender.test.ts`, `src/test/routes/propDetect.test.ts`, `src/components/Mithril/PropDesigner/PropListView.gender.test.tsx` | See Proof | |

Not touched: `mithril-backend/app/models/job.py` (the glossary isn't typed there, and detect is a
frontend route). The objects path of detect and `useGuidedPropBgDesign.ts:497` (objects only)
change only by the Phase-2 move.

## Order of work

One child issue at a time, in this order. Each step is its own commit, and the tree stays green.

**Child 1: Baseline (free).** Gates the rest.
1. `character_facts_lint.py`: `find_transient_state_terms(text) -> list[str]` (KO/EN deny list +
   lasting allowlist from spec §5.1), `lint_present_variant(entities) -> list[str]`,
   `check_gender_evidence(evidence, gender, source_text) -> bool`. Pytest (FR2, FR5, FR7). Done when:
   `pytest tests/test_character_facts_lint.py -q` passes.
2. `audit_character_source_facts.py`, modelled on `scripts/probe_timeline_variant_scope.py`
   (UTF-8 guard, `get_db`, read-only, `--project-id`/all). Steps 2-5 of spec §5.1 A. The evidence
   check reads source text through the existing `download_text_object` + `source_key`. Done when: it
   runs on sandbox and prints the counts; the baseline is posted on #968. Then on prod with read-only
   credentials, **only with your say-so**.
3. Fixture passages (20, synthetic, Korean) + `probe_character_source_facts.py` (before/after arms,
   2 seeds, no Firestore writes). Done when: `--dry-run` lists passages and arms with no model call.
   **The real run waits on budget approval (Q7).**

**Child 2: Glossary source facts (backend, gate OFF).**
4. Template (FR1, FR2, FR5, FR7): copy `GLOSSARY_SYSTEM_PROMPT` into
   `GLOSSARY_SOURCE_FACTS_SYSTEM_PROMPT` with the four spec §5.2 changes (gender section, description
   rule, rewritten examples, `_PRESENT` rule including "never `_YOUNG` for present day"). Register it
   and run `python -m scripts.prompts lock`. Done when: `pytest tests/test_prompt_lockfile.py
   tests/test_prompt_version_guard.py -q` passes and the lock diff only adds the new id.
5. Config gate + handler (NFR1, NFR4). In the glossary job, before the LLM call:
   `first = not ((await id_converter_service.get_data(job.project_id)) or {}).get("glossary")`;
   `use_facts = settings.id_converter_glossary_source_facts_enabled and first`. Pass it to
   `_analyze_glossary_with_gemini`, which picks the template and a schema with `gender`
   (enum `female|male|unknown`) + `genderEvidence` on variants. Post-process: drop both on
   non-CHARACTER; on CHARACTER default a missing `gender` to `unknown`, cut `genderEvidence` to 40
   characters and strip control characters (an empty quote when `unknown`). `record_prompt_call`
   gets the template used. After `validate_id_converter_glossary_output`, log
   `lint_present_variant` results (warn only). Done when: the new pytest passes; with the gate OFF,
   the prompt string and schema dict equal today's (asserted).
6. Frontend glossary types (FR1, NFR3): the TS type, zod schema and hook type get the two optional
   fields. Done when: `npx tsc --noEmit` is clean and the existing validator tests pass.

**Child 3: Detect onto the prompt system (frontend, no behavior change).**
7. `prop-detect.ts`: move both prompt bodies into templates whose render output is byte-identical.
   Add to `lockRegistry.ts`, `npm run prompts:lock`. Done when: a snapshot test on fixed input equals
   the strings captured from the current route **before** the move.
8. Route: `generateStructuredArrayWithRetry` calls `callGeminiText({ apiKey, params, maxRetries: 1,
   meta: { stage: 'prop_detect', routeKind: 'direct', promptVersion: <tpl>.version } })`. Keep the
   2-attempt JSON-repair loop and `recordTextCredit`. Return `promptProvenance` via
   `buildPromptProvenance`; both PropDesigner handlers (`:1334`, `:1614`) and
   `useGuidedPropBgDesign.ts:497` call `recordPromptProvenance`. Remove the route from
   `BYPASSING_ROUTES`. Done when: `npm test` (guard included) passes and `npx tsc --noEmit` is clean.

**Child 4: Source facts in detect and the sheet prompt (frontend, gate OFF).**
9. `sourceFacts.ts` (FR3): `sanitizeSourceFacts(raw, characterIds)` (key pattern
   `^[A-Za-z0-9_가-힣]{1,80}$`, key must be in `characterIds`, gender enum, evidence stripped and cut
   to 40) and `applySourceGender(chars, facts)` (known gives `Female`/`Male` + `source`; anything
   else gives `""` + `unset`). Vitest. Done when: `sourceFacts.test.ts` passes.
10. `propDetectCharactersV2` (`1.1.0`) (FR3, FR6): facts block; gender rule "use fact, else empty
    string"; the protagonist block's 성별 item and the Easy-mode "반대 성별" line removed; lasting-look
    rule for `description`/`characterSheetPrompt`/`variantVisuals`; schema `gender` description
    updated. Relock. Done when: lockfile check passes and a test shows V2 contains no "반대 성별".
11. Route wiring (FR3, NFR1): read `NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS === 'true'`; when ON and
    the sanitized facts are non-empty, use V2 and run `applySourceGender` after
    `ensureFamilyHasBase`; otherwise V1, unchanged. Done when: the contract test shows a
    byte-identical prompt with no facts or the gate OFF, and the override wins over a mocked model
    `gender`.
12. Sheet prompt (FR4): `withSourceGender(desc, gender)` prepends `Female.`/`Male.` unless
    `/\b(female|male|woman|man|girl|boy)\b/i` already matches. Apply in both builders when
    `genderSource === 'source'`. Done when: unit tests pass and a non-source prop's prompt is unchanged.
13. PropDesigner wiring (FR3, FR4, NFR3): build facts from `idConverterGlossary` when gated; send
    them in `handleDetectCharacters`; map `genderSource`/`genderEvidence` onto `Prop`; pass
    `genderSource` into the prompt builders; carry the fields through the merge and the save paths.
    Done when: `npx tsc --noEmit` is clean and `npm test` passes.

**Child 5: Card.**
14. CSV keys (ko first) + `npm run i18n:generate`. Chip: `Female (원문 기준)` and the quote line
    (`text-[10px] text-gray-500 line-clamp-1`, full quote in `title`) when `genderSource === 'source'`;
    otherwise unchanged. (FR8, NFR5.) Done when: component test, `npm run i18n:check`,
    `npm run i18n:generate -- --check` and `npm run lint` all pass.

**Child 6: Sandbox ON, measure, prod.**
15. (Optional, only if budget is approved) run the fixture after arm against the spec §5.6 step-0
    thresholds.
16. Sandbox: turn the backend gate ON, then the frontend gate. After ≥ 5 new sandbox projects (≥ 3
    minimum, Q9), run the audit against the spec §5.6 thresholds and manually read 2 projects'
    sheets. Done when: the results are posted on #968.
17. Prod flip (backend, then frontend) **only with your say-so**; audit again 2 weeks later.

**Child 7: Stage 3 Character Design (added 2026-10-21; built, committed, deployed to sandbox).**
Files: `src/lib/ai/prompts/character-sheet.ts` (`characterAnalyzeV2` `1.1.0`), `prompts.lock.json`,
`src/lib/ai/sourceGender.ts` (+ test), `src/app/api/generate_character_sheet/analyze/route.ts`,
`src/components/Mithril/shared/characterSourceFacts.ts` (+ test; PropDesigner now uses it),
`MithrilContext.tsx` (`startCharacterSheetAnalysis`), `Studio/hooks/useGuidedDesign.ts`,
`src/test/routes/characterAnalyze.test.ts` + snapshot. Order as built:
1. Snapshot the gate-OFF analyze prompt from the unchanged route (`0021c30f`).
2. `sourceGender.ts`: `hasGenderCue`, `quoteInSource`, `enforceSourceGender` (`f5c050de`).
3. `characterAnalyzeV2` + route enforcement + relock (`798d526f`). Sandbox showed this alone left 윤재
   empty, because the chapter has 2 of 49 그녀 and 6 of 66 그는-forms.
4. Glossary facts: the client builds `characterSourceFacts` and the route applies it by character name
   (known wins, unknown blanks, no fact falls back to the verified-quote check) (`9e0da06b`).
   Done when: `npm test`, `tsc` and `npm run lint` (exit 0) pass, and a sandbox re-run of stage 3 matches the
   glossary (done: 수아 female, 윤재 male, three empty, 0 transient terms).

**Backend follow-up after the first sandbox project (child 2 amendment, `ed4425d9`, `c516ee8e`).**
`id_converter_glossary_source_facts` is now `v2`: the quote must itself contain a cue, 입원/초췌/깁스 are named
as scene states, and the handler sets `unknown` when the quote holds no cue. The audit lint gained those
terms and stopped flagging `찢어진 눈`; `--source-file` lets the audit read a local source.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 4-5, a new glossary prompt on a live, auto-chained stage.** IdConverter chains straight into batch tagging, and every later stage keys on its IDs | A prompt that drops or merges entities silently breaks a new project end to end | Gate OFF, first conversion only, sandbox first; the audit compares glossary shape with the baseline (a >20% drop fails); the fixture run catches it earlier if approved |
| `callGeminiText` retries (default 3 attempts, 2s backoff) stack on the route's own JSON loop | Up to 6 calls and longer latency | `maxRetries: 1` (it counts total attempts, `gemini.ts:77`), so behavior matches today; the wrapper rethrows the raw error, so the route's 503 handling still works |
| Byte-identical claim in step 7 | A whitespace slip is a silent prompt change under `1.0.0` | Capture today's rendered strings in the test **before** moving the code |
| First-conversion check via `glossary` truthiness | A project whose upload writes an empty `glossary` first still counts as first (intended); a project with a glossary but no `glossaryVersion` (pre-#771) must count as existing | Check `glossary` non-empty, not `glossaryVersion` |
| Optional `gender` in the response schema | Gemini may omit it on some variants | Default to `unknown` in post-processing; the audit reports the share |
| `withSourceGender` regex matches a gender word that isn't about the character (e.g. "a man in the crowd" in the description) | The gender prefix is skipped when it was needed | Only ever skips adding, never removes; `\b` stops "human" matching; covered by a unit test |
| Image model still picks a gender for unset characters (spec C5) | Sheets for no-cue characters can flip between generations | Accepted by decision Q4; the audit reports the `unknown` share |
| Gemini structured-output schema: adding enum fields with a large glossary | Output-token growth on long novels | ~2 short fields per variant; glossary doc far below 1 MiB (#895) |
| **Pronouns are erased downstream of IdConverter** (found at child 7) | Any stage reading the converted chapter or clips cannot read gender from text; a text-only rule leaves obvious genders empty | Gender comes from the glossary, keyed by ID; stage 3 and PropDesigner both use it. Other stages (`generate-profile`, storyboard text) are not covered |
| One gate covers stage 3, stage 5 detect and the guided step | The prod flip enables stage 5 detect V2, which has never run on real data | Route tests only; accept or split the flag (spec C12) |
| Strict cue list leaves 남자/여자/아버지/아내 characters empty | PD sees blank genders she would expect filled | Unset is valid (Q4); widen the list in lint, `sourceGender.ts` and both prompts together if she objects (spec C13) |
| Cue lists in `character_facts_lint.py` and `sourceGender.ts` drift apart | Backend and frontend disagree on what counts as a cue | Mirrored test tables; edit both together |

## Rejected alternatives

- **Bump `id_converter_glossary` in place to v2:** can't default OFF. Sibling template per the #884 precedent.
- **Edit the detect prompt inline:** passes CI but breaks prompt-management; the move is cheap and serves #719.
- **Trust the prompt alone for gender in detect:** the deterministic override makes FR3 hold at 100%; the prompt rule stays so the model's other fields agree.
- **Re-read the source in detect for pronouns:** detect has no source text, and sending a novel per detect call costs a lot; the glossary already reads it once.
- **Put gender into the glossary Korean description text** instead of a field: no way to tell source from guess, and no evidence to check.
- **Auto-rename `_YOUNG` → `_PRESENT` in post-processing:** a rename the model didn't intend can collide with a real flashback variant; the lint warns, the prompt decides.
- **Separate gate for gender on re-conversions:** existing projects are out of scope (Q5).

## Proof

- FR1: `test_id_converter_glossary_source_facts.py` (schema has fields; non-CHARACTER drops them; evidence ≤ 40 chars); audit evidence-check pass rate.
- FR2: `test_character_facts_lint.py::check_gender_evidence`; audit ≥ 95% evidence holds (spec §5.6); fixture ≥ 11/12 if approved; manual read of 2 sandbox projects.
- FR3: `sourceFacts.test.ts`; `src/test/routes/propDetect.test.ts` (override beats the model; unknown gives `""`); audit 100% detect = glossary.
- FR4: `withSourceGender.test.ts` covering both builders.
- FR5/FR6: `test_character_facts_lint.py`; audit transient-term rate below baseline, 0 for 피/땀/눈물.
- FR7: lint test; audit present-day `_YOUNG` = 0.
- FR8: `PropListView.gender.test.tsx` (source / unset empty / old prop).
- FR9: `characterAnalyze.test.ts` (glossary fact beats the model, `unknown` blanks, no fact falls back to the verified quote, invalid facts dropped, gate OFF ignores facts), `sourceGender.test.ts`; sandbox stage 3 read against the glossary and the source file.
- FR10: V2 prompt test; lint over sandbox stage 3 characters (0 hits).
- NFR1: gate-OFF byte-identical asserts (backend prompt + schema; frontend prompt).
- NFR3: old-doc tests (variant without `gender`, prop without `genderSource`).
- NFR4: handler test: gate ON + existing glossary uses v1.
- NFR5: `npm run i18n:check`, `npm run i18n:generate -- --check`, `mithril/no-raw-hangul`.
- NFR6: `npm run prompts:lock:check`; backend prompt-guard pytest; `promptVersionGuard.test.ts` with detect off the list.
- NFR7: evidence is verbatim (audit substring check); no translation step added.
- Every step: `npx tsc --noEmit` (frontend), `npm run lint`, `npm test`, backend `pytest -q`.
- Baseline: audit run in child 1, posted on #968; thresholds pre-registered in spec §5.6.
- Coverage gaps: none. Every FR/NFR has a step and a Proof line.

## Status (2026-10-21)

Done: children 1-5 and 7, plus the glossary v2 amendment. All are committed, and backend and frontend are
deployed to sandbox with both gates ON. Sandbox read: two new projects with the new glossary prompt
(`AGdBdo78F1XvmhVfctuZ`, `rRRgcJen0FO7ATXtAcqt`), and stage 3 matches the glossary on the second.
Not done: the PD's own project (the real acceptance test), a third sandbox project (the §5.6 minimum),
the card UI check by eye, the optional paid fixture run, PropDesigner detect on real data (skipped: the PD
does not see it), the prod flip (needs the PD's confirmation and Rafi's say-so), and the prod audit two weeks
later. The prod baseline audit was not run (Rafi, 2026-10-20).

## Out of scope

- Other protagonist-opposite defaults (hair, eyes, outfit, expression, personality).
- Existing projects, migrations, backfills, re-conversions.
- Sheet image quality.
- A gender edit control (Q6).
- Auth on the detect route (pre-existing; separate issue suggested in spec C1).
- `prop-name.ts` is also missing from `lockRegistry.ts`. Noticed while planning; not fixed here, worth its own issue.
- Running the paid fixture set before budget approval.
- A "from source" chip on the stage 3 card (decision 2026-10-21).
- Gender in stages other than stage 3 and stage 5 (spec C11), and an edit control for gender.
- A separate issue for the guided flow: it shares `/analyze` and so gets the stage 3 fix, but it was not tested on its own.
