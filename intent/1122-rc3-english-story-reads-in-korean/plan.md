# Plan: An RC3 project can write its content in English

Source: intent/1122-rc3-english-story-reads-in-korean/intent.md, spec.md
Issue: #1122
Status: draft
Date: 2026-12-14

## Context

Every RC3 stage writes its narrative fields in Korean because #1010's language block is a constant. The demo is
prepared from an English story for an audience that doesn't read Korean.

The spec (D1–D12):
- **The switch** is `projects/{id}.outputLanguage`, `ko` by default. There is no backend flag. The project is set on
  create or in settings, and the upload asks once when the story looks English.
- **English prompts** are siblings: each template carrying a Korean block gets `{id}_en`, with that block swapped for
  an English one placed last. `call_stage` swaps the finished template, so selection code doesn't move.
- **Beside the stages:** the glossary gets `_en` siblings (with English gender cues), voice casting reads English
  gender words, and the background set line shows the English text.

Korean projects send exactly today's prompts. The lock only gains entries, and the fixtures are not regenerated.

Checked on 2026-12-14: 61 registered templates carry a Korean block, each exactly once (01 ×3, 02 ×3, 03 ×20 with
the source and Step 3 variants, 05 ×20, 06 ×12, 07 ×1). The `with_source` wrapper (`rc3_direction_source.py:38`) is
the pattern to follow.

## Files that change

Backend (`mithril-backend/`)

| File | Change | Req |
|------|--------|-----|
| `app/prompts/rc3_language.py` | `RC3_LANGUAGE_RULES_EN`, `language_lines_en(stage)`, `stage_of_block(text)`; Korean constants untouched (D3) | R1, R5 |
| `app/prompts/rc3_english.py` (new) | `english(template)`, `english_siblings(templates)` (D4) | R4, R5 |
| `app/prompts/registry.py` | `ENGLISH_TEMPLATES` built from the base list; appended to `ALL_PROMPT_TEMPLATES` (D4) | R1, R4 |
| `prompts.lock.json` | 61 + 3 added entries, none changed | R1 |
| `app/workers/handlers/rc3_calls.py` | `output_language(recorder)`, `stage_template(recorder, template)`; `call_stage` swaps before `ask_stage` (D5, D6) | R3, R6, R7 |
| `app/workers/handlers/rc3_semantic_review_generation.py` | Resolve the template before writing `promptVersion` (D5) | R6 |
| `app/prompts/id_converter.py` | Three `_en` glossary templates (D7) | R8 |
| `app/workers/handlers/id_converter_generation.py` | One project read; `_glossary_template(…, english)` at both uses (`:392`, `:876`) (D7) | R8 |
| `app/core/rc3_voices.py` | English gender words when the text has no Hangul (D8) | R9 |
| `scripts/audit_rc3_language.py` | Reads each project's `outputLanguage`; flags Hangul on `en` projects | Sandbox check |
| `tests/test_rc3_english_templates.py` (new) | R1, R4, R5 | R1, R4, R5 |
| `tests/test_rc3_output_language.py` (new) | `call_stage` and the semantic review | R3, R6, R7 |
| `tests/test_id_converter_glossary_english.py` (new) | R8 | R8 |
| `tests/test_rc3_voices.py` | R9, from the shared case file | R9 |
| `tests/fixtures/voice_gender_cases.json` (new) | One case table for Python and TypeScript | R9 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `src/components/Mithril/services/firestore/types.ts` | `outputLanguage?: 'ko' \| 'en'` on the project type (D1) | R10 |
| `src/lib/rc3/outputLanguage.ts` (new) + test | `projectOutputLanguage(project)`, `readsAsEnglish(text)` (D1, D12) | R13, R14 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 6 keys (spec §4) | R12 |
| `src/components/Mithril/OutputLanguageField.tsx` (new) + test | 한국어 / English choice, `src/ui` tokens (D2) | R10 |
| `src/components/Mithril/CreateProjectPage.tsx` | The field beside `ContinuitySection` (`:631`), RC3 types only, written only when touched (D2) | R10 |
| `src/components/Mithril/RenameProjectModal.tsx` | The field beside `ContinuitySection` (`:166`), saved with `updateProject` (D2) | R10 |
| `src/components/Mithril/services/firestore/projects.ts` | `copyProject` carries `outputLanguage` (`:552-561`) (D2) | R10 |
| `src/components/Mithril/IdConverter/OutputLanguageAskDialog.tsx` (new), `useOutputLanguageAsk.ts` (new) + tests | The ask (D11) | R13–R15 |
| `src/components/Mithril/IdConverter.tsx` | Ask at the top of `applyStoryText` (`:867`) and `analyzeChapterRows` (`:1471`) (D11) | R13–R15 |
| `src/lib/rc3/voices.ts` + test | English gender words, as the Python copy (D8) | R9 |
| `src/components/Mithril/Rc3Script/components/SheetEditArea.tsx` + test | English set line on an `en` project (D9), after #1124 | R11 |

## Order of work

Backend first, then frontend. Each step leaves the tree green.
- After each backend step: `cd mithril-backend && uv run pytest` on the touched tests, plus `tests/test_rc3_templates.py`
  and the replay and source-binding fixture tests (R2). Run `uv run python -m scripts.prompts check` from step 2 on.
- After each frontend step: `npx tsc --noEmit` and the touched vitest files. On local Node 26, run vitest with
  `NODE_OPTIONS=--no-experimental-webstorage`.

One commit per step, as `feat(rc3): … (english step N)`.

1. **English block** (D3). In `rc3_language.py`, add `_BY_STAGE_EN`:
   - 01, 02, 03 and 07 use `_ENGLISH_ALL` ("…는 영어로 작성한다. 한국어 단어나 한국어 문장으로 쓰지 않는다.") with the
     same field lists. Build them from one shared field table so the two languages can't drift apart: move each
     stage's field list into a module constant, with the Korean output unchanged byte for byte.
   - 05 and 06 keep their first line; only `_ISSUES_EN` differs.
   - `_KEEP` is shared as is.

   Add three functions:
   - `language_lines_en(stage)`;
   - `RC3_LANGUAGE_RULES_EN`;
   - `stage_of_block(text) -> str | None`: the stage whose Korean block occurs in `text`, or `None`. It raises
     `ValueError` when a block occurs more than once or two stages' blocks occur.

   The module docstring gains the English table.
   Done when: a test pins every Korean block to its current text (copied from `RC3_LANGUAGE_RULES` before the change)
   and checks each English block: the same field names, `영어로` in place of `한국어로`, the `_KEEP` line identical.

2. **English siblings** (D4; R1, R4, R5). New `app/prompts/rc3_english.py`:
   - `english(template)`: if `stage_of_block(template.render())` is `None`, raise. Otherwise return a
     `PromptTemplate` whose render removes `"\n\n" + language_lines(stage)` (exactly once) and appends
     `"\n\n" + language_lines_en(stage)`. It has ID `f"{id}_en"`, version `f"{version}-en"`, the base's `model`, and
     `_hash_extra=(template.content_hash, language_lines_en(stage))`, as `with_source` does.
   - `english_siblings(templates)`: for each template whose `_render` takes no parameters and whose render contains a
     Korean block, its `english(...)`. Templates with parameters (glossary, staging, older prompts) are skipped.
     None of them carries the RC3 block today; the R4 test proves it.

   In `registry.py`, rename the list to `_BASE_TEMPLATES`. Then:
   - `ENGLISH_TEMPLATES: dict[str, PromptTemplate] = {t.id: english(t) for …}`, keyed by the base ID;
   - `ALL_PROMPT_TEMPLATES = _BASE_TEMPLATES + list(ENGLISH_TEMPLATES.values())`.

   The duplicate-ID assert stays. `rc3_english` never imports the registry, so there is no cycle.
   Run `uv run python -m scripts.prompts lock`.
   Done when:
   - R1: a test diffs the lock against `git show HEAD:mithril-backend/prompts.lock.json` and finds no changed or
     removed entry;
   - R4: a test walks `_BASE_TEMPLATES`, and every no-parameter template whose render contains any Korean block has a
     key in `ENGLISH_TEMPLATES`, with 61 keys today;
   - R5: for each sibling, the render equals the base with the block removed plus the English block, ends with it,
     and contains no line of any Korean block;
   - R2: the fixture tests pass, not regenerated.

3. **Swap in `call_stage`** (D5, D6; R3, R6, R7). In `rc3_calls.py`:
   - `class OutputLanguageUnavailable(Exception)`.
   - `async def output_language(recorder) -> str`: with `recorder.job is None` it returns `"ko"`. Otherwise it reads
     `get_rc3_run_service().get_project(job.project_id)` once and caches the result on the recorder
     (`recorder.output_language`, a new attribute that starts as `None`). `"en"` gives `"en"`; anything else gives
     `"ko"`. A read error or a missing project raises `OutputLanguageUnavailable`.
   - `async def stage_template(recorder, template)`: if `template.id not in ENGLISH_TEMPLATES`, return it without a
     read. Bible, identity, place, sheet-card and visual-QA calls go through `call_stage` too, and never read the
     project. Otherwise return the sibling when `output_language` is `"en"`.
   - `call_stage`: first line `template = await stage_template(recorder, template)`. On
     `OutputLanguageUnavailable`, `recorder.update({"status": "failed", "error": {"stage": stage, "message":
     "output_language_unavailable"}})` and raise `RunStoppedError("output_language_unavailable")`, before
     `ask_stage`. The `prompt_version` at `:415` and in `record_call` is then the sent one.
   - `rc3_semantic_review_generation.py:139-151`: create the recorder first, resolve the template with `stage_template`
     (same failure path through `fail("output_language_unavailable", …)`), then write
     `"promptVersion": template.version` and pass `template` to `call_stage`. The second resolve is a no-op, since
     `_en` IDs are not keys.

   Done when (`test_rc3_output_language.py`, fake run service and provider):
   - **R3:** no field, `ko` and `"fr"` all send the base text and record its version, byte for byte;
   - **R6:** `en` gives the `_en` text and `…-en` for one template per stage (01, 02, 03 base, 03 editor, 05, 06, 07),
     and the review record's `promptVersion` ends in `-en`;
   - **R7:** a raising read gives no provider call and the run's error `output_language_unavailable`;
   - one read for three calls on the same recorder, and zero reads for a template with no sibling.

4. **Glossary** (D7; R8). In `id_converter.py`, add `_english_glossary(text, examples)`, built from `_swap` calls:
   - `MUST be written in KOREAN (Hangul).` becomes `MUST be written in ENGLISH. Names stay as written in the source.`;
   - `Keep the Korean description concise and summarized.` becomes the English version;
   - the example lines become English (`"30, just before her execution, full of regret"` …).

   The source-facts examples differ from the plain ones, so pass each template's own example block. For the two
   source-facts prompts, also add the English cue line to `_SOURCE_FACTS_GENDER_SECTION`'s text, through a `_swap`
   on `그녀 outranks 그.`:
   - she / her → `female`; he / him / his → `male`; she outranks he;
   - Ms, Mrs, Miss, Lady, Princess, Queen → `female`; Mr, Lord, Prince, King → `male`.

   Add three templates, `id_converter_glossary_en`, `…_source_facts_en` and `…_source_facts_places_en`, each with its
   own render function of the same shape. Register all three. Existing render functions and constants are not
   edited, so their hashes hold.

   In `id_converter_generation.py`:
   - `_glossary_template(source_facts, place_tags, english=False)`.
   - `process_glossary_analysis` reads the project once, near `:338`, and keeps it for `_is_rc3_project` (pass the
     doc in, or let `_is_rc3_project` take it). `english = project.get("outputLanguage") == "en"`. A read error
     fails the job with `output_language_unavailable` before the model call.
   - `english` is passed to `record_prompt_call` (`:392`) and `_analyze_glossary_with_gemini` (`:876`), so both name
     the same template.

   Done when (R8): for each of the 3 gate combinations, `en` renders the `_en` text and `ko` renders today's text; the
   source-facts `_en` text contains `she / her`; a raising read gives no provider call; and the existing tests in
   `test_id_converter_glossary_source_facts.py` pass.

5. **Voice gender** (D8; R9). In `rc3_voices.py`:
   - `_HANGUL = re.compile("[가-힣]")`, and English word sets compiled as one `\b(…)\b` regex each, case-insensitive:
     - female: woman, women, girl, lady, queen, princess, mother, grandmother, wife, daughter, sister, she, her;
     - male: man, men, boy, gentleman, king, prince, father, grandfather, husband, son, brother, he, him, his.

     Word boundaries keep "man" from matching "woman".
   - `description_gender`: if the text has any Hangul, it does today's check only; else it does the English check,
     with the same "exactly one side" rule.

   The TypeScript copy (`voices.ts:43-57`) gets the same lists and branch. Both tests read
   `tests/fixtures/voice_gender_cases.json`, which holds the three R9 cases, "a lady in her sixties", "Mr. Kim, a
   banker", the Korean cases already tested, and an empty string.
   Done when: R9 passes in pytest and vitest.

6. **Audit script.** `scripts/audit_rc3_language.py` reads `outputLanguage` per project. On `en`, it reports the
   Hangul share per field (`hangul_share` with `strip_allowed`), flags fields above `FLAG_SHARE`, and adds the
   glossary `description`s. On `ko`, the output is as today.
   Done when: `--help` and a run against a fake store of one `en` and one `ko` project.

7. **i18n** (R12). Add the 6 keys of spec §4 to `public/translations.csv`, then run `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

8. **Project field** (D1, D2; R10).
   - Add `outputLanguage?: 'ko' | 'en'` to the project type.
   - `src/lib/rc3/outputLanguage.ts` gets `projectOutputLanguage(p)` (`'en'` only for `'en'`) and
     `readsAsEnglish(text)`. That one counts `\p{L}` letters in the first 20,000 characters, and is true when there is
     at least one letter and at least 90% are `\p{Script=Latin}` (D12).
   - `OutputLanguageField` is a two-button segmented control (labels 한국어 / English, title and hint from §4), with
     `src/ui` tokens and `cn`.
   - `CreateProjectPage`: shown where `showSeries`'s RC3 check holds. A `touched` flag gates the write (`:333`), so an
     untouched default is not stored (D11).
   - `RenameProjectModal`: shown for RC3 types, with the value from the project. Save calls `updateProject` with
     `outputLanguage` only when it changed.
   - `copyProject` gets `...(sourceProject.outputLanguage ? { outputLanguage: sourceProject.outputLanguage } : {})`.

   Done when (R10): create with and without touching the field, the settings change, the copy carries the field, a
   non-RC3 type shows no field, and the existing `CreateProjectPage.*.test.tsx` and `ProjectListPage.test.tsx` pass.

9. **The upload ask** (D11, D12; R13–R15).
   - `useOutputLanguageAsk()` returns `{ ensureLanguage(sample: string): Promise<boolean>, dialog }`.
   - It resolves `true` with no dialog when the project isn't RC3, `outputLanguage` is stored (or was answered in this
     session: a ref, so a second upload doesn't ask before the project context refreshes), or `!readsAsEnglish(sample)`.
   - Otherwise it opens `OutputLanguageAskDialog`, with **Write in Korean** focused and primary:
     - either answer is saved with `updateProject(id, { outputLanguage })` and resolves `true`;
     - closing resolves `false`;
     - a failed save shows the error through `setError` and resolves `false`.
   - `IdConverter.tsx`:
     - **`applyStoryText`** (`:867`): `if (!(await ensureLanguage(text))) return false;` goes right after the
       project check, before `cancelInFlightJobs`. Nothing is written or cancelled before the answer, so a close
       leaves the applied story, its episodes and its chapter text as they were (R15).
     - **`analyzeChapterRows`** (`:1471`): before `cancelInFlightJobs`, take `filledChapters(inputRows)[0]`, read
       its text with `fetchStoredText(url)` (`:84`), and call `ensureLanguage`. A failed read skips the ask (it
       resolves `true`): the field stays unset and Korean is the default, which is the safe side.
   - Render `dialog` once in the component tree.

   Done when, in `useOutputLanguageAsk.test.ts`, `OutputLanguageAskDialog.test.tsx` and an `IdConverter` test with
   the orchestrator mocked:
   - **R13:** the dialog appears on both paths, Korean preselected, each answer is saved before `submitGlossaryJob`,
     and a second upload doesn't ask;
   - **R14:** no dialog for a Korean story, a stored `ko`, a stored `en`, or a non-RC3 project;
   - **R15:** closing the dialog, or a failed save, calls no `submitGlossaryJob`, no `saveIdConverter`, and no
     `cancelInFlightJobs`.

10. **Background set line** (D9; R11). Start after #1124 is on `main`; rebase first. In `SheetEditArea.tsx` (#1124's
    `:124-131`), when the project is `en`, show `row.descriptionEn` in place of `row.descriptionSetKo`. Same
    condition otherwise (`set:v1`, copy current). Read the project's language from `useProject()`, as `IdConverter`
    does.
    Done when (R11): `SheetEditArea.backgroundSet.test.tsx` gains the `en` case, and the `ko` cases pass unchanged.

11. **Full checks and sandbox.**
    - Backend: `uv run pytest` (whole suite), `ruff check`, and `uv run python -m scripts.prompts check`.
    - Frontend: `npm run lint` (check the exit code, including `mithril/no-raw-hangul`: the 한국어 label needs the
      same treatment as other fixed Hangul labels), `npx tsc --noEmit`, `npm test`, `npm run prompts:lock:check`, and
      both i18n checks.
    - Then the walk below.
    Done when: all pass and the walk matches the spec's sandbox check.

## Sandbox walk

On a new RC3 project, with the UI set to English. These runs spend model credits; confirm the story and the budget
with the PD first.

1. Create the project without touching the language. Upload the English demo story. The dialog asks, with Korean
   preselected. Choose English; in Firestore the project has `outputLanguage: "en"`. A second upload doesn't ask.
2. The glossary descriptions are English, and each character has `gender` from the source.
3. Run script, sheets, direction, storyboard and video. Each run's `calls[].promptVersion` ends in `-en`, and so does
   the semantic review record.
4. Run `uv run python scripts/audit_rc3_language.py --env-file sandbox/.env --verbose` on the project. No field is
   flagged outside names and quoted source text. A stage that drifts gets one wording fix to its English block and
   one rerun (spec §5).
5. In the voice panel, every named character has a voice of the right gender.
6. On an existing Korean project, rerun one script: the same version as before, with no `-en`.
7. The PD reviews script, direction, keyframes and voices.

## Proof

- **Korean unchanged:** the lock diff test (R1), the fixture tests (R2), and the R3 cases.
- **English prompts:** `test_rc3_english_templates.py` (R4, R5) and `test_rc3_output_language.py` (R6, R7).
- **Glossary:** `test_id_converter_glossary_english.py` (R8).
- **Voices:** the shared case file in pytest and vitest (R9).
- **Screens:** the tests of steps 8–10 (R10, R11, R13–R15).
- **Strings and lint:** step 11 (R12).

## Risks

- **The English block may not hold.** Korean blocks still come before it, written in Korean, and the model may drift
  toward Korean. The English block goes last for that reason; the audit of step 6 measures it, and the spec allows
  one wording fix per stage.
- **A new template without a sibling.** The R4 test walks the registry, so a new RC3 template with a Korean block
  fails CI until it has one. `english_siblings` builds it, so nothing has to be written by hand.
- **One extra Firestore read per recorder.** It happens only for templates with a sibling, once per run or review.
- **Changing the language mid-project** leaves earlier results in the old language (spec §7). The setting's hint says
  so.
- **#1124 also touches `prompts.lock.json` and `translations.csv`.** Whichever lands second regenerates both
  (`scripts.prompts lock`, `i18n:generate`) when rebasing; neither edits the other's entries.
- **Rule-based checks that read Korean** go quiet on English output (intent's known gap; spec open point 1). The
  sandbox walk is where any check that changes output, not only a warning, shows up.
