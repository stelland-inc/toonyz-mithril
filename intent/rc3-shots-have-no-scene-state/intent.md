# Intent: RC3 shots carry no scene state, so consecutive clips do not continue each other

- **Author:** mizan
- **Issue:** none yet (batch 3 of the production-workflow redesign; RC-1, RC-6, V-09, V-12, V-16; design `docs/audit/MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` §3–§4, §7, §9.3)
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

What a shot leaves behind exists only as prose, and every later stage rewrites it alone.

**Direction (03)**
- `entry_state` and `exit_state` are narrative ("문을 활짝 열었다").
- They hold no position, facing, held object, door state or outfit.

**Frames**
- Frames are drawn independently. None sees the previous shot.
- A character's outfit is whatever the single sheet shows.

**In the 2026-11-13 batch 1 run**
- **Narin sleeps in her cardigan,** and in S02_SH040 "gets dressed" while already dressed.
- **The shot after the door was opened opens it again.** With first-frame mode the clip now opens on the frame, but the frame itself had no state to follow.
- **Eunho stands inside Narin's room in two shots.** The scene has him in the corridor, and nothing records which side of the door he is on.
- **Two listeners are drawn without sheets.** An off-model girl also appears in S01_SH070.
- **No check could catch these before frames and clips were paid for,** because there is no state to check.

## Proposed outcome

Behind default-off gates:

1. **Scene graph v1** (`RC3_SCENE_GRAPH_ENABLED`). After direction (03), one Mithril-owned structured LLM pass per scene, in scene order, writes:
   - the scene's geography: zones and openings such as doors;
   - its look: time of day and light;
   - every character's and prop's state at scene entry: presence, zone, posture, facing, held props, outfit and condition;
   - for each shot: the camera, who is in frame and where on screen, and the events that change state (enter, exit, move, pick up, hand over, open, close, change outfit with a source paragraph, …).

   Code applies the events to get every shot's start and end state, and checks the plan. The rules:
   - nobody in frame who is absent;
   - no door opened twice;
   - no prop handed over by someone not holding it;
   - no outfit change without a source paragraph;
   - every character in frame has a sheet;
   - screen sides do not swap between consecutive two-character shots.

   Violations go back to the model once for repair. Whatever remains is recorded and shown, and nothing is blocked in v1. The next scene starts from the previous scene's end state, so outfits and props carry over.
2. **Staging in every frame and clip prompt.** Code compiles each shot's state into a STAGING block:
   - place and light;
   - who is in frame, where, wearing and holding what;
   - who is present but out of frame;
   - door states;
   - what happens in the shot.

   The block is appended to the frame image prompt (the stored `prompt` stays the storyboard text, so frame currency is unchanged) and to the clip prompt. It is used only while the graph matches the current direction.
3. **Keyframes in order** (`RC3_SEQUENTIAL_KEYFRAMES_ENABLED`). Within a scene, each frame is drawn after the previous one, with it as a `previous_shot` reference: keep place, light, clothes, held objects and who is where; take framing and pose from the prompt. Scenes still draw in parallel.
4. **The Direction panel shows each scene's staging and its remaining violations.**

## Out of scope

- **Structured emotional performance and reactions** (batch 4); the pass writes no acting.
- **Transition kinds and last-frame chaining** (batch 5).
- **Model-based checks of frames and clips against the state** (batch 6).
- **State sheets** (outfit variants drawn from the identity sheet) and **background plates per camera side**: both need paid draws; see the design §4.2 and §9.3.
- **Blocking the pipeline on violations** (L0 blocking with a PD override) until the pass is measured.
