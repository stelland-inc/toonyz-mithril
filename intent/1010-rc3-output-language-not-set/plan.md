# Plan: Each RC3 output field has one language

Source: intent/1010-rc3-output-language-not-set/intent.md, spec.md
Issue: #1010 (child of #979)
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-05

## Context

None of the RC3 prompts says which language an output should be in, so the model picks one on
every run. In #1005's count, one of 3 ready plans sent Seedance 16 of 16 prompts in Korean.
None of the RC3 pages uses the #804 reading layer, so a Korean PD reads, and edits, English
text. The spec fixes this in three parts, in this order: measure, add a Mithril-side language
block (templates v1 → v2), then wire the #803 save path and the #804 reading layer into the
RC3 pages, plus a warn-only Hangul check on the text actually sent. Requirement tags below are
the spec's decisions (D1–D10) and §6 measurement steps (M1–M4).

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/core/rc3_language.py` (new) | Pure `hangul_share(text, exclude)` and `provider_text_check(text, names)`. Quoted spans (`"…"`, `“…”`, `「…」`) and the given names are stripped before counting. Threshold constant `FLAG_SHARE = 0.05` | D5 |
| `scripts/audit_rc3_language.py` (new) | Read-only sandbox audit. Per field (spec §1 finding 2): Hangul-only, Latin-only and mixed counts; `hangul_share` per provider-bound value; split by `prompt_version` | M1, M3 |
| `app/prompts/rc3_language.py` (new) | `RC3_LANGUAGE_RULES` in Korean and `language_lines(stage)`: the D1 field table, with only the stage's own fields per stage | D1, D2 |
| `app/prompts/rc3_templates.py` | `_system_text(stage_text, stage)` appends `language_lines(stage)`. All 5 templates go to `v2`, with the block added to `_hash_extra` | D2, D3 |
| prompt lockfile | `python -m scripts.prompts lock` after the bump | D3 |
| `app/workers/handlers/rc3_frame_generation.py` | Write `providerTextCheck` beside `request_parts["prompt"]` (around `:94`) | D5 |
| `app/workers/handlers/rc3_clip_generation.py` | Write `providerTextCheck` for `bound["sent_prompt"]` in the `submitting` update (around `:301`) | D5 |
| `app/models/job.py` | Optional `source_ko: dict[str, str \| None] \| None` on `Rc3StoryboardEditRequest` and `source_ko: str \| None` on `Rc3PromptEditRequest` | D6 |
| `app/api/routes/rc3_storyboard_jobs.py` | `edit_rc3_storyboard` writes `textSourceKo.{shotId}`. Reset clears it (shot or all). It sits outside the `storyboardDigest` input | D6 |
| `app/api/routes/rc3_video_request_jobs.py` | `edit_rc3_video_prompt` writes `promptSourceKo.{shotId}`. Reset clears it. `promptRevision` logic is unchanged | D6 |
| `app/services/firestore.py` | Only if the routes need a new update helper. Reuse the existing storyboard and plan update methods where possible | D6 |

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `providerTextCheck?` on `Rc3Frame` (`:3199`) and `Rc3Clip` (`:3318`). `textSourceKo?` on `Rc3Storyboard` (`:3151`). `promptSourceKo?` on `Rc3VideoPlan` (`:3261`). Converters default to missing | D5, D6, D9 |
| `app/api/rc3-storyboard/orchestrator/edit/route.ts` | Forward `sourceKo` as `source_ko` (the proxy maps fields one by one, `:50`) | D6 |
| `app/api/rc3-video-request/orchestrator/edit/route.ts` | Same | D6 |
| `Rc3Script/hooks/useRc3StoryboardEdit.ts` | `useTranslateOnSave(text, 'image', projectId)` per field before the fetch. Send `sourceKo`, and `null` on reset | D6, D7 |
| `Rc3Script/hooks/useRc3PromptEdit.ts` | Same with `'video'` | D6 |
| `Rc3Script/components/StoryboardSection.tsx`, `StoryboardFrameEditor.tsx` | One `usePromptReadingTranslation(projectId)` in the section. `start_state` and `visual_instruction` (`:215-220`) use `registerNode` + `getDisplay(text, textSourceKo?.[shot]?.[field])`. The editor opens on `sourceKo ?? canonical`. Flagged badge on the frame | D8, D5 |
| `Rc3Script/components/VideoSection.tsx`, `ClipPromptEditor.tsx` | Same for the current prompt, `providerPrompt` and `sentPrompt` (`:297-320`), with `promptSourceKo`. Flagged badge on the clip | D8, D5 |
| `Rc3Script/components/SheetEditArea.tsx` | The reading layer on the default prompt (an edited prompt already shows `promptSourceKo`) | D8 |
| `Rc3Script/components/*` (shared) | "Show original" toggle per section, following `EditablePromptCell`'s `showOriginals` | D8 |
| `public/translations.csv` and the generated module | `rc3_language_*` keys (badge, toggle, translating) in ko and en, then `npm run i18n:generate` | D5, D8 |

Reused, not rebuilt: `hooks/usePromptReadingTranslation.ts`, `hooks/useTranslateOnSave.ts`,
`/api/prompt-translate` (glossary masking), `EditablePromptCell` as the reference pattern,
`rc3_binding.asset_names` for the D5 name exclusion, and `prompt_version` already recorded per
call (`rc3_calls.py:194`).

## Order of work

Backend before frontend (additive fields). Each step is committed on `sandbox`. Pushing to
`sandbox` triggers a deploy, so ask first.

1. **Pure core** `app/core/rc3_language.py` + `tests/test_rc3_language_core.py` (D5).
   Done when the pytest passes. It covers pure Korean, pure English, mixed, quoted Korean
   dialogue excluded, names excluded, empty text gives 0, and the 0.05 boundary.
2. **Baseline audit** `scripts/audit_rc3_language.py` (M1, M2). It is read-only and reads
   sandbox credentials as the other `audit_*` scripts do. Run it on sandbox and record the
   table in this plan. Done when the per-field counts are recorded. Confirm or move
   `FLAG_SHARE`, and note whether Korean reached providers in more than one run, which
   decides M4.
3. **Language block + v2** (D1–D3). Add `app/prompts/rc3_language.py`, change
   `rc3_templates.py`, bump to v2 and relock. Update `tests/test_rc3_templates.py` (the
   version asserts at `:40-47`, block present and last, per-stage lines contain only that
   stage's fields). `tests/test_rc3_package.py` must stay green, which means the package
   bytes are unchanged. Done when the backend RC3 tests and the prompt lock check pass.
4. **Boundary check in handlers** (D5). Frame and clip handlers write `providerTextCheck`.
   Extend `tests/test_rc3_frame_handler.py` and `tests/test_rc3_clip_handler.py`: the field
   is written, the share is computed on the text that was sent, and a Korean prompt gives
   `flagged=True`. Done when pytest is green.
5. **`sourceKo` storage** (D6, D9). Request models plus both edit routes. Extend
   `tests/test_rc3_storyboard_route.py` and `tests/test_rc3_video_route.py`: `sourceKo` is
   stored, reset clears it, the digest and `promptRevision` are unchanged by it, and old
   requests without it still pass. Done when pytest is green.
6. **FE types + proxies** (D6, D9). Done when `npx tsc --noEmit` exits 0.
7. **Edit hooks translate on save** (D6, D7). Extend `useRc3StoryboardEdit.test.ts` and
   `useRc3PromptEdit.test.ts`: Korean input sends English plus `sourceKo`, English input
   doesn't call translate, a failed translation keeps the Korean with `sourceKo: null`, and
   reset sends `null`. Script and direction edit hooks are untouched. Done when vitest and
   tsc pass.
8. **Reading layer, toggle, badge, copy** (D5, D8). Add the CSV keys and
   `npm run i18n:generate`. Tests: `StoryboardSection.test.tsx` and `VideoSection.test.tsx`
   (in `ko`, English text shows the reading; `sourceKo` wins; the toggle shows the original;
   the badge shows when flagged and not when the field is missing). Done when vitest, tsc,
   `npm run lint` (exit 0) and `npm run i18n:generate -- --check` pass.
9. **Sandbox check, free** (D8, D9). After the go-ahead to push: open an old run as a `ko`
   PD. Old Korean values show unchanged, English reads in Korean, and nothing errors. Edit
   one frame in Korean and confirm the stored field is English with `textSourceKo` set.
   Done when recorded in this plan.
10. **Paid after-check** (M3, needs a go-ahead). Make 3 new RC3 runs on the baseline's parts
    and rerun the audit split by `prompt_version`. Pass: 0 provider-bound values flagged,
    and PD-only fields at least 95% Hangul-led. On a fail, revise the block once (v3) and
    repeat. A second fail stops the work and goes back to the intent (O2). Done when the
    result is recorded.
11. **@stella hand-off** (D10). Send the block text and the D1 table. Not code. Done when
    it has been sent and the reply is noted in the intent.

M4, the paid KO vs EN provider probe, is planned only if step 2 says so. It gets its own
go-ahead.

## Progress

- **Step 1 done (2026-11-05).** `app/core/rc3_language.py` + `tests/test_rc3_language_core.py`, 10 tests green. Uncommitted.
- **O1 closed (2026-11-05).** No A/B constraint: RC3 is going ahead, so v2 applies to every run. The per-run block choice (spec §8) is not needed.
- **Step 3 done (2026-11-05).** `app/prompts/rc3_language.py` (per-stage block, whole-value English for `start_state` / `visual_instruction` / `provider_prompt`), `_system_text(stage_text, stage)` appends it last, all 5 templates v2 with the block in `_hash_extra`, `prompts.lock.json` relocked (5 RC3 entries only). `test_rc3_templates.py` extended; handler tests that pinned `"v1"` moved to `"v2"`. 756 RC3/prompt tests green, `scripts.prompts check` OK. Uncommitted.
- **Gap fixes (2026-11-05, after step 8).** (1) `SheetEditArea` shows the Korean reading whenever the box shows English: the default prompt, or an edit saved in English (no `promptSourceKo`). An edit saved with the PD's Korean still shows that Korean in the box with no extra block. (2) Sheet draws now get the Korean check, derived on the page from the prompt the next draw would send (`utils/language.ts`, a TS twin of the backend check with the same cases; the row label and id are excluded, as are quoted spans). It shows as the "Korean in prompt (N%)" badge in the row header and by the prompt box, with its own tooltip (`rc3_language_flag_sheet_hint`). It warns before a draw, not after, and covers a failed translate-on-save (the Korean is saved as typed). Not persisted: it is recomputed from the row. **Watch:** if sandbox glossary descriptions are Korean, the default character prompt interpolates them and most rows will flag; that is accurate (Korean does reach the sheet model), so read the first sandbox view before treating it as noise. Gates: `tsc` 0, lint exit 0, i18n check clean, `npm run test` 2137 passed. Uncommitted.
- **Step 8 done (2026-11-05).** New `Rc3Script/components/Rc3Reading.tsx`: `Rc3ReadingText` (reading layer + the existing `PromptReadingBadge`), `Rc3ShowOriginalToggle`, `Rc3LanguageFlag`. One `usePromptReadingTranslation(projectId)` per section (`StoryboardDetail`, `PlanDetail`, `Rc3SheetsStep`). Wired: frame `start_state` / `visual_instruction` (`textSourceKo` first), clip current prompt (`promptSourceKo`), the "sent with" `providerPrompt` and `sentPrompt`, the sheet default prompt, flagged badge on frames and clips. `StoryboardFrameEditor` and `ClipPromptEditor` open on `sourceKo ?? stored` and compare against that, so an unchanged Korean editor saves nothing. 4 `rc3_language_*` keys in `translations.csv` (ko + en) and the generated module. In English the stored text always shows (no Korean copy, no toggle, no translate call). Old docs with Korean in English fields show unchanged (tested).
  **Deviations:** (1) the sheet default prompt keeps its box as the English that is sent; the Korean reading sits under it in a read-only block, because translating inside a box that saves on blur would remount it mid-typing; an edited prompt still shows `promptSourceKo` in the box. (2) A cell with the PD's own Korean is not registered for translation (found by a test: it was costing a model call). (3) Toggle is a checkbox per section. (4) New test helper `components/fakeIntersectionObserver.ts`; the three suites that render these sections install it because the reading layer needs `IntersectionObserver` in Korean. 16 new tests plus those. Gates: `tsc` 0, `npm run lint` exit 0, `i18n:generate --check` clean, `npm run test` 2123 passed, Rc3Script 427. Uncommitted.
- **Step 7 done (2026-11-05).** `useRc3StoryboardEdit.save` and `useRc3PromptEdit.save` run `useTranslateOnSave` (`'image'` / `'video'`) before the fetch: a Korean field is saved as English and the Korean goes as `sourceKo` (storyboard: per translated field only; prompt: a string). English input never calls translate and sends no `sourceKo`. A failed translation saves the Korean as typed with no `sourceKo`, which the backend reads as "clear the old copy". **Deviation from the plan text:** reset sends no `sourceKo` at all instead of `null`: the backend refuses a non-null `source_ko` on a reset (step 5) and clears the copies itself, so nothing needs to be sent. `pending` also covers the translate call. Script and direction edit hooks untouched. 8 new hook tests; `src/components/Mithril/Rc3Script` vitest 411 passed, `tsc` exit 0, eslint on the changed paths exit 0. Uncommitted.
- **Step 6 done (2026-11-05).** `types.ts`: new `Rc3ProviderTextCheck`; `providerTextCheck?` on `Rc3Frame` and `Rc3Clip`, `textSourceKo?` on `Rc3Storyboard`, `promptSourceKo?` on `Rc3VideoPlan`. Both edit proxies forward `sourceKo` as `source_ko` (omitted when the client sends none). Converters are unchanged: they spread the doc, so old docs load with the fields absent (tested, D9). `npx tsc --noEmit` exit 0; vitest on both proxy suites and `rc3Runs.test.ts` 99 passed. Uncommitted.
- **Step 5 done (2026-11-05).** `source_ko` on `Rc3StoryboardEditRequest` (per field) and `Rc3PromptEditRequest`. Both edit routes refuse `source_ko` on a reset or for a field not being edited (`invalid_source_ko`, 422) and pass `source_ko_change` to `apply_storyboard_edit` / `apply_prompt_edit`, which write `textSourceKo` / `promptSourceKo` inside the same transaction (`firestore.py` did need a change). Pure helpers `next_text_source_ko` / `next_prompt_source_ko` in `app/core/rc3_language.py`: an English-only edit drops that field's stale Korean copy, reset shot clears the shot, reset all deletes the field (`DELETE_FIELD`), and omitting `source_ko_change` leaves the field alone. The copy is outside `storyboard` / `generation`, so `storyboardDigest` and `promptRevision` are unchanged by it (tested). 774 RC3/prompt tests green. Uncommitted.
- **Step 4 done (2026-11-05).** Frame handler writes `providerTextCheck` beside `prompt` (names excluded: the frame's reference names). Clip handler writes it beside `sentPrompt` (names excluded: roster names). Warn-only, never blocks. 5 new handler tests; 761 RC3/prompt tests green. Uncommitted. Note: the clip check runs on the roster-prefixed `sentPrompt`, so its English roster lines dilute the share (a fully Korean prompt gave 0.22), which stays well above `FLAG_SHARE`.
- **Step 2 done (2026-11-05).** `scripts/audit_rc3_language.py`, run on sandbox (`toonyz-mithril-sandbox`): 8 runs, 6 directions, 9 storyboards, 6 video plans, all `v1`. Names are not excluded in the audit, only quoted spans.

  Provider-bound fields (Hangul share of letters):

  | Field | n | > 0.05 | p50 | p90 |
  |---|---|---|---|---|
  | `provider_prompt` | 60 | 33 | 0.95 | 0.99 |
  | `start_state` | 145 | 145 | 1.00 | 1.00 |
  | `visual_instruction` | 145 | 124 | 0.85 | 0.99 |

  Kinds per field (Hangul / Latin / mixed): `provider_prompt` 30/27/3; `start_state` 144/0/1;
  `visual_instruction` 48/21/76. Mixed `visual_instruction` is mostly an English shot-type prefix
  ("Close-up shot, 2D 한국 웹툰풍. …") followed by Korean. Story, adaptation, `acting.instruction`,
  `entry/exit_state`, `purpose` are 100% Hangul. Direction `composition / camera_movement / focus /
  audio_intent` are Latin or mixed in 25–65% of values, so even the Korean fields drift.

  Findings: (1) Korean reaching providers is **common**, not rare. `start_state` is Korean in
  every value, so the frame prompt is mostly Korean today. (2) **M4 is triggered** (more than one
  run). It still needs its own go-ahead. (3) `FLAG_SHARE = 0.05` stays: the spread is bimodal
  (Latin-only at ~0, Korean at 0.85+), so any threshold between 0.05 and 0.5 gives the same
  flags. (4) The mixed English-prefix + Korean-body `visual_instruction` shows the shot type
  being English already: D1's rule should say the whole value is English.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 3, v2 changes 02/03/06 output beyond language** | Every new RC3 run uses it. PD-visible quality could move | The block only adds language lines. Step 10 reruns the same parts, and the PD compares content as well as language. Reverting is a version bump |
| The model ignores a trailing rule after a long Korean prompt | The outcome fails | Step 10 measures it. One v3 retry, then O2 |
| Name exclusion misses Korean names, so the badge over-fires | Noise, and the PD stops trusting the badge | Names come from #1005 `asset_names` (glossary first). Step 2's spread sets the threshold |
| `sourceKo` written into the digested payload by mistake | Every reading edit would mark shots stale (#994) | Route tests in step 5 assert the digest and revision are unchanged |
| Translate on save fails (glossary unavailable) | Korean goes to the provider | The existing #803 behaviour keeps the text, and the D5 badge flags it at draw or submit |
| O1: v2 breaks @stella's A/B fidelity | A/B runs are no longer the package as delivered | Ask before step 3 merges. The fallback is a per-run block choice (spec §8) |

## Rejected alternatives

- **Edit the package `.txt` files.** They are frozen (SHA256SUMS, `test_rc3_package.py`). Changes come only from @stella's releases.
- **Auto-translate at the provider boundary now.** That needs a backend port of #803 with glossary masking, which is more cost and code. Deferred as O2 until the block is shown not to hold.
- **A feature gate for v2.** Sandbox and kill-switch only, and versions are already recorded, so a gate would only add a second path (same reasoning as #1005 D8).
- **A reading layer on Korean fields too (script, direction).** They are Korean under D1, and English-UI PDs are not the concern of this issue.
- **Blocking a submit on Hangul.** It goes against measure-first, and checks are warn-only by default.

## Proof

- D1, D2: `tests/test_rc3_templates.py`. Each stage's system text ends with exactly its own language lines, and the package text is a byte-identical prefix.
- D3: version asserts at v2, plus the `python -m scripts.prompts lock` check is clean.
- D5: `tests/test_rc3_language_core.py`, plus the frame and clip handler tests. On screen: the `StoryboardSection` / `VideoSection` badge tests.
- D6: route tests (stored, cleared, digest unchanged), plus the hook tests (translate on save).
- D7: script and direction edit hook tests stay unchanged and green.
- D8: the section tests for reading, `sourceKo` priority and the toggle. Plus sandbox step 9.
- D9: old-doc fixtures without the new fields load in the converters, plus step 9.
- D10: the hand-off is noted in the intent (step 11).
- M1, M2: the baseline table from step 2, recorded here. The threshold starts at 0.05 and the step 2 spread confirms it.
- M3: step 10 thresholds. 0 flagged provider-bound values, and PD-only fields at least 95% Hangul-led.
- Every step: pytest (`mithril-backend/tests/test_rc3_*`), `npm run test`, `npx tsc --noEmit`, `npm run lint` exit code, and `npm run i18n:generate -- --check`.

## Out of scope

From the intent: A-pipeline screens, approving the exact sent text instead of a translation,
voice and lip-sync (#1009), translating the RC3 prompts themselves, and character-name form
(#1005). Deferred here: O2 boundary auto-translate, and the M4 paid provider probe unless
step 2 triggers it.

## Gaps

None. Every D and M has a step and a Proof line. O1 must be answered before step 3 is
pushed, not before it is coded.
