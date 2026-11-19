# Plan: RC3 voices sound too young, and the PD cannot choose them

Source: intent/rc3-voices-sound-too-young/intent.md, spec.md (accepted f77c2296)
Issue: #1033
Status: accepted
Date: 2026-11-18

## Context

PD feedback (#1031 task 3): RC3 voices sound too young and cannot be changed. Cause: the 10-voice
pool in `voice_assignment.py` / `voiceAssignment.ts` is 9 retired Legacy IDs that now redirect (a
"female" Elli plays a young man) plus 2 Default voices that expire 2026-12-31. Outcome: a vetted
list of 13 Korean Voice Library voices for RC3, an automatic voice per character from it, a
per-character PD picker on the Sheets step with free stored samples, voice change stales only that
character's clips, and a daily health check. Per project only. A pipeline untouched.

## Deviations from spec (spec.md updated in the step that makes them)

| Spec | Plan | Why |
|---|---|---|
| D10 new clip field `voices` | Reuse the existing `lipsyncVoice` (object or list of `{speaker, voiceId}`, `rc3_clip_generation.py:542,584`); also record it on the single-line mux fallback path (`Skipped` → `mux_lines`), which writes none today. Add `voiceList: "rc3-v1"` on new clips (see Risks: old clips stay current) | The field already exists on both sides (`types.ts:3525`, `rc3Runs.ts:909`); one field, not two. |
| D5 "row's description" | Gender text = character prop `description`, else glossary variant `description` (no story-pack `facts`) | Backend `voiced_lines` has the props (`list_character_props`) and glossary but not the story pack; both sides must use the same inputs to agree on "Auto". |

## Files that change

Backend
| File | Change | Req |
|---|---|---|
| `app/core/rc3_voices.json` (new) | 13 voices: `id`, `name`, `gender`, `group`, `narrator`, `publicOwnerId`, `previewUrl` | R1, R5 |
| `app/core/rc3_voices.py` (new) | `load_voices`, `automatic_voice`, `description_gender`, `resolve_voice`, `NARRATOR_VOICE_ID`, `check_rc3_voices` | R1, R3–R5, R8 |
| `app/core/voice_assignment.py` | drop `NARRATOR_VOICE_ID` (moves to `rc3_voices.py`); A pipeline unchanged | R5 |
| `app/workers/handlers/rc3_lipsync.py` | `voiced_lines`: read picks + props + glossary once, `resolve_voice` per speaker; daily health check hook | R1, R2, R4, R8 |
| `app/workers/handlers/rc3_clip_generation.py` | record `lipsyncVoice` on the `Skipped` mux path | R7 |
| `app/core/rc3_video.py` | `clip_is_current(..., voices=None)`: recorded `lipsyncVoice` must match `voices` | R7 |
| `app/workers/handlers/rc3_calls.py` | carry (line ~513) passes the live voices map | R7 |
| `app/services/firestore.py` | `get_rc3_voice_picks(project_id)` reads `propDesigner/settings.rc3Voices` | R2 |
| `scripts/rc3_voice_setup.py` (new) | report account voice count, add the 13 voices, `--check` health | R8 |
| `scripts/rc3_voice_samples.py` (new) | 「안녕, 반가워.」 × 13 → S3 `rc3/voice-samples/{id}.mp3` | R6 |
| `scripts/audit_rc3_dialogue_baseline.py` | switch its import to `rc3_voices` (uses `voice_for_speaker` today) | R1 |
| `tests/fixtures/rc3_voice_parity.json` (new), `tests/fixtures/rc3_shot_currency_cases.json` | hash + gender cases; voice-currency cases | R3, R4, R7 |
| `tests/test_rc3_voices.py` (new), `test_rc3_lipsync_voice.py`, `test_rc3_video_core.py`, `test_rc3_carry.py`, `test_rc3_clip_lipsync.py` | see Proof | all |

Frontend
| File | Change | Req |
|---|---|---|
| `src/lib/rc3/voices.ts` (new) + `voices.test.ts` (new) | mirror of the JSON + rules; test asserts equality with `rc3_voices.json` and the parity fixture | R3–R5 |
| `services/firestore/propDesigner.ts` | `subscribeRc3Voices`, `saveRc3Voice(projectId, variantId, voiceId \| null)` | R2 |
| `services/firestore/rc3Runs.ts` | `Rc3ClipLiveInputs.voices`; `isRc3ClipCurrent` voice rule (mirror) | R7 |
| `Rc3Script/hooks/useRc3Voices.ts` (new) | live picks + resolved voice per character row | R2, R3 |
| `Rc3Script/components/Rc3VoicePicker.tsx` (new) + test | Auto/Picked badge, grouped list, ▶ S3 sample (fallback `previewUrl`), D11 confirm | R2, R5, R6 |
| `Rc3Script/steps/Rc3SheetsStep.tsx` | picker on character rows | R2 |
| `Rc3Script/components/DialogueFitPanel.tsx`, `VideoSection.tsx`, `utils/finalCut.ts` | voice name + link (D12); pass `voices` to `isRc3ClipCurrent` | R7 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | new keys (ko first) | — |

Reused: hash `_hash` (`voice_assignment.py`) / `assignVoiceToCharacter` logic; `glossary_genders`; `list_character_props` (`firestore.py`); `VoiceSection` layout (`CharacterSheetGenerator/CharacterCardList.tsx`); `rc3Selection` + `goToStage` link pattern from #1030; `upload_binary_object` / `get_video_url` (`services/s3.py`).

## Order of work

0. **Baseline, free, read only.** List each character's current voice + glossary gender on sandbox `OFfO2U7z` (reuse `audit_rc3_dialogue_baseline.py`); read the account's voice count and `max_voice_add_edits` meaning (docs + `GET /v1/user/subscription`). Done when: both recorded in plan.md "Progress".
1. **Backend core** `rc3_voices.json` + `rc3_voices.py` + `test_rc3_voices.py` + `rc3_voice_parity.json` (R1, R3, R4, R5). Done when: pytest green; 6 F + 6 M + 1 narrator; automatic never returns narrator.
2. **Frontend mirror** `src/lib/rc3/voices.ts` + vitest on JSON + parity fixture (R3–R5). Done when: vitest green, `npx tsc --noEmit` clean.
3. **Health check + setup script** `check_rc3_voices` (mocked HTTP test) + `rc3_voice_setup.py` (R8). Done when: tests green. **Running `--add` on the account needs go-ahead** (free, but changes the shared ElevenLabs account).
4. **Samples script** `rc3_voice_samples.py` (R6). Done when: dry run lists 13 keys. **Real run needs go-ahead** (~100 credits, sandbox + prod buckets).
5. **Backend wiring** `voiced_lines` → `resolve_voice` (picks → automatic; gender glossary → description); narrator from `rc3_voices`; `lipsyncVoice` on the `Skipped` mux path; health check once a day per worker (R1, R2, R4, R5, R8). Done when: `test_rc3_lipsync_voice.py`, `test_rc3_clip_lipsync.py` green; no RC3 path imports the old pool.
6. **Backend currency** `clip_is_current(voices=, picks=)` + carry passes both; fixture cases (R7). Done when: `test_rc3_video_core.py`, `test_rc3_carry.py` green; cases: a clip without `lipsyncVoice` keeps today's result; an old clip (no `voiceList`) stays current under new automatic voices and stales after a PD pick for its speaker; a new clip stales on any voice change.
7. **Frontend data** `subscribeRc3Voices` / `saveRc3Voice`, `useRc3Voices`, `isRc3ClipCurrent` voice rule (R2, R7). Done when: `rc3Runs.test.ts` (shared fixture) green, tsc clean.
8. **Picker UI** on Sheets character rows + D11 confirm + i18n (R2, R5, R6). Done when: `Rc3VoicePicker.test.tsx` green; `npm run i18n:check` and `i18n:generate -- --check` pass; lint exit 0.
9. **Video step** voice name + link in `DialogueFitPanel`; `VideoSection` / `finalCut` pass voices (R7). Done when: vitest green, lint exit 0.
10. **Sandbox deploy + proof** (ask first). Done when: the Proof sandbox steps pass.

Backend steps (1, 3–6) can deploy before frontend: with no picks stored, behavior is automatic voices only.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 5**, `voiced_lines` is shared by plan measure and clip render | A wrong voice or an extra Firestore read failing would break every RC3 dialogue clip | Fail open: any read error → automatic voice; existing tests for measure/render stay green; one read per job, not per line |
| Account voice cap (95 voices, `max_voice_add_edits` 95) | Step 3 add could fail | Step 0 reads it first; remove voices only with owner's OK |
| Shared voice not usable by ID until added | TTS fails → clip silent | Step 3 add before step 5 deploy; health check confirms |
| Every existing RC3 project's automatic voices change on deploy | Already-rendered clips would turn stale (their `lipsyncVoice` differs from the new automatic voice) | Decided (Rafi 2026-11-18): old clips stay current. New clips record `voiceList: "rc3-v1"` next to `lipsyncVoice`. The voice rule compares a speaker when the clip has `voiceList`, **or** when the PD has picked a voice for that speaker. So an old clip stales only after a PD pick for its speaker. |
| Description cue misreads gender | Wrong auto voice | PD fixes in picker; step 10 counts hits on sandbox |
| Frontend/backend drift | Row shows a voice the backend won't use | JSON equality + shared parity fixture in both test suites |

## Rejected alternatives

- New clip field `voices` (spec D10): duplicate of `lipsyncVoice`.
- Storing the pick on each character prop doc: rows can have no prop doc yet.
- Health check as a separate cron service: no cron infra; daily in-worker check is enough.
- Previews via `/api/audio/tts/synthesize` like `VoiceSection`: costs credits per first play.
- Voice currency only for PD picks: would leave clips with retired voices marked current.

## Proof

- R1: `test_rc3_voices.py` (every resolved voice is in the JSON); grep shows no RC3 import of `DEFAULT_VOICE_POOL`.
- R2: `test_rc3_lipsync_voice.py` (pick wins); `Rc3VoicePicker.test.tsx` (save writes map); sandbox step 3.
- R3: `rc3_voice_parity.json` asserted by pytest and `voices.test.ts`.
- R4: parity fixture gender cases; sandbox: 한여름 resolves female if her description has a cue.
- R5: `test_rc3_voices.py` + picker test (narrator never listed).
- R6: picker test (no fetch to `/api/audio`); network panel on sandbox shows only the S3 mp3.
- R7: `rc3_shot_currency_cases.json` cases in `test_rc3_video_core.py` and `rc3Runs.test.ts`; `test_rc3_carry.py`.
- R8: `test_rc3_voices.py` (missing / redirected / `disable_at_unix`); `rc3_voice_setup.py --check` on sandbox reports 13 healthy.
- Lint `npm run lint` exit 0; `npx tsc --noEmit`; full pytest + vitest.
- Sandbox (`OFfO2U7z`): baseline vs after voices; pick a voice for one character → only its clips stale; redo one mux clip, hear the new voice.

## Progress

**Step 0 — done 2026-11-18 (read only, no spend, no writes).**

Baseline, sandbox project `OFfO2U7z0zypHCxTz8sG` (current pool hash, glossary gender where set):

| Speaker | Gender in glossary | Voice today |
|---|---|---|
| C_HANYEOREUM_BEFORE_ACCIDENT | none | Josh (male) |
| C_HANYEOREUM_IN_GYEOUL_BODY_PRESENT | none | Elli (female) |
| C_HANYEOREUM_DECEASED_BODY | none | Antoni (male) |
| C_HANGYEOUL_BEFORE_ACCIDENT | none | Bella (female) |
| C_TAEWOOK_PRESENT | male | Drew |
| C_JIHOON_PRESENT | male | Clyde |
| C_SANGWOO_PRESENT | male | Dave |
| C_MINJUN_PRESENT | none | Drew |
| C_WON_PRESENT | none | Elli |
| C_YURA_PRESENT | female | Elli |
| C_ARIN_PRESENT | none | Bella |
| C_KIM_GYEJANGNIM_PRESENT | none | Antoni |
| C_SILMUGWANNIM_PRESENT | none | Antoni |
| C_JINSU_PRESENT | none | Domi |

- Only 4 of 14 variants carry a glossary `gender`; 10 are blank. Same character gets different voices per era ID (한여름: Josh / Elli / Antoni). So R4 (gender from description) matters a lot on this project; step 10 must count cue hits against these 10.
- Voice names are the old Legacy pool (Elli etc.), as the Context says.
- ElevenLabs account (the key in `mithril-backend/.env`; the key in `Downloads/sandbox-env` returns 401 `invalid_api_key`, so sandbox cannot call ElevenLabs until it is replaced): tier `creator`, `voice_limit` 30, `max_voice_add_edits` 95, `voice_add_edit_counter` 0, 95 voices on the account (44 professional, 21 premade, 21 cloned, 9 generated).
- Open for step 3: `cloned + generated` = 30 = `voice_limit`. Whether library (`professional`) voices count against the 30 slots or only against the 95 add/edit counter is not confirmed; check the docs before `--add`. The counter is at 0 of 95, so the 13 adds fit that limit.

**Step 1 — done 2026-11-18.** Voice list confirmed by Rafi (6 F: Anna Kim, Kanna, Han, Seulki, Bomisori, Joy; 6 M: Taehyung, Krys, Hyuk, Bin, Yohan Koo, Namchun; narrator Jason, replacing spec's Rosa Oh; spec D6 updated). `rc3_voices.json` has `publicOwnerId: null` for all 13 (filled by `rc3_voice_setup.py` in step 3) and `previewUrl: null` for the four voices whose page sample was a signed `api.us.elevenlabs.io` link (Anna Kim, Han, Taehyung; Bongpal not chosen). `rc3_voices.py` has `load_voices`, `character_voices`, `automatic_voice`, `description_gender`, `resolve_voice`, `NARRATOR_VOICE_ID`; `check_rc3_voices` comes in step 3. `tests/test_rc3_voices.py` + `tests/fixtures/rc3_voice_parity.json` (33 hash cases, 10 gender-cue cases): 48 passed. Note: a pick that is stale or the narrator is ignored (falls back to automatic). `voice_assignment.NARRATOR_VOICE_ID` still exists until step 5.

**Step 2 — done 2026-11-18.** `src/lib/rc3/voices.ts` (list, `rc3CharacterVoices`, `rc3DescriptionGender`, `rc3AutomaticVoice`, `rc3ResolveVoice`, narrator ID) + `voices.test.ts` (list equals `rc3_voices.json` minus `publicOwnerId`; shared parity fixture). vitest green, `npx tsc --noEmit` exit 0, eslint on both files exit 0. Note: when step 3 fills `previewUrl`/`publicOwnerId` in the JSON, `previewUrl` must be copied into `voices.ts` too (the test goes red otherwise).

**Step 3 — code done 2026-11-18; `--add` NOT run (waits for go-ahead).** `check_rc3_voices(api_key, client=None)` in `rc3_voices.py` (per voice `GET /v1/voices/{id}`; flags missing 404, redirect to another `voice_id`, `disable_at_unix`, HTTP error / network error; never raises) + 3 mocked-HTTP tests in `test_rc3_voices.py`: 51 passed, ruff clean. `scripts/rc3_voice_setup.py`: default = read-only report, `--add` = add missing + write `publicOwnerId` into the JSON, `--check` = health, exit 1 on a problem. Read-only report run on the `.env` key: all 13 voices are MISSING from the account and all 13 library owner IDs were found (so `--add` can resolve every one). Counter 0 of 95; `voice_limit` 30 vs library voices still unconfirmed (see step 0), so `--add` may be refused by ElevenLabs for the slot limit — it prints the HTTP status per voice.

**Step 3 — `--add` run 2026-11-18 (Rafi OK'd).** Jason first (HTTP 200), then the other 12 (all HTTP 200): the 30-voice limit did not block library adds, counter still 0 of 95. `rc3_voice_setup.py --check` → 13 of 13 healthy, exit 0. `publicOwnerId` now filled for all 13 in `rc3_voices.json`. Script gained `--only NAME`. No TTS call made with the new voices yet (step 4 hears them).

**Step 4 — code done 2026-11-18, real run NOT done (waits for go-ahead).** `scripts/rc3_voice_samples.py`: 「안녕, 반가워.」 × 13 (narrator included) with `eleven_multilingual_v2`, direct httpx (no Redis), uploads `rc3/voice-samples/{voiceId}.mp3` to the env file's videos bucket; skips keys already in S3 (`--force` redoes), `--only NAME`, dry run default. `tests/test_rc3_voice_samples.py` (13 distinct keys) passes, ruff clean. Dry run lists the 13 keys, about 104 credits. The real run is once per env file: sandbox, then prod.

**Step 4 — sandbox run done 2026-11-18 (Rafi OK'd).** Jason first (20,523 bytes, CloudFront 200 `audio/mpeg`), then the other 12 (exit 0, Jason skipped as already there): 13 of 13 samples in `toonyz-mithril-sandbox-media`, ~104 credits. Ran with a temporary merged env (sandbox AWS/CloudFront + the `.env` ElevenLabs key, because the key in `Downloads/sandbox-env` is 401); deleted after. **Prod run still to do** (needs the prod env file + go-ahead). Not yet listened to by a person.

**Step 5 — done 2026-11-18 (backend, not deployed).** `rc3_lipsync.voiced_lines` now resolves each speaker with `rc3_voices.resolve_voice`: `read_voice_context` reads the glossary (gender + variant descriptions), the character props (`name` = variant ID, `description`) and `propDesigner/settings.rc3Voices` once per call, each read fail-open (error → empty map → automatic voice). Description = prop, else glossary variant (D5 deviation). New `Rc3RunService.get_rc3_voice_picks`, `rc3_voices.glossary_descriptions`, `VOICE_LIST_VERSION = "rc3-v1"`. Unknown speaker (`None` / `?`) → narrator Jason. Clips: the single-line mux fallback now records `lipsyncVoice` (list), and every new clip with dialogue (lipsync, fallback, mux) records `voiceList: "rc3-v1"`. Daily health check: `maybe_check_voices()` at the start of `voiced_lines`, first call per UTC day per worker process, background task, log-only, skipped with no key. Old pool gone from RC3: `NARRATOR_VOICE_ID` removed from `voice_assignment.py`; `audit_rc3_dialogue_baseline.py` uses `rc3_voices`; grep finds no `DEFAULT_VOICE_POOL` / `voice_for_speaker` in `app/` outside `voice_assignment.py` itself (A pipeline). Tests: `test_rc3_lipsync_voice.py` (pick wins + read once, description cue, glossary fallback, narrator, fail-open, daily check), `test_rc3_clip_lipsync.py` (+`voiceList`, fallback `lipsyncVoice`), `test_dialogue_mux_lines.py` (narrator Jason); 1362 passed in the rc3/voice/lipsync/dialogue/mux subset. Open: prop `name` = variant ID is assumed from `build_assets` (`CHAR:` + name); step 10 on sandbox confirms with a real project.

**Step 6 — done 2026-11-18 (backend, not deployed).** `rc3_voices.clip_speakers(clip)` (speaker -> recorded voice from `lipsyncVoice`, object or list, narrator skipped) and `clip_voices_current(clip, voices, picks)`: a clip with `voiceList` compares every speaker with the voice the speaker resolves to now; a clip without it compares only a speaker the PD has picked for; no `lipsyncVoice` = today's state. `rc3_video.clip_is_current(..., voices=None, picks=None)` applies it only when `voices` is passed. `carry_clips` reads `rc3_lipsync.read_voice_context` once and passes each clip's live voices + picks. Shared fixture `rc3_shot_currency_cases.json` gained 8 `clips` cases with `voices` / `picks` (new clip unchanged / one voice changed, old clip no pick / PD pick / pick for another speaker, object record, narrator, none recorded) for the vitest in step 7; file keeps its CRLF + 1-space style (diff is additions only). Tests: `test_rc3_video_core.py` (fixture cases + "no voices passed ignores them"), `test_rc3_video_request_handler.py` (changed-voice clip not carried; old clip carried until a pick). Full backend suite: 4019 passed; the 2 failures are `test_id_converter_s3_895.py` (needs Redis on localhost:6379), unrelated.

**Step 7 — done 2026-11-18 (frontend data, no UI yet).** `propDesigner.ts`: `subscribeRc3Voices` (live map, drops empty / non-string values) and `saveRc3Voice(projectId, variantId, voiceId | null)` (merge write of one `rc3Voices.<variant>` key; `null` = `deleteField()`, other picks untouched). `types.ts`: `PropDesignerDocument.rc3Voices`, `Rc3Clip.voiceList`. `voices.ts`: `rc3ClipSpeakers`, `rc3ClipVoicesCurrent` (mirror of the backend rule). `rc3Runs.ts`: `Rc3ClipLiveInputs.voices` / `.picks`; `isRc3ClipCurrent` applies the voice rule only when `voices` is passed. `useRc3Voices(projectId)` hook: `picks`, `loaded`, `voiceFor(variantId, gender, description)` → `{voiceId, picked}`, `pick(variantId, voiceId | null)`; another project's picks never leak. Tests: the 8 new shared-fixture `clips` cases run in `rc3Runs.test.ts` (voices/picks passed through), `voices.test.ts` (+clip helpers), `useRc3Voices.test.ts` (6), `propDesigner.rc3Voices.test.ts` (3): 249 passed in the four files; `npx tsc --noEmit` exit 0; eslint on the touched files exit 0. Callers (`VideoSection`, `finalCut`) do not pass `voices` yet: that is step 9, so clip currency in the UI is unchanged until then.

**Step 8 — done 2026-11-18 (picker on Sheets, not seen in a browser).** `Rc3VoicePicker` (new): Auto / Picked badge (Auto reuses `charsheet_voice_auto_badge`), the 12 character voices by age group (young / middle / older, gender tag each; narrator never listed), play button per voice, reset-to-auto only after a pick, D11 confirm (counts total / mux / lip-synced and the $0.61–0.97 price; nothing saves until Change voice). Sample = `https://{NEXT_PUBLIC_VIDEOS_CLOUDFRONT}/rc3/voice-samples/{id}.mp3`; if it errors, the voice's ElevenLabs `previewUrl` plays; if neither, an error line. No `fetch` anywhere (R6). `utils/voiceImpact.ts` `rc3VoiceImpact(clips, variantId, newVoiceId)` counts newest-plan clips that spoke the character in another voice (lip-synced = `lipsyncStatus: "applied"`). `rc3GlossaryGenders` added to `voices.ts`. `Rc3SheetsStep`: picker on character rows only, using `useRc3Voices`, `useRc3Glossary` (gender) and the clips it already subscribes to; description passed is the sheet text, or the glossary text for a row with no sheet entry (never a story fact), to match the backend. 9 new i18n keys (ko first) + reused `charsheet_voice_*` keys; `i18n:generate` run. Tests: `Rc3VoicePicker.test.tsx` (8), `voiceImpact.test.ts` (2), `rc3GlossaryGenders` (1), Sheets step (+1; the two hooks mocked in `Rc3Steps.test.tsx`). `npx vitest run src/components/Mithril/Rc3Script src/lib/rc3`: 782 passed; `tsc --noEmit` exit 0; `npm run lint` exit 0 (warnings only, none new); `i18n:check` valid, no rc3_voice dead rows; `i18n:generate -- --check` up to date. Open: a clip that recorded no `lipsyncVoice` is not counted in the confirm (nothing says it would change).

**Step 9 — done 2026-11-18 (frontend, not seen in a browser).** `useRc3SpeakerVoices(projectId, run)` (new): reads props + glossary once per run, builds the character rows with `buildRc3SheetRows`, resolves each speaker through `useRc3Voices.voiceFor` with the same text rule as the Sheets picker; `null` until picks, props and glossary have all loaded, so a clip is never judged on half the inputs; read errors fail open. `Rc3VideoStep` and `Rc3FinalCutStep` call it; `VideoSection` passes `voices` / `picks` to both `isRc3ClipCurrent` calls (kept count, play-in-order) and `rc3TimelineClips` (`finalCut.ts`, new `voices` / `picks` inputs) to the stale note. `DialogueFitPanel`: per listed shot, each speaker's voice name (read only) + "Change voice" button (`shotSpeakers` helper; one-actor beats only, `?` skipped). The button sets new `rc3Selection.focusVoice` and goes to the Sheets stage; `Rc3SheetsStep` scrolls to the row's picker (`data-voice-row`) once rows load, then clears it. 2 new i18n keys (ko first). Tests: `useRc3SpeakerVoices.test.ts` (3), `VideoSection.test.tsx` (+3 voice line), `finalCut.test.ts` (+1). `npx vitest run src/components/Mithril/Rc3Script src/lib/rc3 src/components/Mithril/services/firestore`: 1235 passed; `tsc --noEmit` exit 0; eslint on Rc3Script exit 0; `i18n:check` valid, `i18n:generate -- --check` up to date. Open: per spec D12 the voice line sits only in the DialogueFitPanel rows (shots lengthened or too long); a shot with no fit problem shows no voice line. Not covered by a test: the Sheets scroll-to-row on `focusVoice` (check on sandbox, step 10).

**Prod prep — 2026-11-19.** `rc3_voice_setup.py --check` on `mithril-backend/.env` (prod Firebase `toonyz-mithril`; local copy, server env not compared): 13 of 13 healthy. Samples copied, not re-synthesized (0 credits): 13 mp3s downloaded from `toonyz-mithril-sandbox-media` with sandbox creds, uploaded to `toonyzvideosbucket/rc3/voice-samples/{id}.mp3` (`audio/mpeg`, 0 existed before) with prod creds; prod CloudFront 200 `audio/mpeg`, sizes match, 13 of 13. Still to do: confirm the server's `ELEVENLABS_API_KEY` matches and `RC3_DIALOGUE_LIPSYNC_ENABLED=true` (missing in the local `.env`), then deploy backend, then frontend.

**Step 10 — done 2026-11-19 (Rafi).** Sandbox proof run by Rafi; result accepted as satisfactory (details not itemized here: scroll-to-row on `focusVoice`, description-cue hits on the 10 no-gender variants, sample listening). **Prod rollout done 2026-11-19 (Rafi):** server env + `RC3_DIALOGUE_LIPSYNC_ENABLED`, backend then frontend deployed.

## Out of scope

- A pipeline's `DEFAULT_VOICE_POOL` (needs its own issue before 2026-12-31).
- Series carry-over, automatic age matching, child voices, Voice Design/cloning, Seedance voice, lip-sync tuning, SFX/BGM.
- Re-voicing a lip-synced clip without a new render (task 4).
