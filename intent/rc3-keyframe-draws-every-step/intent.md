# Intent: a keyframe is given the whole shot, not its first moment

- **Author:** mizan
- **Issue:** none yet. Found in QA step Q2 on 2026-11-14, in the redraw that confirmed `rc3-staging-text-overrides-the-sheets` (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The user approved the fix ("Yes, fix it first") and pointed out SH006.
- **Type:** fix
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A keyframe is the first frame of a shot; the clip animates the rest. But the keyframe prompt describes the whole shot, so the image model tries to show all of it in one still.

- **SH001, the boy drawn three times.**
  - The PERFORMANCE block gave him a three-step path: "eyes on the speaker…, then eyebrows up… hands rising, then wide open smile".
  - The image has three boys, each with one of those expressions.
- **SH006, the visitor shown before he arrives.**
  - The storyboard text says Narin rushes to the closed door. In the source, she opens it and bumps into 은호.
  - STAGING listed "In frame: Baek Eunho … arriving during the shot" and the events "Narin opens the door. Narin falls."
  - The image shows 은호 standing behind the closed door, seen through its window.
- **The head count answered against itself.**
  - On SH001 the vision model wrote "there are four people visible in the image".
  - It still answered "yes" to "exactly 2 people?", so the frame passed.

## Proposed outcome

Gate `RC3_KEYFRAME_FIXES_ENABLED`, default off:

1. **PERFORMANCE in a keyframe** gives each character only the starting expression: no path and no "shifting to". The clip's block is unchanged.
2. **STAGING in a keyframe:**
   - leaves out a character who is not present at the shot's start (they arrive during it), along with their performance;
   - leaves out the shot's events, which happen after the first frame.
3. **The keyframe vision check:**
   - asks that a late arrival is not visible yet;
   - gives the head count question its expected number. If the model's own `seen` text gives a different number of people, a "yes" counts as "no".

Not gated: a gaze at a place whose description ends in a full stop no longer prints "..".

## Out of scope (found in the same review, reported separately)

- **No hallway or entrance background.** The only background for the flat is one angle of the room, facing the door. Hallway shots (SH008, SH009, SH011) get the room as their reference, so each draws its own hallway and its own door.
- **Identity details the sheet sets but the prompt does not name:**
  - 은호's hair is silver on the sheet, but black in SH010;
  - his coat is simplified in SH009 and SH010;
  - Narin's long black hair with bangs is short and brown in SH012.
  - Nothing in the text names hair colour, and the vision check does not ask about it.
- **Shot framing against STAGING.** SH003 and SH011 are close-ups of one character, yet STAGING puts Narin in frame.
