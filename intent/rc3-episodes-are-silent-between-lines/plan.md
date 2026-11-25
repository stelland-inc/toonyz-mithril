# Plan: Mouth rules, performance voice tags and a sound bed for RC3, behind gates

Source: intent/rc3-episodes-are-silent-between-lines/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Gates

| Gate | Needs | Effect |
|---|---|---|
| `RC3_MOUTH_RULES_ENABLED` | — | The speaker is named and every other mouth is closed. A shot without a lip-synced line gets "Nobody speaks in this shot; every mouth stays closed." |
| `RC3_PERFORMANCE_ENABLED` (batch 4) | scene graph | When the PD set no delivery tag, the speaker's nuance in the shot becomes the TTS tag. |
| `RC3_SOUND_BED_ENABLED` | scene graph | The staging stores `soundPlan`. The final cut renders it and mixes it under the dialogue. |

## Cost

**Mouth rules and voice tags: none.** The TTS cache key includes the tag, so a changed tag pays for one new line.

**Sound bed:** each unique bed and cue is rendered once per project, at pay-as-you-go prices.

| Item | Rendered as | Cost |
|---|---|---|
| Ambience bed | one 20 s loop per place and time | about $0.04 each |
| Music cue | the scene's length | about $0.0025/s, so $0.15 per minute |

An episode like ep.1 has 3–5 places and about 6 scenes of 10–30 s, so a first cut costs well under $1. A re-cut costs nothing.

These figures are estimates, booked with `estimated=true`. Confirm them against the invoice in the QA run.

## Flow

1. **Clip prompt.**
   - A lip-synced line uses `named_speak_prompt`: "{Name} speaks: {line}; everyone else keeps their mouth closed". The name comes from the graph, then the sheet, then "the speaker".
   - Otherwise the prompt gets `NOBODY_SPEAKS`. That covers no dialogue, multiple speakers, a line too long, and no voice; a skipped line plays as narration over closed mouths (audio design option C).
2. **TTS.** `rc3_lipsync.prepare` calls `delivery_tag(PD override, performance_tag(...))`. The override still wins. `tts_tag` maps all 55 nuances (`TTS_TAGS`); intensity 1 and neutral-attentive get no tag.
3. **Plan.** `rc3_sound_plan.plan_from_graphs(direction, graphs)` walks the direction's scene order.
   - **Bed:** the bed key is place and time. The place is the zone of the first present character at entry, else the first zone.
   - **Music:** the main character is the one with the most performances. The arc runs from their first nuance to their last, mapped to a family mood; sinister nuances map to "dark and sinister".
   - **Foley:** cues come from events.
   - The direction handler stores the plan when the gate is on. The staging panel shows it while the staging is current.
4. **Cut.** After the render, `_lay_sound`:
   - reads the current plan;
   - lays it on the cut's clips with `segments`. Consecutive clips under the same bed or scene cue form one segment, and a clip outside the plan breaks both;
   - fetches or renders each file (`rc3_sound.lay_sound`; S3 key `rc3/{project}/sound/{kind}-{sha}.mp3`);
   - runs `video_cut.sound_mix_args`.

   The mix pass:
   - each layer is trimmed, gets a 1 s fade in and out (at most half its length) and is delayed to its start;
   - beds are looped by `-stream_loop`;
   - music goes through `sidechaincompress`, keyed by the cut's own audio;
   - everything is mixed with the dialogue and normalised with `loudnorm` to −16 LUFS;
   - the video stream is copied and `-shortest` is set.

   The result is stored as `soundBed` on the cut (counts, rendered or reused, cost, mixed, error). Any failure ships the unmixed cut.

## Files that change

**Backend (`mithril-backend/`)**

| File | Change |
|------|--------|
| app/prompts/rc3_performance_lexicon.py | `TTS_TAGS`, `tts_tag` |
| app/prompts/rc3_shot_rules.py | `NOBODY_SPEAKS`, `named_speak_prompt` (code constants, like `ONE_CONTINUOUS_SHOT`) |
| app/core/rc3_scene_graph.py | `names_for_shot`, `performance_of` |
| app/core/rc3_visual_qa.py | `cast_names` uses `names_for_shot` |
| app/workers/handlers/rc3_lipsync.py | `performance_tag`, used by `prepare` |
| app/workers/handlers/rc3_clip_generation.py | mouth rules; `_speaker_name` |
| app/core/rc3_sound_plan.py (new) | `plan_from_graphs`, `sound_plan`, `segments`, `mood` |
| app/core/video_cut.py | `SoundLayer`, `sound_mix_args`, volumes and fade |
| app/workers/handlers/rc3_sound.py (new) | ElevenLabs `render_bed` (`/v1/sound-generation`, loop, 20 s, `eleven_text_to_sound_v2`) and `render_music` (`/v1/music`, instrumental, `music_v1`); `cache_key`, `music_length` (3–600 s), `lay_sound` |
| app/workers/handlers/rc3_cut_generation.py | `_lay_sound` after the render; `soundBed` on the cut |
| app/workers/handlers/rc3_direction_generation.py | `soundPlan` with the staging |
| app/config.py | the two gates; the cost estimates per second |
| tests/test_rc3_sound.py (new) | tag map and gates; `prepare` sends the tag; speaker line and name fallbacks; mouth rules in the clip prompt (line, no line, skipped); plan (bed per place and time, music arc, Foley); segments; mix args with and without music; render once and reuse; no key; request shapes; cut with the gate on, failing and off; staging stores the plan |

**Frontend**

| File | Change |
|------|--------|
| services/firestore/types.ts | `Rc3SoundPlan`, `Rc3SoundScene`, `Rc3CutSoundBed`; `soundPlan?` on the direction; `soundBed?` on the cut |
| StagingPanel.tsx + test | each scene's ambience, music mood and Foley (hidden when stale) |
| Rc3FinalCutStep.tsx + test | "Sound: n beds, m cues mixed", or why the cut shipped without them |
| public/translations.csv (+ generated) | `rc3_staging_sound*`, `rc3_cut_sound_*` |

## Checked without paid calls

**Real ffmpeg 7.1** (the worker image) on a 10 s synthetic cut, with speech bursts, a 2 s looping noise bed in two segments, and a music tone:
- the video stream is copied (h264, 10.0 s) and the audio is 9.99 s;
- music drops from −29.8 to −37.4 dB RMS under speech, which is about 7.6 dB of ducking;
- the bed carries on after the cue ends.

## Measurement (paid; in the end-of-work QA run)

These need a valid ElevenLabs key; the sandbox key is still invalid.
- **Sound bed.** Render the sound bed for the batch 1 episode. Listen for:
  - seamless bed loops;
  - cue changes landing on scene joins;
  - ducking that is audible but not pumping.

  Check the cost against the estimate.
- **Mouth rules.** Re-render 3 two-character dialogue shots and 3 silent shots, and check who moves their mouth.
- **Voice tags.** Pair 5 lines, with and without the performance tag.

## Verification

- **Backend:** sound tests 14 passed; full suite 3,831 passed; 8 failures, the same known environment failures as before.
- **Frontend:** full suite 2,513 passed; `tsc` and ESLint clean; translations valid.
