# Intent: RC3 Foley cannot be laid because nothing knows when an event happens in a clip

- **Author:** mizan
- **Issue:** none yet (batch 17; design `MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §9.5; follows batches 6 and 7)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Batch 7's sound plan lists Foley cues from the scene graph events: a door opening, a fall, an object handed over, footsteps. They are not rendered or mixed. The plan says what happens in a shot, but not when in the clip, and a door creak a second off is worse than none.

## Proposed outcome

Behind a default-off gate (`RC3_FOLEY_ENABLED`, with the sound bed and visual QA gates):

1. **Time the events.** The clip vision check (batch 6) also asks, for each sound-making event of the shot: "Does this happen in the clip: Mira opens a rusted back door? If it does, give the second it happens." The reply gets an optional `seconds`.

   A yes with a time is an event time. A "no" is a soft finding: the planned action is missing from the clip.
2. **Render the cues.** The final cut renders each timed cue as a 2 s, non-looping ElevenLabs effect (about $0.004 each). Cues are cached per project by prompt.
3. **Lay them.** Each cue is laid at the clip's start in the cut plus its time, after the PD's trim and speed:
   - a fade of a few milliseconds keeps the attack;
   - the event times come from the draw the cut uses (a PD pick of an older draw has none);
   - a cue whose moment was trimmed off is left out.

   The cut card counts the Foley cues.

## Out of scope

- Footstep loops under walking, and sound for events the scene graph does not record.
