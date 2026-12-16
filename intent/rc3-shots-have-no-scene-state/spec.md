# Spec: Scene graph v1 for RC3

Source: intent/rc3-shots-have-no-scene-state/intent.md
Status: draft
Date: 2026-11-14

## S1. The staging pass

- **When it runs:** in the direction job, after 03's reply is linked and checked, when `RC3_SCENE_GRAPH_ENABLED` is on and the direction has a payload.
- **One structured call per scene, in script order.**
- **Model:** the run's model.
- **Template:** `rc3_staging` v1, Mithril-owned, English, versioned and locked.
- **Schema:** `app/prompts/rc3_staging.schema.json`, Draft 2020-12, validated in full. `call_stage` takes an optional schema and validator; the package stages are unchanged.

**Input (user JSON):**
- `scene`: the script scene (id, location, beats with actor refs, text, kind, source refs).
- `shots`: the direction shots of that scene: id, beats, composition, camera movement, focus, entry and exit state, acting, asset ids.
- `assets`: the snapshot's assets used by the scene: asset id, kind, entity ref, name, description.
- `source`: the scene's source paragraphs (id, text).
- `previous_state`: the previous scene's end state, or null.

**Output:**

```
{ status: "ready" | "review", issues: [{code, message}],
  scene: {
    scene_id,
    look: { time_of_day, light },
    geography: { zones: [{zone_id, description}], openings: [{opening_id, between: [zone, zone], description}] },
    entry: {
      characters: [{ entity_id, present, zone, posture, facing, holding: [prop_id], outfit, condition }],
      props:      [{ prop_id, description, holder, zone, condition }],
      openings:   [{ opening_id, state: closed|ajar|open }]
    },
    shots: [{
      shot_id,
      camera: { size: ECU|CU|MCU|MS|MLS|WS|EWS, angle: eye|low|high|top|pov, move: static|pan|tilt|dolly_in|dolly_out|track|handheld, toward },
      in_frame: [{ entity_id, screen: left|center|right, depth: fore|mid|back }],
      events:   [{ verb, actor, target, to, outfit, source_refs }]
    }]
  } }
```

`verb` is one of:
- enter, exit, move, turn;
- sit, stand, lie;
- pick_up, put_down, hand_over;
- open, close;
- change_outfit;
- appear, disappear;
- hug, push, fall, injure.

**Repair.** If the code finds error-level violations (S2), the pass is called once more with its reply and the violations. The second reply is kept even if violations remain.

**Failure.** A failed or schema-invalid call records the error for that scene. Direction still completes, and the next scene starts from no previous state.

**Stored on the direction doc:**

```
sceneGraphs: {
  <scene_id>: { graph, violations: [{level, code, shot_id, message}], repaired, error, model }
}
sceneGraphDigest: <directionDigest at the time>
```

The graph is current only while `sceneGraphDigest == directionDigest`; editing a shot makes it stale.

## S2. The engine (pure, `app/core/rc3_scene_graph.py`)

- **`initial_state(scene_graph)`** returns the entry state, with `previous_state` already merged in by the pass.
- **`apply_event(state, event)`** returns the new state plus violations.
- **`walk(scene_graph)`** returns `states[0..n]`, where `states[i]` is the start of shot i, plus violations.
- **`check(scene_graph, shot_ids, assets)`** returns all violations.

**Error-level violations** (sent back for repair):

| Code | Rule |
|---|---|
| `SHOTS_MISMATCH` | the graph's shot ids are not the direction's, in order |
| `UNKNOWN_ENTITY` | an event or in-frame id that is not in the entry characters or props |
| `UNKNOWN_ZONE` / `UNKNOWN_OPENING` | a zone or opening not in the geography |
| `NOT_PRESENT` | in frame but absent at shot start, with no enter/appear in the shot |
| `ENTER_WHILE_PRESENT` / `EXIT_WHILE_ABSENT` | presence changed in the wrong direction |
| `ALREADY_OPEN` / `ALREADY_CLOSED` | the door opened twice, or closed twice |
| `NOT_HOLDING` | put_down / hand_over of a prop the actor does not hold |
| `HELD_BY_OTHER` | pick_up of a prop someone else holds |
| `OUTFIT_WITHOUT_SOURCE` | change_outfit without `source_refs` |

**Warning-level violations:**

| Code | Rule |
|---|---|
| `NO_SHEET` | a character in frame has no character asset |
| `SIDES_SWAPPED` | two characters in frame in consecutive shots of the scene swap left/right while the camera is static |

## S3. The STAGING block (`compile_staging`)

- **Format:** English, one short line per item, prefixed `STAGING (keep exactly):`.
- **Contents, in order:**
  - place (zone descriptions in frame, else the scene's first zone), time of day and light;
  - door states;
  - each in-frame character: screen side and depth, posture, facing, outfit, condition, held props;
  - present characters not in frame: "not in frame";
  - events, in order, as plain sentences;
  - "Nobody else is in the frame." when the in-frame list is not empty.
- **Names:** the asset name, or the entity id when there is none.

**Frames.** `rc3_frame_generation` appends the block to the image prompt only. The frame doc records `stagingBlock`; `prompt` and currency are unchanged.

**Clips.** `rc3_clip_generation` appends the block to the sent prompt, before the one-continuous-shot line. The clip doc records `stagingBlock`.

**When the block is sent:** both gates read the direction's graph; no block is sent when the graph is missing, stale or failed.

## S4. Keyframes in order

> 2026-12-17: a storyboard no longer queues its frames. A person starts them (`POST /rc3-frame-jobs/start`, `app/services/rc3_keyframe_start.py`); the order below is kept for the shots they confirm. The chain passes over a shot that is drawn, held by its facts, or that nobody started.

- **Queueing.** With `RC3_SEQUENTIAL_KEYFRAMES_ENABLED`, `queue_storyboard_frames` queues only the first shot of each scene. Its jobs are flagged `rc3_chain`.
- **Next frame.** When a chained frame finishes, the frame handler queues the next shot of the same scene, unless that frame is already done.
- **Previous-shot reference.** A frame whose previous shot in the scene has a drawn image gets that image as one extra reference, role `previous_shot`. This applies to chained frames and to single redraws.
- **The new role.** `previous_shot` joins the allowed reference roles. Its intro reads: "Reference N — previous shot (continuity): keep the place, light, clothes, held objects and who is where; take framing and pose from the prompt". The `image_reference_roles` template becomes v2; the existing roles render exactly as before.

## S5. UI

The Direction panel shows a "Staging" section when `sceneGraphs` exists:
- per scene: look, zones, the model and whether it was repaired;
- per shot: in-frame line and events;
- violations: errors in red, warnings in amber;
- a "stale" note when the graph is older than the direction.

## S6. Tests

- **Engine:** every rule, on the batch 1 door sequence and the dressing case.
- **Pass:** gate on/off; repair round called only on errors; failure is fail-open; scenes carry state; storage and digest.
- **Compiler:** the batch 1 door shot; out-of-frame characters; no block when stale.
- **Frame and clip handlers:** the block is sent but not stored in `prompt`.
- **Sequential queue and chain;** previous-shot reference; role rendering unchanged for old roles.
- **UI:** the section renders, violations show, stale shows.
