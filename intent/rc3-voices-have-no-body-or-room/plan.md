# Plan: Audio V7, vocal sound design and space

Source: intent/rc3-voices-have-no-body-or-room/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs acceptance)
Date: 2026-11-14

The spec is folded into this plan.

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_VOCAL_LAYER_ENABLED` | off | vocal cues laid in the cut; each clip's dialogue in its room and on its side; the clip check asks the event timing questions (as `RC3_FOLEY_ENABLED` does) |

The space step needs `RC3_SCENE_GRAPH_ENABLED`, because the zones and screen sides come from it.

## Vocal cues: `app/core/rc3_vocal_plan.py` (pure)

`vocal_cues(graph)` returns at most one cue per character per shot, in shot order.

**Sources:**
- **Events:**
  - `fall`: the faller cries out in pain;
  - `injure`: the hurt character cries out in pain;
  - `push`: the shoved character grunts.
- **Reactions:** a listener, reactor or witness at intensity ≥ 3 reacting (`reacts_to`) to an event in the same shot. Fear and surprise gasp, cry sobs, laugh laughs. The cue starts 0.15 s after the event.
- **Conditions:** someone in frame who is out of breath, breathless, panting, gasping or exhausted in the scene state after the shot, and does not speak in it, breathes heavily. A breath is laid 0.4 s into the shot.

**Other fields on each cue:**
- **Pan** comes from the character's screen side: left −0.35, centre 0, right 0.35.
- **`interjection(kind, language)`** gives the eleven_v3 tag plus a short interjection in the character's language (Korean or English; Korean otherwise), for example `[gasps] 헉!`.

**`space(direction_doc, shot, speaker)`:**
- **Room:** the reverb preset comes from the zone the speaker is in at the start of the shot, matched on whole words (a hallway is a room, a warehouse is large):
  - small (car, closet, lift…): `aecho` 8 ms;
  - room (room, corridor, office…): 18 and 32 ms;
  - large (hall, church, cave, station…): 70 and 140 ms;
  - outdoors: dry.
- **Pan:** from the speaker's screen side. A clip with no speaker gets the first visible character's room and no pan.

## Laying

- **`rc3_sound_plan`:**
  - **The scene plan** gains `vocal` (stored on the direction's `soundPlan` too).
  - **`segments`** lays each cue at the clip check's event time (batch 17) plus its delay, after the clip's trim and speed, or early in the shot for a breath. A cue whose event was not timed is left out, as Foley is.
- **`rc3_lipsync.voice_vocal`:** the character's voice (Voice Bible with V1), an eleven_v3 TTS of the interjection, cached under its digest and booked.
- **`rc3_sound.lay_vocals`:**
  - one `SoundLayer` per cue: up to 1.6 s, volume 0.9, Foley's short fade, and its pan;
  - a cue that cannot be voiced is reported and the rest still play.
- **`video_cut`:**
  - **`SoundLayer.pan`** adds `stereotools=balance_out` in the sound mix.
  - **`CutClip.reverb` and `pan`** go into the clip's own chain before `apad,atrim`, so the clip keeps its exact length. This is checked with real ffmpeg below.
  - **Only dialogue is affected.** Beds, music and Foley stay dry and centred.
- **Cut handler:**
  - with the gate, `_with_space` gives each clip its speaker's room and pan (the speaker comes from the clip's `lipsyncVoice`);
  - `_lay_sound(vocal=True)` adds the vocal layers to the mix; the vocal layer runs whether or not the bed gate is on;
  - the cut stores `vocalLayer {cues, laid[], errors[], mixed, error}`.
- **Clip check:** asks the event timing questions with `RC3_FOLEY_ENABLED` or this gate.

## UI

- **Staging panel:** "Vocal: SH1 C_A pain; SH1 C_B gasp" in each scene's sound line.
- **Cut card:** "Vocal layer: N of M laid (K could not be voiced)", or why it was not mixed.

## Decisions left open

- **Pipeline A's `sfxS3Key`:** the audit asks for it to be wired or removed. It is a Pipeline A decision, and this work does not touch Pipeline A. Recommendation: remove it, because nothing has timing for it.

## Not done

- **Panning V6's laid lines per speaker:** they share the clip's pan.
- **J/L overlaps:** they stay dry.
- **A reaction to an event in an earlier shot:** its time is in another clip.
- **Japanese or Chinese interjections:** Korean is used. Add them to `VOCALS` when a series needs them.

## Verification

- **Backend:** full suite 3,999 passed; 8 failures, the same known environment failures as before. `test_rc3_sound` now expects the `vocal` list. `tests/test_audio_v7.py` (new, 8) covers:
  - cues from events, reactions and conditions (one per character per shot; a faint reaction left out);
  - interjections by language;
  - room and side (large, dry outdoors, no speaker, stale graph, whole words);
  - segments at timed events (trim, delay, breath; an untimed event left out);
  - the pan in the mix;
  - the room before the length pin in the render;
  - voicing in the character's voice, cached;
  - the report of what could not be voiced;
  - the cut placing rooms and laying vocals only with the gate.
- **Real ffmpeg 7.1:** a 3 s clip with room "room" and pan −0.35 rendered at exactly 3.000 s, with left −31.5 dB and right −35.2 dB RMS; the dry clip was equal on both sides. A panned layer mixed without error.
  - **A bug found and fixed by this check:** with the filter placed after the length pin, the clip grew to 3.032 s. That drift would add up across clips.
- **Frontend:** full suite 2,555 passed; `tsc` and ESLint are clean, and the translations are valid.
- **QA (paid), test 11:**
  - vocal cues land within ±0.25 s of the clip check's event times;
  - the PD judges at least 80 % of them justified;
  - the PD hears the room match the place (hall against street) and the speaker on their side.
