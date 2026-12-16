# Spec: An RC3 project can write its content in English

- **Issue:** #1122
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-14
- **Related:** #1010 (the language rule this extends), #1121 (the background set line)

RC3 flow only. A project gets an **output language**, Korean (default) or English. There is no backend flag: the
project setting is the switch. A Korean project sends exactly the prompts it sends today.

---

## 1. Summary

1. `projects/{id}.outputLanguage` is set when the project is created, or later in its settings. If nobody has chosen
   and the uploaded story is English, the upload asks first, with Korean preselected.
2. The RC3 language block (#1010) gets an English twin. For an English project, `call_stage` sends each stage's prompt
   with the Korean block taken out and the English block added at the end.
3. The glossary prompt, the one older prompt that the demo needs for its content, writes descriptions in English.
4. Voice casting reads English gender words, because English descriptions have no Korean ones.
5. The background card shows the English set text instead of the Korean one.

## 2. Facts (from code, 2026-12-14)

1. The language block is one constant per stage (`app/prompts/rc3_language.py`), placed by `_system_text`
   (`rc3_templates.py:72-80`) after the package text. Mithril's other blocks (purpose, canon, place IDs, direction
   craft and reading, room, neighbours) are Korean and come **after** it.
2. Templates are chosen in the handlers and then composed further **by template ID**: `DIRECTION_SOURCE_TEMPLATES`,
   the Step 3 variants, the shot-facts variants and the 02 / 07 candidates.
3. Stage calls go through `call_stage` (`rc3_calls.py:443`), which renders the template, sends it, and records
   `template.version` in the run's `calls`. The full system text is stored with the request in S3. The semantic review
   also writes `PROMPT.version` on its own review record (`rc3_semantic_review_generation.py:142`).
4. The RC3 stepper is: glossary (id converter) and story splitter, then script, sheets, direction, storyboard, video,
   final cut (`projectTypes.ts:232-241`).
5. All three glossary templates say the variant `description` "MUST be written in KOREAN", with Korean examples
   (`prompts/id_converter.py`).
6. Voice casting takes the glossary `gender`, and when there is none reads **Korean cues only** from the description
   (`rc3_voices.py:24-25`, `:52-59`, `:158-173`; the page's copy, `src/lib/rc3/voices.ts:43`). The plain glossary
   template gives no `gender`. An English description would leave the gender unknown, and the voice would be picked by
   ID hash from all twelve.
7. `gender_hint` (`rc3_script_characters.py:144`) already reads English gender words for script-only speakers.
8. The story splitter's cliffhanger `reason` is written in Korean (`prompts/story_splitter.py`) and shown only on its own page
   (`StorySplitter.tsx:610`). That page is a `tool` stage, outside the RC3 stepper (`projectTypes.ts:234`).
9. The reading-translation layer is active only for a Korean UI, so a demo with the UI in English shows stored text.
10. #1121's background card shows `descriptionSetKo`, the Korean rendering of the set text (`SheetEditArea.tsx:124-131`).
11. `copyProject` writes a fixed list of project fields (`projects.ts:552-561`).
12. An RC3 project's glossary job starts from two places, both in `IdConverter.tsx`: a story file or pasted text
    (which submits as soon as it is given, near `:934`) and the chapter list's 작품분석 button (near `:1537`). RC3
    projects skip the quickstart flow (`QuickstartGate.tsx:17-25`).
13. The sandbox runs the source-facts glossary (`ID_CONVERTER_GLOSSARY_SOURCE_FACTS_ENABLED=true`, places too). Its
    gender section names **Korean cues only** (그녀, 그는, 아가씨, 오빠 …) and says "no such quote, set `unknown`"
    (`prompts/id_converter.py`, `_SOURCE_FACTS_GENDER_SECTION`). On an English story every character would come back
    `unknown`, and voice casting would fall to the description (fact 6).
14. The set line of fact 10 is in PR #1124 (#1121), open and not yet on `main`.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Field | `outputLanguage: 'ko' \| 'en'` on the project document. Missing or any other value means `ko`. | Intent outcome 1. No backfill. |
| D2 | Where it is set | A two-option choice, 한국어 / English, on the create page and in the project settings dialog, beside the series section, for RC3 project types only. `copyProject` carries it. It can be changed at any time; nothing already written is translated. The field is written only when someone touches the control, so an untouched default stays "not chosen" (D11). | The glossary is the first model call, so it must be settable at creation. Fact 11: a copy would otherwise fall back to Korean. |
| D3 | English block | `rc3_language.py` gets an English version of each stage's lines: the same field table, "영어로" in place of "한국어로", `issues[].message` in English, and the same keep-as-source rule for names and quoted text. Stages 05 and 06 differ only in `issues[].message`. | One table, two languages. Written in Korean like the rest of the prompt. |
| D4 | How an English prompt is made | One function, `english(template)`: render the base, remove the stage's Korean block, **append the English block last**. ID `{id}_en`, version `{version}-en`, hash from the base hash and the English block. One is registered and locked for every RC3 template that carries a Korean block, candidates and composed variants included. It raises if the Korean block is not found exactly once. | Fact 2: composition is keyed by ID, so swapping the finished template leaves selection alone and covers every variant. Fact 1: Korean blocks follow the language block, so in English the rule goes last to have the final word. |
| D5 | Where it is applied | In `call_stage`, from the project of `recorder.job`, read once per recorder. No job (probes, bible reads) means Korean. If the project can't be read, the stage stops with `output_language_unavailable` before the model call. The semantic review records the version actually sent (fact 3). | One choke point for all six stages. A silent Korean fallback would pay for a run in the wrong language. |
| D6 | Record | The `-en` version in `calls[].promptVersion` is the record. No new run field. | Intent outcome 4. The full system text is already stored (fact 3). |
| D7 | Glossary | Each of the three glossary templates gets an `_en` sibling: the description rule and its examples in English. The two source-facts `_en` siblings also name English gender cues: she / her → `female`, he / him / his → `male`, and titles (Ms, Mrs, Miss, Lady, Princess, Queen → `female`; Mr, Lord, Prince, King → `male`). The id converter job picks by the project's language, read once; a failed read stops the job with `output_language_unavailable`, as in D5. | Fact 5. Sheets, script and voices all read these descriptions. Fact 13: without English cues, every character of an English story is `unknown`. |
| D8 | Voice gender | `resolve_voice` and its page copy also read English gender words, **only when the description has no Hangul**. | Fact 6. A character should not get a voice of the wrong gender. Korean descriptions are unaffected. |
| D9 | Background set line | On an English project, the line shows `descriptionEn` (the set text that is drawn from) instead of `descriptionSetKo`. Built after #1124 is on `main`. | Facts 10 and 14. The route and storage of #1121 are unchanged. |
| D10 | Other older prompts | Unchanged: story splitter, episode splitter, the storyboard and image-to-video prompts. | Only the glossary writes content the demo flow carries forward. The splitter's page is not in the RC3 stepper and no link to it was found; the split runs from the glossary stage, which shows the cliffhanger sentence (quoted from the story), not the Korean `reason`. |
| D11 | The suggestion | Before a glossary job starts (fact 12), a dialog asks which language to write in when all hold: an RC3 project, no `outputLanguage` stored, and the story reads as English. Korean is the preselected button. The answer is saved, either way, before the job starts, so it is asked once. Closing the dialog cancels the upload and changes nothing. A failed save stops the upload with an error. **Amended by #1148:** a stored language that disagrees with the story is asked about too. | The story never sets the language on its own: the reader is the PD. Fact 12: a file upload has no button of its own to put a control beside. |
| D12 | "Reads as English" | At least 90% of the story's letters are Latin. For chapter files, the first chapter's text. | Cheap, with no model call. Another Latin-script language is asked too, which costs one click. |

## 4. New strings

| Key | KO | EN |
|---|---|---|
| `mithril_project_output_language` | 생성 언어 | Content language |
| `mithril_project_output_language_hint` | AI가 작성하는 글의 언어입니다. 이미 만든 결과는 바뀌지 않습니다. | The language the AI writes in. Results already made don't change. |
| `mithril_output_language_ask_title` | 결과를 영어로 작성할까요? | Write the results in English? |
| `mithril_output_language_ask_body` | 영어 원고로 보입니다. 작성 언어는 프로젝트 설정에서 바꿀 수 있습니다. | This story looks English. You can change the language in the project settings. |
| `mithril_output_language_ask_ko` | 한국어로 작성 | Write in Korean |
| `mithril_output_language_ask_en` | 영어로 작성 | Write in English |

The option labels, 한국어 and English, are the same in both UI languages.

## 5. Requirements

Korean is unchanged:
- R1. Every existing prompt ID keeps its version and hash in `prompts.lock.json`; the lock diff only adds entries.
- R2. The fixtures `tests/fixtures/rc3_replay` and `tests/fixtures/rc3_source_binding` pass without being regenerated.
- R3. For a project without the field, or with `ko`, `call_stage` sends the same system text and records the same
  version as today.

English prompts (backend):
- R4. Every registered RC3 template that contains a Korean language block has an `_en` sibling. The test walks the
  registry, so a new template without one fails.
- R5. Each `_en` render has the English block once, at the end, and no line of the Korean block. All other text is the
  base's.
- R6. For an `en` project, each of 01, 02, 03 (and its editor pass), 05, 06 and 07 sends the `_en` text and records
  `…-en`; so does the semantic review record.
- R7. A failed project read stops the stage with `output_language_unavailable` and no model call.
- R8. The glossary job on an `en` project renders the `_en` template for each gate combination; on a `ko` project,
  today's. The source-facts `_en` text names the English gender cues; a failed project read starts no model call.

Voices:
- R9. No Hangul: "a young woman with short hair" resolves female, "an old man" male, "a woman and her son" unknown.
  With Hangul, results are as today. The Python and TypeScript copies pass the same cases.

Frontend:
- R10. The choice appears on create and in settings for RC3 types only, defaults to Korean, is saved, and survives
  `copyProject`.
- R11. On an English project, a background's set line shows the English set text.
- R12. Every new key has KO and EN; `npm run i18n:check`, `npm run i18n:generate -- --check` and
  `npm run prompts:lock:check` pass; new UI uses `src/ui` tokens.
- R13. An RC3 project with no `outputLanguage` and an English story: both upload paths ask before any glossary job,
  Korean preselected. Each answer is saved and then the job starts; the next upload does not ask.
- R14. No dialog for a Korean story with no language stored, or a non-RC3 project. (Amended by #1148: a stored `ko` or `en` is
  asked about when the story disagrees with it.)
- R15. Closing the dialog, or a failed save, starts no job and leaves the applied story as it was.

Sandbox check, the intent's measurement:
- Run an English story end to end on a new project set to English, UI in English.
- No Hangul in the #1010 fields, `issues[].message` or glossary descriptions, outside names and quoted source text
  (`scripts/audit_rc3_language.py` reports the share per field; update it to read the project's language).
- If a stage drifts to Korean, fix the English block's wording and rerun that stage once. If it still drifts, come back
  to this spec.
- The PD reviews script, direction, keyframes and each character's voice.

## 6. Open points

1. **The Korean-word checks.** The intent says they are all warning-only. This spec relies on that and has not checked
   each one; voice casting (D8) was the one found so far that changes output, not only a warning. The sandbox run is
   where any other shows up.

## 7. Out of scope

As in the intent. Also:
- **Korean text already stored** in a project before the setting was changed. Set the language first, then run.
- **The glossary chunk translation**, the sheet-card and staging reads, the music brief and the visual checks: they
  write English today or are not affected by the setting.
- **Voice design text** and the voice bible.
