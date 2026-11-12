# Intent: ID conversion shows the PD raw provider errors

- **Author:** Rafi Ramadhan
- **Issue:** #1018
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-12

## Problem

A PD saw raw provider exception text when ID conversion failed on the main IdConverter
page (batch conversion step). The page showed:

- the localized generic message "문제가 발생했습니다. 다시 시도해 주세요." and a retry button.
  These are fine.
- below them, the "세부 정보" disclosure (`JobErrorDetails`), which, opened, shows:
  > code provider_error
  > message 500 INTERNAL. {'error': {'code': 500, 'message': 'An internal error has occurred. Please retry or report in https://developers.generativeai.google/guide/troubleshooting', 'status': 'INTERNAL'}}

The disclosure is on purpose. #593 added it to keep the detail "one click away for whoever
debugs it" (`JobErrorDetails.tsx:5`). But it renders for every user, so the PD sees the raw
provider text. Rendered at `ProcessingView.tsx:319` (batch) and on the glossary-failure path
of `IdConverter.tsx` (`setErrorDetail`, `:526`, `:631`, `:1161`).

The same raw text also reaches the PD in the quickstart, with no disclosure at all. Found
in code, not yet observed: `useGuidedIngest.ts:276` (glossary) and `:302` (batch) copy
`error_message` straight into `error`. It is shown verbatim by `QuickstartChatBox.tsx:626`,
`Studio/QuickstartIngest.tsx:358` and `StoryAdaptation/components/IdConversionChip.tsx:176`.
The hook's fallbacks there ("Glossary analysis failed.", "ID conversion failed.") are
hardcoded English.

The backend stores `str(exc)` as `error_message` and the correct `error_code`
(`provider_error`). It already retries `provider_error` up to 3 times with backoff
(`app/core/errors.py` `ERROR_RETRY_CONFIG`), so this message appeared only after every
attempt failed. Missing retries are not the cause.

Expected: the PD sees only plain-language text in the UI language. The raw provider text
is developer-only.

## Proposed outcome

- When an ID-converter job (glossary or batch) fails, the PD sees no exception text, JSON,
  URL, or error code on any surface: the main IdConverter page, the quickstart chat box,
  quickstart ingest, or the ID-conversion chip in Story Adaptation.
- The PD message is in Korean or English to match the UI. It says what kind of failure
  happened when that is known from `error_code`: temporary AI-service problem, rate limit,
  timeout, quota / API key, content policy, internal. An unknown or missing code shows
  today's generic message.
- The "세부 정보" disclosure stays, but only admin users (`isAdmin` in `MithrilAuthContext`)
  see it. A non-admin PD sees no disclosure at all.
- Developers can still get the raw detail from that admin-only disclosure, the browser
  console (already logged), the job doc (`error_message`, `error_code`), and worker logs.

## Affected users and systems

- Users: PD (must not see detail); developers / admins (still need it).
- Pipelines and project types: text-to-video types that run IdConverter (incl. NSFW and
  webnovel-trailer variants), and the quickstart.
- Stages: `id-converter` (glossary + chained batch); quickstart ingest; the Story
  Adaptation ID-conversion chip.
- Backend: none required. `error_code` already carries the failure kind.
- Data: reads `error_code` / `error_message` / `validation_stage` on
  `id_converter_glossary` and `id_converter_batch` job docs. Old failed docs must still render.
- Prompts: none.
- i18n: new rows in `public/translations.csv` (KO + EN), regenerated module.

## Constraints

- All new UI text through `t()` (`guides/i18n.md`). No raw Hangul in components.
- No new user settings.
- Keep the `console.error` logging of the raw detail.

## Out of scope

- Other quickstart steps that pass raw errors the same way (`adaptation.error`,
  `design.error`, `storyboard.error`, `propBg.error`, `frames.error`, `episodes.error`) and
  `storySplitter.error` on the IdConverter page. Same pattern. Follow-up issue if this works.
- RC3 handlers, which also write `f"{type(exc).__name__}: {exc}"`. Separate issue.
- Backend retry counts and `classify_exception` bucketing.
- How often Gemini returns 500.

## Measurement

Bug fix, no rate baseline needed. To confirm: force an ID-converter batch and glossary job
to fail with `provider_error`, and once with no `error_code`. On each of the four surfaces,
in KO and EN, check that a non-admin PD sees only the localized message, that an admin
also sees the "세부 정보" disclosure with the raw text, and that the raw text is in the console
and the job doc.

## Open questions

None. Resolved 2026-11-12 (originator): seen on the main IdConverter page, batch step; the
raw detail is developer-only; the "세부 정보" disclosure is kept for admins only rather than
removed, so #593's "one click away for whoever debugs it" still holds for the team.
