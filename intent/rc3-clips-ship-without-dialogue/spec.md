# Spec: RC3 clips ship without their dialogue

- **Issue:** #1030 (PD feedback 2026-11-17, task 1 of 6; child of #979; builds on #1009)
- **Intent:** [intent.md](intent.md) (accepted e3dd04c4, amended 4efbf9a7)
- **Author:** Rafi Ramadhan
- **Status:** accepted
- **Date:** 2026-11-17

RC3 only. Production runs with `RC3_DIALOGUE_LIPSYNC_ENABLED` on and an ElevenLabs key (intent,
Constraints). No new gate, no new job type, no new PD setting, no prompt change. The
`app/prompts/rc3/` package is not edited.

---

## 1. Summary

Every spoken dialogue beat is heard in its clip, never silent and never cut off.

- One known speaker: #1009 lip-sync as today; on a failed check, the plain mux.
- Several speakers, or an unknown speaker: every line muxed in its own voice, in script order,
  0.3 s apart, with the narrator voice (Rachel) for unknown speakers. Not lip-synced.
- Each shot's length is fitted to its dialogue when the video plan is built, before 06 and before
  any Seedance spend. A line that cannot fit 10 s stops the plan on that shot.
- A missing ElevenLabs key fails the clip loudly.
- A one-off script voices clips that were already rendered silent.

What the code showed:

1. **One plan job per shot.** `build_plan` (`rc3_video.py:100`) makes `VJ-{shot_id}` with
   `shot_ids=[shot_id]`, so a job's dialogue is one shot's `primary_beat_ids`.
2. **Lengths are set before 06.** The plan handler computes `shot_lengths` →
   `fill_to_target` → `build_plan` → `plan_errors`, then calls 06 with the plan
   (`rc3_video_request_generation.py:112-160`). 06 reads `request_duration_sec`, so the fit must
   land before the 06 call.
3. **The line already has two cached syntheses.** `rc3_lipsync.prepare` makes the eleven_v3 line
   plus its STT transcript (`v3_line`, cache keyed by text, voice, model, tag) and the v2 line for
   the Seedance reference (`reference_url` → `v2_line`). The plain mux reuses the cached v2 line.
   Both caches are per project in S3, so synthesizing at plan time costs nothing extra at render.
4. **Fit rule today.** `max_line_sec`: 4.0 s on a 5 s clip (measured), else
   `(duration − 0.5) / 1.35`: 5.56 s on 8 s, 7.04 s on 10 s. Applied to the v3 line only.
5. **Skips with no text ship silent.** `job_line` returns only `{"skip": ...}` for
   `multi_speaker` and `unknown_speaker`, so `Skipped` carries no text and the handler cannot mux.
6. **The mux cuts long lines.** `build_mux_args` uses `apad` + `-shortest` (`dialogue_mux.py:289`).
7. **The plan already shows total and target** (`VideoSection.tsx:670`, `totalSec` / `targetSec`).
8. **Shots cannot be split in-page.** #996 edits shot fields only; no shot add or remove.

## 2. Decisions

| # | Decision | Why |
|---|---|---|
| D1 | One new pure function `shot_lines(plan_job, direction, script)` in `rc3_dialogue.py` returns every spoken line of the job with its speaker and a mode: `lipsync` (exactly one known speaker), `mux` (several speakers, or any unknown), or nothing. `job_line` stays for the lip-sync path and is built on it. | One source for "what this shot says". #1027 records `spokenLine` from it (note on #1027 plan step 6). |
| D2 | Order in the plan job: snapped lengths → **dialogue minimums** → `fill_to_target` → `build_plan`. | Dialogue lengthening first means `fill_to_target` pads fewer seconds, which wins the time back with no extra trim step. A total over target comes only from dialogue shots on a plan that was already at target. |
| D3 | A shot's dialogue need is measured from the syntheses it will ship with: `lipsync` shots from the longer of the v3 line and the v2 line; `mux` shots from the v2 lines plus 0.3 s gaps. | The v2 line is the fallback; if only v3 were measured, a failed check could still mux a v2 line that does not fit. |
| D4 | Fit: a `lipsync` shot fits a length when `fits_duration(v3)` holds **and** the v2 line fits the mux rule. A `mux` shot fits when `need / 1.15 <= length − 0.3`. The shot takes the smallest grid length (5, 8, 10) that fits. | 1.15× is the intent's speed-up cap; 0.3 s tail matches the gap. Lip-sync keeps its own measured rule. |
| D5 | A shot that fits no grid length fails the plan with `DIALOGUE_TOO_LONG` before 06 is called (no LLM spend), listing each shot with its line and limit. | Intent outcome; nothing is rendered or paid past TTS. |
| D6 | The mux places lines from t = 0, 0.3 s apart, and speeds the whole dialogue track up by the smallest factor ≤ 1.15 that ends it 0.3 s before the clip's end. Over 1.15× at render time, the clip stops before the Seedance render with `line_too_long`. | Never cut off. Render-time overflow can only come from a delivery tag changed after the plan (the plan fitted the old tag). |
| D7 | `multi_speaker` and `unknown_speaker` ship `lipsyncStatus: "fallback"` with that reason. Seedance gets every line in its prompt via `speak_prompt` and `generate_audio=False` (no reference audio). | Voiced, not lip-synced, as the intent says. Without reference audio Seedance needs no audio render. |
| D8 | Narrator voice: Rachel `21m00Tcm4TlvDq8ikWAM`, a backend constant `NARRATOR_VOICE_ID` in `voice_assignment.py`; `voice_for_speaker` keeps returning `None` for unknown and callers fall back to it. | Intent decision 3; keeps the TS/Python hash parity untouched. |
| D9 | No ElevenLabs key: the clip fails with `invalid_request` "ElevenLabs key missing" before the render; the plan job fails the same way before measuring. | Intent: fail loudly. |
| D10 | Plan-time TTS is booked on the ledger against the plan job (`record_tts_credit`, job type `rc3_video_request`). Cache hits book nothing. | #1014 rule: every fresh synthesis is booked. |
| D11 | The stopped-plan screen offers "Shorten the line" only. "Split this shot" is shown as text ("or re-run Direction"), not a button. | Finding 8: no in-page split exists. Deviation from the intent's "split this shot" link. |
| D12 | Old clips: `scripts/rc3_voice_old_clips.py`, dry-run by default, `--apply` writes. Voices every `done` clip with no `lipsyncStatus` whose shot has dialogue, with the D6 mux on the stored video. The voiced video becomes a new draw in the clip's history and the chosen one; the silent draw stays restorable. A line over 1.15× is listed as "needs redraw" and skipped. | Intent outcome; TTS only, no Seedance. The history shape is checked in the plan (#1019/#1017 draw history). |

## 3. Requirements

| # | Requirement |
|---|---|
| R1 | Every dialogue beat in a shot's `primary_beat_ids` is heard in that shot's shipped clip, in full. |
| R2 | A `lipsync` shot ships lip-synced when the #1009 check passes, else the D6 mux of its v2 line. |
| R3 | A `mux` shot ships every line in script order, each in its speaker's voice or the narrator's, 0.3 s apart. |
| R4 | The plan's lengths come from D2 and D4. The total is at or above `target_duration_sec` whenever `fill_to_target` reaches it today. |
| R5 | `DIALOGUE_TOO_LONG` fails the plan before 06 with each shot's `lineSec` and `limitSec`. |
| R6 | No clip render runs when its dialogue cannot fit (D6) or the key is missing (D9). |
| R7 | The plan doc records per dialogue shot what was measured and what length it got; the page shows it. |
| R8 | The page offers "Shorten the line" on lengthened shots and on `DIALOGUE_TOO_LONG` shots, opening that beat in the script step's beat editor. |
| R9 | Old plans (no `dialogueFit`) and old clips load and show as today. |
| R10 | `shot_lines` text equals `job_line` text for every `lipsync` shot (no change for single-speaker clips). |

## 4. Data

Plan doc (new, written by the plan job):
- `dialogueFit: { [shotId]: { mode: "lipsync" | "mux", lineSec: number, plannedSec: number,
  lengthSec: number } }`. `plannedSec` is the snapped length before dialogue; `lengthSec` the one
  used. Only shots with dialogue appear.
- `dialogueTooLong: [{ shotId, beatIds: string[], lineSec, limitSec }]`, present only on a
  `DIALOGUE_TOO_LONG` failure.

Clip doc (existing fields, new values):
- `lipsyncStatus: "fallback"` with `lipsyncReason: "multi_speaker" | "unknown_speaker"`.
- `lipsyncSpeedup: number | null` (new): the D6 factor when > 1.
- `lipsyncVoice` becomes a list for `mux` shots: `[{ speaker, voiceId }]`. A single object stays
  valid on old docs.

Nothing is migrated. Missing fields mean "made before this change".

## 5. Design

### 5.1 Backend

- `app/core/rc3_dialogue.py`: `shot_lines` (D1); `job_line` delegates to it and keeps its return
  shape. `dialogue_need(mode, v3_sec, v2_secs)` and `min_length(need, mode, grid)` (D3, D4).
  Constants `LINE_GAP_S = 0.3`, `MUX_SPEEDUP_MAX = 1.15`, `MUX_TAIL_S = 0.3`. Pure.
- `app/core/rc3_video.py`: `apply_dialogue_minimums(lengths, minimums)` before `fill_to_target`;
  `DIALOGUE_TOO_LONG` code. Pure.
- `app/core/dialogue_mux.py`: `build_lines_mux_args(video, lines, gap, speedup)` placing several
  audio files with `adelay` on an `anullsrc` bed, then `atempo`; render to wav first, then mux
  (the #1009 ffmpeg gotchas: one-pass filtergraphs corrupted `start_time`, `amix` without a bed
  shifted early). `mux_factor(need, duration)` returns the D6 factor or `None` over 1.15.
- `app/core/voice_assignment.py`: `NARRATOR_VOICE_ID` (D8).
- `app/workers/handlers/rc3_lipsync.py`: `measure(project_id, lines, mode, tag, on_tts)` makes
  or reuses the v3 + v2 (lipsync) or the v2 lines (mux) and returns their lengths; used by both
  the plan job and `prepare`. `prepare` returns a new `MuxOnly(lines, voices)` for `mux` shots.
  `plain_mux` takes a list of lines and the D6 factor.
- `rc3_video_request_generation.py`: after `shot_lengths`, measure every dialogue shot
  (ElevenLabs concurrency 5), apply minimums, fail `DIALOGUE_TOO_LONG` (D5) or continue; write
  `dialogueFit`. Key check first (D9).
- `rc3_clip_generation.py`: key check (D9); `MuxOnly` → `speak_prompt` with all lines, silent
  render, D6 mux; `Skipped(line_too_long)` → D6 mux, or stop before render when over 1.15×.
  Write `lipsyncSpeedup` and the voice list.
- `scripts/rc3_voice_old_clips.py` (D12).

### 5.2 Frontend

- `types.ts` / `rc3Runs.ts`: `dialogueFit`, `dialogueTooLong`, `lipsyncSpeedup`, voice list;
  mappers default them to `null`.
- `VideoSection.tsx`: under total/target, "N shots lengthened for dialogue". Per shot with
  `lengthSec > plannedSec`: "Line 7.2 s, shot 5 s, lengthened to 8 s" + "Shorten the line instead".
  On `DIALOGUE_TOO_LONG`: each shot with its line and limit + "Shorten the line", and the text
  "or re-run Direction" (D11).
- "Shorten the line" opens the script step with that beat's editor open (`ScriptBeatEditor`).
  How the step is targeted (query param or section state) is decided in the plan.
- `lipsyncBadge.ts`: labels for `multi_speaker` / `unknown_speaker` as voiced, not lip-synced,
  and the speed-up note. i18n keys through `translations.csv` (ko first).

## 6. Tests

- `shot_lines`: no dialogue; one speaker; two speakers; unknown alone; known + unknown; ellipsis
  calming; R10 parity with `job_line` on the existing fixtures.
- Fit: 5/8/10 boundaries for both modes; v2 longer than v3 decides; over 10 s → too long.
- `apply_dialogue_minimums` + `fill_to_target`: lengthening reduces padding; total stays ≥ target;
  overrun only when snapped lengths already reach target.
- Mux: `mux_factor` at 1.0, 1.15, over; args place lines at 0, gap, and keep the bed.
- Plan handler: measures, writes `dialogueFit`, fails `DIALOGUE_TOO_LONG` without calling 06,
  books TTS once, cache hit books nothing, missing key fails.
- Clip handler: `MuxOnly` path renders silent and muxes; `line_too_long` muxes with speed-up or
  stops before `submit_job`; missing key never calls the provider.
- Old-clip script: dry run writes nothing; apply adds a draw and keeps the old one.
- Frontend: mapper defaults; lengthened row and link; too-long panel; badge labels.

## 7. Risks and proof

Risks:
- Plan-time latency: one v3 + STT + v2 per dialogue shot before 06. About 20 dialogue shots at
  concurrency 5 is tens of seconds. Measure on the sandbox run.
- Seedance with several lines in the prompt and no reference audio may move the wrong mouth.
  Accepted: not lip-synced by definition (task 4).
- A delivery tag set after the plan can push a line over (D6 stops the clip; the PD rebuilds the
  plan or drops the tag).
- Narrator shares Rachel with female characters hashed to her (intent decision 3; task 3).

Proof (sandbox, after deploy; paid parts need Rafi's go-ahead):
1. Free baseline from the intent: dialogue jobs by outcome over sandbox plans, and how many
   dialogue shots would be lengthened or fail.
2. New plan on project `WUQoQT` (has a `multi_speaker` shot, `S02_SHOT03`) and on `mJAIrIoS`
   (long lines `S03_SH04`, 68 chars; `S01_SH03`, 62): `dialogueFit` as expected, total vs target
   shown.
3. Render those shots (paid): every line heard in full, right voices, badges correct.
4. Old-clip script on one project: dry run list, then apply; every dialogue clip voiced.
5. Rafi listens to one final cut and hears every line.

## 8. Out of scope

As in the intent: voice by age, lip-sync tuning and per-speaker lip-sync, SFX, BGM, note text,
the A pipeline, and AI shortening of lines.

## 9. Open questions

None.
