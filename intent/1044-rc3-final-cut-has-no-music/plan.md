# Plan: RC3 final cut has no music

Source: intent/1044-rc3-final-cut-has-no-music/intent.md, spec.md (accepted 2026-11-20)
Issue: #1044
Status: accepted
Date: 2026-11-20

## Context

PD feedback (#1031 task 2b): RC3 videos have no BGM. Spec: PD opts in on the final cut step;
a new `rc3_music` job writes an English music prompt from the script (Gemini flash) and gets an
instrumental track from ElevenLabs Music; tracks are kept as history; the existing `rc3_cut` job
lays the picked track under the whole cut, ducked under spoken lines, faded around muted clips,
two-pass loudnorm to −14 LUFS. Gate `RC3_MUSIC_ENABLED` / `NEXT_PUBLIC_RC3_MUSIC_ENABLED`,
default OFF. RC3 types only (`webnovel-trailer-rc3` and its NSFW variant if present; stage key
`rc3-final-cut`).

## Files that change

Backend (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/core/video_cut.py` | `MusicBed`, `music_envelope()` (pure), `build_cut_plan(music=…)`; loudnorm measure args + parse | R1 R5 R6 R7 (D14) |
| `app/core/rc3_music.py` (new) | pure: scene purposes → prompt payload, length rounding/clamp, cost calc, ElevenLabs request body | R3 R9 |
| `app/prompts/rc3_music.py` (new) | `ACTIVE_RC3_MUSIC_BRIEF_PROMPT` v1, flash; response schema | R3 |
| `app/prompts/registry.py`, `prompts.lock.json` | register + lock | R3 |
| `app/config.py` | `rc3_music_enabled=False`, `elevenlabs_music_cost_per_min=0.15` | R1 R9 |
| `app/models/job.py` | `JobType.RC3_MUSIC`; `Rc3MusicJobSubmitRequest` / status response; `rc3_music_length_sec`; `Rc3CutMusic` + `Rc3CutJobSubmitRequest.music`; job field `rc3_cut_music` | R2 R10 |
| `app/services/firestore.py` | `create_rc3_music_job`; `Rc3RunService`: `create/update/get_music_track`, `list_music_tracks`; `create_rc3_cut_job` stores `rc3_cut_music` | R2 R4 R10 |
| `app/services/elevenlabs_music.py` (new) | `compose(prompt, length_ms, api_key)` → bytes; timeout 120 s, one retry on 5xx/timeout | R3 |
| `app/workers/handlers/rc3_music_generation.py` (new) | orchestration: load script, LLM brief, compose, upload, track doc, booking, cancel | R2 R3 R9 |
| `app/workers/handlers/rc3_cut_generation.py` | gate check, track validation (D10), download bed, pass to builder, run measure pass, record `music` on cut doc | R5–R7 R10 R11 |
| `app/workers/tasks.py` | `process_rc3_music_job` task | R2 |
| `app/api/routes/rc3_music_jobs.py` (new) | submit/status/cancel; refuse when gate off | R1 R2 |
| `app/api/rc3_gate.py`, `app/api/routes/__init__.py` | register router (same as `rc3_cut_jobs`) | R2 |
| `tests/test_rc3_cut_core.py` | envelope, music args, golden off | R1 R5 R6 |
| `tests/test_rc3_cut_handler.py`, `test_rc3_cut_route.py` | track check, music passed, gate off ignores music | R1 R10 R11 |
| `tests/test_rc3_music_core.py`, `test_rc3_music_handler.py`, `test_rc3_music_route.py` (new) | prompt payload, request body, booking, retry, failure | R2–R4 R9 |
| `tests/test_prompt_lockfile.py` | passes with the new template | R3 |

Frontend (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3MusicTrack`, `Rc3PlanMusic`, `Rc3Cut.music`, `Rc3VideoPlan.music` | R11 |
| `components/Mithril/services/firestore/rc3Runs.ts` | `subscribeToRc3MusicTracks`, `setRc3PlanMusic` (merge, one key) | R4 R7 |
| `components/Mithril/VideoTimeline/mockClips.ts`, `ClipItem.tsx`, `TimelineTrack.tsx`, `VideoTimelineEditor.tsx` | `musicMuted?` + per-clip switch, shown only when a `musicEnabled` prop is true | R6 |
| `components/Mithril/VideoTimeline/PreviewPlayer.tsx` | optional bed `<audio>` synced to playhead, volume only | spec D8 |
| `app/api/rc3-music/orchestrator/{submit,status,cancel}/route.ts` (new) | proxies, copy of `rc3-cut` | R2 |
| `components/Mithril/Rc3Script/hooks/useRc3MusicOrchestrator.ts` (new) | standard hook (initialSnapshotRef, processedJobIdsRef, pendingUpdates, clearPendingUpdates, reset on ids) | R2 |
| `components/Mithril/Rc3Script/components/Rc3MusicPanel.tsx` (new) | switch, new track, track list (play/length/Use), short-track note | R2 R4 D13 |
| `components/Mithril/Rc3Script/steps/Rc3FinalCutStep.tsx` | mount panel, pass mutes, block export while a track runs, send `music` | R2 R8 |
| `components/Mithril/Rc3Script/utils/finalCut.ts` | seed `musicMuted` from `mutedShotIds`; build cut `music` payload | R6 R8 |
| `public/translations.csv`, `src/lib/i18n/translations.generated.ts` | new keys | R12 |
| tests: `useRc3MusicOrchestrator.test.ts`, `Rc3MusicPanel.test.tsx`, `Rc3FinalCutStep.test.tsx`, `rc3-music/orchestrator/routes.test.ts`, `finalCut` tests | | R1 R2 R4 R8 |

## Order of work

Bottom-up; each step committable and green.

1. **Pure mix core** (R5 R6 R7, D14). `video_cut.MusicBed`, `music_envelope(durations, cue_windows, muted, track_sec)` → ffmpeg `volume` expression; `build_cut_plan(music=None)` unchanged; with music: bed input trimmed to cut length, `BED_GAIN` 0.5, `DUCK_GAIN` 0.25, ramps 0.3/0.5 s, fades 1.5/2 s, `amix=normalize=0`, `loudnorm` with optional `measured_*`; `loudnorm_measure_args()` + `parse_loudnorm_json()`. Done when: `pytest tests/test_rc3_cut_core.py` green incl. golden "music off = today's args".
2. **Measure the mix offline** (R6 R7). Script in scratchpad runs step 1's args on the sandbox clips + track B (already downloaded). Done when: integrated −14 ±1 LU, TP ≤ −1.5, STT CER 0 on the 4 dialogue clips (free except a few cents of STT). Lock constants if numbers need a tweak.
3. **Contract** (R2 R10). `job.py` enum/models/fields; settings; firestore service methods (music tracks, job create, cut job stores `rc3_cut_music`). Done when: model + service unit tests green; `create_rc3_cut_job` without music writes the same doc as today.
4. **Prompt** (R3). `app/prompts/rc3_music.py`, registry, `python -m scripts.prompts lock`. Done when: `pytest tests/test_prompt_lockfile.py` green; render snapshot test.
5. **Music core + provider** (R3 R9). `app/core/rc3_music.py`, `services/elevenlabs_music.py`. Done when: `test_rc3_music_core.py` (payload, length clamp 10–180, body has `force_instrumental`, `music_v2_5`, cost) green; provider retry tested with a fake transport.
6. **Music handler, task, route** (R1 R2 R3 R4 R9). Done when: `test_rc3_music_handler.py` (happy path writes track doc + 2 bookings; 5xx retry; failure → `failed`, no booking; cancel) and `test_rc3_music_route.py` (gate off → refused; ownership) green.
7. **Cut handler** (R1 R5 R10 R11). Gate check; D10 validation; download bed; measure pass then render; `music` on cut doc. Done when: `test_rc3_cut_handler.py` (foreign/incomplete track → `invalid_request`; gate off ignores music; two ffmpeg runs with music, one without) and `test_rc3_cut_route.py` green. Full backend `pytest -k "rc3 or cut or music or prompt"` green.
8. **Frontend data** (R4 R11). Types, `subscribeToRc3MusicTracks`, `setRc3PlanMusic`. Done when: `tsc --noEmit`; firestore unit tests.
9. **Proxies + hook** (R2). Done when: routes test (gate env) and hook test (snapshot race, re-track on navigation, reset on ids) green.
10. **Timeline mute** (R6). `musicMuted` switch behind `musicEnabled`; preview bed audio. Done when: editor tests green; switch hidden when music off.
11. **Panel + step wiring** (R2 R4 R8, D13). Switch on → one job if no completed track; New track; Use (no job); export blocked while running; cut payload `music`. Done when: `Rc3MusicPanel.test.tsx`, `Rc3FinalCutStep.test.tsx` green.
12. **i18n** (R12). Keys in CSV, `npm run i18n:generate`. Done when: `npm run i18n:check`, `i18n:generate -- --check`, `npm run lint` exit 0.
13. **Sandbox verify** (all; paid, go-ahead). Deploy backend first, gate on in sandbox. Project `WcvhTaxgG2cXu017eqRd` plan `b9f50a4b`: music on, one new track, Use the first again, export with SH03 muted, re-export. Done when: Proof sandbox lines all hold; Rafi listens.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: step 7, cut handler** | Shared export path; a wrong graph breaks every cut | Music off = byte-identical golden test (D14); music only through a new kwarg; step 2 runs the real args before wiring |
| Long `volume` expression (many cues × clips) | ffmpeg parse limits or slow eval | Max 20 clips × 50 cues; test the longest case in step 1; fall back to `sendcmd`-free piecewise sum (still one expression) |
| Cue windows missing (no `dialogueTiming`) | Line not ducked | Clip with a single `caption` ducks for its whole length (D11); clip with neither is no-speech |
| Two-pass loudnorm doubles audio work | Render time | Measure pass is audio-only; step 2 records the time |
| ElevenLabs licence (individual plan) | Account suspension risk | Gate off in prod until intent OQ5 is settled |
| Plan doc `music` write races a cut submit | Export uses stale mutes | Cut payload carries `music` from page state, not read back from the plan doc |
| Track shorter than a grown timeline | Silent tail | D13 note + new track |

## Rejected alternatives

- Sidechain ducking keyed on clip audio (step 3 measurement): ducks on loud effects too; cue windows are exact and testable.
- Music generated inside `rc3_cut`: every export would pay and change the music (breaks R8).
- Looping a short track: mid-phrase loop; a new track costs ~$0.08.
- Frontend calling ElevenLabs: providers stay in the backend (CLAUDE.md request flow).

## Proof

- R1: `test_rc3_music_route.py` gate off; `test_rc3_cut_handler.py` gate off ignores music; frontend panel hidden without env.
- R2: `test_rc3_music_handler.py`; `Rc3MusicPanel.test.tsx` (switch on starts one job, export blocked).
- R3: `test_rc3_music_core.py` request body; sandbox: track length ±0.5 s, AST no Singing/Speech.
- R4: `Rc3MusicPanel.test.tsx` Use writes `trackId`, no submit.
- R5 R6: `test_rc3_cut_core.py` envelope; step 2 + sandbox listening.
- R7: step 2 + sandbox `ebur128` on the export: −14 ±1 LUFS, TP ≤ −1.5.
- R8: `Rc3FinalCutStep.test.tsx` re-export sends same `trackId`, no music submit.
- R9: handler test bookings; sandbox: two ledger rows per track, none on failure.
- R10: `test_rc3_cut_handler.py`.
- R11: golden test; frontend load of a plan/cut without `music`.
- R12: `npm run i18n:check`, `npm run lint` exit 0.
- Baselines: dialogue CER 0 without music (step 3, intent); loudness −12.9 single-pass.

## Out of scope

As spec §6. Plus: booking the `rc3_cut` render; prod rollout (separate go-ahead after OQ5).
