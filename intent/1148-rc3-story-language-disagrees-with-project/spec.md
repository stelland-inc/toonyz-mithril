# Spec: Ask when the story's language disagrees with the project's

- **Issue:** #1148
- **Intent:** [intent.md](intent.md)
- **Author:** rafiisakh-io
- **Status:** draft
- **Date:** 2026-12-16
- **Amends:** #1122 spec, D11 and R14

Frontend only. No change to prompts or the backend.

## 1. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | When | In `ensureLanguage`, which both upload paths already await before anything is cancelled or written. | The glossary job reads the language as it starts. |
| D2 | Mismatch | Stored `ko` and `readsAsEnglish`, or stored `en` and `readsAsKorean`. | Only two languages are supported. |
| D3 | "Reads as Korean" | More than half of the letters in the first 20,000 characters are Hangul. For chapter files, the first chapter, as in #1122 D12. | A Korean story keeps some Latin names and terms. Text that is neither mostly Hangul nor 90% Latin is not questioned. |
| D4 | The question | A dialog naming both languages, with the stored one preselected. | The language is the PD's choice; the story does not override it. |
| D5 | Switch | Saves `outputLanguage` before the job starts. | As #1122 D11. |
| D6 | Keep | Saves `outputLanguageKept: 'ko' \| 'en'` on the project. No question while it equals the stored language. | It survives a reload. A language changed later in settings is checked again. |
| D7 | The unset-language dialog | Unchanged, but answering Korean for an English story also saves `outputLanguageKept: 'ko'`. | That PD has already decided. |
| D8 | Copies | `copyProject` carries `outputLanguage`, not `outputLanguageKept`. | A copy given a new story is one of the cases to catch. |

## 2. Text

| Key | KO | EN |
|---|---|---|
| `mithril_output_language_mismatch_ko_title` | 한국어로 계속 작성할까요? | Keep writing in Korean? |
| `mithril_output_language_mismatch_ko_body` | 영어 원고로 보이지만, 이 프로젝트는 한국어로 작성합니다. | This story looks English, but the project writes in Korean. |
| `mithril_output_language_mismatch_en_title` | 영어로 계속 작성할까요? | Keep writing in English? |
| `mithril_output_language_mismatch_en_body` | 한국어 원고로 보이지만, 이 프로젝트는 영어로 작성합니다. | This story looks Korean, but the project writes in English. |
| `mithril_output_language_keep_ko` | 한국어 유지 | Keep Korean |
| `mithril_output_language_keep_en` | 영어 유지 | Keep English |
| `mithril_output_language_switch_ko` | 한국어로 변경 | Switch to Korean |
| `mithril_output_language_switch_en` | 영어로 변경 | Switch to English |

## 3. Requirements

- R1. Stored `ko` with an English story, and stored `en` with a Korean story: both upload paths ask before any glossary job,
  with the stored language preselected.
- R2. Switch saves the other language, then the job starts.
- R3. Keep saves `outputLanguageKept`, then the job starts. The next upload does not ask, in this session or after a reload.
- R4. No question when the story matches the stored language, or for a non-RC3 project.
- R5. Closing the dialog, or a failed save, starts no job and changes nothing.
- R6. Answering Korean in the unset-language dialog counts as Keep. Answering English does not: it matches the story.
- R7. A kept language that is no longer the stored one does not silence the question.
- R8. A copy does not carry `outputLanguageKept`.

## 4. Effect to know about

A project that answered "Korean" in #1122's dialog before this change has no `outputLanguageKept`. It is asked once more on
its next English upload.
