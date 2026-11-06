# Intent: Dialogue clips get either lip-sync or the character's voice, never both

- **Author:** Rafi Ramadhan
- **Issue:** #1009 (child of #799)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-05

## Problem

A Seedance clip that carries dialogue can have the character's assigned voice or mouth movement
that matches the line. Today it cannot have both.

- **Default path (#801 mux):** Seedance renders a silent clip, then `app/core/dialogue_mux.py` lays
  the ElevenLabs line over it at t=0. The voice is exactly the character's assigned ElevenLabs voice,
  but the clip was generated without knowing the line, so the mouth does not speak it.
- **Existing re-voice path** (`_try_attach_revoice_audio` in `app/workers/handlers/video_generation.py`,
  gate `SEEDANCE_REVOICE_ENABLED`, default off, off in sandbox and prod): sends the ElevenLabs line as
  `reference_audio` and ships Seedance's own audio. The 2026-11-05 probe (#799 comment
  [6648586119](https://github.com/stelland-inc/toonyz-mithril/issues/799#issuecomment-6648586119))
  showed this does not hold the line or the voice. With no line in the prompt, Seedance invented a
  different sentence, and it spoke in a female voice from a male (Josh) reference because the frame
  showed a woman. Reference audio is not a voice ID.
- **RC3 lane:** `app/workers/handlers/rc3_clip_generation.py` renders with `generate_audio=False`,
  so its clips have no dialogue audio at all.

The plain ElevenLabs delivery (`eleven_multilingual_v2`, no voice settings, `app/services/tts.py`)
also sounds flat next to Seedance's own speech. The originator heard this when comparing the two.

## Proposed outcome

For a Seedance clip with a dialogue line and an assigned voice, on both the WebnovelTrailer video
job and the RC3 clip path, the delivered clip:

1. speaks **the dialogue line**, verified by speech-to-text against the line;
2. in **the character's assigned ElevenLabs voice**, not a Seedance voice;
3. with the **mouth in sync**: every word starts within 80ms of when the clip's mouth says it;
4. with a **livelier delivery** than today's plain line, judged by PD listening.

A clip that fails 1–3 is **regenerated** automatically (at most twice), not shipped, and PD can see
why. The plain mux is used only after that. Single-speaker clips only.
The existing Seedance-voice re-voice path is retired.

## Affected users and systems

- Users: PD and creators reviewing and exporting trailer clips; RC3 test-lane runs.
- Pipelines and project types: text-to-video. `webnovel-trailer`, `webnovel-trailer-nsfw`, and the
  RC3 lane.
- Stages: the WebnovelTrailer video stage, and the RC3 clip stage.
- Backend: the `video` job (`video_generation.py`), `audio_embed` (`audio_embed_generation.py`,
  `dialogue_mux.py`), the RC3 clip handler, `app/services/tts.py`, `app/providers/seedance.py`.
- Data: the `revoice_*` fields on video jobs (`app/models/job.py`) and `revoiceApplied`, which the
  frontend reads (`jobQueue.ts`, `useVideoOrchestrator.ts`, `WebnovelTrailer/index.tsx`). Old jobs and clips must still load.
- Prompts: the Seedance clip prompt changes whenever the line is added to it (lockfile and version
  bump apply).

## Constraints

- New behavior is behind a gate that defaults OFF.
- Seedance only. Other video providers keep the #801 mux unchanged.
- Re-pace is measured on each clip and never set as a constant. Across four identical runs it varied
  from 1.30x to 1.41x overall and 1.14x to 1.40x within one sentence.
- Never fail a clip because of dialogue. Seedance moderation of input audio is non-deterministic
  (#799), so a refused submit must still yield a clip.
- Seedance rejects reference audio shorter than 1.8s. The existing padding handles this.
- Cost per clip goes up: speech-to-text calls, a possibly pricier TTS model, and regenerations.
  This must be measured, not assumed.
- Originator suggests (from the probe, to be confirmed in the spec): put the line in the prompt as
  well as the reference; make the final audio with `eleven_v3` and emotion tags; fit it to the
  clip's own word timing with a seamless warp (midpoint joins plus 10ms crossfades, splitting only
  at pauses); keep every stretch within about 0.7–1.35. Script:
  `mithril-backend/scripts/probe_seedance_lipsync_remux.py` (fca8d9e1).

## Out of scope

- BGM and SFX (timeline-level, per `project_elevenlabs_audio_integration`).
- Non-Seedance providers.
- Choosing or designing character voices; the existing voice assignment stays.
- Using Seedance's voice as the character voice (rejected: the frame overrides the reference).
- Clips with more than one speaker (they keep the plain mux; needs its own probe).

## Measurement

- Baseline from the probe (one frame, one female voice, one 5s line, fast model): the line was said
  correctly in 4/4 clips with it in the prompt, and 0/1 without it. Word warp kept the max error at
  ≤80ms on 3/3 clips. Seamless warp held 60ms on 1 clip, and lips were confirmed by eye.
- No baseline exists for male voices, other ages, long lines, multi-speaker clips, or frames with
  more camera or head motion. Taking one is the first step, on a validation set across those.
- Success metric: the share of single-speaker dialogue clips that ship passing checks 1–3 within the
  2-regeneration cap, the regenerations used, and the extra cost per clip. The threshold is set
  after the validation set (Decisions 1–2).

## Decisions (originator, 2026-11-05)

1. **Regeneration cap:** at most 2 regenerations per dialogue clip (3 Seedance renders in total),
   then the plain mux. No first-pass target until the validation set measures a real rate.
2. **Cost:** measure first. The validation set records speech-to-text, `eleven_v3` and regeneration
   cost per clip; the product owner sets a ceiling from those numbers.
3. **RC3 voices:** RC3 dialogue beats already carry `text` and a speaker entity (`actor_refs`,
   `app/core/rc3_script.py`), but nothing maps a speaker to a voice. Reuse the existing assignment:
   speaker entity → character master or sheet `voiceId`, falling back to the pool assignment in
   `src/utils/voiceAssignment.ts`.
4. **Emotion tags:** derived automatically from data the clip already has (dialogue tone markers
   such as `[Whispering]`, scene direction, `directionGoal`), and editable by PD before render.
5. **Multi-speaker clips:** out of scope for v1. Only single-speaker clips take the new path;
   multi-speaker clips keep the plain mux.
6. **Regeneration:** automatic, with a visible badge on the clip saying why it was regenerated or
   fell back (wrong line, stretch out of range, sync over 80ms).

## Open questions

1. The per-clip cost ceiling, once the validation set has measured it. Product owner.
