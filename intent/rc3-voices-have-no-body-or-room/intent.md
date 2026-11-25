# Intent: RC3 voices have no body and no room

- **Author:** mizan
- **Issue:** none yet (audio phase V7 of `docs/audit/MITHRIL_CHARACTER_VOICE_AUDIT.md` §10; §3.7, §3.8, acceptance test 11)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-14

## Problem

1. **Characters make no sound outside their lines.**
   - Someone who falls, is hurt, is shoved, is startled or breaks down is silent unless they have a line.
   - The scene graph knows the event (`fall`, `injure`, `push`), and batch 17 times it in the clip.
   - The performance knows who reacts and how (V6 records it).

   No vocal sound is made from any of it.
2. **Every line sounds as if it were recorded in the same booth.**
   - There is no room: a cathedral, a car and a street all sound the same.
   - There is no position: a character at screen left speaks from the centre.

## Proposed outcome

**Behind `RC3_VOCAL_LAYER_ENABLED`** (default off; costs a short TTS line per new sound, cached):

1. **Planning vocal cues.** The sound plan gains, per scene, vocal cues made by code from the scene graph:
   - **Events:** `injure` makes the hurt character cry out in pain; `fall` makes the faller cry out; `push` makes the shoved one grunt.
   - **Reactions:** a listener, reactor or witness who reacts to an event in the same shot, at intensity 3 or more, gasps (fear, surprise), sobs (cry) or laughs (laugh).
   - **Conditions:** a character on screen who is out of breath in the scene state, and does not speak in the shot, breathes heavily.
   - **Limit:** one cue per character per shot.
2. **Voicing and timing.**
   - Each cue is voiced in the character's own Voice Bible voice: an eleven_v3 audio tag with a short interjection in their language (for example `[gasps] 헉!`). It is cached like any line.
   - The cut lays it at the event's time from the clip check (batch 17), a reaction 0.15 s after it, as Foley is laid.
   - A cue whose event was not timed is left out. A breath has no event and is laid early in the shot.
3. **Space.**
   - **Room:** each clip's dialogue gets a room preset from the zone the speaker is in (large hall, room, small space, or none outdoors).
   - **Pan:** it is panned by the speaker's screen side. Vocal cues are panned by their character's side.
   - **Scope:** beds, music and Foley are not changed.

## Out of scope

- **Pipeline A's `sfxS3Key`:** it is sent but never mixed (audit §3.7), and the audit asks for it to be wired or removed. It is a decision about Pipeline A, which this work does not change. Recommendation: remove it, because RC3 is the production path and Pipeline A has no timing to place an effect.
- **Panning lines laid by V6 per speaker:** they follow the clip's pan.
- **J/L overlaps (batch 18):** they keep their clip's dry sound.
- **A vocal cue for a reaction to an event in an earlier shot:** its timing is in another clip.
