# Spec: RC3 voices sound too young, and the PD cannot choose them

- **Issue:** #1033 (task 3 of #1031; child of #979; builds on #1009, #1030)
- **Intent:** [intent.md](intent.md) (accepted 2026-11-18)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-18

RC3 only. No new job type, no new gate, no prompt change; the `app/prompts/rc3/` package is not
edited. The legacy pool (`DEFAULT_VOICE_POOL`, frontend and backend) is left as it is for the
A pipeline (see 8. Out of scope; it needs its own issue before 2026-12-31).

---

## 1. Summary

- A fixed, vetted list of 13 Korean Voice Library voices replaces the old pool for RC3: 12
  character voices in six groups, plus one narrator voice no character can get.
- On the Sheets step each character row shows its voice ("Auto" or "Picked"), plays a sample,
  and lets the PD pick another voice from the list.
- With no pick, the voice is automatic: a hash of the variant ID over the list's voices of the
  character's gender. Gender comes from the glossary, then from the sheet description, else the
  hash uses all 12.
- Samples are our own: one fixed Korean line per voice, made once and stored in S3. Playing one
  costs nothing.
- Changing a voice makes only that character's clips stale. The PD sees which clips and what a
  redo costs before confirming.
- A health check flags any listed voice that ElevenLabs will remove or that no longer resolves to
  itself.

What the code showed:

1. **One place picks RC3 voices.** `rc3_lipsync.voiced_lines` (`rc3_lipsync.py:135`) calls
   `voice_for_speaker(speaker, gender=...)` with the glossary gender from `speaker_gender`; unknown
   speakers get `NARRATOR_VOICE_ID`. `measure` (plan time) and the clip render both go through it,
   so changing it changes both.
2. **TTS caches are keyed by voice.** `lipsync_cache_hash(text, voice_id, model, tag)`
   (`dialogue_mux.py`), so a new voice is a cache miss and is synthesized once; an unchanged voice
   costs nothing.
3. **A character row is a variant ID.** `buildRc3SheetRows` (`Rc3Script/utils/sheets.ts:247`) makes
   one row per script actor ID (= the speaker ID in `actor_refs`), backed by a character
   `PropDocument` whose `name` is that ID, with `description` = the prop's own text, else the
   glossary variant description, else story-pack `facts`. A row may have no prop doc yet.
4. **Per-project RC3 settings already live on `projects/{p}/propDesigner/settings`** (the style
   profile, `propDesigner.ts`).
5. **A voice picker already exists for the A pipeline.** `VoiceSection` in
   `CharacterSheetGenerator/CharacterCardList.tsx` (Auto badge, list, preview), stored as
   `CharacterDocument.voiceId`, with a series-level `MasterCharacterDocument.voiceId`. Its preview
   calls `/api/audio/tts/synthesize` on the first play of each voice, so each first play costs
   credits.
6. **Clip currency (#1027).** `clip_is_current` (`rc3_video.py:505`) compares `spokenLine`
   (speaker + text), not the voice. A clip records its voices in `lipsyncVoice` (#1030).
7. **Hash parity.** `voiceAssignment.ts` and `voice_assignment.py` share the 31-multiplier hash,
   held by `mithril-backend/tests/fixtures/voice_assignment_parity.json`.

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | The RC3 list is one JSON file, `mithril-backend/app/core/rc3_voices.json`: per voice `id`, `name`, `gender`, `group` (`young` / `middle` / `older`), `narrator` (bool), `previewUrl` (ElevenLabs' sample, fallback). Backend loads it in a new `app/core/rc3_voices.py`; frontend mirrors it in `src/lib/rc3/voices.ts`, held by a vitest that reads the JSON (same pattern as the parity fixture). | One list, two runtimes, a test that goes red when they drift. The backend image cannot read `src/`. |
| D2 | Voice order is: the PD's pick → the automatic voice. The pick is stored per project as `rc3Voices: { [variantId]: voiceId }` on `projects/{p}/propDesigner/settings`. | A map on an existing doc works for rows with no prop doc yet (fact 3) and is one read for the backend. Per variant, so `C_X_PRESENT` and `C_X_YOUNG` stay separate (intent Q2). |
| D3 | Per project only. No series carry-over in this issue. | Rafi 2026-11-18: ship per project first. Carry-over needs the same variant ID across episodes, and #984 is gated off in prod. |
| D4 | Automatic voice: `_hash(variantId) % n` over the list's non-narrator voices of the character's gender (6 each), or all 12 when the gender is unknown. Same hash as today, new list, new parity fixture `rc3_voice_parity.json`. | Deterministic, mirrored in TS so the row shows the same "Auto" voice the backend will use. |
| D5 | Gender: glossary gender (#968) first. When it is `unknown`, a deterministic cue match on the row's description (fact 3): female cues 여성, 여자, 소녀, 아가씨, 영애, 공주, 황후, 여왕, 할머니; male cues 남성, 남자, 소년, 왕자, 공자, 도련님, 할아버지. Exactly one side matching gives that gender; both or neither stays unknown. No LLM call. Shared fixture covers the rule. | Intent Q1: read the description before guessing. Self-descriptive nouns only (not 누나, 형, 그녀), because a description often names other people. |
| D6 | The narrator (Jason, a middle-aged male voice; Rosa Oh was dropped as too young, Rafi 2026-11-18) is the only `narrator: true` voice. It is never in the automatic set and never offered in the picker. `NARRATOR_VOICE_ID` points to it. | Intent: no character shares the narrator. |
| D7 | Samples: a one-off script `scripts/rc3_voice_samples.py` speaks one short fixed line (「안녕, 반가워.」) in each of the 13 voices with `eleven_multilingual_v2` and uploads `rc3/voice-samples/{voiceId}.mp3` to S3 (CloudFront). The picker plays that file; if it fails to load, it plays `previewUrl`. | One-time cost about 13 × 8 characters (~100 credits); every play after is a static file. Same line for every voice, so they compare fairly. Not booked on a project ledger (no project). |
| D8 | The 13 voices are added to the ElevenLabs account once by a script (`scripts/rc3_voice_setup.py`, free), which first reports the account's voice count. | Library voices are used by their own ID, never through a redirect. The account holds 95 voices; whether that is a cap is checked before adding (Risks). |
| D9 | Health check `check_rc3_voices()` in `rc3_voices.py`: `GET /v1/voices/{id}` per listed voice; warns when a voice is missing, resolves to another `voice_id`, or has `disable_at_unix` set. Runs from `scripts/rc3_voice_setup.py --check` and once a day in the worker (first RC3 dialogue job after midnight UTC; result cached in memory). | The next retirement shows in a log before a PD hears it. No new cron service. |
| D10 | A clip records `voices: { [speaker]: voiceId }` (the voices it shipped). `clip_is_current` adds: when the clip recorded `voices`, each must equal the voice the speaker resolves to now. A clip without the field keeps today's state. Frontend mirrors the rule. | Voice change stales only that character's clips (#1027 style). Same "older clip keeps its state" rule as `spokenLine`. |
| D11 | Before a pick is saved on a row whose character already has clips, the picker states: N clips need a new voice; mux clips re-voice for cents, lip-synced clips need a new render ($0.61–0.97 each). Confirm saves; nothing is redone automatically. | Intent constraint; the PD redoes clips from the Video step as today. |
| D12 | The Video step's `DialogueFitPanel` shows each line's voice name (read only) with a link to that character's row on Sheets, using the existing `rc3Selection` + `goToStage` link pattern from #1030. | The PD notices a wrong voice where they hear it. |

## 3. Requirements

| # | Requirement |
|---|---|
| R1 | Every RC3 dialogue line is spoken by a voice from the list; none by an old pool ID. |
| R2 | A PD pick is used for every later plan measure and clip render of that variant in that project. |
| R3 | With no pick, the same variant in the same project always gets the same voice, frontend and backend agreeing. |
| R4 | A character whose glossary gender is unknown but whose description has exactly one gender's cue gets a voice of that gender. |
| R5 | The narrator voice is never assigned to, or offered for, a character. |
| R6 | Playing a sample makes no ElevenLabs call. |
| R7 | After a voice change, only clips that speak that character stop counting as current. |
| R8 | The health check warns on a missing, redirected or soon-removed listed voice. |

## 4. Data

- **New:** `projects/{p}/propDesigner/settings.rc3Voices` map, variant ID → voice ID. Absent = all
  automatic.
- **New on clip docs:** `voices` map (D10). Old clips have none.
- **New in S3:** `rc3/voice-samples/{voiceId}.mp3`.
- Old projects load unchanged: no map means automatic voices from the new list. Their already
  rendered clips keep their old voices until redone (intent: no automatic re-voice).

## 5. Design

### 5.1 Backend

- `app/core/rc3_voices.py` + `rc3_voices.json`: load the list, `automatic_voice(variant_id, gender)`,
  `description_gender(text)`, `resolve_voice(variant_id, picks, gender)`, `check_rc3_voices()`.
- `rc3_lipsync.voiced_lines`: read `rc3Voices` once per job, resolve gender (glossary, then the sheet description through the same
  source `build_assets` uses), call `resolve_voice`. Narrator fallback stays for unknown speakers.
- `voice_assignment.py`: unchanged for the A pipeline; its `NARRATOR_VOICE_ID` moves to
  `rc3_voices.py` (RC3 is its only user).
- Clip handler: record `voices` on the clip doc. `rc3_video.clip_is_current`: the D10 rule.
- Scripts: `rc3_voice_setup.py` (add + `--check`), `rc3_voice_samples.py`.

### 5.2 Frontend

- `src/lib/rc3/voices.ts`: list mirror, `automaticVoice`, `descriptionGender`, `resolveVoice`.
- `Rc3SheetsStep` character rows: a voice control modeled on `VoiceSection` (Auto/Picked badge,
  grouped list, ▶ sample from S3), writing `rc3Voices` through a new function
  in `propDesigner.ts`. D11 confirm when the character has clips (the step already subscribes to
  the newest plan's clips).
- `DialogueFitPanel`: voice name + link (D12). Frontend currency mirror: the D10 rule.
- i18n: new keys in `public/translations.csv` (ko first), `npm run i18n:generate`.

## 6. Tests

- Python: list loads and has 6 + 6 + 1 voices; `automatic_voice` never returns the narrator;
  `description_gender` cue cases (one side, both, neither, other-person nouns ignored);
  `resolve_voice` order (pick → automatic); `clip_is_current` with and without `voices`.
- Shared fixtures `rc3_voice_parity.json` (hash + gender rule) asserted by pytest and vitest; the
  vitest also asserts `voices.ts` equals `rc3_voices.json`.
- Vitest: Sheets row shows Auto voice, pick writes the map, D11 confirm appears only with clips;
  `DialogueFitPanel` shows the voice and link.

## 7. Risks and proof

| Risk | Proof / mitigation |
|---|---|
| The account's 95 voices may be a cap, blocking D8. | `rc3_voice_setup.py` reports the count and the API's answer before adding; remove unused library voices only with the owner's OK. |
| A description cue misreads gender. | PD fixes it in the picker. Count on sandbox how many `unknown` characters the cue resolves, and how many wrongly. |
| Owner removes a voice (notice period 730 days today). | D9 warns; replace the voice in the list and in `voices.ts` in one change. |
| Re-voice of a lip-synced clip without a new render (re-warp onto the archived Seedance audio) may be possible and much cheaper. | Not in this issue; D11 quotes the render price. Noted for task 4. |

Sandbox proof (intent Q3: sandbox is enough), on `OFfO2U7z`:
1. Before: list each character's current voice and glossary gender.
2. After deploy: every row shows a voice from the list; 한여름 (glossary `unknown`) gets a female
   voice if her description has a cue, else the PD picks one.
3. Pick a new voice for one character; its clips show stale, others stay current; redo one mux
   clip and hear the new voice.
4. Health check run reports all 13 voices healthy.

## 8. Out of scope

- The A pipeline's `DEFAULT_VOICE_POOL` (CharacterSheetGenerator, WebnovelTrailer, audio export):
  it has the same Elli → Peter problem and loses Sarah and Adam on 2026-12-31. **Needs its own
  issue before then.**
- Series carry-over of a pick (next issue; needs stable variant IDs across episodes, #984).
- Automatic age matching; child voices; Voice Design or cloning.
- A Seedance-made voice (`probe.md`, dropped).
- Lip-sync timing (task 4), SFX/BGM (tasks 2a, 2b).

## 9. Open questions

None. Answered by Rafi 2026-11-18: per project first (D3); any short sample line (D7).
