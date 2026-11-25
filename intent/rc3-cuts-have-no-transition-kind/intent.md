# Intent: RC3 cuts have no transition kind, so continuous action restarts and joins are arbitrary

- **Author:** mizan
- **Issue:** none yet (batch 5 of the production-workflow redesign; design `docs/audit/MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §9.1–9.2; DUR-6)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

**Nothing records how one shot follows another.**
- A continuous action (the door keeps opening), a cut to a new angle, a reaction shot and a time skip are all treated the same way.
- Every clip starts from its own keyframe, so an action that should carry on restarts.
- There is no rule for when the editor may soften a join. The final cut is hard cuts, plus fades to black the PD can switch on per clip.

**The ingredients for continuity already exist (batch 2):**
- first-frame mode binds a clip's opening to an image;
- every clip returns its last frame.

What is missing is the decision of when to use the previous clip's last frame, and when a cut is meant.

## Proposed outcome

Behind a default-off gate (`RC3_TRANSITIONS_ENABLED`, on top of the scene graph gate):

1. **The staging pass writes each shot's `transition_in`.** Kinds:
   - continuous, match_on_action, cut_in, cut_out, shot_reverse_shot, insert, reaction;
   - establishing, time_skip, scene_change, dream_exit.

   Each comes with a short reason. It is the same call per scene, with template and schema variants.
2. **Code checks the transitions:**
   - a scene's first shot is an establishing, scene change, time skip or dream exit (`SCENE_OPENS_CONTINUOUS`, warning);
   - a `continuous` shot keeps the previous shot's camera size and direction (`CONTINUOUS_SETUP_CHANGED`, warning);
   - an outfit change needs a time skip or scene change into its shot (`OUTFIT_CHANGE_WITHOUT_SKIP`, warning).
3. **Chain.** A `continuous` shot whose previous clip is done and kept its last frame starts from that last frame in first-frame mode (`frameMode: chain`). The approved keyframe is used otherwise. At most 3 clips in a row are chained; the next one falls back to its keyframe so drift cannot pile up.
4. **Joins in the final cut:**
   - at a `time_skip` or `dream_exit` boundary, the cut dips through black for 0.3 s on each side;
   - every other boundary stays a hard cut;
   - fades the PD set on a clip are kept as they are.
5. **The staging panel shows each shot's transition.** The clip card shows "continues from the last frame of SHx".

## Out of scope

- **Cross-dissolves (xfade).** The cut renders hard joins and per-clip fades only.
- **J and L audio cuts** (the audio track, WR R3).
- **End frames for state-critical shots** (`keyframe_pair`): this needs the storyboard to draw an end keyframe, which is a paid image per shot. It is listed for the end-of-work QA.
