# Intent: RC3 clips ship without their dialogue

- **Author:** Rafi Ramadhan
- **Issue:** #1030 (child of #979)
- **Type:** bug
- **Status:** accepted
- **Date:** 2026-11-17

## Problem

PD feedback, 2026-11-17: "basic character dialogue is missing." It is the first of six points in
that feedback. The others are voice age, lip-sync, the note text, SFX and BGM, each handled
separately.

An RC3 clip only gets dialogue audio through the #1009 lip-sync path:

- `rc3_clip_generation.py:359` sends `generate_audio` only when `rc3_lipsync.prepare` returns a
  prepared line. Otherwise Seedance renders a silent clip.
- That path runs only when `rc3_dialogue_lipsync_enabled` is on. The default is `False`
  (`config.py:300`). With the flag off, **every** RC3 clip is silent.
- With the flag on, a failed warp, `line_too_long` and `prepare_failed` fall back to the plain
  ElevenLabs mux (`rc3_lipsync.plain_mux`). The other skips carry no text, so their lines still
  ship silent:
  - `multi_speaker`: more than one speaker in the clip.
  - `unknown_speaker`: the speaker is unknown, alone or next to known speakers.
  - `no_voice`: unreachable today. `voice_for_speaker` only returns `None` for an empty or unknown
    ref, which `job_line` already reports as `unknown_speaker`.
  - `no_key`: no ElevenLabs key on the worker.
- A line that does not fit (`line_too_long`) is muxed with `-shortest` (`dialogue_mux.py:289`), so
  the audio stops when the video does. **The PD hears it cut off mid-word.**
- Shot lengths never look at dialogue. The video plan job (`rc3_video_request_generation.py:112`)
  takes prompt 02's per-scene `estimated_duration_sec` (an LLM guess), splits it equally across the
  scene's shots (`shot_shares`), snaps to the `[5, 8, 10]` grid (`snap_to_grid`, so up to 6.5 s
  becomes 5 s), then `fill_to_target` lengthens shots until the total reaches the brief's
  `target_duration_sec`. A shot with a 7 s line gets the same length as a silent reaction shot.
  The line's fit is first checked at render time, when the plan is already fixed.
- The final cut (`rc3_cut`, `app/core/video_cut.py`) uses each clip's own audio and lays a silent
  track under clips without any, so a silent clip stays silent in the exported video.
- Clips already rendered silent stay silent. Nothing revisits them.

The PD's project is not in sandbox (no `rc3Runs` doc there mentions 서윤).

## Proposed outcome

- Every spoken dialogue beat in an RC3 script is audible in its clip and in the final cut, never
  silent and never cut off.
- One speaker: lip-synced when the #1009 warp passes, plain mux otherwise (as today).
- Several speakers: every line is heard, each in its own speaker's voice, in script order, 0.3 s
  apart. Not lip-synced. The clip says "voiced, not lip-synced" with reason `multi_speaker`.
- Unknown speaker: the line is heard in one fixed narrator voice (Rachel), the same for every
  unknown speaker. The clip says "speaker not registered" so the PD can add the character and redraw.
  In a clip that mixes known and unknown speakers, the unknown lines use the narrator voice.
- A line that does not fit is never cut off, and the fit is settled when the video plan is built,
  before any Seedance spend:
  1. The plan job measures each shot's dialogue (its lines plus gaps, for several speakers) from a
     cached ElevenLabs synthesis. The clip render reuses the same audio, so it is not paid twice.
  2. A shot's length is at least what its dialogue needs. A speed-up of at most 1.15× counts
     before the shot moves up a grid step (5 → 8 → 10 s; RC3's longest is 10 s).
  3. Then the shots are snapped and filled to the target as today.
  4. To win the time back, shots that were padded only to reach the target and carry no dialogue
     are shortened step by step, as long as the total stays at or above `target_duration_sec`.
  5. A shot whose dialogue still does not fit 10 s stops the plan with "split this shot or shorten
     the line" on that shot. Nothing is rendered.
  The PD sees the result on the plan before rendering, for example "Total 63 s (target 60), 2 shots
  lengthened for dialogue." Each lengthened or stopped shot shows its measured line against its
  length, for example "Line 7.2 s, shot 5 s, lengthened to 8 s", so the PD knows how much to cut.
  The plan still owns the timing; lip-sync never changes a clip's length at render time (the
  purpose of #1009 D17).
- Shortening the line is the PD's alternative. A lengthened shot offers "Shorten the line
  instead", and a stopped shot offers "Shorten the line" next to "split this shot". Both open that
  dialogue beat in the existing script editor (#995). After the edit the plan is rebuilt with the
  new measurement.
- No ElevenLabs key on the worker: the clip fails loudly with that reason instead of shipping
  silent.
- A clip with no dialogue beat is unchanged: silent, `generate_audio` off. Seedance's own audio is
  not turned on (it made up speech in the #1009 probe). Its sound comes from the SFX and BGM tasks.
- Clips already rendered silent on existing projects get their dialogue muxed onto the stored
  video by a one-off backend script. TTS cost only, no new Seedance render, no new UI.

## Affected users and systems

- Users: PD (hears the clip and the final cut).
- Pipelines and project types: text-to-video, the RC3 project types (`*-rc3`, including NSFW).
- Stages: `rc3-video`, `rc3-final-cut`.
- Backend: the video plan job (`rc3_video_request_generation.py`, `app/core/rc3_video.py`
  `shot_lengths` / `fill_to_target`), the `rc3_clip` job (`rc3_clip_generation.py`,
  `rc3_lipsync.py`, `app/core/rc3_dialogue.py`, `app/core/voice_assignment.py`,
  `app/core/dialogue_mux.py`), plus a one-off script for old clips.
- Frontend: the RC3 video step shows the plan's total against the target, which shots were
  lengthened for dialogue with their measured line length, and the "Shorten the line" link into
  the script step's beat editor (`ScriptBeatEditor`); the clip badge shows the new reasons (`multi_speaker`,
  `unknown_speaker`, line sped up).
- Data: plan doc (`totalSec`, `targetSec`, `lengthsFilled`, plus a record of shots lengthened or
  shortened for dialogue); clip docs (`lipsyncStatus`, `lipsyncReason`, `dialogueTiming`). Old
  plan and clip docs must still load.
- Prompts: none in `app/prompts/rc3/` (frozen). Several-speaker clips put every line into the
  Seedance prompt through the existing code constant `speak_prompt`.

## Constraints

- Production setup (Rafi, 2026-11-17): `RC3_DIALOGUE_LIPSYNC_ENABLED` will be on and the
  ElevenLabs key provided. This change does not add a new gate.
- Cost: every ElevenLabs synthesis and Seedance render is booked on the credits ledger (#1014).
  The fallbacks add no Seedance render. A lengthened clip costs only the extra seconds
  (about $0.12/s). Dialogue TTS moves from render time to plan time; it is cached, so a plan that
  is never rendered still pays for its TTS once.
- The package's plan checks (`check_plan`, `GENERATED_DURATION_INSUFFICIENT`) still pass: the total
  never drops below the target. The package code is not edited.
- Ease of use: no new PD setting. Speed-up limit, gap length and narrator voice are backend
  defaults. Reasons go to the clip doc and logs.
- Unnamed-speaker beats repaired into action beats (ff0ec523) are not dialogue and stay unvoiced.
- Dialogue can be edited today: #995 lets the PD change a beat's text and speaker, and no line is
  locked (`locked_dialogue` is sent empty, `rc3_script.py:116`). A script edit stales the direction
  and everything after it, redone through the stale auto-resolve (#1023). Until per-shot
  carry-over (#1027) lands, shortening a line late costs more than lengthening the clip, which is
  why lengthening stays the default.
- Sandbox first, then production. The paid sandbox check needs Rafi's go-ahead.

## Out of scope

- Voice choice by age (next item from the same feedback).
- Lip-sync quality or tuning, and lip-sync for each speaker in a several-speaker clip (task 4).
- SFX, BGM, and the note text.
- Shortening a line automatically with AI. Rewriting the author's line is the PD's call; a
  "suggest a shorter line" button may come later as its own item.
- The A pipeline (WebnovelTrailer), already out of scope for #1009.

## Measurement

- Baseline (free, first step): over sandbox RC3 video plans, count dialogue jobs by outcome:
  lip-synced, plain mux, cut off (`line_too_long`), silent by skip reason. Also the share of
  dialogue shots whose line does not fit their planned length, and how far totals would move over
  target if those shots were lengthened.
- After the change, on a fresh sandbox run: 0 dialogue jobs ship silent or cut off, and every one
  has a `lipsyncStatus` and, when not lip-synced, a reason. The plan's total is at or above the
  target and the overrun is shown.
- Old-clip script: run on one existing project; every dialogue clip on it then has audio.
- Spot check: Rafi or the PD listens to one final cut and hears every line in full.

## Decisions (Rafi, 2026-11-17)

1. No cap on the total over target. The plan shows the overrun.
2. Gap between lines in a several-speaker clip: 0.3 s, a backend default.
3. Narrator voice: Rachel (`21m00Tcm4TlvDq8ikWAM`, already in the pool), chosen by Claude. It said
   Korean lines verbatim in the #1009 probes. A female character whose ID hashes to Rachel shares
   the voice with the narrator; voice choice by age (task 3) replaces the hash and removes that.

## Open questions

None.
