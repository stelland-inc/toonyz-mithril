# Plan: RC3 background pictures are drawn from a set-only description

Source: intent/1121-rc3-background-descriptions-carry-story-text/intent.md, spec.md
Issue: #1121
Status: draft
Date: 2026-12-14

## Context

A background sheet is drawn from its row's description, which is story text: who was there, what they did, what was
heard. `z-image-turbo` cannot hold "no people" against that, so in `H4hKO0TN2a3sPHknxfpW` both backgrounds drew
people on every redraw, and all six keyframes on them failed.

The spec (D1–D13):
- **The rewrite:** a background row's English copy is a set rewrite instead of a literal translation. It keeps the
  place, fixed objects, materials, light and time of day; it drops people, names, actions, sounds and story; it ends
  with an "empty" cue. One call returns the English (for the prompt) and a Korean rendering (for the card).
- **Checks and fallback:** the route rejects output with person words, character names or variant IDs. Any failure
  falls back to today's literal copy, and the draw goes ahead.
- **Storage:** the copy records its mode (`"set:v1"` or `"literal"`). A background with the wrong mode is outdated
  and rewritten at its next save or draw.
- **The card:** a read-only Korean line, "그림에 쓰는 장면: …", under the description.

Everything is behind `rc3_background_set_text_enabled`, off by default. With it off, rows with no mode are byte for
byte as today, and a set copy made while it was on is no longer drawn from (D13).

## Files that change

Backend (`mithril-backend/`)

| File | Change | Req |
|------|--------|-----|
| `app/config.py` | `rc3_background_set_text_enabled: bool = False` (D1) | R15 |
| `sandbox/.env.example` | `RC3_BACKGROUND_SET_TEXT_ENABLED=true` (D1) | — |
| `app/api/routes/rc3_approvals.py` | `"backgroundSetText": settings.rc3_background_set_text_enabled` in `/config` (D1) | R15 |
| `tests/test_rc3_background_set_text_switch.py` (new) | The `/config` key follows the setting | R15 |

Frontend

| File | Change | Req |
|------|--------|-----|
| `src/lib/rc3/useRc3Config.ts` | `backgroundSetText?: boolean`; absent reads false | — |
| `src/lib/ai/prompts/bg-sheet.ts` | `rc3BackgroundSetV1` template (D3) | R1 |
| `prompts.lock.json` | Entry for `rc3-background-set-v1` via `npm run prompts:lock` | R1 |
| `src/lib/ai/prompts/__tests__/bg-sheet.test.ts` (new) | R1 | R1 |
| `src/lib/ai/backgroundSet.ts` (new) | `characterNames(glossary)`, `findCharacterName(text, names)`, `checkSetOutput({en, ko}, names)` (D5) | R2 |
| `src/lib/ai/__tests__/backgroundSet.test.ts` (new) | R2 | R2 |
| `src/app/api/rc3-background-set/route.ts` (new) + `route.test.ts` | The rewrite route (D3–D5, D12) | R3–R5 |
| `src/components/Mithril/services/firestore/types.ts` | `BackgroundDocument`: `descriptionEnMode?`, `descriptionSetKo?` | — |
| `src/components/Mithril/services/firestore/rc3Sheets.ts` | `writeDescriptionEn(…, copy)` takes optional `mode`, `setKo` (D7) | R6, R8 |
| `src/components/Mithril/Rc3Script/utils/sheets.ts` | `Rc3SheetRow` fields; `descriptionEnFields` reads them; `promptDescription(row, opts?)` and `copyOutdated(row, opts)` (D7, D13) | R9, R12a |
| `src/components/Mithril/Rc3Script/utils/sheets.test.ts` | `promptDescription` / `copyOutdated` cases | R9, R12a |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.ts` | `ensureDescriptionEn` background path; the switch passed to `promptDescription` at `:829`, `:848`, `:864`; returns `backgroundSetText` for the card (D2, D6, D7, D13) | R6–R13 |
| `src/components/Mithril/Rc3Script/hooks/useRc3Sheets.backgroundSet.test.ts` (new) | R6–R12a | R6–R12a |
| `src/components/Mithril/Rc3Script/components/SheetEditArea.tsx` | `backgroundSetText` in `SheetActions`; the set line, hint and fallback line (D8) | R13 |
| `src/components/Mithril/Rc3Script/components/SheetEditArea.backgroundSet.test.tsx` (new) | R13 | R13 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | 3 new keys (spec §4) | R14 |

`/api/rc3-config` passes the backend's JSON through unchanged, so it needs no edit. `buildBgImagePrompt`, the image
route, `findPersonAssoc`, `nextDrawing.ts` and `sheetPrompt.ts` are not changed: the last two build character and
item prompts only, and read `promptDescription(row)` with no options, which behaves as today.

## Order of work

Each step leaves the tree green.
- After a backend step: `cd mithril-backend && pytest` on the touched tests.
- After a frontend step: `npx tsc --noEmit` and the touched vitest files. On local Node 26, run vitest with
  `NODE_OPTIONS=--no-experimental-webstorage`.

One commit per step, as `feat(rc3): … (bg-set step N)`.

1. **Switch** (D1; R15). Add the setting next to `rc3_keyframe_gate_warn_enabled` (`config.py:1300`), with a comment
   in the style of its neighbours. Add `"backgroundSetText": settings.rc3_background_set_text_enabled` to `/config`
   (`rc3_approvals.py`, after `keyframeWarn` at `:401`) with a `# #1121` comment. Add the line to
   `sandbox/.env.example` with a one-line comment. Add `backgroundSetText?: boolean` to the config type in
   `useRc3Config.ts` (next to `sequentialKeyframes`, `:91`).
   Done when: R15 passes (default false; true with the env var, using the settings override the keyframe-warn test
   uses).

2. **Template** (D3; R1). In `bg-sheet.ts`, `rc3BackgroundSetV1: PromptTemplate<{ description: string }>`:
   id `rc3-background-set-v1`, version `1.0.0`, model `promptTranslateV1.model` (import, not a copied string).
   - The render states the keep, drop and end rules of D3 in that order, the 80-word limit, "plain English, no lists",
     and the JSON shape `{"en": …, "ko": …}` where `ko` is `en` in natural Korean.
   - It gives prompt B (spec fact 10) as the one example of a good `en`, and the cafe description as an input whose
     story parts must go.
   - The description is placed last, fenced, after "Description:".

   `bg-sheet.ts` is already in `lockRegistry.ts`, so run `npm run prompts:lock` and commit the lock change.
   Done when: R1 passes and `npm run prompts:lock:check` passes, as do `promptLockfile.test.ts` and
   `promptVersionGuard.test.ts`.

3. **Output checks, pure** (D5; R2). `src/lib/ai/backgroundSet.ts`, no I/O, so the route and tests share it:
   - `characterNames(glossary)` returns `{latin: string[], hangul: string[], ids: string[]}` from entities with
     `type === 'CHARACTER'`: each `name`, sorted into Latin or Hangul by whether it contains Hangul, and every
     `variants[].id`. Empty and one-character names are skipped.
   - `findCharacterName(text, names)` returns the first name found, or null:
     - IDs: case-insensitive, bounded by `(?<![A-Za-z0-9])` and `(?![A-Za-z0-9])`;
     - Latin names: case-sensitive, the same bounds;
     - Hangul names: left bound is the start, whitespace or punctuation; right bound is the end, whitespace,
       punctuation or one of the particles of D5 followed by the end, whitespace or punctuation. Particles are listed
       longest first (`이랑`, `에서`, `에게`, `한테` before one-syllable ones).
     - Names are regex-escaped.
   - `checkSetOutput({en, ko}, names)` returns `null` or the fallback reason, checking in D5's order: `invalid`
     (empty `en`, Hangul in `en`, `en` over 800 characters, empty `ko`), then `person_word` (`findPersonAssoc(en)`),
     then `character_name` (`findCharacterName` on `en`, then on `ko`).
   Done when: R2 passes, with every listed reject and pass case.

4. **Route** (D3–D5, D12; R3–R5). `src/app/api/rc3-background-set/route.ts`, modelled on the single-text path of
   `/api/prompt-translate` (`route.ts:81-217`):
   1. Body `{projectId, description}`, both non-empty strings, else 400 `Missing or invalid projectId/description`.
      Like `/api/prompt-translate`, the route has no session check of its own (it reads the project's glossary and
      calls the model; it writes nothing).
   2. No `GEMINI_API_KEY`: `{fallback: "no_api_key"}`.
   3. `getIdConverter(projectId)` once; a throw is `{fallback: "glossary_unavailable"}` and the model is not called.
      No glossary doc counts as no names.
   4. `callGeminiText` with `model: rc3BackgroundSetV1.model`, `config: {responseMimeType: "application/json",
      responseSchema}` where the schema is `{type: Type.OBJECT, properties: {en: {type: Type.STRING}, ko: {type:
      Type.STRING}}, required: ["en", "ko"]}` (the pattern of `generate_bg_sheet/plan-prompts/route.ts:24, :82-83`), `maxRetries: 1`, `meta: {stage: "rc3_background_set",
      routeKind: "direct", promptVersion, projectId}`.
   5. Empty candidate text: `{fallback: "safety_blocked"}`. Unparseable JSON or wrong types: `{fallback: "invalid"}`.
   6. Trim both fields; `checkSetOutput`. A reason: `console.warn("[rc3-background-set]", projectId, reason,
      found)` (the name, for `character_name`) and `{fallback: reason}`.
   7. Otherwise `{en, ko, mode: "set", promptVersion}`.
   8. Any throw: `{fallback: "provider_error"}`. Every fallback is status 200.
   Done when: R3–R5 pass with Gemini and `getIdConverter` mocked.

5. **Storage and staleness, pure** (D7, D13; R9, R12a in part).
   - `types.ts`: `BackgroundDocument` gains `descriptionEnMode?: 'set:v1' | 'literal'` and `descriptionSetKo?:
     string`, with `#1121` comments.
   - `rc3Sheets.ts`: `writeDescriptionEn(…, copy: {text, basis, mode?, setKo?})`. With `mode`, it also writes
     `descriptionEnMode`, and `descriptionSetKo: setKo` for `"set:v1"` or `deleteField()` otherwise. Without `mode`
     the update is exactly today's two fields (characters and items never pass one).
   - `sheets.ts`:
     - `Rc3SheetRow` gains `descriptionEnMode?` and `descriptionSetKo?`.
     - `descriptionEnFields` adds each only when the doc has it, so rows with no mode are unchanged and the
       `step3Regression` goldens keep their hashes.
     - `promptDescription(row, opts?: {setText?: boolean})`: as today, except that a background row with
       `opts.setText === false` and `descriptionEnMode === 'set:v1'` returns `row.description`. With no `opts`, as
       today.
     - New `copyOutdated(row, {setText})`: true when the basis is missing or differs, or the copy is empty; for a
       background row, also when `setText` and the mode is not `'set:v1'`, or when not `setText` and the mode is
       `'set:v1'`. Characters and items use the first rule only.
   Done when: unit tests cover each `copyOutdated` branch and `promptDescription` with and without options; the
   `step3Regression` goldens pass unchanged.

6. **Hook** (D2, D6, D7, D10, D13; R6–R12a). In `useRc3Sheets.ts`, `setText = Boolean(configRef.current?.
   backgroundSetText)` is read at call time (CP1.1):
   - `defaultPrompt` (`:829`) and `copyUsed` (`:848`) call `promptDescription(row, { setText })` for backgrounds.
   - `ensureDescriptionEn` (`:860`):
     - the two early returns (`:864`, `:865`) become one check: `if (!projectId || !row.docId || !source ||
       !copyOutdated(row, { setText })) return null`. For characters and items `copyOutdated` is today's rule, so
       their behaviour does not move (R10).
     - The run key adds the mode wanted (`set` or `literal`), so a literal run and a set run of the same text never
       share a promise.
     - Background with `setText`: `fetch('/api/rc3-background-set', {projectId, description: source})`. On
       `{en, ko, mode: "set"}`: write and patch `{descriptionEn: en, descriptionEnBasis: source, descriptionEnMode:
       'set:v1', descriptionSetKo: ko}`. On `{fallback}`, a non-OK status or a network error: today's path (translate
       if Hangul, else copy), written and patched with `descriptionEnMode: 'literal'` and `descriptionSetKo`
       removed; log the reason with `console.warn`.
     - Background without `setText` whose copy is `'set:v1'`: today's path, written with `mode: 'literal'` (D13).
     - Every other row: today's code, unchanged, with no `mode`.
   - `patchRow` gets the same fields as the write, so the card updates without a reload (R6).
   - The save path (`:525`) and the draw path (`:1207`) are not changed: the draw still skips the copy for an edited
     prompt; the save still runs it (D10).
   Done when: R6–R12a pass in `useRc3Sheets.backgroundSet.test.ts`, and every existing `useRc3Sheets.*.test.ts` and
   `Rc3SheetsStep.*requests.test.ts` passes unchanged (R12).

7. **i18n** (R14). Add the 3 keys of spec §4 to `public/translations.csv` beside the other `rc3_sheets_*` keys, then
   run `npm run i18n:generate`.
   Done when: `npm run i18n:check` and `npm run i18n:generate -- --check` pass.

8. **Card** (D8; R13). The hook returns `backgroundSetText: boolean` (from `configRef`, next to `styleText` at
   `:1376`). `SheetEditArea`'s `SheetActions` takes it as optional, the way it takes `styleText`
   (`Partial<Pick<UseRc3Sheets, 'styleText' | 'backgroundSetText'>>`, `:27`), so absent reads off. Under the
   description field (`:299`), only for a background row with it on:
   - `descriptionEnMode === 'set:v1'` and a current basis: `rc3_sheets_bg_set_line` with `{text: setKo}`, then
     `rc3_sheets_bg_set_hint`, both `text-ink-muted text-xs`, no input.
   - `descriptionEnMode === 'literal'` and a current basis: `rc3_sheets_bg_set_fallback`, same style.
   - Otherwise (no copy yet, or an outdated one): nothing.
   Use `src/ui` tokens and `cn`; no Hangul literals.
   Done when: R13 passes, and `SheetEditArea.fromRecord.test.tsx` and `SheetEditArea.identity.test.tsx` pass
   unchanged.

9. **Full checks and sandbox.**
   - Backend: `pytest tests/test_rc3_background_set_text_switch.py tests/test_prop_design_sheet_edit.py` and
     `ruff check`.
   - Frontend: `npm run lint` (check the exit code, including `mithril/no-raw-hangul`), `npx tsc --noEmit`,
     `npm test`, `npm run prompts:lock:check`, and both i18n checks.
   - Then the walk below.
   Done when: all pass and the walk meets the spec's sandbox check.

## Sandbox walk

On `H4hKO0TN2a3sPHknxfpW`, with `RC3_BACKGROUND_SET_TEXT_ENABLED=true` in the sandbox's `sandbox/.env`.

Redraws are paid and replace the current picture on the PD's test project (the old one stays in the history,
#1020). Confirm with the PD before the walk.

1. **Baseline.** Before switching on, count the people-check pass rate on first draws from `rc3PeopleChecks` across
   the sandbox projects that have checks, as the intent's measurement asks. Note the five backgrounds the target is
   measured on.
2. Switch on and reload. Open Characters & Places. The cafe and pub cards show no set line yet (no copy in set mode).
3. Redraw the pub without editing the prompt. Before the draw, the copy is made: the card shows "그림에 쓰는 장면: …".
   In Firestore the background doc has `descriptionEnMode: "set:v1"`, and the sent prompt (prompt provenance)
   contains the English set text, not the story text.
4. The people check for the new picture reports 0 people. Repeat for the cafe: 0 people, and the set text names
   neither 수아, 민희 nor 최윤재.
5. The PD checks that both pictures keep the place type (downtown cafe with ivy; beach pub at sunset into night).
6. Redraw the other three baseline backgrounds; at least 4 of the 5 pass on the first draw.
7. Edit one background's prompt by hand and redraw: the edited text is sent unchanged.
8. Switch off and reload: no set line shows; the next redraw sends the literal translation and the doc's mode becomes
   `"literal"`.

## Proof

- **Template and lock:** `bg-sheet.test.ts` and the lockfile tests (R1).
- **Checks:** `backgroundSet.test.ts` (R2).
- **Route:** `rc3-background-set/route.test.ts` (R3–R5).
- **Hook:** `useRc3Sheets.backgroundSet.test.ts` (R6–R12a); the existing hook and request tests for R10 and R12.
- **Card:** `SheetEditArea.backgroundSet.test.tsx` (R13).
- **Switch:** `test_rc3_background_set_text_switch.py` (R15).
- **Strings and lint:** step 9 (R14).
- **Switch off unchanged:** the `step3Regression` goldens and the existing suites.

## Risks

- **The model keeps a name or a person.** The checks catch it and the row falls back to today's prompt, so the worst
  case is today's picture. The route logs the reason, so a pattern shows up in the logs before it shows up in pictures.
- **The rewrite drops something that belongs to the set.** The PD sees the set text on the card and fixes it through
  the description. The sandbox walk's place check (step 5) and the intent's side check measure this before production.
- **Name matching against everyday words.** A character named "Sky" or 바다 makes that word fall back wherever it
  stands alone. Safe, but the fallback rate for that project rises; the logged name makes it visible.
- **Repeated calls after a fallback** (D12). One flash-lite call per save or draw of that row, only on a PD action.
- **Two copies made at once.** A save and a draw of the same text share one run (by key, including the mode). A save
  and a draw across a switch flip can each write once; the later write wins, and either is a valid copy for its mode.
- **More strings for the PD to check.** 3 KO drafts in spec §4.
