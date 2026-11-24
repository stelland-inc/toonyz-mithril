# Spec: RC3 final cut has no music

- **Issue:** #1044 (task 2b of #1031)
- **Intent:** [intent.md](intent.md) (accepted 2026-11-20)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-20

Sandbox first. Backend and frontend. One new LLM prompt (lockfile applies). New gate, default
OFF.

---

## 1. Summary

On the RC3 final cut step (`rc3-final-cut`) the PD can switch music on for a video plan. The
first switch-on makes a track: a new backend job, `rc3_music`, asks Gemini to write a short
English music prompt from the run's script, sends it to ElevenLabs Music for an instrumental
track as long as the timeline, stores the mp3 and books the cost. The PD can ask for another
track; every track stays listed and any one can be picked again for free. Each timeline clip has a
"music" switch (on by default). On export the existing `rc3_cut` job lays the picked track under
the whole cut: lowered under every spoken line, faded around muted clips, faded in and out at the
ends, and the mix brought to a fixed loudness. Re-exporting uses the same track. With music off,
the cut is byte-identical to today's.

## 2. Facts (from code, 2026-11-20)

1. **Cut job.** `process_rc3_cut` (`app/workers/handlers/rc3_cut_generation.py`) downloads each
   clip by key (checked against the clip doc, D14 of #1017), probes it and runs one ffmpeg graph
   from `video_cut.build_cut_plan` (`app/core/video_cut.py`). Free: no ledger booking. Cut doc at
   `.../videoPlans/{planId}/cuts/{jobId}`.
2. **Graph.** Per clip: `-ss/-t` trim, `setpts`/`atempo` rate, fades, volume, a silent
   `anullsrc` input for clips without audio; audio pinned to each clip's length
   (`apad,atrim`); `concat` to `[outv][outa]`; AAC 128k 48 kHz. Limits: 20 clips, 180 s.
3. **Timing.** `CutClip.cues` carry each clip's spoken lines in source seconds (from the clip's
   `dialogueTiming`, #1017 D10); `map_cue_windows` maps them through trim and rate. A clip with
   lines but no timing sends one `caption` instead.
4. **Request.** `Rc3FinalCutStep.tsx` submits `{clips, captionsEnabled, exportOptions}` through
   `useRc3CutOrchestrator`; job fields `rc3_cut_clips`, `rc3_cut_captions_enabled`,
   `rc3_cut_options` (`app/models/job.py:524`). `TimelineClip` (`VideoTimeline/mockClips.ts`)
   has `volume`, `fadeIn`, `fadeOut`, no music field.
5. **LLM calls.** One-off RC3 calls follow `rc3_scene_text_check.py`: a `PromptTemplate`
   (`app/prompts/base.py`, id + bare version + model) registered in `app/prompts/registry.py`,
   called with `google.genai`, logged with `log_ai_call`.
6. **Ledger.** `book_rc3_cost(job, provider_id, cost_usd, estimated=)`
   (`app/workers/handlers/rc3_calls.py:39`) is fail-open and record-only (#1014).
7. **ElevenLabs.** `settings.elevenlabs_api_key` is already set for TTS. Music API (read
   2026-11-20): `POST /v1/music`, `music_length_ms` 3 000–600 000, `force_instrumental`,
   models `music_v1`/`music_v2`/`music_v2_5`, $0.15 per minute on the API.
8. **Measured** (intent, 2026-11-20): `music_v2_5` with `force_instrumental` returned the exact
   asked length (33.6 s) in 4.6–6.0 s, no vocals. Bed at 0.5 gain, ducked under clip audio,
   `loudnorm` −14: STT CER 0 on all four dialogue clips, no clicks at 0.5 s mute fades. Single-pass
   `loudnorm` landed at −12.9 LUFS.
9. **Script.** The run doc's `script.scenes[]` each carry `purpose` (Korean text) and
   `scene_id`. No genre or mood field exists anywhere in the run.

## 3. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | **Gate.** `rc3_music_enabled: bool = False` (`RC3_MUSIC_ENABLED`) on the backend; `NEXT_PUBLIC_RC3_MUSIC_ENABLED` on the frontend shows the controls. Backend off: `rc3_music` submits are refused (`invalid_request`) and a cut request carrying music is cut without it. | New behaviour default OFF. |
| D2 | **New job type `rc3_music`.** `JobType.RC3_MUSIC`; route `/api/v1/rc3-music-jobs/{submit,status,cancel}`; handler `rc3_music_generation.py`; Taskiq task; frontend proxies `/api/rc3-music/orchestrator/{submit,status,cancel}` and `useRc3MusicOrchestrator` with the standard hook pattern (CLAUDE.md). Input: project, run, direction, storyboard, plan ids and `length_sec`. | A track takes an LLM call plus ~5 s of generation; the frontend never calls providers. Same shape as every other job. |
| D3 | **Music prompt (LLM).** New `PromptTemplate` `rc3_music_brief` v1, model `gemini-2.5-flash`, in `app/prompts/rc3_music.py`, registered and locked. Input: the run's `script.scenes[].purpose` in order and `length_sec`. Output (JSON schema): `{"prompt": str ≤ 450 chars, "mood": [str]}`; the prompt is English, instrumental, names a mood arc in story order and asks for an underscore that leaves room for dialogue. The model is told not to name artists, songs or vocals. | Intent OQ2: automatic, follows the story's turns. English keeps the provider text clean (#1010). Flash: a short creative rewrite. |
| D4 | **Track.** ElevenLabs `POST /v1/music`, `model_id: music_v2_5`, `force_instrumental: true`, `music_length_ms = ceil(length_sec) * 1000` (min 10 s, max 180 s), `output_format=mp3_44100_128`. Stored at `projects/{p}/rc3/{run}/music/{trackId}.mp3`. Timeout 120 s; one retry on 5xx or timeout. | Fact 7–8. 180 s is the cut limit (fact 2). |
| D5 | **Cost.** Book the music on the `rc3_music` job: `book_rc3_cost(job, "elevenlabs_music", length_sec / 60 * settings.elevenlabs_music_cost_per_min)`, constant default 0.15. The Gemini call books as other RC3 LLM calls do. A failed generation books nothing. | Intent: every music spend on the ledger. |
| D6 | **Track docs.** `.../videoPlans/{planId}/musicTracks/{trackId}`: `status` (`pending` \| `running` \| `completed` \| `failed`), `jobId`, `prompt`, `mood`, `model`, `lengthSec`, `audioKey`, `audioUrl`, `costUsd`, `createdAt`, `error`. Never deleted. | History like frames and sheets (#1019/#1020): every try stays listed. |
| D7 | **Plan music settings.** On the video plan doc: `music: {enabled: bool, trackId: str \| null, mutedShotIds: str[]}`. Missing = off. Written by the page when the PD changes them (Firestore, no job). | The switch, the picked track and the mutes survive reload and are what export reads. |
| D8 | **PD flow.** On the final cut step (gate on): a "Music" switch, off by default. Switching on with no completed track starts one `rc3_music` job for the timeline's current length and picks it when it lands. A "New track" button starts another; it is picked when it lands. A list shows every track (newest first) with play, length and a "Use" button (free; sets `trackId`). Export waits while a track job runs. The timeline preview plays the picked track under the clips (volume only, no ducking). | Intent outcome; OQ3 (new track with history). |
| D9 | **Per-clip mute.** `TimelineClip.musicMuted?: boolean`; a music switch per clip in the timeline editor, shown only when music is on. Saved to `music.mutedShotIds`. | Intent: PD mutes the bed on any clip. A creative choice, not a level knob. |
| D10 | **Cut request.** `rc3_cut_music: {track_id: str, muted_shot_ids: list[str]} \| None` on the job. The handler accepts a `track_id` only if its doc is under the same plan and `completed` (as D14 of #1017 checks clip keys), downloads `audioKey`, and passes it to the builder. Unknown or not completed → `invalid_request` before any file is read. The cut doc records `music: {trackId, mutedShotIds}`. | Browser sends ids, never URLs. Re-export reuses the picked track (no generation). |
| D11 | **Mix (pure, `video_cut`).** `build_cut_plan(..., music=MusicBed(path, duration, muted: list[bool]))`. The bed input is trimmed to the cut length; gain = `BED_GAIN` 0.5 × envelope. Envelope, all in output seconds: fade in 1.5 s at 0; fade out 2 s ending at the cut's end, or at the track's end if the track is shorter; on a muted clip 0, with 0.5 s ramps just outside the clip; under each spoken line (cue windows from fact 3, mapped to output time; a clip with a single `caption` counts as speech for its whole length) × `DUCK_GAIN` 0.25 with 0.3 s ramps. Built as one `volume='…':eval=frame` expression. Then `amix` (no normalize) with `[outa]` and a two-pass `loudnorm` to I −14, TP −1.5, LRA 11. Constants in code; no PD controls. | Line windows already exist and do not duck on loud effects; sidechain keyed on clip audio would. Two-pass because single-pass missed by 1.1 LU (fact 8). |
| D12 | **Loudnorm passes.** Pass 1 runs `loudnorm` with `print_format=json` on the mixed audio only (`-vn`, null output) and reads the measured values; pass 2 is the normal render with `measured_*` set. Both inside the existing render timeout. | Audio-only measure is seconds for 180 s. |
| D13 | **Track shorter than the cut** (timeline grew after the track was made): music fades out at the track's end and the rest of the cut has none; the page shows a note suggesting a new track. Longer track: trimmed with the end fade. No looping. | Looping a generated piece mid-phrase sounds wrong; a new track is cheap. |
| D14 | **Music off** (or `rc3_cut_music` null): `build_cut_plan` output byte-identical to today. | Intent: off = today's cut. |
| D15 | **Stray clip music.** Not detected (#1041 §8 deferred). The PD fixes it with the per-clip mute (D9) or a redraw. | Intent OQ4. |

## 4. Requirements

- R1 Gate off: no music controls; `rc3_music` refused; cut args byte-identical (golden).
- R2 Music on, no track: one track job starts; when it lands it is picked; export is blocked until then.
- R3 A track is instrumental and within ±0.5 s of the asked length; failure leaves the cut usable without music.
- R4 New track: another job, picked when done; earlier tracks stay listed; "Use" switches with no job and no cost.
- R5 Cut with music: the bed runs from 0 to the cut's end without restarting; fades in 1.5 s, out 2 s.
- R6 Under every cue window the bed is at `DUCK_GAIN` of its level; muted clips have no bed, with 0.5 s ramps outside them.
- R7 Integrated loudness of a music cut within ±1 LU of −14 LUFS, true peak ≤ −1.5 dBTP.
- R8 Re-export of the same plan with the same settings makes no `rc3_music` job.
- R9 Every `rc3_music` job books its Gemini call and its track on the ledger; failures book nothing.
- R10 A `track_id` from another plan, or not completed, fails the cut with `invalid_request`.
- R11 Old plans and cut docs (no `music`) load and cut as today.
- R12 New UI text in `public/translations.csv` (ko + en), no raw Hangul in components.

## 5. Data

- `.../videoPlans/{planId}`: `music: {enabled, trackId, mutedShotIds}` (D7).
- `.../videoPlans/{planId}/musicTracks/{trackId}` (D6).
- `.../videoPlans/{planId}/cuts/{jobId}`: `music: {trackId, mutedShotIds} | null`.
- Job: `rc3_music_length_sec` on `rc3_music`; `rc3_cut_music` on `rc3_cut`.
- S3: `projects/{p}/rc3/{run}/music/{trackId}.mp3`.
- Settings: `rc3_music_enabled`, `elevenlabs_music_cost_per_min`.
- No migration; missing fields read as music off.

## 6. Out of scope

Music inside clips. Per-scene or beat-matched music. Level, ducking or mood controls. A track
library or upload. Detecting stray clip music. Re-cutting old exports. A pipeline and stage 39.
Booking the `rc3_cut` render itself (still free, #1014 note). The ElevenLabs plan upgrade (intent
OQ5, before publishing outside the team).

## 7. Proof

- Unit (backend): `video_cut` envelope expression for fades, mutes, duck windows, short and long
  tracks; D14 golden (music off byte-identical); D10 track check; D4 request body; D3 schema and
  prompt render; D5 booking and fail-open; `rc3_music` handler happy path, provider 5xx retry,
  failure leaves the track doc `failed`.
- Unit (frontend): hook pattern (pending updates, re-track on navigation); switch on starts one job;
  "Use" writes `trackId` without a job; mutes saved; export blocked while a track runs.
- Prompt lockfile and registry tests green.
- Sandbox, gate on (paid, go-ahead): project `WcvhTaxgG2cXu017eqRd` plan `b9f50a4b`. Switch music
  on, one new track, export with SH03 muted. Measured: STT CER on the dialogue clips vs the
  no-music export, integrated loudness and true peak, track length, generation time, ledger rows.
  Rafi listens: no restart, ducking audible, mute clean, prompt fits the story.

## 8. Open questions

None. Decided in the intent (2026-11-20): one bed, opt-in, per-clip mute, ElevenLabs Music, LLM
prompt from the script, new track with history, stray clip music by hand.
