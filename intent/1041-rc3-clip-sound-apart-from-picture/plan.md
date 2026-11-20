# Plan: RC3 clip sound is made apart from the picture

Source: intent/1041-rc3-clip-sound-apart-from-picture/intent.md, spec.md
Issue: #1041
Status: accepted
Date: 2026-11-20


> **Revised 2026-11-20 (Rafi): Seedance owns everything.** The first build kept the #1009 warp,
> the CER-0 transcript gate, the plain mux and a stripped-audio fallback, and only ran with
> `rc3_dialogue_lipsync_enabled` also on; sandbox clips stayed silent. Now, with
> `RC3_NATIVE_AUDIO_ENABLED` alone, every clip is one Seedance render with `generate_audio`,
> shipped as is: no warp, no mux, no strip, no ElevenLabs measuring, no transcript gate. Known
> speakers (at most 3) send the PD-picked voice as `reference_audio`; narrator lines and
> no-dialogue clips are native too. The only fallback: a refusal with references re-renders once
> without them (`nativeReason: "refused"`), still Seedance audio. Speech-to-text runs once for
> caption timing and never blocks. D2-D5, D7, D8 below are superseded by this.

## Context

PD feedback 2026-11-17 (#1031): RC3 clips have no sound effects and loose lip-sync, because
sound is made apart from the picture (ElevenLabs line laid onto a Seedance video). Decided
(intent + spec accepted, 996ca672): Seedance makes dialogue + effects in the render itself, with
each speaker's PD-picked voice as `reference_audio`; an exact-match STT check, else today's warp
/ re-render / mux. Gate `RC3_NATIVE_AUDIO_ENABLED`, default OFF. Old clips untouched. BGM out.

## Files that change

Backend (`mithril-backend/`)

| File | Change | Req |
|------|--------|-----|
| `app/config.py` | `rc3_native_audio_enabled: bool = False` | R1 |
| `app/models/provider.py` | `reference_audio_urls: list[str] = []` beside the single URL | R3 |
| `app/providers/seedance.py` | send one `reference_audio` item per URL in the list (single URL path unchanged) | R3 |
| `app/core/rc3_native_audio.py` (new) | pure: `route(found)` (D2), `exact_check(lines, words)` (D3, CER 0 via `lipsync_warp._norm`), `heard_speech(words)` (D7), `SOUND_SUFFIX` / `SOUND_SUFFIX_NO_LINE` (D6), `speak_lines_prompt(prompt, lines)` + `audio_roster(speakers)` (D5), `speaker_groups(lines)` (D5) | R2–R5 |
| `app/workers/handlers/lipsync_dialogue.py` | `LipsyncParams.native_first: bool = False`; in `_check_attempt`, when set, the D3 check runs on the same transcript first and a pass returns `applied` with the raw render and `native=True` + `dialogue_timing` from Seedance words. Default False = trailer path identical | R2, R8 |
| `app/workers/handlers/rc3_native_audio.py` (new) | orchestration: `prepare_multi` (per-speaker v2 reference, joined 0.3 s, padded, uploaded), `run_native(render_fn, transcribe, …)` loop for multi (D5) and no-dialogue (D7, one re-render), `refusal_fallback` (D8: one silent render + `plain_mux`) | R3, R5, R6, R7 |
| `app/workers/handlers/rc3_lipsync.py` | `params_for(..., native_first)`; reference helpers reused for multi | R2, R3 |
| `app/workers/handlers/rc3_clip_generation.py` | gate read; route per D2; native submit (`generate_audio`, references, suffix); native single via `run_lipsync(native_first=True)`; refusal → `refusal_fallback`; D10 fields | R1–R10 |

Frontend (`src/`)

| File | Change | Req |
|------|--------|-----|
| `components/Mithril/services/firestore/types.ts` | `Rc3Clip.audioSource?`, `nativeReason?`, `referenceAudio?` | R9 |
| `components/Mithril/shared/lipsyncBadge.ts` | `lipsyncBadgeData(..., audioSource)` → `native?: true` / `noEffects?: true` | R10 |
| `components/Mithril/Rc3Script/utils/video.ts` | pass `clip.audioSource` | R10 |
| `components/Mithril/shared/LipsyncControls.tsx` | `LipsyncBadgeView` labels for native / no effects | R10 |
| `public/translations.csv` + generated module | `lipsync_badge_native` (Seedance 음성), `lipsync_badge_no_effects` (효과음 없음) | R10 |

No prompt template, no lockfile, no new job type, no contract change in `job.py`.

## Order of work

0. **Baseline (free, sandbox read).** Count on one sandbox plan: clips by `lipsyncStatus` / mode (single / multi / narrator / none) and `generateAudio`. Done when: numbers in plan.md "Progress".
1. **Core** `app/core/rc3_native_audio.py` + `tests/test_rc3_native_audio.py` (R2–R5). Done when: pytest green for routing table (incl. narrator, 4 speakers), exact check (STT mishearing fails at 0, passes `word_check` 0.15), heard-speech, suffix/prompt strings, speaker grouping.
2. **Provider list** (R3): `reference_audio_urls` in model + Seedance payload. Done when: `tests/providers/test_seedance_ref_to_video.py` covers two URLs (two items, order kept), single URL and restyle unchanged.
3. **Native-first in the lip-sync loop** (R2, R8): `native_first` in `lipsync_dialogue.py`. Done when: `tests/test_lipsync_dialogue.py`: CER-0 pass ships raw + timing from Seedance words; CER 0.1 falls to warp on same render, no extra `render_fn` call; default False byte-identical (existing tests untouched).
4. **Native orchestration** `handlers/rc3_native_audio.py` (R3, R5, R6, R7). Done when: `tests/test_rc3_native_audio_handler.py` with fakes: multi pass / fail→regen→mux; no-dialogue pass / one re-render / strip; refusal → one silent render + mux; `before_regen` veto respected; every render calls `book_render`.
5. **Clip handler wiring** (R1, R4, R9, D10). Done when: `tests/test_rc3_clip_lipsync.py` + `test_rc3_clip_handler.py`: gate off = submit JSON golden identical; gate on routes each mode; narrator stays mux; clip doc gets `audioSource` / `nativeReason` / `referenceAudio`, `lipsyncStatus: applied` + `lipsyncVoice` list for native.
6. **Backend checks + commit.** Done when: `pytest` (targeted + full RC3 set) green; ruff clean.
7. **Frontend** types → badge util → view → i18n (R9, R10). Done when: `npx tsc --noEmit`, `vitest` (`lipsyncBadge` + `video.test.ts` + `VideoSection.test.tsx`), `npm run i18n:check`, `npm run i18n:generate -- --check`, `npm run lint` exit 0.
8. **Sandbox run (paid, go-ahead needed).** Deploy backend then frontend, gate on in sandbox `.env`. One run ≥ 8 shots: single, multi (2–3), no-dialogue, one narrator shot. Record per clip `audioSource`, D3 pass rate, refusals, renders, cost. Rafi listens: effects on the motion, no music, voices match picks; final cut captions. Done when: results in plan.md, Rafi accepts.
9. **Prod** (after go): gate on in prod `.env`, deploy backend then frontend; close #1041, tick 2a and 4 in #1031.

## Risks

| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 5 clip handler** | 712-line hot path; dialogue, scene text, budget, history all pass through it | Orchestration moved to the new module (step 4); gate-off golden test on submit JSON; one mode per test |
| CER 0 rejects good clips (STT mishears) | Multi-speaker regenerations cost money | Single falls to warp on the same render (free); pass rate logged and read in step 8 |
| Seedance invents words or music | Wrong dialogue ships | D3 exact check blocks dialogue; music judged by ear in step 8 (no auto check) |
| 3-audio / 15 s limit is a third-party claim | Multi request could 400 | 400 = provider error → refusal-style fallback (silent + mux); step 8 includes a 3-speaker shot if one exists |
| Copyright filter refusals (2/5 in probe) | Extra silent render per refusal | D8 bounded to one; refusal rate recorded in step 8 |
| `native_first` in shared `lipsync_dialogue.py` | Trailer path also uses it | Default False; existing trailer tests unchanged |
| Per-speaker reference joining lines | Seedance may reorder lines across speakers | Prompt names lines in order; D3 compares order (joined text) |

## Rejected alternatives

- **Replace `reference_audio_url` with a list** (spec D5 wording): trailer/restyle carry the single field with different semantics; additive list is safer. Deviation recorded here.
- **New lip-sync status `native`**: breaks `voiceImpact` / badge code; `applied` + `audioSource` keeps them working (spec D10).
- **Native logic inside the clip handler**: handler is already fat; split per backend refactor rule.
- **Auto music detection**: no reliable cheap check; ear judgment in step 8.

## Proof

- R1: `test_rc3_clip_handler.py` gate-off golden submit + clip doc.
- R2: `test_lipsync_dialogue.py` native-first pass / warp-on-same-render.
- R3: `test_seedance_ref_to_video.py` two items; `test_rc3_native_audio_handler.py` roster + prompt.
- R4: `test_rc3_native_audio.py` routing (narrator, 4 speakers).
- R5: handler test: no words → keep; words → one re-render → strip.
- R6: handler test: moderation → one silent render + mux, clip `done`.
- R7: handler test: ledger booked per render, `before_regen` checked before each extra render.
- R8: native-first test asserts `dialogue_timing`; step 8 final cut captions on words.
- R9: `rc3Runs.test.ts` / `video.test.ts` old clip without `audioSource` loads, current.
- R10: `lipsyncBadge` vitest + `VideoSection.test.tsx`.
- Step 8 measured: D3 pass rate, refusals, renders per clip, cost per clip vs today. No threshold; Rafi's go/no-go.
- Lint: `npm run lint` exit code; backend ruff.

## Out of scope

BGM (task 2b). Re-rendering old clips. Warp tuning (task 4 closes). Sending `audio_intent`.
Music auto-detection. Narrator lines in native audio. Plan length changes.

## Progress

2026-11-20, steps 1–7 built, uncommitted. Step 0 (sandbox baseline) not run. Steps 8 (paid sandbox run) and 9 (prod) wait for Rafi.

- Backend: `pytest -k "rc3 or lipsync or seedance or native or video"` 1593 passed. New: `test_rc3_native_audio.py`, `test_rc3_native_audio_handler.py`, `test_rc3_clip_native.py`; added cases in `test_lipsync_dialogue.py`, `test_seedance_ref_to_video.py`. Ruff clean on new files (older files keep their existing findings).
- Frontend: `tsc --noEmit`, vitest (`lipsyncBadge`, `video`, `rc3Runs`, `VideoSection`), `i18n:check`, `i18n:generate --check`, `npm run lint` exit 0.
- Deviations: the badge shows `Seedance 음성` only on a native clip that has dialogue (a native effects-only clip has no voice to name). The stored submit JSON drops `reference_audio_urls` when empty, so gate-off stays byte-identical. A redo without native audio resets `audioSource` / `nativeReason` / `referenceAudio` to null.

### Step 8 result (sandbox, 2026-11-20) — Rafi accepted

Design as shipped in `211b93e8`: every clip is one Seedance render with native audio; no warp, no CER-0 gate, no plain mux. Narrator lines are native too.

| Clip | Route | Speakers / voices | Renders | Cost |
|---|---|---|---|---|
| SH01 | effects | none | 1 | $0.61 |
| SH02 | single | Sua (1 reference) | 1 | $0.97 |
| SH03 | effects | none | 1 | $0.61 |
| SH04 | narrator | none (no reference; Seedance picks the voice) | 1 | $0.61 |
| SH05 | single | Yoonjae (1 reference) | 1 | $0.61 |
| SH07 | multi | Sua + Yoonjae (2 references) | 1 | $0.61 |

- 6 of 6 current clips: `audioSource: native`, one render each, no refusal, no fallback, `dialogueTiming` present from the Seedance transcript. Rafi listened to all six: good (effects, no music, voices match picks, narrator read).
- Test data: beats S02_B01 (narrator), S02_B02 (Yoonjae), S02_B04 + S02_B05 (Sua, Yoonjae; SH07 direction edited to carry both) were rewritten in place on the sandbox project; originals backed up outside the repo.
- Extra spend before the worker was recreated: 4 earlier renders ($3.17), gate off, not part of the measure.
- Not exercised: refusal re-render, 3-speaker shot, SH06/SH08/SH09. SH07 had 5 s for two lines (last word at 4.84 s): a longer second line would be cut off by plan length (plan lengths unchanged, out of scope).
- Open: SH02 doc carries `lipsyncReason: stretch_out_of_range` next to `applied` + native (stale from the earlier attempt); harmless to the badge.
