# Spec: RC3 background pictures are drawn from a set-only description

- **Issue:** #1121
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Isakh
- **Status:** draft
- **Date:** 2026-12-14

RC3 lane only (stage 41, `Rc3SheetsStep`), **background rows only**. Frontend, plus one backend config flag:
- a new Next.js route and prompt template for the set rewrite;
- the #1097 English-copy step for background rows;
- one read-only line on the background card.

No change to the image route, the image model, `buildBgImagePrompt`, the person guard, character or item rows, the
backend draw paths, or wall views.

Everything is behind a new switch, `rc3_background_set_text_enabled`, off by default (D1). With it off, every path is
as today, and a set copy made while it was on is no longer drawn from (D13), so turning it off is a full rollback.

The intent's outcome is kept, with one change: the PD sees the set text **in Korean**, read only (D8). #1097 keeps
one Korean field on the card and never shows the English copy, so showing the English set text, as the intent first
said, would break that rule.

---

## 1. Summary

A background row's English copy is no longer a literal translation of its description. It is a **set rewrite**: the
place, its fixed objects, materials, light and time of day, with no people, names, actions, sounds or story. It ends
with a positive "empty" cue.

One model call returns the English set text and a Korean rendering of it:
- the English goes into the image prompt where the literal copy went;
- the Korean shows under the description as "그림에 쓰는 장면: …", so the PD can see what the picture is drawn
  from. The PD changes it by changing the description.

If the rewrite fails or its output still names a person, the row falls back to today's literal translation and the
draw goes ahead.

## 2. Facts (from code, 2026-12-14)

1. A background's image prompt is `buildBgImagePrompt(style, promptDescription(row) || row.label)`
   (`useRc3Sheets.ts:829`, `useGuidedPropBgDesign.ts:108-110`):
   > `{style}. Background art, environment only, no characters or people. {description}. Wide establishing shot.
   > Art style: {style}.`
2. `promptDescription` returns `descriptionEn` when `descriptionEnBasis` equals the current description, else the
   description itself (`utils/sheets.ts:129-134`). Rows load the pair with `descriptionEnFields`, which needs both
   fields set (`:149-153`).
3. `ensureDescriptionEn` (#1097 D3–D5) makes the copy when it is missing or outdated (`useRc3Sheets.ts:860-889`). It
   runs after a description save (`:525`), **whether or not the prompt is hand-edited**, and before a draw whose prompt
   is not hand-edited (`:1207`). It is shared by characters, items and backgrounds.
   - **Current copy.** It returns at once when a copy is current: `promptDescription(row) !== row.description`
     (`:864`), or a basis that matches the description with a non-empty copy (`:865`). Neither check knows how the copy
     was made.
   - **Korean only.** It translates only when the description contains Hangul (`:873`). English text is copied as it
     stands, so English story text reaches the model unchanged.
   - **Writes.** It writes `{descriptionEn, descriptionEnBasis}` with `writeDescriptionEn` (`rc3Sheets.ts:325-333`).
   - **Failures.** A failed translation writes nothing, and the draw sends the description as it stands.
4. The translation is `/api/prompt-translate` (`route.ts:81-217`): `promptTranslateV1` on `gemini-3.5-flash-lite`
   (`prompt-translate.ts:19-35`). It translates word for word. Glossary names and IDs are **masked and restored
   verbatim** (`:150-189`), so a character's name survives into the English.
5. A hand-edited prompt (`promptBasis && prompt`) is sent as written (`promptToSend`, `useRc3Sheets.ts:893-896`).
   With an edit, the draw checks it with `findPersonAssoc` and refuses on a hit (D11, `:1053-1055`).
6. The image route rejects any affirmative person word before the model call (`assertNoPersonAssoc`,
   `generate_bg_sheet/generate-image/route.ts:105-114`). Names are not person words, so "Suah drank coffee" passes.
   The model is `z-image-turbo`, and its negative prompt already lists people, person, figure and silhouette
   (`bg-sheet.ts:191-196`).
7. The glossary (`idConverter`) entities have `name`, `type` (`CHARACTER`, …) and `variants[].id`
   (`types.ts:2589-2594`), read with `getIdConverter`.
8. The card's one text field is the Korean description (`SheetEditArea.tsx:299`, #1097). Backgrounds have no
   references and no next-drawing preview (`:104`, `:123`).
9. The page's RC3 switches come from `GET /rc3-approvals/config` through `useRc3Config` (`useRc3Sheets.ts:329-340`).
   A settings-backed switch is read there from `settings`, e.g. `sequentialKeyframes`
   (`settings.rc3_sequential_keyframes_enabled`) or `keyframeWarn` (`rc3_approvals.py:401`), and has a backend test
   of its `/config` key (e.g. `test_rc3_keyframe_warn_switch.py`).
10. **Evidence**, sandbox project `H4hKO0TN2a3sPHknxfpW`, 2026-12-14:
    - the cafe, sent story text, had 7 people; the pub, sent mood only, had 4;
    - the PD's hand-written set inventory ("prompt B": fixed objects, light, no events) drew clean with the same
      template and model.
11. Prompt templates are version-locked in `prompts.lock.json`; `npm run prompts:lock:check` fails on a template that
    is missing or changed without a version bump.

## 3. Decisions

| # | Decision | Chosen | Why |
|---|---|---|---|
| D1 | Switch | `rc3_background_set_text_enabled: bool = False` in `config.py`; `"backgroundSetText": settings.rc3_background_set_text_enabled` in `/rc3-approvals/config`; `RC3_BACKGROUND_SET_TEXT_ENABLED=true` in `sandbox/.env.example`. | Fact 9: the page's settings-backed RC3 switches arrive this way. |
| D2 | Where | In `ensureDescriptionEn`, for `row.kind === 'background'` with the switch on, the copy comes from the set rewrite (D3) instead of `translateOnSave`, **whether or not the description has Hangul**. Characters and items are unchanged. | Fact 3: English story text has the same problem and is sent untouched today. |
| D3 | The rewrite | New `POST /api/rc3-background-set` with `{projectId, description}`. One `callGeminiText` call on `promptTranslateV1.model` with `responseMimeType: "application/json"` and a schema `{en: string, ko: string}`. The template, `rc3BackgroundSetV1` in `src/lib/ai/prompts/bg-sheet.ts`: **keep** the place type, architecture, fixed elements and their materials, props that belong to the set, light, weather, time of day; **drop** people, character names, actions, dialogue, sounds, events, story history ("the place where …") and crowd cues; **end** with one short phrase saying the place is empty (e.g. "empty tables and chairs, deserted"); `en` at most 80 words, plain English, no lists; `ko` is `en` in natural Korean. | Fact 10: a set inventory drew clean. One call gives the prompt text and the PD's reading text. |
| D4 | No masking | The route does not mask glossary names. Instead it rejects output that contains one (D5). | Fact 4: masking keeps names verbatim; here names must go. |
| D5 | Output checks | The route answers `{en, ko, mode: "set", promptVersion}` only when all hold: `en` is non-empty, at most 800 characters, and has no Hangul; `ko` is non-empty; `findPersonAssoc(en)` is null; and neither text names a glossary `CHARACTER` entity (its `name` or any of its `variants[].id`). A name is found only as a **whole word**, never inside another word (so "Sun" is not found in "sunset"): a `variants[].id` case-insensitively, bounded by non-letters; a Latin `name` **case-sensitively**, as written in the glossary, bounded by non-letters (so a character "Ivy" is found in "Ivy's table" but not in "ivy vines"); a Hangul `name` bounded on the left by the start, a space or punctuation, and on the right by the end, a space, punctuation or one of the particles 이, 가, 은, 는, 을, 를, 의, 와, 과, 도, 에, 에서, 에게, 한테, 랑, 이랑. **Known limit:** a name that is an everyday word is still found where the word stands on its own: "Ivy" at the start of a sentence, or 하늘 / 바다 in `ko`. Such a row falls back (D6), which never blocks a draw, and the route logs which name it found. Otherwise it answers `{fallback: reason}` (`invalid`, `person_word`, `character_name`, `no_api_key`, `glossary_unavailable`, `provider_error`, `safety_blocked`) with 200, as `/api/prompt-translate` does. | The rewrite is asked to drop people; the checks make sure it did, and a check that can't run (no glossary) never passes unchecked text. |
| D6 | Fallback | On `{fallback}` or a network error, `ensureDescriptionEn` runs today's path (translate if Hangul, else copy as is) and writes it with `mode: "literal"`. The draw goes ahead. | Intent outcome 4. A failed rewrite never blocks a draw. |
| D7 | Storage | `writeDescriptionEn` takes optional `{mode, setKo}` and writes `descriptionEnMode` (`"set:v1"` or `"literal"`) and `descriptionSetKo` (set mode only, else deleted) beside `descriptionEn` and `descriptionEnBasis`. `descriptionEnFields` reads both. For a background row with the switch on, the copy is **outdated** when the basis differs **or** `descriptionEnMode !== "set:v1"`, so a literal copy (old, or a fallback) is rewritten at the next save or draw. Both early returns of `ensureDescriptionEn` (`:864`, `:865`) take this rule for such a row: a current basis with the wrong mode does not return. `patchRow` gets the same four fields as the write, so the card's line (D8) shows without a reload. | Fact 3's staleness rule plus a mode, so switching on or bumping the template version reaches existing rows without a backfill. Fact 3: the early returns know only the basis, so without this a literal copy is never rewritten. |
| D8 | What the PD sees | Under the description of a background row whose `descriptionEnMode` is `"set:v1"`: a muted, read-only line, "그림에 쓰는 장면: {setKo}" (`rc3_sheets_bg_set_line`), with the hint "장면을 바꾸려면 위 설명을 고치세요." (`rc3_sheets_bg_set_hint`). After a fallback the line reads `rc3_sheets_bg_set_fallback` instead. Nothing new is editable. | #1097: one editable Korean field. The PD sees why a picture has no people, and fixes the set by changing the description. |
| D9 | The prompt | Unchanged: `buildBgImagePrompt` is not touched, and `promptDescription` picks up `descriptionEn` as today (with the switch on; D13 for off). The template's "no characters or people" sentence and the negative prompt stay. | Smallest change. The rewrite gives the model nothing to draw people from. |
| D10 | Hand-edited prompts | Untouched: `promptToSend`'s edited path never reads `descriptionEn`, and a draw of an edited prompt never calls the rewrite (`:1207`). A description save still runs `ensureDescriptionEn` (fact 3), so an edited row's set text is made then; it is used only if the PD rebuilds the prompt, like any default prompt. | Intent outcome 2. The save path is left as #1097 made it. |
| D11 | Existing pictures | Not redrawn. A background's set text is made at its next description save or draw. | A redraw is the PD's paid choice. |
| D12 | Cost | One flash-lite call per background description change, made only when the copy is outdated (D7). It is recorded the way `/api/prompt-translate` records its calls (`meta.stage = "rc3_background_set"`, `promptVersion`). **After a fallback the copy stays outdated**, so a cause that persists (no glossary, a name the model keeps, a safety block) calls the route again at every save and every draw of that row, plus today's translation. This is accepted: a call is cheap, it happens only on a PD action, and each retry can succeed. The fallback reason is logged with the call, so a row that keeps falling back can be found. | Same class of call as today's translation, so there is no new spend path. Retrying lets a transient failure heal without a PD edit. |
| D13 | Switch turned off | With the switch off, `promptDescription` does not use a copy whose `descriptionEnMode` is `"set:v1"` (it returns the description, as for an outdated copy), and `ensureDescriptionEn` treats that copy as outdated, so the next save or draw writes today's literal copy with `mode: "literal"`. The hook passes the switch to `promptDescription`; with no argument it behaves as today. The card shows no set line (D8). | Turning the switch off must be a rollback: if the rewrite turns out to lose places, pictures go back to today's prompt without a data fix. |

## 4. New strings

KO is a draft for the PD to check.

| Key | KO | EN |
|---|---|---|
| `rc3_sheets_bg_set_line` | 그림에 쓰는 장면: {text} | Drawn as: {text} |
| `rc3_sheets_bg_set_hint` | 장면을 바꾸려면 위 설명을 고치세요. | To change the scene, edit the description above. |
| `rc3_sheets_bg_set_fallback` | 장면 설명을 만들지 못해 설명을 그대로 번역해 그립니다. | The scene text couldn't be made; the description is translated as it is. |

## 5. Requirements

Template and checks (`bg-sheet.test.ts`, `backgroundSet.test.ts`):
- R1. `rc3BackgroundSetV1.render({description})` contains the description and the keep, drop and empty rules. Its
  version is `1.0.0`, it has an entry in `prompts.lock.json`, and `npm run prompts:lock:check` passes (fact 11).
- R2. The output checks of D5 each reject one case:
  - Hangul in `en`;
  - an empty `ko`;
  - "a man waits by the bar";
  - "Suah's favourite table", with a `CHARACTER` glossary entity named "Suah";
  - a variant ID, in another case than the glossary's;
  - "민희가 앉던 자리" in `ko`, with a `CHARACTER` named "민희";
  - 801 characters.

  These pass:
  - "An empty beach pub with ivy, empty stools, deserted";
  - "ivy vines over the bar", with a `CHARACTER` named "Ivy" (case-sensitive name);
  - "a sunset sky", with a `CHARACTER` named "Sun" (whole word only);
  - "민희진 거리" in `ko`, with a `CHARACTER` named "민희" (진 is not a particle, so this is another word).

Route (`src/app/api/rc3-background-set/route.test.ts`, Gemini mocked):
- R3. The cafe description of fact 10 gives `{en, ko, mode: "set"}` when the model returns a clean set; the glossary
  is read once.
- R4. The model output names a character: `{fallback: "character_name"}`, with 200 status.
- R5. Glossary read fails: `{fallback: "glossary_unavailable"}`, and the model is never called. No API key, provider
  error and empty output each give their reason.

Hook (`useRc3Sheets` tests, switch on unless stated):
- R6. Background, Korean description, set answer: `writeDescriptionEn` gets `{text: en, basis, mode: "set:v1",
  setKo: ko}`; `patchRow` gets the same four fields, and the card shows the set line without a reload;
  `translateOnSave` is not called.
- R7. Background, English description: the set route is called too (no Hangul short-cut).
- R8. Background, fallback answer: `translateOnSave` runs and the write has `mode: "literal"`. At the next draw the
  copy counts as outdated, and the set route is called again; a third fallback in a row calls it again too (D12).
- R9. Background with `descriptionEnMode: "literal"` and a matching basis: neither early return of
  `ensureDescriptionEn` (`:864`, `:865`) stops it; it is outdated and rewritten. The same with no
  `descriptionEnMode` at all (a copy from before this change). With `"set:v1"` and a matching basis: nothing is called.
- R10. Character and item rows: exactly today's calls and writes.
- R11. Hand-edited background prompt: the draw sends it unchanged and does not call the set route. A description save
  on that row does call it (D10), and the draw that follows still sends the edited prompt unchanged.
- R12. Switch off, rows with no `descriptionEnMode`: every hook test of #1097 passes unchanged.
- R12a. Switch off, background with a `"set:v1"` copy and a matching basis: `promptDescription` returns the
  description, not the set text; the next draw calls `translateOnSave` (not the set route), writes `mode: "literal"`,
  and the prompt is built from the literal copy (D13). `promptDescription` with no switch argument is unchanged.

Card (`SheetEditArea.test.tsx`):
- R13. Background in set mode: `rc3_sheets_bg_set_line` with the Korean text, and the hint; no new input. Literal
  mode with the switch on: `rc3_sheets_bg_set_fallback`. Characters, and the switch off: no line.
- R14. Every new key has non-empty KO and EN; `npm run i18n:check` and `npm run i18n:generate -- --check` pass; no
  Korean literals in components (`mithril/no-raw-hangul`); new UI uses `src/ui` tokens and `cn`.

Backend (`mithril-backend/tests/test_rc3_background_set_text_switch.py`):
- R15. `GET /rc3-approvals/config` has `backgroundSetText` equal to `settings.rc3_background_set_text_enabled`:
  `False` by default, `True` with `RC3_BACKGROUND_SET_TEXT_ENABLED=true`.

Sandbox check, the intent's measurement, switch on:
- Redraw the two backgrounds of `H4hKO0TN2a3sPHknxfpW` from their current (story) descriptions, without editing the
  prompt. Both people checks have 0 people.
- Across the sandbox projects in the baseline, at least 4 of 5 backgrounds pass the people check on the first draw.
- The place type and time of day are kept; the PD checks this on the drawn pictures.

## 6. Out of scope

As in the intent. Also:
- **Wall views and plates** drawn by the backend (`rc3_background_views.py`) keep their own descriptions.
- **The guided (non-RC3) background flow** (`useGuidedPropBgDesign`): it shares `buildBgImagePrompt` but not the
  #1097 copy.
- **Catching character names in the image route's person guard.** D5 checks names on the rewrite only.
- **Duplicate-item counts**, which #1120 handles.
