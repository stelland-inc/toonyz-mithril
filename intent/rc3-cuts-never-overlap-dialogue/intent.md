# Intent: RC3 cuts never let dialogue run across a cut

- **Author:** mizan
- **Issue:** none yet (batch 18; design `MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §9.5 "J and L cuts come from the transition kind"; follows batch 5)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

Every line lives inside its own clip, and the final cut joins clips hard. Sound and picture always change at the same frame.

A reaction shot therefore appears only after the speaker finishes, and a reply starts only once its speaker is on screen. Editors avoid this. In an exchange the picture usually goes to the listener while the line is still running (L cut), and a reply is often heard before its speaker is seen (J cut).

Batch 5 records which boundaries are reactions and shot/reverse-shot, but the cut does nothing with it.

## Proposed outcome

Behind a default-off gate (`RC3_JL_CUTS_ENABLED`, with the transitions and scene graph gates):

1. **L cut** into a `reaction` shot when the shot before has a line.
   - **Picture:** it cuts to the listener 0.6 s before the line ends, but never before the line has been on screen for 0.5 s.
   - **Audio:** the rest of the line, up to 2 s, plays over the listener.
   - **Limit:** it never runs into the listener's own line.
2. **J cut** into a `shot_reverse_shot` shot whose speaker talks.
   - **Picture:** it comes in 0.4 s after the new line starts.
   - **Audio:** the start of the line plays under the shot before.
   - **Limit:** it never overlaps the previous speaker's line, and is at most 2 s or half the clip.
3. **How it is made.** The picture is trimmed, and the trimmed audio is laid back across the boundary in the mix pass the sound bed uses, with a 30 ms fade.

   Line times come from the clip's `dialogueTiming`, for the draw the cut uses. A boundary is left alone when:
   - the PD already trimmed it;
   - either clip has a speed change or no audio;
   - the overlap would be under 0.25 s.
4. **Captions go with the line.** The caption of the part laid across is copied onto the other clip at the same moment, so it runs on without a break:
   - L cut: the end of the speaker's caption shows over the listener;
   - J cut: the start of the next speaker's caption shows over the end of the shot before.

   A clip captioned as a whole (no timed cues) is left as it is, because timed cues would replace its caption.
5. **Show.** The cut records the overlaps, each with `captionCarried`, and the card counts the J and L cuts.

## Out of scope

- **J/L cuts across the segment joins of a cut over 20 clips:** the overlap is laid in the final mix, so it works there too, but this is untested.
