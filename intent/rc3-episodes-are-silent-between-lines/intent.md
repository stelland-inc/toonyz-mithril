# Intent: RC3 episodes are silent between lines, and any mouth may move when someone speaks

- **Author:** mizan
- **Issue:** none yet (batch 7 of the production-workflow redesign; WR R3; design `docs/audit/MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §9.5, `MITHRIL_AUDIO_LIPSYNC_DESIGN.md` §3)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**Silence between lines.** A clip without a lip-synced line is rendered with `generate_audio=false`, so the final cut is silent except for dialogue. Every cut is a jump from one silence to another, and nothing carries the place or the mood: no room tone, no street, no score.

**Any mouth may move.** The video model is told only "the character speaks: {line}":
- It is never told who speaks, or that everyone else stays quiet. In a two-character frame it picks the mouth (audio design L2; #973 not implemented).
- Shots with no line get no mouth instruction at all.
- A line that could not be lip-synced is laid over a render whose mouths may move anyway.

**The voice ignores the performance.** Since batch 4 the scene graph says how each character performs. The TTS emotion tag still comes only from the PD's manual override, so a panicked line is read flat.

## Proposed outcome

1. **Mouth rules** (`RC3_MOUTH_RULES_ENABLED`):
   - With a lip-synced line: "{Name} speaks: {line}; everyone else keeps their mouth closed". The name is the graph's English name, then the sheet's name.
   - With no lip-synced line (no dialogue, or a line that will be laid as narration): "Nobody speaks in this shot; every mouth stays closed." This is the closed-mouth fallback (audio design option C).
2. **The voice follows the performance** (with the performance gate). When the PD set no delivery tag, the speaker's nuance in this shot becomes a short ElevenLabs v3 tag. For example, `fear.panic` becomes `[panicked]` and `anger.cold` becomes `[cold]`. Barely-shown nuances get no tag.
3. **A sound plan from the scene graph** (`RC3_SOUND_BED_ENABLED`, on top of the scene graph gate). Code writes it when the staging runs, and the staging panel shows it:
   - **Ambience:** one bed per place and time of day. Consecutive scenes in the same place and time share one bed, so it runs under every cut inside them.
   - **Music:** one instrumental cue per scene, from the main character's performance arc (first nuance to last). There is no cue for a scene without performances.
   - **Foley:** cues listed from events (door, fall, hand-over, footsteps). They are listed for the PD but not rendered or mixed, because when an event happens inside a clip is not measured.
4. **The final cut lays the plan under the picture:**
   - Beds are rendered by ElevenLabs sound generation (looping, 20 s, looped to length). Music is rendered by ElevenLabs music (instrumental, the scene's length).
   - Both are cached per project by prompt and length.
   - In one extra ffmpeg pass the cut mixes them under the dialogue, with soft fades at bed and cue changes and music ducked under speech, then normalises loudness. The video stream is copied.
   - Cost is booked as an estimate (sound $0.12/min, music $0.15/min of output).
   - Any failure leaves the unmixed cut and records the error on the cut.

## Out of scope

- **TTS before timing** (sizing shots to measured speech) and voices owned by the character. These belong with the series voices in WR R4.
- **J and L cuts**: they need dialogue placed on an episode timeline instead of inside clips.
- **Foley rendering**: it needs event timing inside a clip.
- **Mouth-activity QA and a lip-sync model probe.** The probe is paid and is listed for the end-of-work QA.
