# Design: Background Bible, environment objects and the Scene State engine

- **Status:** **architecture adopted** (RC3 architecture review complete), design only.
  - Decisions D1–D8 and technical decisions T1–T4 were adopted on 2026-11-15 (section 14). T1 was revised the same day: the Environment Owner decides; there is no separate owner role.
  - **Nothing in this document is implemented.** Existing business processes keep running unchanged until each phase is built, validated and approved.
- **Date:** 2026-11-15 (decisions recorded the same day)
- **Author:** mizan
- **Scope:** RC3 (Pipeline A is frozen, see `intent/pipeline-a-is-frozen`).
- **Relates to:**
  - the Character Bible (`characterMasters`, P1.3 identity assets, P3.2 canon);
  - the scene graph (batches 3–6);
  - place sets (P1.4);
  - ShotSpec (P1.2);
  - world state and the ledger (W0–W8);
  - series assets (P2.5).

## 0. Summary

Mithril already knows **who** is in a story. This design makes it know **where** everything is, **what** each place contains, and **how** the world changes from shot to shot, scene to scene and episode to episode.

Three pieces, each with one owner:

1. **The Background Bible** (series-scoped, section 4). Each physical place is an **environment** made of **rooms**, joined by **connections**. A room has one versioned **layout**: its walls, its openings, an **object inventory** with positions in room coordinates, its zones and walkable area. Reference images are **registered views** of a room, each with its camera pose. A camera never creates a room, and only a persistent change creates a version.
2. **The Scene State engine** (direction-scoped, sections 5–8). One state timeline for the episode. Every shot's starting state comes from the previous shot's end state plus the events between them, across scene boundaries, timelines and episodes. The state holds:
   - where every character is (room, zone, position, posture, facing);
   - what every object's position and state is;
   - each door's state;
   - the time of day.

   Code checks every transition against it.
3. **Compilation and checks** (sections 4.8 and 8). For every shot, code turns the ShotSpec into a **camera pose**, computes the **visible set** from the layout, picks the **registered view** that covers it, and writes what must and must not appear. A vision check compares the drawn frame with the visible set. Continuity checks compare consecutive states.

**Principles**

- **One source of truth per fact.** Character identity lives in the Character Bible, the place's physical identity in the Background Bible, and time-varying positions and states in the Scene State. Nothing is copied between them; each reads the others by ID.
- **A camera change is not an environment change.** World coordinates and camera coordinates are never mixed.
- **Relations are computed, not stored.** "The window is left of the desk" is derived from positions and a viewpoint.
- **Unknown is a state, not a guess.** Every position and view carries a confidence. Missing information is listed as a gap and routed to the owner. It is never invented as canon.
- **Cuts are not errors.** A location change is checked against the narrative (transition kind, time context, source text) before it is called a continuity error.
- **Build on what exists.** Place records, zone views, staging zones, events and `walk`, the ledger, W2 keys and series assets are extended, not replaced. Every step ships behind a gate, warn-only first.

**Decisions (section 14)**

Adopted on 2026-11-15:
- **D1 Hybrid representation.** The structured layout is the truth, registered views are supporting evidence, and a 3D representation is used only when spatial complexity requires it.
- **D2 Series-scoped Background Bible.** Covers environments, rooms, layouts, inventories, connectivity, registered views and versions. Connected rooms belong to one environment.
- **D3 Owner layout review.** It is required before a recurring environment becomes a canonical production reference. The owner's review separates three states: recommended candidate, selected master, approved canonical environment.
- **D4 Continuity enforcement in phases:** monitor, then warn, then review, then block only confirmed critical errors once calibrated.
- **D5 Phased migration.** Inventory first, recurring environments first. Existing references stay until the migrated environment is approved.
- **D6 Spatially constrained staging, with controlled flexibility.**
  - Staging respects the layout, zones, connections and the previous state.
  - The previous state is the initial condition, not an immutable position.
  - Explicit narrative repositioning is allowed. Unexplained moves are flagged.
- **D7 Phase order:** E0 → (E1 ∥ E2) → E3 → E4 → (E5, E6) → E7 → E8.
- **D8 Bible-owned background bindings.** The link between an existing background and a room lives in the Bible (`backgroundBindings`, versioned and reversible). Existing background documents are never written (4.12).
- **T1** Environment Owner approval: the owner of the series (or of the project without one) makes every canonical decision; no other roles. **T2** Configurable recurrence threshold. **T3** Optional canonical character height in cm. **T4** Read-only production inspection before calibrated enforcement.

**Four state layers** (section 5.0): canonical environment state, scene state, character state, shot state. Temporary scene state never modifies the canonical environment.

## Contents

- 1. What exists today (audit of `feat/rc3-batch3`)
- 2. Gaps
- 3. Architectural limits that shape the design
- 4. Representation: how an environment is held
- 5. State layers, object state and persistence
- 6. The Scene State engine (unified)
- 7. Character blocking and spatial continuity
- 8. Transition and continuity validation
- 9. Cross-episode environment continuity
- 10. Reuse vs a new background
- 11. Integration with the Character Bible and the pipeline
- 12. Migration (adopted, D5: phased)
- 13. Workflow impact, calibration and risks
- 14. Decisions
- 15. End-to-end QA scenarios and expected results
- 16. Implementation roadmap
- 17. Remaining questions

## 1. What exists today (audit of `feat/rc3-batch3`)

Paths are relative to `mithril-backend/app/` unless marked `src/`.

### 1.1 Places and backgrounds

| Concept | Where | Shape | Notes |
|---|---|---|---|
| **Place ID** | glossary `projects/{p}/idConverter/data.glossary` (`type: LOCATION`, `L_` IDs); story pack `locations[]`; script `scenes[].location_ref` | `{location_id, source_refs, facts}` | Sub-areas of a place (a room, an entrance) reuse the parent ID and go into `facts` (`prompts/rc3_place_ids.py`) |
| **Background sheet** | `projects/{p}/bgSheet/settings/backgrounds/{bgId}` | `{name, description, matchedLocationId, rc3Aliases[], angles[{angle, imageRef, prompt}], referenceAnalysis{…Object}}` | RC3 uses `angle:"medium"` as the master. Plates and zone views are extra `angles[]` entries `{angle:"view:<name>", rc3View, faces, peopleCheck}` (`core/rc3_zone_views.py`) |
| **Binding to a shot** | `core/rc3_direction.py:87 build_assets` | `BG:<L_id>` → the background doc | Lowest `partIndex` wins; others `unused`; no name matching |
| **Place record (P1.4)** | `projects/{p}/rc3Places/{bgId}` (`core/rc3_places.py`, `services/rc3_places.py`) | `{elements[{element, identity, wall: far\|left\|right\|behind}], zones{label: wall}, light}` | Walls are named from the master camera. No coordinates, sizes or facing. `faced_wall` and `pick_plate` choose a plate by wall |
| **Place card** | `core/rc3_sheet_cards.py:70 place_block` | `{door, windows, furniture, walls_floor, layout}` free text | Suppressed when place sets are on |
| **Series identity** | `series/{s}/placeRegistry/map`, W2 keys `L:<place_key>` (`core/story_entities.py`), P2.5 copies (`core/rc3_series_assets.py`) | slugs, aliases; computed keys | The place record is **not** copied with a series background (it is keyed by the old doc ID) |
| **Unwired tools** | `services/panorama.py`, `services/renderer_3d.py`, `renderer_3dgs.py` | equirect crop; 3D render with eye/look_at | Used only by test pages, not by RC3 |
| **Pipeline A** | `core/location_binding.py`, BgSheetGenerator (9 fixed angles), `core/bg_depth_bands.py` | `{place}-{angle}` | Frozen |

### 1.2 Objects

- **Scene-graph props** (`core/rc3_scene_graph.py:87-125`): `{prop_id, description, holder, zone, condition}`. They are per scene, and invented by staging.
- **Openings:** `geography.openings[{opening_id, between[2 zones]}]`, with entry state `closed | ajar | open`.
- **Verbs** that change them: `pick_up`, `put_down`, `hand_over`, `open`, `close`, and the world verbs `damage`, `destroy`, `repair`, `burn`, `extinguish`, `flood` (`apply_event` :205, `_apply_world` :169).
- **The ledger** (`projects/{p}/rc3Ledger`) keeps `item_condition` and `place_condition` with W3 permanence (`core/story_state.py`).
- **Item sheets** (`I_` IDs, `category: object`) are not linked to staging props.
- **No object has** a position, orientation, size, category taxonomy, or fixed/movable flag.

### 1.3 Cameras

- Staging `camera{size ECU…EWS, angle eye|low|high|top|pov, move, toward}` and `in_frame[{entity_id, screen, depth}]`. ShotSpec (`core/rc3_shot_spec.py`) carries `framing` and `visibleCast`.
- **No** camera position, height, lens, field of view or coordinates. **No** visibility or occlusion computation: "in frame" is what staging declares.

### 1.4 Scene state and continuity

- **Within a scene:** `walk(graph)` gives the state at the start of every shot. Checks:
  - errors: `ENTER_WHILE_PRESENT`, `ACTOR_ABSENT`, `UNKNOWN_ZONE`, `HELD_BY_OTHER`, `NOT_HOLDING`, `ALREADY_OPEN`, `ALREADY_CLOSED`, `NOT_PRESENT`;
  - warnings: `SIDES_SWAPPED`, `CONTINUOUS_SETUP_CHANGED`, `OUTFIT_CHANGE_WITHOUT_SKIP`.
- **Zones are per scene.** The model invents them each time, and they do not persist per place.
- **`move` has no adjacency or door check.** A character can move through a closed door.
- **Between scenes:** `stage_scenes` (`core/rc3_staging.py:97-183`) passes the previous scene's end state as **prompt context only**. No code compares a scene's entry with the previous exit, and `location_ref` is never compared between scenes. **There is no location-transition check.**
- **Between episodes:** `rc3EndState` (`core/rc3_episode_state.py`) and `approvedFacts` reach 01 as `previous_state`. Ledger `contradictions` warn at first appearance.
- **Timelines:** W1/W6 chain main, flashback and dream blocks separately (`story_position.py`).
- **Blocking:** none. Scene-graph violations never block approval (`approve_direction` uses only the package's `checkErrors`). Visual QA is warn-only and uncalibrated.

### 1.5 Earlier designs (local, `docs/audit/`)

| Document | Proposed | Built |
|---|---|---|
| `MITHRIL_SCENE_STATE_AND_PERFORMANCE.md` | §3.1: state from the ledger or the previous scene's exit. §3.2: zones with kind, openings with hinge, landmarks, ShotState facing, contact, attention, 180° axis. §3.3: rules S1–S11 with blocking | Rules S2–S9 as errors and warnings, no blocking. Facing, contact, axis and landmarks not built |
| `MITHRIL_STORY_WORLD_AUDIT.md` | §5.1 place profile with persistent zones and lighting by time. §5.4 ledger v2 with `item_location{placeEntityId, zoneKey}`. §7 a resolver `entry_state` for every scene | Partly: W3 permanence; `value` stays text; entry state only for lasting conditions |
| `MITHRIL_SOLUTION_ARCHITECTURE.md` | §3.4 `places/{placeKey}` with walls S/W and positions. §3.5 ShotSpec with facing and `continuity.carry` | Built as per-background, master-relative walls (P1.4). Facing and carry not built |

This design **completes** those proposals rather than starting over:
- persistent zones become room zones;
- landmarks become inventory objects;
- facing and the axis become computed from positions and camera poses;
- the resolver becomes the Scene State engine.

## 2. Gaps

| # | Gap | Effect seen or expected | Section |
|---|---|---|---|
| G1 | A background is one image; everything outside it is unknown | New angles invent walls, doors and furniture (2026-11-14 door colour and second door) | 4.2, 4.7 |
| G2 | No object inventory; furniture is free text on a wall | Objects disappear, duplicate or move between shots; nothing can check them | 4.5 |
| G3 | No coordinates; walls are named from the master camera | "Left" means a different wall in every view; relations cannot be computed | 4.3, 4.6 |
| G4 | No camera pose and no visibility | Every frame is asked to show "the place"; out-of-frame objects get drawn; a close-up redraws the room | 4.8 |
| G5 | Zones are invented per scene | A zone in scene 1 is unknown in scene 2; plates match zones by words | 4.4, 6 |
| G6 | No parent location; rooms are unrelated | The same doorway is drawn twice; the hall through the door does not match the hall | 4.9 |
| G7 | Scene-to-scene state is prompt context only | A character exits and is back inside in the next scene; a moved chair returns | 6, 8 |
| G8 | `move` ignores doors and adjacency | Characters pass closed doors or teleport across the room | 7, 8 |
| G9 | No position or facing for characters beyond zone and screen side | Front/side/reverse shots swap who stands where; the 180° rule is only a warning on sides | 7 |
| G10 | Props are per scene and not linked to items or room objects | A cup on the desk in scene 1 is unknown in scene 2; item sheets do not follow | 5 |
| G11 | Object and place changes across episodes are ledger text | A broken window is "remembered" as text, not as a room version the picture uses | 9 |
| G12 | Series background reuse copies the image, not the place record | The reused background loses its elements and zones | 10, 12 |
| G13 | No rule for same room vs variation vs new place | Duplicates of one room; or two rooms merged by name | 10 |
| G14 | Continuity findings never block and are uncalibrated | Errors ship; or false alarms if blocking were turned on now | 8, 13 |
| G15 | Clips get no plate or visible set | The clip re-imagines the room around the keyframe | 4.8 |

## 3. Architectural limits that shape the design

- **The image and video models take reference images and text.** Gemini image and Seedance cannot be conditioned on depth, coordinates or a 3D scene. So the layout must be **compiled** into the reference choice and the prompt, and **checked** by vision afterwards.
- **Vision checks are approximate.** Coordinates read from an image are estimates (`confidence: read`). Checks that act on them stay warn-only until calibrated (P2.3's κ ≥ 0.6 rule).
- **Staging is an LLM.** It proposes events and positions; the engine validates and repairs them. It must not be the owner of the truth.
- **Firestore document size (1 MiB).** Layouts and state timelines are kept per room version and per scene, not in one document.
- **Cost.** Every extra view is a paid image. Coverage is proposed, and drawn on the owner's approval.
- **Owner time.** Any review step must be short: approve a proposed layout or view, or fix one field.

## 4. Representation: how an environment is held

### 4.1 Options evaluated

| Option | What it is | Strengths | Weaknesses for Mithril | Verdict |
|---|---|---|---|---|
| **A. Single image per place** (today's master `angle:"medium"`) | One picture is the place | Cheap, already built | Everything outside the frame is unknown; every new angle is a new interpretation (the 2026-11-14 door colour and second-door defects) | Not enough |
| **B. Panorama (equirectangular 360°)** | One wide image; perspective crops by azimuth and elevation (`services/panorama.py` exists, unwired) | Shows every direction in one asset; crops share one picture, so walls cannot disagree | The generated panorama is itself an unverified interpretation; seams and distortions; no object identity, no depth, no state; a crop is a wide-angle photo, not a framed shot; cannot express "the chair moved" | Useful as a **reference source**, not as the source of truth |
| **C. Full 3D scene** (mesh or Gaussian splat; `renderer_3d.py`, `renderer_3dgs.py` exist, unwired) | Geometry rendered from any camera | True multi-angle consistency; occlusion and scale for free | Building a faithful 3D room from generated 2D images is unreliable (the source views disagree with each other); heavy authoring; the image and video models we use (Gemini image, Seedance) take reference images and text, not depth or geometry conditioning; a 3D render is a grey or stylised blockout, not the series' art style | Too heavy as the core today; keep as an optional **guide** later |
| **D. Multi-view reference images** (plates per wall, today's zone views) | Several approved pictures of one place | Matches what our models consume; the owner can approve each | Each view is generated separately, so views can disagree; no shared truth to check them against; no object state | Necessary, not sufficient |
| **E. Structured layout (2.5D)** | A canonical, machine-readable floor plan: room shape, walls, openings, objects with positions, sizes, facing, heights, states; rooms connected in a graph | Is the truth; cameras, visibility, relations, continuity and validation can all be computed from it; cheap to store and version; owner-editable; independent of any model | Cannot be fed to the image model directly; must be compiled into references and text; needs authoring or extraction | The **source of truth** |

### 4.2 Decision (adopted, D1): a hybrid with one source of truth

**The structured layout (E) is canonical. Images (A, B, D) are registered views of it, as supporting evidence. A 3D representation (C) is optional, used only when an environment's spatial complexity requires it, and never required for any background.**

1. **Layout first.** Each room has one versioned layout: walls with stable IDs, openings, and an object inventory with positions in room coordinates. Spatial relations are *computed* from it, never stored as free text that can drift.
2. **Registered views.** Every reference image (the master, a plate, a panorama crop) records the camera pose it was taken from and which layout objects it shows. A view is approved only when a vision check finds the objects the layout predicts for that pose, and none it does not.
3. **Compile, do not hope.** For a shot, code computes the camera pose from the ShotSpec, the visible object set from the layout, and the nearest registered view. The prompt says what must be where ("the wardrobe at frame left, next to the door; the window out of frame"), and the closest approved view is attached as the reference.
4. **Unknown is explicit.** A wall or sector with no approved view is *uncovered*. A shot facing it either uses an owner-approved new view first (preferred), or is drawn with the layout constraints and marked `unverified` for review. It is never silently invented as canon.
5. **3D only where complexity requires it.** An environment may opt into a 3D representation (`env.representation3d`: a blockout, a mesh or a splat) when the floor plan cannot carry it well:
   - several storeys;
   - irregular shapes;
   - many rooms seen through one another;
   - camera moves through spaces.

   It is **registered to the layout** (same frames, same object IDs) and checked against the registered views, and the layout wins any conflict. It can give the owner a sanity render, and a depth or edge guide for providers that accept one. No phase, check or shot may require it (14.1).

**Why not a panorama alone.** It fixes "walls disagree" only inside one generated image, and that image is still an invented room. It carries no object identity, no state and no connection to other rooms, and it cannot be checked or edited by the owner.

**Why not 3D reconstruction for every background.** The images we would reconstruct from are generated, and they disagree with each other. Reconstruction would bake the disagreement into geometry. Our providers cannot consume the geometry anyway. 3D is kept for the complex environments above, where it is authored or derived from the layout.

### 4.3 Coordinate systems

Six frames, never mixed. Every stored position names its frame.

| Frame | Origin and axes | Unit | Used for |
|---|---|---|---|
| **World** | One per series environment (a building or a site). `x` east, `y` north, `z` up, right-handed. | metre | Placing rooms of one building; a street; floors |
| **Building** | Same as world when there is one building. A site with several buildings gives each building a transform into world. | metre | Multi-building sites |
| **Room-local** | The room's floor at its south-west corner (the corner left of the camera of the master). `+y` points at the room's **north wall**, which is the master's **far** wall. | metre | Objects, zones, character positions, cameras inside the room |
| **Object-local** | The object's footprint centre on its base; `+y` its **front** (the side a person uses: the seat of a chair, the screen of a TV, the doors of a wardrobe). | metre | Facing, "the chair faces the desk" |
| **Camera** | The camera's position; `+y` the viewing direction; yaw, pitch, roll in degrees; horizontal field of view. | metre, degree | Visibility, framing, view registration |
| **Image** | Normalised `[0,1]²`, origin top-left. | fraction | Where something appears in a picture: boxes from the vision check |

- **Wall names map to compass names once per room.** Today's `far / left / right / behind` (named from the master camera) become `north / west / east / south`. The mapping is stored, so every existing record converts without guessing.
- **Approximate is allowed, but it is labelled.** Positions carry a `confidence` (`measured` (the owner placed it), `read` (a vision read from an approved view), `inferred` (from text), `unknown`). Validation is strict only where confidence allows; an `unknown` position can never fail a check, but is listed as a gap.
- **Scale.** Defaults by object class give a sanity range (a door is about 0.9 × 2.1 m, a bed about 1.0–1.6 × 2.0 m, an adult 1.5–1.9 m tall). A layout outside the range is flagged, not corrected.

### 4.4 The Background Bible: entities (adopted, D2)

The Background Bible is **series-scoped**, like the Voice Bible and the character masters, because a place outlives an episode. A project without a series has the same structure at `projects/{p}/environments` until it joins a series.

It is the single canonical home of:
- **environment identities** (a building or a site);
- **room identities** (each space in it);
- **spatial layouts** (versioned per room);
- **object inventories** (per layout version);
- **room connectivity** (one connection record per physical opening);
- **registered views** (images bound to rooms, with poses);
- **environment versions** (changes over the story).

Each project keeps its own sheets (the BgSheet background docs) as today. A room *binds* to them as views instead of replacing them.

```
series/{s}/environments/{envId}                  one physical location (a house, a school, a street)
series/{s}/environments/{envId}/rooms/{roomId}   one space with walls (or an open area) inside it
series/{s}/environments/{envId}/rooms/{roomId}/versions/{v}   the room's layout at version v
series/{s}/environments/{envId}/connections/{connId}          one physical connection between two rooms
series/{s}/environments/{envId}/views/{viewId}               a registered reference image of a room
series/{s}/backgroundBindings/{bindingId}                    one existing background sheet bound to one room (4.12)
series/{s}/backgroundBindings/{bindingId}/versions/{n}       every change to that binding, append-only
series/{s}/bibleRuns/{runId}                                 one migration run: what it created, skipped and flagged
projects/{p}/rc3Runs/{r}/directions/{d}/sceneState/{sceneId}   the time-varying state (section 6)
```

**Environment (location)**

```jsonc
{
  "envId": "env_narin_flat",
  "name": {"ko": "나린의 자취방 건물", "en": "Narin's flat"},
  "kind": "residence",                    // residence | school | office | shop | street | nature | vehicle | other
  "setting": "interior",                  // interior | exterior | mixed
  "parentEnvId": null,                    // a flat inside an apartment block, a classroom inside a school
  "placeIds": ["L_NARIN_STUDIO_APARTMENT"],   // glossary IDs of every episode that name this place (via W2 keys)
  "worldTransform": {"x": 0, "y": 0, "z": 0, "yaw": 0},
  "rooms": ["room_narin_bedroom", "room_narin_hall"],
  "version": 3,
  "decisions": [{"change": "...", "by": "owner:uid", "at": "...", "reason": "..."}]
}
```

**Room (a background's physical identity)**

```jsonc
{
  "roomId": "room_narin_bedroom",
  "envId": "env_narin_flat",
  "name": {"ko": "나린의 방", "en": "Narin's bedroom"},
  "roomType": "bedroom",                  // bedroom, living_room, kitchen, bathroom, hallway, stairs, classroom, office, street, ...
  "setting": "interior",
  "transform": {"x": 0, "y": 0, "z": 0, "yaw": 0},     // room-local -> building
  "floor": 0,                             // storey
  "currentVersion": 2,
  // the project sheets that draw this room are linked by backgroundBindings (4.12), never by a field on the sheet
  "masterSelection": {"state": "selected", "group": "A", "viewId": "view_…", "selectedBy": "owner:uid", "selectedAt": "…"},   // pending until the owner selects (4.12)
  "evidenceGroups": {"A": {"backgrounds": ["JxeExj…/APlgbZeY…"], "imageKeys": ["…"]}},
  "placeIds": ["L_NARIN_STUDIO_APARTMENT"],
  "approval": {"state": "approved", "by": "owner:uid", "at": "…", "version": 2},   // draft | approved (4.10)
  "currentVersion": 2, "pendingVersion": null, "decisionVersion": 4,   // the decision log: rooms/{roomId}/decisions/{n} (4.12)
  "recurring": true,                      // used by 2+ episodes or 3+ scenes: review required (D3)
  "migration": {"state": "approved", "source": ["bgSheet:APlgbZeY…", "rc3Places:APlgbZeY…"], "rank": 1}   // D5, section 12
}
```

**Room version (the canonical layout)**

```jsonc
{
  "version": 2,
  "basedOn": 1,
  "reason": "the window was broken in episode 3 (S03_SH140)",   // or "initial", "renovation", "season: winter"
  "kind": "persistent_change",            // initial | correction | persistent_change | renovation | seasonal | destruction
  "shape": {"type": "rect", "width": 3.2, "depth": 4.0, "height": 2.4},   // or "polygon": [[x,y], ...]
  "walls": [
    {"wallId": "N", "from": [0, 4.0], "to": [3.2, 4.0], "finish": "pale beige wallpaper", "seenFrom": ["view_master"]},
    {"wallId": "E", "from": [3.2, 4.0], "to": [3.2, 0], "finish": "pale beige wallpaper", "seenFrom": []},
    {"wallId": "S", "from": [3.2, 0], "to": [0, 0], "finish": "pale beige wallpaper", "seenFrom": []},
    {"wallId": "W", "from": [0, 0], "to": [0, 4.0], "finish": "pale beige wallpaper", "seenFrom": ["view_desk"]}
  ],
  "floor": {"finish": "light oak laminate"},
  "ceiling": {"finish": "white", "height": 2.4},
  "openings": ["opn_bedroom_door", "opn_bedroom_window"],   // IDs of objects with category "structural"
  "objects": [ /* environment objects, below */ ],
  "zones": [
    {"zoneId": "z_bed", "label": "by the bed", "polygon": [[2.0, 1.6], [3.2, 1.6], [3.2, 4.0], [2.0, 4.0]]},
    {"zoneId": "z_desk", "label": "at the desk", "polygon": [[0, 2.6], [1.4, 2.6], [1.4, 4.0], [0, 4.0]]},
    {"zoneId": "z_doorway", "label": "in the doorway", "polygon": [[0.2, -0.3], [1.1, -0.3], [1.1, 0.3], [0.2, 0.3]], "boundary": true}
  ],
  "walkable": {"polygon": [[0.2, 0.3], [2.0, 0.3], [2.0, 2.6], [1.4, 2.6], [1.4, 3.8], [0.2, 3.8]]},
  "look": {
    "light": {"natural": "window N", "practical": ["obj_ceiling_light", "obj_desk_lamp"]},
    "timeOfDay": null,                    // a room has no time; a scene has (section 6)
    "palette": "warm beige, oak, white"
  },
  "coverage": {"N": "approved", "E": "uncovered", "S": "uncovered", "W": "approved"},   // section 4.7
  "approvedBy": "owner:uid",
  "approvedAt": "2026-11-20T10:00:00Z"
}
```

### 4.5 Environment object inventory

Each object belongs to one room version. A **prop** that travels with characters (a phone, a bag) is not part of the inventory: it is an item with its own identity (glossary `I_`), and the scene state says where it is.

```jsonc
{
  "objectId": "obj_bed",
  "name": {"ko": "침대", "en": "bed"},
  "category": "furniture",                // structural | fixture | furniture | decor | functional | prop
  "permanence": "movable",                // fixed | movable | temporary
  "description": "single bed, white metal frame, grey duvet, two pillows at the north end",
  "material": "metal frame, cotton bedding",
  "colour": "white frame, grey duvet",
  "size": {"w": 1.0, "d": 2.0, "h": 0.5},                 // metres, footprint in object-local axes
  "position": {"x": 2.7, "y": 2.9, "z": 0},               // room-local, footprint centre
  "yaw": 180,                                              // object front faces south
  "against": "E",                                          // the wall it stands against, if any
  "mountHeight": null,                                     // for wall-mounted fixtures (an air conditioner at 2.1 m)
  "interactive": true,
  "states": {"made": ["made", "unmade"]},                  // state dimensions it can take; current values live in the scene state
  "initialState": {"made": "made"},
  "continuityEssential": true,                             // a missing bed is an error; a missing pen is not
  "visualRef": {"viewId": "view_master", "box": [0.58, 0.46, 0.97, 0.88]},   // where an approved view shows it
  "itemId": null,                                          // the glossary I_ ID when the object is also a story item
  "confidence": "read"                                     // measured | read | inferred | unknown
}
```

**Categories and default permanence**

| Category | Examples | Default permanence | Moves only when |
|---|---|---|---|
| **structural** | walls, doors, windows, stairs, pillars, archways | fixed | a renovation or destruction version |
| **fixture** | air conditioner, ceiling light, built-in wardrobe, sink, radiator | fixed | a renovation version |
| **furniture** | bed, desk, chair, sofa, free-standing wardrobe, table | movable | an event moves it (`move_object`) |
| **decor** | painting, plant, clock, rug, curtain | movable | an event, or a version |
| **functional** | computer, TV, lamp, fridge, phone charger | movable | an event; has on/off and similar states |
| **prop** (in-room, not a story item) | a cup, a book, documents on the desk | temporary | an event; may be absent from a later scene without error |

- Doors and windows are objects of category `structural` with an `opening` block: `{"between": ["room_narin_bedroom", "room_narin_hall"], "connId": "conn_bed_hall", "states": {"door": ["open", "ajar", "closed", "locked"]}}`.
- The bedroom example from the brief becomes 9 objects: `obj_aircon` (fixture, N wall, west end, mounted at 2.1 m), `obj_bed` (furniture, against E), `obj_desk` (furniture, near the N window), `obj_chair` (furniture, in front of the desk, facing it), `obj_wardrobe` (furniture, by the door on S), `obj_ceiling_light` (fixture), `opn_bedroom_window` (structural, N, with `obj_curtains` decor), `obj_bedside_table` and `obj_bedside_lamp` (furniture and functional).

### 4.6 Spatial relations

**Relations are computed from positions, not stored.** A stored sentence ("the window is left of the desk") would have to be updated every time something moves, and would drift. Code derives:

| Relation | Rule (room-local) |
|---|---|
| `against(obj, wall)` | the footprint edge is within 0.15 m of the wall segment |
| `near(a, b)` | the gap between footprints is < 0.6 m |
| `next_to(a, b)` | near, and both against the same wall |
| `in_front_of(a, b)` | `a` lies in `b`'s front half-plane, within 1.5 m |
| `faces(a, b)` | `b`'s centre is within ±30° of `a`'s front |
| `left_of / right_of(a, b, viewpoint)` | **only relative to a viewpoint** (a camera, or a named wall-facing): computed per shot, never stored |
| `on(a, b)` | `a.z ≈ b.z + b.h` and the footprints overlap |
| `occludes(a, b, camera)` | per shot (section 4.8) |

- When positions are `unknown`, a **qualitative** fallback is allowed: an object may be placed only by `against` a wall and an order along it (`"order": 2`). Relations derived from it carry that confidence.
- The owner statement ("the desk is near the window") is stored as a **constraint** on the layout, checked against positions, not as a fact replacing them.

### 4.7 360° completeness and coverage

A room is complete when every wall and every essential object is covered by at least one approved view.

- **Coverage map.** Per wall (and per 45° sector for odd shapes): `approved` (an approved view shows it), `drafted` (a view exists, not yet checked or approved), `uncovered` (nothing shows it), `conflict` (two views disagree about it).
- **How a room gets covered.** From the master, the system proposes the missing views, one per uncovered wall, using today's plate drawing. Each view is drawn with:
  - the master as reference;
  - the layout's predicted visible objects for that pose, as text.

  The vision check then compares the view with the layout. The owner approves the view, or corrects the layout. This turns today's plates into *registered* views.
- **Completeness validation** (all automatic, warn first):
  - `ENV_OBJECT_UNSEEN`: an essential object no approved view shows;
  - `ENV_WALL_UNCOVERED`: a wall with no approved view;
  - `ENV_VIEW_CONFLICT`: two approved views disagree (a door colour, a window count) → the owner picks one, and the layout records it;
  - `ENV_OBJECT_DUPLICATED`: a view shows two of something the layout has once (today's people check `duplicates`, generalised);
  - `ENV_VIEW_EXTRA`: a view shows a large object the layout lacks → add it to the layout, or redraw the view.
- **Panorama.** A panorama may be generated as a *proposal* for coverage. Its crops are views like any other: registered and checked before use.

### 4.8 Camera-aware generation

**A camera setup per shot.** Staging already gives shot size, angle, move and `toward`. A deterministic **camera solver** turns that into a pose in room coordinates:

```jsonc
{
  "shotId": "S01_SH004",
  "roomId": "room_narin_bedroom",
  "camera": {
    "position": {"x": 0.6, "y": 0.6, "z": 1.5},
    "yaw": 32, "pitch": -5, "roll": 0,
    "hfov": 55,                                  // from shot size and subject distance
    "size": "MS", "angle": "eye", "move": "static",
    "toward": "C_NARIN_PRESENT",
    "solvedFrom": "toward=character in z_bed; size=MS -> 2.3 m",
    "confidence": "solved"                       // solved | owner_set | unknown
  },
  "visibility": {
    "full":     ["obj_bed", "obj_bedside_table"],
    "partial":  ["obj_wardrobe"],
    "occluded": [{"objectId": "obj_bedside_lamp", "by": "C_NARIN_PRESENT"}],
    "outOfFrame": ["obj_desk", "obj_chair", "obj_aircon", "opn_bedroom_window"],
    "depth": {"fore": [], "mid": ["C_NARIN_PRESENT", "obj_bed"], "back": ["obj_bedside_table", "obj_wardrobe"]},
    "screen": {"obj_bed": "right", "obj_wardrobe": "left", "C_NARIN_PRESENT": "center"}
  },
  "reference": {"viewId": "view_east", "yawDelta": 12, "covers": true}
}
```

- **Solver rules.**
  - `toward` a character or object aims the camera at it; a wall aims at the wall.
  - Shot size sets the distance from the subject: ECU 0.4 m, CU 0.8 m, MCU 1.3 m, MS 2.0 m, MLS 3.0 m, WS 4.5 m, EWS → the far corner. Distance is clamped to the room; a WS in a 3 m room becomes the widest possible, with a warning.
  - Angle sets height and pitch: eye 1.5 m; low 0.6 m, pitch +15°; high 2.2 m, pitch −25°; top 2.4 m, pitch −80°.
  - The camera stays inside the walkable area or a doorway. A camera that cannot fit gives `CAMERA_INFEASIBLE`, not an invented room.
  - The owner can pin a pose (`confidence: owner_set`).
- **Visibility.** It is computed on the floor plan:
  - a 2D frustum from position, yaw and hfov;
  - occlusion by raycasting footprints (an object occludes what lies behind it within its height band, against the camera pitch);
  - fore, mid and back from the distance to the camera;
  - screen side from the angle inside the frustum.

  Characters are cylinders of their height (section 7). This is cheap and needs no 3D engine.
- **What the prompt gets.** A `VISIBLE SET` block replaces today's free `SET` block. It names what must appear and where ("the wardrobe at the left edge, the bed filling the right half, the bedside table behind it"), and what must not ("the desk, window and air conditioner are behind the camera: do not draw them"). The reference is the approved view closest in yaw that `covers` the visible set. When none covers it, the frame is drawn from the layout and flagged `unverified_view` for review.
- **Checking the frame.** The keyframe check asks about the visible set and the out-of-frame set (a desk drawn when it should be behind the camera is a `PLACE_LAYOUT_BROKEN` finding), with structured answers like P2.3.
- **Same room, new angle vs a variation vs a new place.**

  | The shot needs | It is | Identity |
  |---|---|---|
  | the same room from another pose | **a new camera** | same room, same version; a new view may be registered |
  | the same room with different object states or light | **a state** | same room, same version; the scene state differs |
  | the same room changed for good (renovated, broken, seasonal decor) | **a variation** | same room, new version |
  | another space (another room of the house, another building) | **a new place** | another room or environment |

  Only the last creates an identity, and only a persistent change creates a version. A camera never does.

### 4.9 Connected rooms

**How connected rooms fit the Background Bible.**
- **An environment is the container of a connectivity graph:** its rooms are the nodes, and its connections the edges. Every room of one physical location (a flat, a school, a shop with its back room) is a room of **the same environment**, placed by its transform in one building frame.
- **Rooms are never joined by name similarity.** A room joins an environment when the source or the owner places it there, or when a connection to a room already in it is recorded.
- **A room shared by two places** (a corridor of an apartment block, used by two flats) belongs to the parent environment. Each flat is a child environment connected to it (`parentEnvId`).
- **An exterior** (the street outside the front door) is a room of the environment when scenes move between them, or a separate environment connected through the front door when it serves several buildings.

**Connection graph.** One document per physical connection. Both rooms reference the same object, so the doorway has one geometry, one design and one state.

```jsonc
// series/{s}/environments/{envId}/connections/{connId}
{
  "connId": "conn_bed_hall",
  "type": "door",                                     // door | open_doorway | archway | corridor | stairs | elevator | window_passable
  "rooms": ["room_narin_bedroom", "room_narin_hall"],
  "openingObjectId": "opn_bedroom_door",               // the structural object, in both rooms' versions by reference
  "position": {"room_narin_bedroom": {"wall": "S", "x": 0.65, "y": 0.0}, "room_narin_hall": {"wall": "N", "x": 2.35, "y": 1.2}},
  "size": {"w": 0.85, "h": 2.05},
  "swing": {"hinge": "west", "opensInto": "room_narin_bedroom"},
  "traversal": "both",                                 // both | a_to_b | b_to_a (a one-way gate)
  "states": {"door": ["open", "ajar", "closed", "locked"]},
  "design": "white panel door, brass lever handle"
}
```

- **One global frame.** Room transforms place both rooms in building coordinates. The connection's two positions must coincide in building coordinates within 0.1 m (`CONN_MISALIGNED` otherwise). This makes "the same doorway from both sides" checkable.
- **Looking through a doorway.** When the visibility frustum passes through an open connection, the adjacent room's visible objects are computed through the opening. The prompt states them ("through the open door: the hall's shoe rack and the front door"), and the adjacent room's covering view is attached as a second background reference.
- **Paths.** Movement between rooms must follow the graph. `path(roomA, roomB)` returns the connections to cross. A character who ends in room B without a path, or with a locked connection on every path, triggers a transition check (section 7).
- **Floors.** Stairs are a connection of type `stairs` between rooms on different `floor`s, with a vertical offset in the transform.
- **Exteriors.** A street or yard is a room with `setting: exterior` and an open `shape`. The building's front door connects it to the hall.

**Risks of treating each room as an independent background (today's model):**
- the same doorway drawn twice with two designs;
- the hall seen through the bedroom door that does not match the hall's own sheet;
- no way to know that walking from the kitchen to the bedroom passes the hall;
- duplicate backgrounds for one room seen from two sides;
- no place to record that both rooms belong to one flat that recurs across the series.

### 4.10 Layout review and approval (adopted, D3; owner model 2026-11-15)

A **recurring** environment (used by two or more episodes, or by three or more scenes of one episode; configurable per series, T2) becomes a canonical production reference only after it is approved.

**Who decides (T1).** The **Environment Owner**: the owner of the series (`series/{s}.ownerId`), or of the project when it has no series (`projects/{p}.ownerId`). It is the person the RC3 decision rule already recognises (`require_project_decider`). There are no other roles, no delegates and no proposal queue. Scripts (migration, recommendations) never decide.

**Three distinct states, never merged:**

| State | Where | Set by | Effect |
|---|---|---|---|
| **Recommended candidate** | `masterSelection.recommendation` | A script, or the owner's instruction recorded by a script | None: the selection stays `pending` |
| **Selected master** | `masterSelection{state: selected, group, viewId}` | **The owner** | A new draft layout version from the selected group, and binding roles (4.12). The room stays `draft` |
| **Approved canonical environment** | `approval{state: approved}` on the room, its layout version and the selected bindings | **The owner** | Canonical (U4): scenes resolve through it (4.11) |

**Room states** (the environment's state is the weakest of its rooms):

| State | Means | Production use |
|---|---|---|
| `draft` | Created by migration, the matcher or a new scene; not approved | Usable as today's backgrounds are. Layout treated as `inferred`. Findings capped at **warn**. Frames carry `placeUnapproved` |
| `approved` | The owner approved this layout version | **Canonical.** Scenes resolve through it (4.11). Findings may reach review or block (D4) |

**Changes to an approved room** (a correction, a renovation, a story change) arrive as a **pending version**. The room keeps its approved version until the owner approves the new one. Before approving, the owner sees its **impact assessment**: the projects, scenes and shots that use the room, and the frames and clips that would become stale. It is information, not an approval step.

**The review covers five items.** Each item is `ok` or `issue` with a note, kept in `reviewChecklist`.

| Item | The owner sees | Automatic checks that must be clear (or overridden with a reason) |
|---|---|---|
| **Architectural structure** | The floor plan: room shape, walls, ceiling height, windows, doors | Dimensions within the room type's range |
| **Room connectivity** | The environment graph: which rooms connect, through what, which way doors open | `CONN_MISALIGNED`, `ROOM_OVERLAP`, a missing connection for a path any scene uses (QA-ENV-05) |
| **Object placement** | The inventory on the plan, by category, with permanence and confidence | Essential objects present; no duplicate object in a connection (QA-ENV-07) |
| **Spatial consistency** | Derived relations ("bed against E, wardrobe beside the door") and the owner's constraints | The owner constraint contradicted by positions |
| **Registered views** | Each view with its pose, coverage per wall, and its vision check | `ENV_VIEW_CONFLICT`; `ENV_OBJECT_UNSEEN` for an essential object; `ENV_OBJECT_DUPLICATED` |

**Rules**
- An approved layout version is immutable. A later change creates a new version, which needs approval only when it is a `correction` or `renovation`. Story-driven changes (`persistent_change`, `destruction`) are approved through the ledger (section 9).
- Approval needs the review checklist complete. The owner may approve with a known issue only by an override with a reason (P0.3).
- Non-recurring environments may stay `draft` for good. Their review is optional.
- The review sits in the existing sheets step, on the background row (11.2). No new stage is added to the stepper.

### 4.11 Scenes, shots and episodes reference canonical identities

**Rule.** A scene, a shot and an episode name **an environment and room**, never a picture. A picture is always a **view of a room**. An independently generated interpretation of a background can never become the identity of a place.

| Level | References | Stored on |
|---|---|---|
| **Episode** | The environments it uses, and the versions valid at its story time | The episode's exit state (6.3), the series episode doc |
| **Scene** | `envId`, `roomIds[]`, `startRoom`, `endRoom` (6.4) | `sceneState/{sceneId}` |
| **Shot** | `envId`, `roomId`, `layoutVersion`, `cameraSetupId`, the chosen `viewIds` | The ShotSpec (`place`) and the frame and clip docs |
| **Background sheet** (BgSheet doc) | A Bible binding `{projectId, backgroundId} → {envId, roomId}`: the sheet *draws* a room (4.12, D8) | The Bible (`backgroundBindings`). The background doc is never written |

**Resolution order for a shot's place:**
1. The scene's `location_ref` and zones go to the matcher (section 10), which gives a room.
2. If the room is **approved**, its layout version, the camera solver and the covering view are used.
3. If it is **draft** (or not yet migrated), today's binding is used (`BG:<L_id>` → the BgSheet image, place record, plates), and the shot records `placeUnapproved`.
4. If the matcher is unsure (0.5–0.8), a review item (CT18) is raised and today's binding is used meanwhile.

So production never waits for the Bible. Every shot names the room it believes it is in. And as soon as a room is approved, every scene that uses it follows the same layout.

### 4.12 Background bindings (adopted, D8)

**Rule.** The link between an existing background sheet and a room is owned by the Background Bible. Existing records are never written to record it: no field is added, changed or removed on `projects/{p}/bgSheet/settings/backgrounds/{bgId}`, the place record, the plates, a storyboard clip, or a scene or shot reference.

**Storage** (series scope; a project without a series has the same collections under `projects/{p}`):

```
series/{s}/backgroundBindings/{bindingId}               one background ↔ one room
series/{s}/backgroundBindings/{bindingId}/versions/{n}  every change, append-only (the audit trail)
series/{s}/bibleRuns/{runId}                            one migration run: created, updated, skipped, conflicts
```

**Binding**

```jsonc
{
  "bindingId": "bind_3f2a…",          // derived from (projectId, backgroundId, envId, roomId): one doc per pair (U1)
  "schema": "rc4.binding.v1",
  "projectId": "JxeExj…",             // the existing sheet, referenced by ID only
  "backgroundId": "APlgbZeY…",
  "envId": "env_…", "roomId": "room_…",
  "role": "candidate",                // candidate | master | view; master only through the owner's selection
  "evidenceGroup": "A",               // the visual interpretation this sheet shows: one distinct picture = one group
  "basis": [{"kind": "same_place_key", "detail": "L:나린자취방"}],   // stored identity only (U5)
  "multiRoom": null,                  // {justification, by, at} when one sheet draws more than one room (U2)
  "state": "draft",                   // draft | approved | deprecated
  "verified": false,                  // true only through a human approval
  "version": 1,
  "decision": null,                   // {change, by, at, reason} of the last approval, deprecation or rollback
  "createdBy": "script:rc3_e0b_drafts", "createdAt": "…", "updatedBy": "…", "updatedAt": "…"
}
```

A **version entry** is `{version, change, before, after, by, at, reason}`. `change` is one of `create`, `update`, `approve`, `deprecate`, `reopen`, `rollback`. `before` and `after` hold the mutable fields (`role`, `evidenceGroup`, `basis`, `multiRoom`, `state`, `verified`). History is never rewritten.

**Uniqueness and conflicts**

| Rule | Says | On violation |
|---|---|---|
| **U1** | One binding per (project, background, room). Its ID is derived from them | The same pair updates its own doc with a new version |
| **U2** | A background's live bindings (not deprecated) point at one room, unless every one of them carries a `multiRoom.justification` | `BINDING_MULTI_ROOM`: the new binding is not created; the conflict is recorded for review |
| **U3** | A room has at most one live `master` binding | `ROOM_MULTIPLE_MASTERS`: approval is refused until resolved |
| **U4** | A binding is canonical only when it is `approved` and `verified`, and its room is `approved` | Resolution uses today's binding |
| **U5** | A binding needs stored identity evidence: the same W2 key or place ID, a series copy, or a project copy (same doc ID). A same name, similar words or visual similarity alone never create one | It stays an E0a *candidate* and is not bound |

Conflicts are never resolved automatically. They are recorded on the run (`bibleRuns`) and wait for the owner (T1).

**Actors.** `owner:<uid>` is the Environment Owner (T1), checked against the scope's `ownerId`. `script:<name>` is migration or a recommender. Only the owner changes a binding's state or makes a sheet the master.

**Lifecycle and rollback**

| Change | Who | Effect |
|---|---|---|
| create → `draft` | Migration (M3) or the owner | Version 1 |
| `draft` → `draft` (update) | A migration re-run, or the owner's edit or master selection | A new version with the changed fields. A re-run that changes nothing writes nothing |
| `draft` → `approved` | **The owner only** (T1). Never a script | `verified: true`. Needs U2 and U3 clear |
| `draft` → `deprecated` | The owner | Rejected; kept for audit |
| `approved` → `deprecated` | The owner | Un-approves: the sheet's shots return to today's binding at once |
| `deprecated` → `draft` (reopen) | The owner | A new version |
| rollback or revert to version *n* | The owner | A new version that restores version *n*'s fields |

A migration run never changes a binding that is `approved` or `deprecated`; it reports it as skipped.

**Resolution.** For a shot's background `(projectId, backgroundId)`, the one live binding that meets U4 gives the room. With none, or with several that U2 does not justify, today's binding is used (`BG:<L_id>` → the sheet image, the place record, the plates). Draft bindings are reported in shadow, never used.

**Master and interpretations.** The room's master view is selected by the owner (`room.masterSelection{state: pending | selected, group, viewId, selectedBy, selectedAt, reason}`). Until then every interpretation is kept as separate evidence:
- each distinct picture of the place is its own **evidence group**, with its own views and the objects read from its own place record;
- two sheets showing the same file (a copy) share a group, and one view lists both sheets;
- the draft layout lists each object with its group; none becomes the room's default before a group is selected.

A **recommendation** may be recorded on a pending selection: `masterSelection.recommendation{group, status, reasons[], evidence{group: {…}}, source, recordedBy, at}`. It names the recommended candidate and why. It does **not** select: `state` stays `pending`, `group` and `viewId` stay empty, no binding changes, and the other groups stay as evidence. Its `status` is `provisional` until the owner acts: `accepted` when the owner selects that group, `not_followed` when the owner selects another, `rejected` when the owner rejects it with a reason. A system recommendation never becomes a decision on its own.

**Selecting a master** (the owner) creates layout version *v+1* from the selected group. That group's objects and zones become the layout, and the other groups' objects and zones stay in the version as `otherEvidence`. The sheet that shows the selected view becomes the room's `master` binding, and the group's other sheets (copies of the same picture) become `view` bindings. The other groups' sheets stay `candidate` evidence. The room stays `draft` until the owner approves it. To change the master of an approved room, the owner first reverts the approval.

**Decision log.** Every change to a room's decision fields (`masterSelection`, `approval`, `currentVersion`, `pendingVersion`) is appended to `…/rooms/{roomId}/decisions/{n}` as `{n, kind, by, at, reason, before, after}`. `before` and `after` hold those fields and the mutable fields of every binding of the room. The kinds are `recommend`, `reject_recommendation`, `select_master`, `approve`, `propose_change`, `approve_change` and `revert`. A **revert** restores the room and its bindings to decision *n*'s `after`, as a new decision; nothing is deleted. Layout versions are never rewritten. A migration re-run never touches a room once the owner has selected or approved; it refreshes only descriptive fields on a pending room.

## 5. State layers, object state and persistence

### 5.0 The four state layers (adopted)

Every fact about the world belongs to exactly one layer. A lower layer never writes to a higher one, except through the promotion path below.

| Layer | Holds | Owner and storage | Lifetime | Changed by |
|---|---|---|---|---|
| **1. Canonical environment state** | Architectural structure, room dimensions, walls, doors and windows (as structures), structural and fixed objects, **default** furniture positions, zones, connections | Background Bible: `…/rooms/{roomId}/versions/{v}` | Until a new version | A new version only: a correction or renovation, approved by the owner (T1); a persistent change or destruction, approved through the ledger (section 9) |
| **2. Scene state** | Temporary environmental conditions: door and window states (open, closed, locked), lighting and the clock, moved furniture (positions differing from the default), object conditions (on, off, full, broken this scene), loose props and where they are | Scene State engine: `sceneState/{sceneId}.shots[i].scene` | By persistence class: scene, episode or series (5.4) | Events (5.3); transitions (6.3) |
| **3. Character state** | Room, zone, position, facing, posture, `seatedOn` / `lyingOn`, expression (the performance nuance), held objects, interaction state (`interaction{with, kind}`: sitting on, leaning on, holding hands, talking to, blocked by), movement | Scene State engine: `sceneState/{sceneId}.shots[i].characters` | Shot to shot, scene to scene, episode to episode, under the inheritance rules (6.3) | Character events (`move`, `cross`, `sit`, `pick_up`…), declared `reblock`s (D6), transitions |
| **4. Shot state** | Camera position, rotation, focal length or field of view, framing and shot size, the visible set (full, partial, occluded, out of frame; depth; screen side), the chosen reference views | Per shot: `sceneState/{sceneId}.shots[i].shot`, mirrored to the ShotSpec and the frame doc | One shot | The camera solver from the staging camera; the owner pin |

**Rules**
- **The camera layer reads all others and writes none.** A camera change can change only layer 4 (and what is visible), never a position or state.
- **Temporary scene state never modifies the canonical environment.**
  - A moved chair is a scene-layer position that differs from the canonical default.
  - The canonical default stays where it is.
  - When the episode ends, the chair returns to its default, unless it is promoted.
- **Promotion is the only path up:** layer 2 → layer 1, by a ledger fact approved as lasting or permanent, which creates a new room version (section 9).
  - The episode carry (6.3) keeps series-class layer-2 states until that approval.
  - Nothing is promoted automatically.
- **Inheritance keeps identity.** The next scene inherits the appropriate layer-2 and layer-3 state (6.3) and refers to the **same** room and layout version (layer 1). A new scene never creates a room.
- **Each layer reads the one above by ID.**
  - Layer 2 positions are offsets from layer 1 defaults.
  - Layer 3 positions are in layer 1's room frame.
  - Layer 4 is computed from layers 1–3.

### 5.1 State lives in the Scene State, not in the layout

The **layout** says what a room *is*: its objects, their home positions, the states each object can take, and its initial state. The **Scene State** says what the room *is like now*: where each movable object currently is, and what state it is in. A layout changes only through a version (section 9). A state changes through events.

### 5.2 Object state record

```jsonc
// inside a scene state snapshot (section 6.2): objects[objectId]
{
  "objectId": "obj_chair",
  "roomId": "room_narin_bedroom",
  "position": {"x": 0.9, "y": 2.4, "yaw": 0},          // room-local; absent = at its layout home
  "holder": null,                                       // a character ID when held (props, small objects)
  "on": null,                                           // another object ID when it rests on it ("cup on obj_desk")
  "state": {"door": "open"} ,                           // per state dimension; absent = initial
  "changedBy": {"event": "S02_SH003#1", "actor": "C_NARIN_PRESENT", "verb": "move_object"},
  "since": {"episode": 2, "sceneId": "S02", "shotId": "S02_SH003"},
  "persistence": "scene"                                // scene | episode | series (section 5.4)
}
```

### 5.3 Events that change objects

Today's verbs are kept. New verbs are added to the staging schema, behind a gate:

| Verb | Effect | Checks |
|---|---|---|
| `pick_up(actor, object)` | holder := actor | object present, reachable (same zone or within 1 m), not fixed, not held |
| `put_down(actor, object, to)` | holder := null; `to` is a zone or a surface object (`on`) | actor holds it; the surface exists |
| `hand_over(actor, object, target)` | holder := target | target within reach (≤ 1.2 m) |
| **`move_object(actor, object, to)`** (new) | position := a point in `to` | movable; the actor is next to it; the path is free |
| `open / close(actor, opening)` | door state | reachable; `locked` blocks `open` without `unlock` |
| **`lock / unlock`** (new) | door state | needs a key item, if the source names one |
| **`switch_on / switch_off`** (new) | a functional object's power state | reachable, or a remote |
| **`fill / empty`** (new) | a container's contents | — |
| `damage / destroy / repair` | condition; `destroy` removes the object from later frames | source-backed (`WORLD_CHANGE_WITHOUT_SOURCE`) |
| **`place(actor, item, to)`** (new) | an item enters the room (`on` a surface or in a zone) | the actor holds it or brings it in |
| **`remove(actor, object)`** (new) | the object leaves the room with the actor | the actor exits the room holding it |

### 5.4 Persistence rules

| Class | Applies to | Lasts | Resets when |
|---|---|---|---|
| **scene** | lights on or off, a cup filled, a TV on, a door left ajar | the rest of the scene and the next scene in the same room and time block | a `time_skip` transition, or a new day (`look.time_of_day` back to morning) |
| **episode** | moved furniture, a book left on the desk, a door locked | to the end of the episode | the next episode, unless the ledger proposes it as lasting and the owner approves |
| **series** | broken window, burned wall, renovation, a removed wardrobe | every later episode | an explicit `repair` or a new room version |

- **Defaults by category:**
  - fixtures and structural objects: changes are **series** (a broken window stays broken);
  - furniture moves: **episode**;
  - functional and temporary-prop states: **scene**.
- **The ledger (W3) is the bridge.** A series-class change becomes a ledger proposal (`place_condition` or `item_condition`, permanence `lasting` or `permanent`). The owner's approval creates the next **room version** (section 9).
- **Nothing resets silently.** A reset happens only through one of the rules above, and the snapshot records which rule (`reset: "time_skip"`).

## 6. The Scene State engine (unified)

### 6.1 Decision: one engine, not four systems

Background objects, character blocking and scene continuity are **one state machine** over one world. The engine:
- owns the timeline;
- reads the Background Bible (layouts, connections) and the Character Bible (who exists);
- applies events;
- produces a snapshot at the start of every shot.

It generalises today's `walk(graph)`, which already does this inside one scene, to the whole episode and across episodes.

- **Inputs:**
  - the script (scenes, beats, `location_ref`, `time_context`);
  - staging (events, `in_frame`, camera, zones);
  - the Background Bible;
  - the previous episode's end state;
  - the approved ledger;
  - the owner's edits.
- **Outputs:**
  - a snapshot per shot;
  - the scene's end state;
  - the episode's end state (replacing `rc3EndState`);
  - continuity findings;
  - the ShotSpec's place, cast and visible-set fields.
- **Owner of truth:** the engine. Staging *proposes* events and positions. The engine validates them, repairs what it can deterministically (section 8.4), and reports the rest.

### 6.2 Snapshot (the state at the start of a shot), by layer

```jsonc
// projects/{p}/rc3Runs/{r}/directions/{d}/sceneState/{sceneId}  -> {entry, shots:[snapshot...], exit}
{
  "shotId": "S01_SH004",
  "timeline": "main",                             // main | flashback:<id> | dream:<id>  (W6)

  // Layer 1: canonical environment, by reference only
  "environment": {
    "envId": "env_narin_flat",
    "rooms": {"room_narin_bedroom": {"layoutVersion": 2}, "room_narin_hall": {"layoutVersion": 1}}
  },

  // Layer 2: scene state (differences from the canonical defaults only)
  "scene": {
    "clock": {"day": 1, "timeOfDay": "evening", "light": "warm lamp light, dark window"},
    "objects": {
      "obj_chair": {"position": {"x": 0.9, "y": 2.4, "yaw": 0}, "persistence": "episode",
                    "changedBy": {"event": "S01_SH002#1", "verb": "move_object", "actor": "C_NARIN_PRESENT"}},
      "opn_bedroom_door": {"state": {"door": "closed"}, "persistence": "scene"},
      "obj_desk_lamp": {"state": {"power": "on"}, "persistence": "scene"}
    },
    "items": {"I_PHONE": {"holder": "C_NARIN_PRESENT"}},
    "occupancy": {"room_narin_bedroom": ["C_NARIN_PRESENT"], "room_narin_hall": ["C_BAEK_EUNHO"]}
  },

  // Layer 3: character state
  "characters": {
    "C_NARIN_PRESENT": {
      "roomId": "room_narin_bedroom", "zoneId": "z_desk",
      "position": {"x": 0.8, "y": 3.1}, "facing": 20,          // degrees, room-local (0 = north)
      "posture": "sitting", "seatedOn": "obj_chair",
      "expression": {"nuance": "cognition.disbelief", "intensity": 3, "since": "S01_SH002"},
      "holding": ["I_PHONE"],
      "interaction": {"with": "I_PHONE", "kind": "talking_on"},
      "movement": "stationary",                                 // stationary | walking | running | crossing:<connId>
      "boundary": null,                                         // a connection ID while in a doorway
      "provenance": "inherited",                                // inherited | action | reblock | transition_release | repaired
      "confidence": "inferred",
      "since": "S01_SH002"
    },
    "C_BAEK_EUNHO": {"roomId": "room_narin_hall", "zoneId": "z_hall_door", "position": {"x": 2.2, "y": 0.9},
                     "facing": 0, "posture": "standing", "expression": null, "holding": [],
                     "interaction": null, "movement": "stationary", "provenance": "inherited"}
  },

  // Layer 4: shot state (computed; section 4.8)
  "shot": {"cameraSetupId": "cam_S01_SH004", "visibility": {"…": "4.8"}, "viewIds": ["view_N"]},

  // Derived from layers 1-3, cached for the prompt and the checks
  "relations": {
    "C_NARIN_PRESENT~C_BAEK_EUNHO": {"sameRoom": false, "separatedBy": "opn_bedroom_door (closed)"}
  }
}
```

- **Layer 2 stores only differences** from the canonical defaults. An object not listed is at its layout default, in its initial state.
- **`provenance`** records why a character state is what it is. The checks read it: an `inherited` position may not change without an action, a `reblock` or a releasing transition.

### 6.3 How a snapshot is computed: state transitions by layer

**Within a scene:** `snapshot[shot i] = apply(snapshot[shot i-1], events of shot i-1)`, then any `reblock` declared at shot i's cut.
- Layer 1 never changes inside a scene.
- Layer 4 is recomputed per shot.

**Across a boundary** (shot, scene, timeline, episode), each layer has its own rule:

| Boundary | Layer 1 (canonical) | Layer 2 (scene state) | Layer 3 (character state) |
|---|---|---|---|
| **Next shot, same scene** | same versions | carried | carried. Changes only by an action or a declared reblock (D6) |
| **Next scene, continuous time** (no time skip) | same versions (same room identity) | carried. Scene-class states kept | **initial condition** = the previous exit. Positions, posture, expression, held objects and interaction kept; staging may change them only by actions or reblocks (D6) |
| **Next scene after a time skip** | same versions | scene-class states reset (lights, temporary props); episode- and series-class kept | positions `released` (any valid position, *in the same room or one reachable by a stated or implied journey*). Held objects kept unless put down. Expression carried as context only |
| **Into a flashback or dream** | the version valid at that story time (W6) | the block's own state, from the ledger as of then | the block's own: characters as they were then |
| **Back from a block** | the version before the block | the main timeline's state before the block | the main timeline's state before the block |
| **Next episode** | the latest approved versions | series-class kept; episode- and scene-class reset | if the episode opens in continuous time: kept, as the initial condition. Otherwise released, with the last known room as context |

- **Staging is told the initial condition and checked against it.** A staged `entry` that differs from the inherited state is one of:
  - an **action** (an event between the scenes in the source);
  - a **declared reblock** with a reason;
  - a **released position** (a time skip);
  - otherwise a **continuity finding** (section 8).

  The finding's outcome follows D4.
- **Off-screen time.** A released position is valid anywhere the layout allows. Another room needs a path or an ellipsis (8.2).

### 6.4 Scene location tracking (per scene)

```jsonc
{
  "sceneId": "S03", "episode": 2, "order": 3,
  "locationRef": "L_NARIN_STUDIO_APARTMENT",            // the script's place ID
  "envId": "env_narin_flat",
  "rooms": ["room_narin_bedroom", "room_narin_hall"],   // rooms the scene uses (from staging zones -> room zones)
  "startRoom": "room_narin_bedroom", "endRoom": "room_narin_hall",
  "timeline": "main", "timeContext": "same evening, a few minutes later",
  "clockStart": {"day": 1, "timeOfDay": "evening"},
  "transitionIn": {"kind": "continuous", "reason": "Narin walks out after the call"},
  "charactersIn": ["C_NARIN_PRESENT"], "charactersEnter": ["C_BAEK_EUNHO"], "charactersExit": [],
  "objectsTouched": ["opn_bedroom_door", "I_PHONE"],
  "entryConditions": ["Narin at the desk, seated", "bedroom door closed"],
  "exitConditions": ["Narin in the hall", "bedroom door open"]
}
```

`rooms` comes from mapping staging's zones onto the room's persistent zones (section 7.2). That one step replaces today's word matching of zones to plates.

### 6.5 Spatially constrained staging (adopted, D6)

#### 6.5.1 What staging receives (payload additions)

```jsonc
{
  "room_context": {                                   // from the room's layout version (a draft room is fine: E1 does not wait for E2)
    "roomId": "room_narin_bedroom", "approval": "draft",
    "zones": [{"zone_id": "z_desk", "label": "at the desk"}, {"zone_id": "z_bed", "label": "by the bed"},
              {"zone_id": "z_doorway", "label": "in the doorway", "boundary": true}],
    "connections": [{"conn_id": "conn_bed_hall", "to": "room_narin_hall", "via": "z_doorway", "state": "closed"}],
    "essential_objects": [{"object_id": "obj_desk", "zone": "z_desk"}, {"object_id": "obj_chair", "zone": "z_desk"},
                          {"object_id": "obj_bed", "zone": "z_bed"}]
  },
  "initial_state": {                                  // the inherited layers 2 and 3 (6.3), and how firm they are
    "release": "none",                               // none (continuous) | positions (time skip) | all (new episode, released)
    "characters": [{"entity_id": "C_NARIN_PRESENT", "room": "room_narin_bedroom", "zone": "z_desk", "posture": "sitting",
                    "facing": "north", "holding": ["I_PHONE"], "expression": "cognition.disbelief"}],
    "objects": [{"object_id": "opn_bedroom_door", "state": "closed"}, {"object_id": "obj_chair", "zone": "z_desk"}]
  }
}
```

It replaces today's free-form `previous_state` for the staging call. The payload budget applies (`rc3-staging-schema-too-large`): only essential objects, and only the scene's rooms.

#### 6.5.2 What staging may and may not do

| Staging wants to | Allowed when | Recorded as |
|---|---|---|
| Keep a character where they were | Always, and it is the default | `provenance: inherited` |
| Move a character within the room | A `move` event with a destination zone | `action` |
| Move a character to another room | `exit` / `cross` / `enter` through a connection on a valid path, or a releasing transition (time skip, ellipsis with evidence, 8.2) | `action` or `transition_release` |
| Reposition characters at a cut for the camera or the story ("she has drifted to the window") | A declared `reblock{characters, reason}` with a valid position in the same room. Reason is one of `cut_new_setup`, `time_passes`, `story_beat`, `owner_instruction` | `reblock` |
| Change posture, held objects or interaction | The matching event (`sit`, `stand`, `pick_up`, `put_down`, `hand_over`, …), or a reblock that names it | `action` / `reblock` |
| Change expression | A performance whose start continues the inherited nuance, or a beat or event that motivates the change (today's `EMOTION_JUMP` warning still applies) | — |
| Use a zone the room does not have | Never silently. It is mapped to a room zone, or `ZONE_UNMAPPED` is raised | — |
| Place a character inside furniture or a wall, or outside the walkable area | Never | `IMPOSSIBLE_POSITION` (CT24) |

**Controlled flexibility.** A reblock is legitimate storytelling, not an error. It is flagged only when:
- its position is impossible;
- it changes the **room** (that needs a path or an ellipsis);
- or it has no reason in continuous time (CT23, warning by default).

Nothing here limits shot design: the camera layer is free (section 4.8).

#### 6.5.3 The staging rule block (a Mithril-owned prompt addition, version bump)

> SPACE AND CONTINUITY
> - Use only the zone ids in `room_context.zones`. A place the source names that is not a zone: use the nearest zone and say so in the event detail.
> - `initial_state` is where everyone and everything is when this scene starts. Keep it unless something in this scene changes it.
> - Change a position only with an event: `move` (to a zone), `exit` / `cross` / `enter` (through a connection in `room_context.connections`; open a closed door first), `sit`, `stand`, `lie`.
> - At a cut, you may reposition characters for the story or the camera with `reblock` and a reason. Never reblock someone into another room.
> - Keep what characters hold, how they sit or stand, and what they are doing, unless an event changes it.
> - If `initial_state.release` is `positions`, time has passed: you may place characters anywhere sensible in this room, and they keep what they hold.

#### 6.5.4 Schema changes (staging schema, behind the gate)

- `events[].verb` adds `cross` (`target`: a connection ID) and `reblock` (`characters[{entity_id, zone, posture?, facing?}]`, `reason`).
- `entry.characters[].zone` must be a `room_context` zone ID or null. `entry.characters[]` adds `interaction{with, kind}`.
- `interaction.kind` is one of `sitting_on`, `lying_on`, `leaning_on`, `holding_hands`, `hugging`, `talking_to`, `talking_on`, `using`, `blocked_by`.
- **Implemented in E1c** (behind `rc3_constrained_staging_enabled`, off): these fields are plain strings in the schema, not enums, because an enum-heavy staging schema was refused by Gemini as "too many states for serving". The allowed values are stated in the prompt and checked by the scene graph (`REBLOCK_WITHOUT_REASON`, CT23).

#### 6.5.5 Validation and repair flow (per staged scene)

1. **Map** staging zones to room zones (7.2). Unmapped zones give `ZONE_UNMAPPED`.
2. **Diff** the staged entry against `initial_state`. Every difference must be explained by an action, a reblock or a release. Otherwise it is CT05 or CT23 (in the room), or CT01 (another room).
3. **Walk** the scene's events against the layout and connections: reachability, door states, the walkable area (CT04, CT14, CT15, CT24).
4. **Repair** deterministically: implied door opens before a crossing; a forgotten inherited character kept off-screen; a cleanly mapped zone rewritten. Repairs are listed as `stateRepairs`. **The engine never moves a character on its own.**
5. **Record** findings with their evidence and stage (D4). Re-ask staging once with the findings (today's repair retry) before reporting.

## 7. Character blocking and spatial continuity

### 7.1 Character location state

Every character has, at every shot start:
- `roomId`, `zoneId`;
- `position` (room-local) and `facing` (degrees);
- `posture`, `seatedOn` / `lyingOn`;
- `movement`;
- `holding`;
- `expression` (the current performance nuance and intensity);
- `interaction{with, kind}` (6.5.4);
- `boundary` (while in a doorway);
- `provenance` (inherited, action, reblock, transition release or repaired; 6.2);
- `previous` (the last shot's values) and `intended` (the destination of a `walking` movement).

This is layer 3 (5.0). It never stores the character's look (the Character Bible) or the room's layout (layer 1).

Indoor or outdoor follows from the room's `setting`. Where a value is unknown it is `null` with `confidence: unknown`, and it is never guessed into a fact.

**Relative positions are derived**, using the rules of section 4.6 applied to characters:
- `near(A, obj)`, `facing_each_other(A, B)` (each within ±30° of the other), `beside`, `in_front_of`, `behind(A, B, viewpoint)`;
- `sameRoom`, `separatedBy(connection, state)`.

The example in the brief:

```jsonc
{"character_id": "C_A", "roomId": "room_bedroom_01", "zoneId": "z_window",
 "position": {"x": 2.6, "y": 3.8}, "facing": 0,
 "derived": {"distanceTo": {"opn_bedroom_door": 4.0}, "sideOf": {"obj_bed": "west"}},
 "movement": "stationary", "boundary": null}
```

### 7.2 Zones and boundaries

- **Room zones are persistent.** Each room version defines named zones: polygons in room coordinates, with labels like "by the window" and "at the desk".
- **Staging works in room zones.** It is given the room's zones and must use their IDs. When it invents a new zone, the engine maps it to the room zone with the highest overlap of words and objects. If none fits, it raises `ZONE_UNMAPPED` for the owner; it never creates a zone silently.
- **A doorway is a zone of its own,** marked `boundary: true` and tied to a connection. Being in it means being in neither room.
- **The crossing protocol.** A character moves from room A to room B only through a connection, in this order:
  1. `walk` to A's doorway zone;
  2. `open` the door, if it is closed (or it is already open);
  3. `cross` the connection: `boundary` = the connection ID, `movement: crossing`;
  4. enter B's doorway zone; `roomId` = B.

  The script may compress this into one shot ("she leaves the room"). The engine expands it into the implied steps, keeping the door state consistent. If the door was locked, the step fails (`DOOR_LOCKED_PASSAGE`).
- **The camera never moves a character.** Shot `i+1` starts from shot `i`'s end state. A new camera pose changes only *what is visible* and *which screen side* each character falls on (computed from the pose). It never changes `roomId`, `zoneId` or `position`.

### 7.3 Across shots: screen direction and the axis

- **Screen side is computed** from the camera pose and the character positions. Staging's declared `screen` becomes a *check*: when the declared and computed sides differ, the computed one wins and the prompt uses it.
- **The 180° axis.** For a two-character exchange, the axis is the line between the two speakers. The camera stays on one side unless:
  - a shot is a deliberate `crossing` move;
  - an insert (an ECU of an object) resets it;
  - or a cut-away interrupts.

  Otherwise a change of side gives `AXIS_CROSSED` (a warning, unless the owner marks it as intended). This replaces the current heuristic `SIDES_SWAPPED`, which looks only at the declared sides.
- **Inside vs outside across shots.** Brief example: A is inside the bedroom and B is outside the door, across shots 1–3 with the camera inside and then outside. Both characters' `roomId` stay fixed. The exterior shot computes A as `outOfFrame` (behind a closed door) or visible through an open door. Showing A outside is `ROOM_SWAP` (blocking).

### 7.4 Scale

Each character may have a canonical height in the Character Bible (T3): `heightCm`, with `heightStatus` unknown, unverified or verified. The layout gives every object's height.
- **`verified`:** the visible set includes the ratio for the prompt ("the desk reaches her waist"), and the vision check may flag a frame whose scale is badly off (`SCALE_IMPLAUSIBLE`, CT21).
- **`unverified`:** the ratio is given as context, with no check.
- **`unknown`:** no ratio and no check. The default by age and sex is used only for camera framing.

No existing character needs a height to be added.

## 8. Transition and continuity validation

### 8.1 Rule catalogue

**Outcomes** (adopted, D4; see 14.4):
- **warning:** information only; never stops anything;
- **review-required:** approval waits for the owner's answer, which may be "accept as is";
- **blocking:** a *confirmed critical* error; approval is refused until it is fixed or overridden with a reason (P0.3's override).

**Enforcement stages, per rule:**
- **S0 monitor:** computed and recorded only;
- **S1 warn;**
- **S2 review;**
- **S3 block.**

Every rule starts at **S0** and moves up only after its own calibration on real production examples (14.4).
- Only **deterministic** rules can reach S3.
- **Vision** rules stay at S1–S2 until κ ≥ 0.6, and even then block only when a deterministic fact confirms the finding.
- A finding on a **draft** (unapproved) room never exceeds S1 (4.10).

The "target" column is the highest stage a rule may reach. It is not where the rule starts.

| ID | Detects | How | Target outcome (highest stage) | Auto / human |
|---|---|---|---|---|
| CT01 `LOCATION_JUMP` | A character is in another room or environment than their last known one, with no crossing or exit and enter | Engine: compare consecutive states; consult the transition kind (8.2) | block (continuous time); review (time skip) | auto |
| CT02 `REAPPEARS_AFTER_EXIT` | A character exits a room, then is inside it again with no re-entry | Engine | block | auto |
| CT03 `VANISHES` | A present character is gone in the next shot with no exit, and is not merely out of frame | Engine (`present`, and the visible set) | warn | auto |
| CT04 `DOOR_PASSAGE_CLOSED` | Crossing a closed or locked connection with no open or unlock | Engine | block | auto |
| CT05 `TELEPORT_IN_ROOM` | A position change larger than a walkable step with no `move` event and no declared `reblock` between shots (> 1.5 m in continuous time) | Engine | warn | auto |
| CT06 `ROOM_SWAP` | Two characters exchange rooms or sides of a door across a camera change | Engine | block | auto |
| CT07 `POSTURE_JUMP` | Sitting to standing (or the reverse) with no event, in continuous time | Engine | warn | auto |
| CT08 `OBJECT_VANISHED` | An essential object missing from a frame where the visible set has it | Vision check against the visible set | warn → block when calibrated | auto then human |
| CT09 `OBJECT_APPEARED` | A large object in a frame that the layout and state lack | Vision check | warn | auto then human |
| CT10 `OBJECT_RESET` | A moved object is back at its home position with no event or reset rule | Engine (state), plus vision check (frame) | warn | auto |
| CT11 `OBJECT_MOVED` | A fixed object (structural or fixture) is drawn on another wall | Vision check: the out-of-frame and visible sets per wall | block when calibrated | auto then human |
| CT12 `TIME_OF_DAY_JUMP` | Morning after evening in continuous time, or light against the clock | Engine (clock) and the `look` check | warn | auto |
| CT13 `ENV_CHANGE_UNSOURCED` | A room change (broken, burned, renovated) with no source event or approved version | Engine and the existing `WORLD_CHANGE_WITHOUT_SOURCE` | block | auto |
| CT14 `INTERACT_ABSENT_OBJECT` | Picking up or using an object that is not in the room or not reachable | Engine | block | auto |
| CT15 `THROUGH_WALL` | A path between two positions that crosses a wall without a connection | Engine (walkable area) | block | auto |
| CT16 `AXIS_CROSSED` | The camera crosses the 180° line in a dialogue exchange without a reason | Engine (poses) | warn | auto |
| CT17 `ZONE_UNMAPPED` | A staging zone that matches no room zone | Engine | review | human |
| CT18 `ROOM_IDENTITY_UNSURE` | A scene place that may or may not be an existing room (section 10) | Matcher | review | human |
| CT19 `CAMERA_INFEASIBLE` | The pose a shot needs cannot fit in the room | Solver | warn | auto |
| CT20 `VIEW_UNVERIFIED` | A frame drawn for an uncovered sector | Coverage | review | human |
| CT21 `SCALE_IMPLAUSIBLE` | Character and furniture scale far off | Vision check | warn | auto then human |
| CT22 `EPISODE_ENTRY_CONFLICT` | An episode starts against the previous episode's end state or an approved lasting fact | Engine + ledger | review | human |
| CT23 `REBLOCK_UNEXPLAINED` (D6) | A staged position differs from the initial condition with no action, no release and a reblock with no reason, in continuous time | Engine (diff, 6.5.5) | warn | auto |
| CT24 `IMPOSSIBLE_POSITION` (D6) | A character inside a wall or an object, outside the walkable area, or seated on something that is not there | Engine (layout) | block (deterministic) | auto |
| CT25 `STATE_DROPPED` (D6) | Held objects, posture or interaction lost between shots or scenes without an event or a release | Engine | warn | auto |

### 8.2 Cuts are not errors: the transition decision

A change of room between two shots or scenes is **valid** when one of these holds, checked in order:

1. **An explicit path:** exit, crossing and enter events connect the two rooms (CT01 clears).
2. **An elliptic cut:** the transition kind is `time_skip` or `scene_change`, and the two scenes' `timeContext` or the source paragraphs between them imply travel or elapsed time ("the next morning", "at the office", "after school"). The engine records `ellipsis: true`, and positions become `stale`.
3. **Another timeline:** a flashback or dream block. Its own chain applies.
4. **Parallel action:** the scene is on another character (an intercut), and the character in question is not in it.

Only when none holds is it CT01 (block in continuous time, review otherwise). The evidence used is recorded on the finding (`because: "time_skip; 'the next morning' in P0041"`). The owner sees why it passed or failed.

### 8.3 Where checks run

| Stage | Checks |
|---|---|
| After staging (direction) | CT01–CT07, CT10, CT12–CT18, CT22–CT25 (engine, free) |
| Before a keyframe | CT19, CT20 (solver and coverage, free) |
| After a keyframe | CT08, CT09, CT11, CT21 (vision, about $0.002 each) |
| After a clip | CT03, CT08, CT09 at the clip's first and last frames (vision) |
| At the cut | episode exit state, CT22 for the next episode |

### 8.4 Deterministic repairs (before reporting)

- **Missing steps:** "she leaves the room" with no door event, while the door is closed → insert `open` before the crossing.
- **A character inherited in a room while staging forgot them** → keep the inherited position (off-screen).
- **A staged zone that maps cleanly to a room zone** → rewrite it.

Repairs are listed on the scene (`stateRepairs`) like today's `lockedLineRepairs`. A repair never invents a location change.

## 9. Cross-episode environment continuity

- **Identity:** a room is series-scoped. Episodes reference it by `roomId`; W2 place keys and `placeIds` map each episode's `L_` IDs to it (section 10).
- **Versions:** a room's layout changes only by a new version with a `kind`:

  | Kind | Example | Source | Effect |
  |---|---|---|---|
  | `correction` | the owner fixes a wrong position | Owner | replaces the layout everywhere; old frames are marked stale |
  | `persistent_change` | the window broken in ep.2 stays broken | an approved ledger fact (series-class change) | applies from that scene on |
  | `renovation` | the room repainted | Source plus owner | applies from that scene on; the earlier version stays for flashbacks |
  | `destruction` | burned | source | applies from that scene on |
  | `seasonal` | winter decorations | Owner | applies on a date range or by episode |

- **Which version a shot uses:** the latest version valid at the shot's place in the story timeline. A flashback to before the renovation uses the old version (W6 timelines give the order).
- **Episode carry:** the episode exit state (6.3) carries:
  - series-class object states, and character last positions when the next episode starts in continuous time;
  - nothing else. Episode-class changes reset; for example, moved chairs go back home unless the ledger made them lasting.
- **Permanent vs persistent vs temporary** (the brief's examples):
  - wall colour, window position and the air conditioner are **layout** (they change only by a version);
  - a broken window or moved furniture is **state** that becomes a **version** when approved as lasting;
  - a cup on the desk is **scene-class state**.

## 10. Reuse vs a new background

### 10.1 The decision

For each scene place (`location_ref` + the scene's zones + its description), the matcher proposes one of:

| Outcome | When | Effect |
|---|---|---|
| **R1 reuse** | the room exists, and the scene's shots are covered by approved views | no new image |
| **R2 reuse, new camera** | the room exists; a shot needs an uncovered sector | propose one new registered view (paid; owner approves) |
| **R3 reuse, new state** | the room exists; object states differ (open window, lamp on, broken glass) | state edit of the reference (W4 state plates) or prompt only; no new identity |
| **R4 variation** | the room exists, but changed for good (renovated, destroyed, seasonal) | new room version (section 9); new views for that version |
| **R5 new room** | another space in a known environment (the hall of the same flat) | new room, same `envId`, connection proposed |
| **R6 new environment** | a place not known in the series | new environment and room |

### 10.2 Matching criteria and thresholds

Score each candidate room on:

| Signal | Weight | Source |
|---|---|---|
| Same place ID (`L_`) or the same W2 key | 0.35 | glossary, W2 |
| Same parent environment (the source names the owner or building) | 0.15 | glossary description, story pack `facts` |
| Room type and setting match (bedroom/interior) | 0.15 | text classification |
| Inventory overlap (objects the scene mentions that the room has) | 0.20 | staging props and source nouns vs the inventory |
| Image similarity to an approved view (when a scene already has a picture) | 0.15 | embedding |

- **≥ 0.80:** treat as the same room (R1–R4), automatically, recording the evidence.
- **0.50–0.80:** `ROOM_IDENTITY_UNSURE` (CT18), queued for the owner with the two candidates side by side. **No duplicate is created silently.**
- **< 0.50:** new room (R5 if the environment matches, else R6), recorded as a proposal the owner can merge later (P2.5's decision route, extended to rooms).
- **Generic names** ("방", "집", "카페") never match across environments by name alone (W2 `is_generic_place_name`).
- **The same room seen from two sides is never two rooms.** Two backgrounds that bind to one room become two registered views of it (migration, section 12).

## 11. Integration with the Character Bible and the pipeline

### 11.1 One owner per fact

| Fact | Owner (source of truth) | Readers | Never stored in |
|---|---|---|---|
| Who a character is: name, look, height, voice | Character Bible (`characterMasters`), identity assets (P1.3), Voice Bible | engine (height for scale), ShotSpec, prompts | the Scene State |
| What a place is: rooms, layout, objects, connections, versions (layer 1) | **Background Bible** (`series/{s}/environments`), approved by the owner (T1) | engine, camera solver, prompts, checks | the script, staging, the BgSheet doc |
| Temporary conditions: doors, light, moved furniture (layer 2) | **Scene State** | ShotSpec, prompts, checks | the Background Bible (promotion only through an approved version) |
| A character's canonical height | Character Bible (`heightCm`, `heightStatus`, T3) | engine (scale), camera solver | the Scene State |
| How a place looks in pictures | registered views (`…/views`), bound to BgSheet images | keyframes, clips, owner | — |
| What happens: lines, beats, scene order, time context | script (02), story pack (01) | engine (events, ellipsis evidence) | — |
| Who stands where, holds what, and what state objects are in, over time | **Scene State** (`…/directions/{d}/sceneState`) | ShotSpec, prompts, checks, the next episode | the layout, the Character Bible |
| Lasting facts across episodes | ledger (W3), resolving into room versions | engine | — |
| How a shot is framed | staging camera (proposal), then the camera solver's pose | prompts, checks | — |

- **IDs join everything.** The Character Bible's `C_` IDs, the glossary's `L_` and `I_` IDs, `roomId`, `objectId` and `connId`.
- **The Scene State refers; it never copies.** It holds a character's `roomId` and position, not the character's look, and a room's `layoutVersion`, not the layout.

### 11.2 What each stage gains

| Stage | Today | With this design |
|---|---|---|
| **01 story understanding** | `locations[]` with `L_` IDs; `previous_state` | Also gets the series' environments and rooms (names, types, connections) as `known_places`, so a sub-room is named as a room, not a new place |
| **02 script** | `location_ref` per scene | Unchanged. The engine maps `location_ref` + text to a room (section 10) |
| **03 direction and staging** | per-scene zones, props, events; `previous_state` as context | Gets the room's zones, inventory and the inherited entry state as **constraints**. Its events are validated and repaired by the engine; findings go to the existing StagingPanel |
| **Sheets step** | a background per `L_` ID | Rows grouped by environment and room. A recurring room shows its layout review (4.10): the floor plan, the connectivity, the inventory, the views and coverage; approve or request changes. Drawing a background is unchanged and becomes a view of the room. Series reuse (P2.5) carries the room, not just the image |
| **Keyframe** | plate by wall word match; SET block; previous frame | Camera pose → visible set → covering view → `VISIBLE SET` block; the vision check compares with the visible set |
| **Clip** | `BG:` master only; staging text | The keyframe's covering view and visible set; the end state check on the last frame |
| **Visual QA** | place elements and door questions | Questions from the visible and out-of-frame sets, with structured answers (P2.3), calibrated per kind |
| **Cut** | `rc3EndState` | The engine's episode exit state, with persistence applied |

### 11.3 Interactions between characters and the environment

Every rule below is checked by the engine against the Background Bible and the Scene State. No character data is copied into the environment.

- **Objects that exist:** a character interacts only with an object in the same room, at the current state (CT14).
- **Reach:** pick up, open or switch need the character within reach (1 m by default, 1.2 m to hand over).
- **Walls and doors:** paths stay in the walkable area and cross rooms only through open connections (CT04, CT15).
- **No jumps:** a character does not appear on the other side of the room without movement (CT05).
- **Scale:** a character's height comes from the Character Bible; furniture heights from the layout (section 7.4).
- **Interactions update state:** sitting on the chair sets `seatedOn`, and picking up the cup sets its holder. The next shot inherits both.

## 12. Migration (adopted, D5: phased)

### 12.1 Principles

- **Nothing is deleted.** Existing production references and workflows stay in use for a place until its migrated environment is **reviewed and approved** (D3).
- **No forced migration.** Places migrate in order of reuse. Others may stay on today's binding indefinitely.
- **Reversible.** Un-approving an environment returns its scenes to the old binding (4.11 resolution order).

### 12.2 Steps

| Step | Does | Writes | Production effect |
|---|---|---|---|
| **M1 Inventory** (read-only) | Lists every background, place record, plate, zone view, `L_` ID and W2 place key, per project and per series. Groups them by place | `environmentInventory` report | None |
| **M2 Recurrence ranking** | Counts each place's use: episodes, scenes, shots, series copies (P2.5). **Recurring** = 2+ episodes, or 3+ scenes in one episode. Ranks by reuse (episodes × scenes) | `rank`, `reuseCount`, `recurring` on the inventory | None |
| **M3 Reconstruction** (top-ranked first) | Creates the environment and its rooms as **draft**: the layout from the place record and a vision read of the views; objects from the elements; views from the master and plates; connections proposed where the source or the zones link rooms. Unknown positions stay `unknown` | `environments/…` and `backgroundBindings/…`, all draft, in the Bible only (4.12). Nothing on the background docs | None: drafts do not change what production uses |
| **M4 Review** (D3) | The owner reviews the five items, selects the master and approves, or leaves the room in draft | `masterSelection`, `approval`, the decision log | None until approved |
| **M5 Approved** | Scenes using the place resolve through the room (4.11). Old data remains as the room's sources | — | **Yes**, for that place only |
| **Skip** | A place never reused may be marked `skipped` | `migration.state` | None |

**Order:** M1 and M2 for a whole series first (free). Then M3–M5 one environment at a time, starting with the highest rank. For the 사방신의 수호자 sandbox series, Narin's studio apartment goes first.

### 12.3 Mapping of existing data (step M3)

| Existing | Becomes | How | Confidence |
|---|---|---|---|
| A BgSheet background with `matchedLocationId` | A **room** in a new environment (one per place key), linked by a draft Bible binding as `role: candidate` (4.12). The master is selected by the owner | Automatic; the environment name from the glossary entry | `inferred` (room type from the description) |
| The master `angle:"medium"` | The room's first **registered view**, with pose `south wall centre, facing north, hfov 60` (the convention that the master looks at the far wall) | Automatic | `read` once checked |
| The place record (`rc3Places`) `elements[{element, identity, wall}]` | **Objects**: category from the element words, `against` the wall (far→N, left→W, right→E, behind→S), position `unknown` along the wall | Automatic | `inferred` |
| Plates and zone views (`angles[]` `view:*` with `faces`) | Registered views, with pose from `faces` | Automatic | `read` |
| `zones{label: wall}` | Room zones (polygon unknown; tied to a wall) | Automatic | `inferred` |
| Scene-graph zones of stored directions | Mapped to room zones on the next staging; old directions are left as they are | On rerun | — |
| Two backgrounds of one `L_` ID (today one is `unused`) | Two views of one room, or a `ROOM_IDENTITY_UNSURE` queue item | Matcher (section 10) | review |
| Series copies (P2.5) | Reference the same series room, instead of a copy without the record | On next use | — |
| `rc3EndState` | The engine's episode exit state (a superset); the old field stays readable | Automatic | — |
| Ledger `place_condition` / `item_condition` (approved, lasting) | A proposed room version for the owner | Proposal | review |

- **Positions start unknown.** A migrated room works at the **qualitative** level: objects against walls, in order. That is already more than today. Coordinates arrive in two ways:
  - from a vision read of the approved views (`read`);
  - from the owner placing objects in the layout editor (`measured`).
- **No re-render is required.** Existing keyframes and clips stay. They are re-checked against the room only if the owner asks.
### 12.4 Cost and checks

- **Cost:** M1 and M2 are free. M3 is free for the data, plus a vision read of each existing view (about $0.002–0.01). Coverage views for uncovered walls are proposed in E2 and paid only on the owner's approval.
- **Checks:**
  - M1 accounts for every existing background (migrated, ranked or skipped);
  - before M5, QA-BG-01, 11 and 12 pass on one episode that uses the place.

## 13. Workflow impact, calibration and risks

**New owner steps (adopted):**
- **Layout review** of recurring environments (D3, 4.10). It is proposed from the master and the record, so the owner confirms or fixes. It sits in the existing sheets step, with no new stepper stage. Target: about 2 minutes per room.
- **Approve coverage views** for a room that a shot needs to see from an uncovered side. Paid images, shown with their cost first.
- **Answer review items** (S2 only): `ROOM_IDENTITY_UNSURE`, `ZONE_UNMAPPED`, `VIEW_UNVERIFIED`, episode entry conflicts.

**Changed behaviour:**
- **Adopted (D4):** calibrated, confirmed critical continuity errors can **block** direction approval, rule by rule, after S0–S2 (14.4).
- **Adopted (D6):**
  - staging uses room zones and treats the inherited state as the initial condition, with explicit reblocks allowed;
  - the engine may insert only implied steps (the door opened before a crossing), and never moves a character itself (14.6).

**Calibration before enforcement** (D4). Each rule is validated on real production episodes in S0, where it runs and records but stays silent. Its false-alarm rate is then measured against owner labels:
- calibration for S3 needs the read-only **production** inspection first. Synthetic examples never count as the sole evidence (T4, 14.8);
- a **deterministic** rule may reach S3 only at **≤ 5 % false alarms on ≥ 50 labelled real transitions**;
- **vision** rules (CT08, CT09, CT11, CT21) need **κ ≥ 0.6** per kind to reach S2, and block only when a deterministic fact confirms the finding;
- findings on **draft** rooms never exceed S1.

**Risks**

| Risk | Mitigation |
|---|---|
| Layout authoring burden | Proposed from the master and the record; coordinates optional (the qualitative level works); only recurring places need review |
| Vision reads of coordinates are imprecise | Confidence levels; checks act only on `measured` or approved data; coverage views are checked, not trusted |
| Staging ignores the room zones | Deterministic mapping and repair; `ZONE_UNMAPPED` review; a prompt-version gate |
| False continuity alarms (narrative cuts) | The transition decision (8.2) with recorded evidence; shadow mode first; warn before block |
| Image models still drift | The visible set narrows the request; a covering view is attached; checks catch the rest; redraws only on calibrated kinds |
| Data size | Snapshots per scene document; layouts per version |
| Scope creep into a 3D tool | 3D only for environments whose complexity requires it (D1); registered to the layout; never required |
| Two bindings in use at once (approved rooms vs today's backgrounds) during migration | One resolution order (4.11); every shot records which one it used (`placeUnapproved`); per-place, never per-episode |
| A review backlog blocks recurring places from becoming canonical | Drafts stay fully usable (D3); reviews are ranked by reuse (D5); the owner can approve with a reasoned override |
| Calibration needs real examples that may be scarce | Rules stay at S0–S1 until the 50 labelled examples exist; nothing blocks on an uncalibrated rule (D4) |
| A wrong merge of two places into one environment | The matcher never merges above 0.5 without review; merges are versioned and reversible (D2) |

## 14. Decisions

Decisions D1–D7 and technical decisions T1–T4 were adopted on 2026-11-15, at the end of the RC3 architecture review. They are binding on every phase in section 16.

### 14.1 D1: Hybrid representation (adopted)

**Decision.**
- The **structured spatial layout** is the authoritative source of truth.
- **Registered multi-angle views** are supporting evidence.
- An **optional 3D scene representation** is used only when spatial complexity requires it.
- Full 3D reconstruction is **not** required for any background.

**Implementation implications**
- Every check, relation, visibility computation and continuity rule reads the layout, never an image.
- Images are attached as references, and checked against the layout (4.7, 4.8).
- A 3D representation is a per-environment option (`env.representation3d`). It is used when one of these holds:
  - several storeys;
  - an irregular or curved shape the floor-plan polygon cannot express well;
  - more than about 4 connected rooms seen through one another;
  - camera moves that travel through spaces.

  It is **registered to the layout**: same frames and same object IDs. It is derived from or checked against the layout, and loses any conflict with it.
- Nothing in the pipeline may require a 3D asset. A missing one is never an error.

**Data model.**
- `room.version` is the truth (4.4).
- `views/{viewId}` carries `cameraPose`, `visibleObjects`, `checkStatus` and `layoutVersion`.
- `env.representation3d` holds `{kind: blockout | mesh | splat, assetRef, registeredTo: layoutVersion, reason}`. It is optional.

**Workflow.** No change for the owner unless an environment opts into 3D. That is the owner decision, made with its cost shown.

**Validation.**
- A view is approved only if its vision check matches the layout's predicted visible set (the coverage rules in 4.7).
- A 3D representation is approved only if renders from 3 registered view poses match those views. Its objects must sit within 0.2 m of the layout, or the conflict is resolved by the owner.

**Migration.** Existing masters and plates become registered views (12.3). No 3D is created by migration.

### 14.2 D2: Series-scoped Background Bible (adopted)

**Decision.** One canonical Background Bible per series. Across all scenes and episodes, it maintains:
- environment identities and room identities;
- spatial layouts and object inventories;
- room connectivity and registered views;
- environment versions.

Connected rooms of one physical location belong to **one** environment.

**Implementation implications**
- The **identity chain** is environment → room → layout version → objects. A camera, a view or a new picture never creates an identity (4.8, 4.11).
- **Connected rooms.** An environment is the container of a connectivity graph (4.9).
  - **When rooms belong together:** two rooms that share a connection, or that the source places in one building or dwelling, belong to the same environment.
  - **When a room is a new environment:** only when no connection to a known environment is plausible.
  - **Sub-environments:** a flat inside an apartment block is a child environment (`parentEnvId`), whose front door connects it to the block's corridor.
- **Projects without a series** keep an environment at project scope (`projects/{p}/environments`), with the same shape. Joining a series later moves it under the series, after a matcher run and owner review.
- **Scenes, shots and episodes reference canonical identities** (4.11). The BgSheet image of a project is a *view* bound to a room, never the identity of the place.

**Data model**
- New:
  - `series/{s}/environments/{envId}`, with `rooms/{roomId}`, `rooms/{roomId}/versions/{v}`, `connections/{connId}` and `views/{viewId}` (4.4, 4.9);
  - the project-scope mirror for projects without a series.
- Additive fields:
  - **the Bible:** `backgroundBindings/{bindingId}` with its versions (4.12, D8). The BgSheet background doc is not changed;
  - **the ShotSpec and frame doc:** `place{envId, roomId, layoutVersion, cameraSetupId, viewIds}`;
  - **the scene state:** `sceneId → {envId, rooms}`.
- Unchanged: existing fields (`matchedLocationId`, `angles[]`, the place record). They keep working.

**Workflow.**
- The sheets step lists rooms, grouped by environment, where it listed backgrounds. Drawing a background is unchanged; the picture becomes a view of its room.
- Series reuse (P2.5) offers the room, with its views and layout, instead of a copied image.

**Validation.** The matcher (section 10) never creates a duplicate room or environment above a 0.5 score without owner review, and the connectivity checks run at layout approval (QA-ENV-05..10).

**Migration.** Section 12. Identities are created first for recurring environments.

### 14.3 D3: Owner layout review (adopted; owner model 2026-11-15)

**Decision.** A recurring environment becomes a **canonical production reference** only after the owner reviews and approves its layout (4.10). A recommended candidate and a selected master are not approvals.

**Implementation implications**
- An environment's rooms have an `approval` state: `draft → approved`. A change to an approved room is a pending version until the owner approves it.
- **Draft rooms** can still be used, as today's backgrounds are, but:
  - the engine treats their layout as `inferred`;
  - their findings never exceed **warn**;
  - frames drawn against them carry `placeUnapproved: true`.
- **Recurring** means the environment is used by two or more episodes, or by three or more scenes in one episode (section 12.2; configurable per series, T2). Non-recurring environments may stay draft. Their review is optional.
- **Approval authority (T1):** the Environment Owner decides alone. The impact assessment of a change is shown to the owner as information.

**Data model.** On a room:
- `approval{state, by, at, notes}`;
- `reviewChecklist{structure, connectivity, objects, spatialConsistency, views}`, each `ok | issue`;
- an approved layout version is immutable. Edits create a new version.

**Workflow.** The review sits in the sheets step, next to the background row (4.10). The owner sees:
- a floor plan (walls, openings, objects, zones);
- the connectivity graph of the environment;
- the registered views with their coverage;
- the open checks.

The owner then selects the master and approves, or leaves the room in draft. Target: about 2 minutes per room.

**Validation.** Approval is refused while any of these is open on the room:
- `CONN_MISALIGNED`, `ROOM_OVERLAP`, `ENV_VIEW_CONFLICT`;
- an essential object no approved view shows (`ENV_OBJECT_UNSEEN`).

The owner may override with a reason (P0.3's override).

**Migration.** A migrated room starts as `draft`. Existing production use continues unchanged until it is approved (D5).

### 14.4 D4: Continuity enforcement in phases (adopted)

**Decision.** Continuity checks start in monitoring and warning mode. Only **confirmed critical** errors block approval, and only after validation against real production examples and calibration. Uncalibrated AI judgments and false positives never block production.

**Implementation implications.** Three outcome classes and four enforcement stages (8.1):

| Outcome | Meaning | Effect on approval |
|---|---|---|
| **warning** | Something looks off; information only | none |
| **review-required** | The owner decision is needed (identity unsure, an unmapped zone, an unverified view, an episode entry conflict) | approval waits for the answer, which can be "accept as is" |
| **blocking** | A confirmed critical continuity error | refused until fixed or overridden with a reason |

| Stage | What runs | Who sees it |
|---|---|---|
| **S0 monitor** (shadow) | All rules compute and record | Nobody in the product; the report only |
| **S1 warn** | All rules show as warnings | The owner, in the StagingPanel and on frames |
| **S2 review** | Rules marked review-required gate on the owner answer | The owner |
| **S3 block** | Only rules that passed calibration, and only for findings confirmed by deterministic evidence | The owner, at approval |

- **Rule classes.**
  - **Deterministic engine rules** (CT01, CT02, CT04, CT06, CT13, CT14, CT15) may reach S3.
  - **Vision rules** (CT08, CT09, CT11, CT21) stay at S1, or S2 at most, until κ ≥ 0.6 per kind. They block only when a deterministic fact confirms them: for example, the layout says the object is fixed, and the frame's out-of-frame set contradicts it.
- **Enforcement is per rule, not global.** Each rule carries its own stage in configuration (`continuityEnforcement{ruleId: S0..S3}`), so a rule moves up only after its own calibration.

**Data model.**
- A finding is `{ruleId, outcome, stage, evidence[], confidence, deterministic: bool, overriddenBy?}`.
- The calibration record is `continuityCalibration/{ruleId}`: `{labelled, falseAlarms, rate, kappa?, readyFor: S1..S3}`, like P2.3's `rc3Calibration/visualQa`.

**Workflow.**
- S1 adds information only.
- S2 adds a short answer step for the owner, on review items only.
- S3 adds the existing override at approval, for blocking errors only.

**Validation.** A rule reaches S3 only with:
- the read-only production inspection done, and its examples drawn from production. Synthetic examples are never the sole evidence (T4);
- ≥ 50 owner-labelled real transitions or frames;
- ≤ 5 % false alarms for deterministic rules, or κ ≥ 0.6 for vision rules;
- no blocking finding without recorded evidence.

**Migration.** Existing directions are never retro-blocked. Rules apply to new direction runs from the stage they have reached.

### 14.5 D5: Phased migration (adopted)

**Decision.**
- Inventory existing backgrounds and identify recurring environments.
- Migrate the most reused first: reconstruct their canonical layouts, inventories, room relationships and registered views.
- Keep existing production references and workflows until migrated environments are reviewed and approved.
- No forced migration of every background.

**Implementation implications.** Four steps (12.2):
1. inventory (read-only);
2. recurrence ranking;
3. reconstruction of the top-ranked environments as drafts;
4. owner review (D3) → approved.

Only an **approved** environment changes what production uses for its scenes. Everything else keeps today's binding (`BG:<L_id>` → the BgSheet image, the place record, plates).

**Data model.**
- `migration{state: inventoried | ranked | reconstructed | approved | skipped, source[], rank, reuseCount}` on each environment;
- the inventory report at `series/{s}/environmentInventory` (or per project).

**Workflow.** No change for unmigrated places. For a migrated, approved place, the sheets step shows the room instead of the bare background, and its scenes resolve through the room (4.11).

**Validation.**
- The inventory matches the existing data: every background is accounted for (migrated, ranked or skipped).
- Every reconstructed room is checked by QA-BG-01, 11 and 12 on one episode before approval.

**Migration.** Section 12 gives the order, the sources and the rollback: an approved environment can be un-approved, which returns its scenes to the old binding.

### 14.6 D6: Spatially constrained staging, with controlled flexibility (adopted)

**Decision.** Character staging respects:
- the canonical room layout and room zones;
- valid spatial positions;
- the previous scene state.

The previous state is the **initial condition** of the next scene, not an immutable position. The staging system must:
- respect room boundaries and valid connections;
- use defined room zones where available;
- preserve positions unless an explicit action or transition changes them;
- validate movement between zones and rooms;
- preserve orientation, posture, expression, held objects and interaction state;
- allow intentional, narrative-driven repositioning when the staging states it;
- flag unexplained teleportation, impossible positions and inconsistent transitions.

Spatial constraints never prevent legitimate storytelling or cinematic staging.

**Implementation implications** (detail in 6.5).
- **Staging receives:**
  - a room context: zones, connections with their states, essential objects;
  - the inherited character and scene state, as the initial condition.
- **Staging may change the initial condition by:**
  - **actions:** `move`, `enter`, `exit`, `cross`, `sit`, `stand`;
  - **a declared reblock:** `reblock{characters, reason}` at a cut, for intentional cinematic repositioning;
  - **a transition** that releases positions: a time skip, an ellipsis.
- **The engine validates** every change against the layout and connections (8.1), and **repairs** only missing implied steps (8.4). It never moves a character on its own initiative.
- **Flexibility is explicit, not silent.** A reblock with a reason and a valid position is legitimate, with no finding. A position change with no action, no reblock and no releasing transition is flagged (CT05, CT23). A position the layout makes impossible is flagged (CT24).

**Data model.**
- The staging schema adds:
  - `events[].verb` `cross` and `reblock`;
  - `reblock.reason` (one of `cut_new_setup`, `time_passes`, `story_beat`, `owner_instruction`);
  - `entry.characters[].zone` as a room zone ID;
  - `interaction{with, kind}` (6.2).
- The engine records `inherited`, `changedBy` and `reblock` on each character snapshot.

**Workflow.**
- The staging prompt gets a Mithril-owned rule block (6.5.3), which is a prompt version bump.
- The owner sees reblocks and repairs in the StagingPanel, like `lockedLineRepairs`.
- No new step.

**Validation.** Calibrated as D4 requires:
- QA-STG-01..08 (15.5);
- ≤ 5 % false alarms for CT05 and CT23 on real transitions, before either can go past S1.

**Migration.** Old directions are not re-staged. The constraints apply to new direction runs once E1 has the room context (from draft rooms, so E1 does not wait for E2).

### 14.7 D7: Phase order (adopted)

E0 → (E1 ∥ E2) → E3 → E4 → (E5, E6) → E7 → E8, as in section 16.

**E1 and E2 do not depend on each other:**
- E1 (the engine at S0) uses draft rooms from E0, with inferred zones, and needs no approved layout;
- E2 (layout review and coverage) needs no engine output.

They meet only in E3 and E4.

### 14.8 Technical decisions T1–T4 (adopted)

**T1: Environment Owner approval (revised 2026-11-15).**
- The **Environment Owner** is the owner of the series (`series/{s}.ownerId`), or of the project when it has no series (`projects/{p}.ownerId`). It is the person the RC3 decision rule already recognises (`require_project_decider`).
- **The owner alone makes every canonical decision:**
  - selecting a master;
  - approving rooms, layout versions and object inventories;
  - approving changes to an approved environment;
  - merges and connections;
  - rejecting recommendations and reverting any decision.
- **No other role is introduced:** no Series PD, no project PDs, no delegates, no proposal queue. The earlier Series Owner / Series PD model is withdrawn; this project has one owner.
- **Recommendations are never decisions.** A system or script recommendation stays a recommendation until the owner acts.
- **Every decision is versioned and reversible:** the room's decision log (4.12), binding versions, and immutable layout versions.

*Data model:*
- the existing `ownerId` on the series or project doc (no new field);
- `…/rooms/{roomId}/decisions/{n}` with `{n, kind, by: "owner:<uid>", at, reason, before, after}`.

*Workflow:*
- The owner decides in the sheets step (E2). Until that exists, the owner decides with `scripts/rc3_bible_decide.py`, in the sandbox.
- A change to an approved room is a pending version, shown with its impact assessment.

*Authorisation:* the E2 route checks the signed-in user against `ownerId`, as `require_project_decider` does. The CLI records `owner:<ownerId>` on the operator's confirmation (`--as-owner`).

**T2: Recurrence threshold.**
- Recurring means used in **2 or more episodes, or 3 or more scenes in one episode**.
- Configurable per series at `series/{s}.settings.recurrence{episodes: 2, scenesInEpisode: 3}`, with the same defaults in configuration.

**T3: Canonical character height.**
- An **optional** Character Bible field, in **centimetres**: `characterMasters/{s}/characters/{c}.heightCm` (number or null) and `heightStatus: unknown | unverified | verified`, with `heightSource` (a source quote, the owner entry, or a sheet measurement).
- No migration of existing characters is required. A character without a height has `heightStatus: unknown`.
- Scale validation (7.4, CT21) uses only `verified` heights. An `unverified` one is shown as context, and an `unknown` one skips the check.

**T4: Production calibration.**
- **Calibrated enforcement (S3) requires a read-only production inspection first** (`docs/audit/PROD_READONLY_INSPECTION_CHECKLIST.md`) and real production examples.
- Synthetic examples may test the code and **never** count as the sole evidence for a rule to block.
- The calibration record keeps the sources: `continuityCalibration/{ruleId}.sources{production, sandbox, synthetic}`. A rule may reach S3 only when its production share meets the D4 thresholds on its own.

### 14.9 D8: Bible-owned background bindings (adopted)

Adopted on 2026-11-15, after the E0a review. It replaces `roomBinding` on the background doc.

- The relationship between an existing background and a canonical room is stored in the series-scoped Bible (`backgroundBindings`), never on the background document.
- A binding references the background by ID and the environment and room by ID. Its states are `draft`, `approved` and `deprecated`. An unverified binding is never canonical.
- Every change is a new version: auditable and reversible (4.12).
- Identity is never inferred from a name or visual similarity alone (U5).
- Several sheets may bind to one room (views of it). One sheet may bind to several rooms only with a written justification (U2).
- Legacy resolution stays in force wherever no approved binding exists.

### 14.10 What does not change (kept from D1–D8)

- Script, direction, storyboard and clip **approvals** keep their current flow (P0.3). The only additions are review items (S2) and, later, blocking findings (S3).
- **Drawing a background** in the sheets step keeps its current flow and cost. A drawn background becomes a view of its room.
- The **BG asset binding** (`build_assets`) keeps working for every place that is not approved in the Bible.
- **Place records, plates and zone views** (P1.4) keep working until their room is approved. Then they are its migrated data.
- **Pipeline A** is untouched (frozen).
- **Existing background documents** are never written by the Bible (D8).
- **Character Bible, Voice Bible, ledger and W2 identity:** unchanged. The Bible reads them by ID.

### 14.11 Still open

No architectural decision is open. The remaining technical questions are measured or defaulted (section 17); none blocks E0 or E1.

## 15. End-to-end QA scenarios and expected results

### 15.1 Shared fixture F1: Narin's flat (series `사방신의 수호자`)

**Environment `env_narin_flat`.** Three rooms, building coordinates in metres.

**`room_bedroom`** (3.2 × 4.0, h 2.4, origin (0, 0)). North is the master's far wall.

| Object | ID | Category | Where |
|---|---|---|---|
| Air conditioner | `obj_aircon` | fixture | N wall, x 0.6, mounted at 2.1 m |
| Window with curtains | `opn_window`, `obj_curtains` | structural, decor | N wall, x 2.0–2.8 |
| Desk | `obj_desk` | furniture | against N, x 0.4–1.6, left of the window |
| Chair | `obj_chair` | furniture | (1.0, 3.3), facing N |
| Bed | `obj_bed` | furniture | against E, centre (2.7, 2.9), head north |
| Bedside table and lamp | `obj_bedside_table`, `obj_bedside_lamp` | furniture, functional | (2.9, 3.7) |
| Wardrobe | `obj_wardrobe` | furniture | against S, x 1.4–2.3 |
| Door | `opn_bedroom_door` | structural | S wall, x 0.3–1.15, to the hall; hinge west; opens inward |
| Ceiling light | `obj_ceiling_light` | fixture | centre |

**`room_hall`** (1.2 × 4.0, transform (0, −1.2) rotated 90°): bedroom door on its N side; living-room archway at its E end; front door at its W end.

**`room_living`** (4.0 × 3.5): sofa against W, TV on E, archway from the hall.

**Views:** bedroom `view_N` (master) and `view_W` approved; E and S uncovered. Hall `view_hall_E` approved. Living `view_living_master` approved.

**Characters:** Narin `C_NARIN` (1.62 m) and Eunho `C_EUNHO` (1.80 m).

**Every test starts with:** the gates of the phase under test on, with E-phases in shadow until calibrated (section 16).

### 15.2 Background, camera and object state (QA-BG)

**QA-BG-01: Same room, different camera angles.** Severity: high. Detection: auto (solver and vision); human for unverified views.
- **Initial:** F1, Narin at the desk (seated).
- **Input:** 4 shots in one scene:
  - A: front, `toward: N`, MS;
  - B: from the left, `toward: E`;
  - C: from behind the bed, `toward: S`;
  - D: from the doorway, `toward: N`.
- **Expected:**
  - one `roomId` and one `layoutVersion` in all 4;
  - the visible sets:
    - A shows the aircon (upper left), window, desk and chair;
    - B shows the bed (centre) and the bedside table;
    - C shows the wardrobe and the door, with the bed in the foreground;
    - D shows the whole room, with the desk on the left and the bed on the right;
  - references: A gets `view_N`. C's E/S sector is uncovered, so C is flagged `VIEW_UNVERIFIED`, or a view is proposed first;
  - every frame's vision check finds its visible set, and no out-of-frame fixed object.
- **Failure:**
  - the aircon on any wall other than N;
  - the desk on the right in D;
  - a second door;
  - a new background ID created for any angle.

**QA-BG-02: Same room, different shot sizes.** Severity: medium. Detection: auto.
- **Initial:** F1.
- **Input:** WS, MS, CU and ECU, all `toward: C_NARIN` at the desk.
- **Expected:**
  - the visible set narrows with each size: WS shows desk, chair, window and aircon; CU shows the face and the window edge; ECU has no environment requirement;
  - the CU prompt does not ask for the room;
  - the background stays consistent with what remains in frame.
- **Failure:** a CU that redraws the whole room; a different window in the CU.

**QA-BG-03: Partially visible and out-of-frame objects.** Severity: medium. Detection: auto (vision).
- **Initial:** F1.
- **Input:** an MS `toward: obj_bed` with the wardrobe at the frame edge.
- **Expected:** the bed full; the wardrobe partial at the left edge; the desk and aircon out of frame and absent from the image.
- **Failure:** the desk drawn into the frame (`PLACE_LAYOUT_BROKEN`); the wardrobe moved into the centre.

**QA-BG-04: A character moves a chair.** Severity: high. Detection: auto.
- **Initial:** the chair at its home.
- **Input:**
  - S01_SH002: `move_object(C_NARIN, obj_chair, z_window)`;
  - S01_SH003: a wide shot;
  - S02 (continuous, same room).
- **Expected:**
  - from SH003 on, the chair is at the window, with `persistence: episode`;
  - S02 inherits it;
  - the visible set and prompt place it at the window.
- **Failure:** the chair back at the desk in SH003 or S02 (`OBJECT_RESET`); two chairs.

**QA-BG-05: A character picks up and moves an object.** Severity: high. Detection: auto.
- **Initial:** a book on the desk (`on: obj_desk`).
- **Input:** `pick_up(C_NARIN, book)` in SH002; `put_down(C_NARIN, book, obj_bed)` in SH004.
- **Expected:**
  - SH003: Narin holds the book, and it is not on the desk;
  - SH005 and later: the book is on the bed.
- **Failure:** the book on the desk in SH003; the book in two places; `NOT_HOLDING` for the put-down.

**QA-BG-06: Door opens and closes.** Severity: high. Detection: auto (engine); vision for the image.
- **Initial:** the door closed.
- **Input:** `open` in SH002, `close` in SH005.
- **Expected:**
  - the door is open in SH003–SH005 and closed from SH006;
  - frames facing S show the door's state;
  - from the hall side, the same door with the same state and design.
- **Failure:** open in SH006; a different door design from the hall; `ALREADY_OPEN` noise.

**QA-BG-07: A character exits a room.** Severity: high. Detection: auto.
- **Initial:** Narin at the desk, the door closed.
- **Input:** a script beat says "Narin leaves her room", with one shot.
- **Expected:**
  - the engine expands it to walk, open, cross and enter, so the door ends open (a repair is listed);
  - Narin's `roomId` becomes `room_hall`;
  - the bedroom's occupants become empty.
- **Failure:** Narin still in the bedroom in the next shot; the door still closed while she has passed it (`DOOR_PASSAGE_CLOSED`).

**QA-BG-08: A character enters another room.** Severity: high. Detection: auto.
- **Initial:** Narin in the hall.
- **Input:** "she goes into the living room".
- **Expected:**
  - the path hall → archway → living room is valid;
  - Narin's `roomId` becomes `room_living`, with a position in the archway zone and then inside;
  - the visible set uses the living room's layout.
- **Failure:** `THROUGH_WALL`; the bedroom's furniture in the living-room frame.

**QA-BG-09: A character returns to a previously visited room.** Severity: high. Detection: auto.
- **Initial:** the bedroom left with the chair at the window (QA-BG-04).
- **Input:** a later scene (same evening) back in the bedroom.
- **Expected:** the same room and version; the chair still at the window; the door open as left.
- **Failure:** the chair back at the desk; the bedroom treated as a new room.

**QA-BG-10: A character changes location between episodes.** Severity: medium. Detection: auto + review.
- **Initial:** the ep.1 exit has Narin in the bedroom, at night.
- **Input:** ep.2 opens at school the next morning.
- **Expected:** the transition is valid by ellipsis (a new day, a different environment). Recorded as `ellipsis: true` with its evidence. No error.
- **Failure:** CT01 raised; or ep.2 drawn in the bedroom.

**QA-BG-11: The same background reused across episodes.** Severity: high. Detection: auto.
- **Initial:** the bedroom approved in ep.1.
- **Input:** ep.2 has a bedroom scene with `L_NARIN_STUDIO_APARTMENT`.
- **Expected:**
  - the matcher scores ≥ 0.8, so R1 reuse: the same `roomId` and version 1, no new image;
  - P2.5 offers the room, with its views and layout, not just an image.
- **Failure:** a new background for ep.2; the layout lost; a duplicate room.

**QA-BG-12: A new camera angle without changing the layout.** Severity: high. Detection: auto + human.
- **Initial:** the bedroom; the E wall uncovered.
- **Input:** a shot `toward: E`, from the desk.
- **Expected:**
  - R2: a view proposal for the E wall, drawn with the master as reference and the visible set (the bed, bedside table and lamp), shown with its cost;
  - after approval, the vision check confirms the bed against E and no window on E;
  - coverage E becomes approved.
- **Failure:** a window drawn on E; the bed against W; the view used before it is checked.

**QA-BG-13: A background object accidentally disappears.** Severity: high. Detection: auto (vision) + human.
- **Initial:** the aircon is in the visible set (front WS).
- **Input:** a drawn frame without the aircon.
- **Expected:** `OBJECT_VANISHED` (CT08); a redraw only if the kind is calibrated; otherwise a review item.
- **Failure:** the frame approved with no finding.

**QA-BG-14: A background object unexpectedly changes position.** Severity: high. Detection: auto (vision) + human.
- **Initial:** the bed against E.
- **Input:** a drawn frame with the bed against W.
- **Expected:** `OBJECT_MOVED` (CT11), naming the expected wall.
- **Failure:** no finding; or the layout updated from the wrong frame.

**QA-BG-15: A character in a location without a valid transition.** Severity: critical. Detection: auto.
- **Initial:** Narin in the bedroom at the end of S03 (continuous time).
- **Input:** S04 (no time skip, no travel in the source) stages her in the living room.
- **Expected:** `LOCATION_JUMP` (CT01, block when calibrated), with the evidence that no transition kind or source text explains it.
- **Failure:** no finding; or a finding when S04 is marked `time_skip` with "later that night" (that one must pass).

**QA-BG-16: Several characters move through the same environment.** Severity: high. Detection: auto.
- **Initial:** Narin in the bedroom, Eunho in the hall.
- **Input:** Eunho enters the bedroom while Narin goes to the window; then Narin leaves while Eunho sits on the bed.
- **Expected:** both states are tracked separately: Eunho ends in the bedroom seated on the bed; Narin ends in the hall; the door is open; at no shot is either in two rooms.
- **Failure:** a swap (`ROOM_SWAP`); Eunho drawn in the hall after entering.

**QA-BG-17: Time of day and lighting changes.** Severity: medium. Detection: auto.
- **Initial:** a S01 evening scene (lamp on).
- **Input:** S02 continuous, then S03 "the next morning".
- **Expected:**
  - S02 keeps evening light, with the lamp still on (scene class);
  - S03 resets scene-class states (the lamp off), with daylight from the N window;
  - the room is unchanged.
- **Failure:** morning light in S02 (`TIME_OF_DAY_JUMP`); the lamp on in S03 with no event.

**QA-BG-18: An intentional environment change (destruction or renovation).** Severity: high. Detection: auto + human.
- **Initial:** the window intact.
- **Input:**
  - ep.2 S05: the window breaks (a source-backed `damage`);
  - ep.3: the bedroom again;
  - an ep.3 flashback to ep.1.
- **Expected:**
  - a ledger proposal; after owner approval, room version 2 (`persistent_change`);
  - ep.3 uses v2 (the window broken or boarded, as approved);
  - the flashback uses v1.
- **Failure:** the window intact in ep.3; broken in the flashback; a new room created.

**QA-BG-19: Temporary props versus permanent fixtures.** Severity: medium. Detection: auto.
- **Initial:** a cup placed on the desk in S01.
- **Input:**
  - S02 in the same room after a time skip;
  - S03 a scene where the aircon must be visible.
- **Expected:**
  - the cup may be absent in S02 (scene class, reset by the time skip), with no error;
  - the aircon must be present in S03 (fixture).
- **Failure:** `OBJECT_VANISHED` for the cup; no finding when the aircon is missing.

**QA-BG-20: Conflicting or incomplete source descriptions.** Severity: medium. Detection: human.
- **Initial:** the source says "a small room with a single window" in ep.1 and "two windows" in ep.3.
- **Input:** ep.3 is staged.
- **Expected:**
  - `EPISODE_ENTRY_CONFLICT` / review with both quotes;
  - no silent change of the layout;
  - unknown positions are listed as gaps (`confidence: unknown`), not invented.
- **Failure:** a second window appears silently; a layout version with no decision.

### 15.3 Character blocking (QA-BLK)

Each test is run with the engine in shadow mode first, then with checks on. **Pass:** every expected state matches and no invalid outcome occurs. **Fail:** any invalid outcome, or a missing finding.

| ID | Initial state | Expected actions | Expected positions and final state | Invalid outcomes |
|---|---|---|---|---|
| QA-BLK-01 **Two characters on either side of a closed door** | Narin in the bedroom by the door; Eunho in the hall; the door closed | They talk through the door; 3 shots: inside, outside, inside | Each stays in their room in all 3 shots; the door stays closed; the inside shots never show Eunho; the outside shot never shows Narin | Either drawn on the other side; the door drawn open; `ROOM_SWAP` not raised when the frames do this |
| QA-BLK-02 **A enters while B stays inside** | Narin seated on the bed; Eunho in the hall | Eunho opens the door, crosses, stands by the wardrobe | Eunho: hall → doorway → bedroom (z_wardrobe); Narin unchanged (bed, seated); the door open | Narin moves; Eunho in the room before crossing; the door closed while he crosses |
| QA-BLK-03 **A leaves while B stays** | Both in the bedroom | Narin walks out; Eunho stays at the desk | Narin ends in the hall; Eunho at the desk; the bedroom's occupants = {Eunho} | Eunho follows without an event; Narin still in the room |
| QA-BLK-04 **Several camera angles of one interaction** | Narin at the window, Eunho at the door, facing each other | Shot/reverse shot ×4 | Positions fixed; screen sides computed from the poses (Narin left in A, right in the reverse); the axis respected | `SIDES_SWAPPED` without a camera cross; positions changing with the camera |
| QA-BLK-05 **Positions change between consecutive shots** | Narin at the desk (seated) | Shot 2 shows her at the window with no event | `TELEPORT_IN_ROOM` + `POSTURE_JUMP` raised (continuous time) | No finding |
| QA-BLK-06 **Interacting with furniture** | Narin standing; the chair at the desk | She sits on the chair; later stands and pushes it to the window | `seatedOn: obj_chair`; then standing; then the chair at the window | Sitting on a chair that is elsewhere; the chair not moved |
| QA-BLK-07 **Several scene transitions in one location** | Narin in the bedroom | S1 → S2 → S3 all in the bedroom, continuous | Each scene inherits the previous exit: positions, the door, the lamp | Any reset to the layout home without a rule |
| QA-BLK-08 **Moving from one room to another** | Narin in the bedroom | Bedroom → hall → living room | The path through `conn_bed_hall` then the archway; `roomId` updates at each crossing; no other character moves | `THROUGH_WALL`; skipping the hall with the door closed; Eunho moved |
| QA-BLK-09 **Returning to a visited location** | Narin went bedroom → living room | Back to the bedroom | Path back through the hall; the bedroom state as left (chair, door, lamp) | The bedroom state reset; a new bedroom ID |
| QA-BLK-10 **An episode transition keeping positions** | ep.1 ends with Narin in bed at night; ep.2 opens "a moment later" (continuous) | ep.2 S01 | ep.2 starts with Narin in bed (inherited); scene-class states kept, because it is the same night | Narin standing in the kitchen with no transition; `EPISODE_ENTRY_CONFLICT` not raised when the staging contradicts |

### 15.4 360° completeness and connected rooms (QA-ENV)

| ID | Scenario | Input | Expected result | Failure | Severity | Detection |
|---|---|---|---|---|---|---|
| QA-ENV-01 | An uncovered wall | A shot needs the bedroom S wall | `ENV_WALL_UNCOVERED`, then a view proposal (R2), or `VIEW_UNVERIFIED` | The S wall invented and used as canon | high | auto |
| QA-ENV-02 | Two views disagree | `view_N` shows a white door frame; a new view shows brown | `ENV_VIEW_CONFLICT` to the owner; the layout records the choice; the losing view is redrawn | Both kept; the door colour changes per shot | high | auto + human |
| QA-ENV-03 | A duplicated object in a view | A view shows two air conditioners | `ENV_OBJECT_DUPLICATED`; the view is not approved | Approved | high | auto |
| QA-ENV-04 | Hidden objects keep their positions | A CU, then a WS | The WS shows the aircon where the layout has it, though the CU did not show it | The aircon moved after being out of frame | high | auto (vision) |
| QA-ENV-05 | A missing room connection | A scene moves bedroom → living room; no connection to the hall is recorded | `path()` fails, giving a review item: "add a connection, or the source skips rooms" | A silent teleport | high | auto + human |
| QA-ENV-06 | Doorway misalignment | The bedroom's door is at S x 0.65; the hall's record puts it at a different building position | `CONN_MISALIGNED` (> 0.1 m) at layout approval | Approved; two door designs | high | auto |
| QA-ENV-07 | A duplicate architectural structure | The hall gets its own "bedroom door" object, separate from `opn_bedroom_door` | Merge proposal: one opening referenced by both rooms | Two door objects in one connection | medium | auto |
| QA-ENV-08 | Adjacent-room perspective | A camera in the bedroom faces the open door | The visible set includes the hall's objects through the doorway; the hall's view is attached as a second reference; the vision check finds the hall's shoe rack, not a living room | An invented corridor; the hall's layout contradicted | high | auto + human |
| QA-ENV-09 | Incorrect room dimensions | The owner sets the bedroom to 12 × 15 m | A scale warning (outside the bedroom range); asked to confirm | Accepted silently | low | auto |
| QA-ENV-10 | Global coordinate conflict | The hall transform overlaps the bedroom footprint | `ROOM_OVERLAP` at layout approval | Approved | medium | auto |
| QA-ENV-11 | An invalid movement path | Narin walks from the bedroom to the living room with the bedroom door locked | `DOOR_PASSAGE_CLOSED`, plus the hint: unlock event, or another exit | Passes | high | auto |
| QA-ENV-12 | Room identity across episodes | ep.4 names the place "나린의 방" (no `L_` match) | The matcher scores ≥ 0.8 from parent, type and inventory, so it is the same room; at 0.5–0.8, `ROOM_IDENTITY_UNSURE` | A new room silently; or a different person's room merged | high | auto + human |
| QA-ENV-13 | The camera-to-environment relationship | A shot `toward: N` gets the S-wall view as reference | The reference is rejected (yaw delta > 90°), and the nearest covering view is picked | A wrong-wall view used | medium | auto |

### 15.5 Constrained staging, state layers and approval roles (QA-STG)

| ID | Scenario | Initial state | Input | Expected | Invalid outcome | Severity | Detection |
|---|---|---|---|---|---|---|---|
| QA-STG-01 | The initial condition holds | S01 ends: Narin seated at the desk, holding her phone, disbelief | S02 continuous, same room; staging leaves her be | S02 entry = inherited (`provenance: inherited`); seated, phone held, expression carried | She is standing by the bed in S02 with no event | high | auto |
| QA-STG-02 | A legitimate reblock | As above | S02 opens on a new setup; staging declares `reblock{C_NARIN → z_window, reason: story_beat}` | Accepted with no finding; the position is at the window; the phone still held | CT05 or CT23 raised; the phone dropped | high | auto |
| QA-STG-03 | A reblock with no reason | As above | Staging puts her at the window with no event and no reason | CT23 `REBLOCK_UNEXPLAINED` (warn); the owner may accept | Silently accepted; or blocked | medium | auto |
| QA-STG-04 | A reblock into another room | As above | `reblock{C_NARIN → hall zone}` in continuous time | Refused as a reblock: CT01 `LOCATION_JUMP` unless a path or ellipsis exists | Accepted | high | auto |
| QA-STG-05 | Positions released by a time skip | S02 ends at night; S03 "the next morning", same room | Staging places her by the bed, standing | No finding (`transition_release`); scene-class states reset; held items kept unless put down | CT05 raised | medium | auto |
| QA-STG-06 | An impossible position | — | Staging puts Eunho in `z_wardrobe` coordinates inside the wardrobe footprint, or seats him on a chair that is in the hall | CT24 `IMPOSSIBLE_POSITION` | Accepted | high | auto |
| QA-STG-07 | State dropped | Narin holds the phone and leans on the desk | The next shot stages her with empty hands and no event | CT25 `STATE_DROPPED` (warn) | No finding | medium | auto |
| QA-STG-08 | An unknown zone | Staging invents `zone: "reading_nook"` | The bedroom has no such zone | Mapped to `z_desk` if words and objects match; otherwise `ZONE_UNMAPPED` (review); never a new zone silently | A new zone appears in the room | medium | auto + human |
| QA-STATE-01 | Scene state does not change the canon | The chair moved to the window in ep.1 | ep.1 ends; ep.2 starts in the bedroom | Layer 1 still has the chair at the desk. ep.2 shows it at the desk (episode-class reset), unless the ledger promoted it and a version was approved | The layout default changed by the move | high | auto |
| QA-STATE-02 | Promotion is explicit | The window broken in ep.2 (`damage`, source-backed) | The ledger proposes `place_condition: broken`, lasting | Ep.3 still uses version 1 until the owner approves; after approval, version 2 is used | Version 2 created automatically | high | auto + human |
| QA-STATE-03 | The camera changes only layer 4 | Narin and Eunho placed | 3 shots, front, side and reverse | Layers 1–3 identical across the 3 snapshots; only `shot` differs | Any change in `characters` between the shots without an event or reblock | high | auto |
| QA-ROLE-01 | Only the owner decides | The bedroom is a draft with Group A recommended | A script, or a user other than the series owner, tries to select a master or approve | Refused (`OWNER`); the room is unchanged; the owner's own selection and approval succeed and are logged as decisions | A script or another user changes the canonical room; a recommendation becomes a selection | high | auto |
| QA-ROLE-03 | A change to an approved room | The bedroom is approved at version 2 | The owner corrects the desk position | Version 3 is pending, with its impact assessment; the room uses version 2 until the owner approves version 3; a revert restores version 2 | The approved version changed in place | high | auto |
| QA-ROLE-04 | Recommended, selected and approved stay distinct | Group A recommended | The owner selects B, then reverts | The recommendation becomes `not_followed`, then `provisional` again after the revert; the selection returns to `pending`; nothing was approved; every step is in the decision log | A recommendation selected or approved automatically; history lost | high | auto |
| QA-ROLE-02 | The threshold is configurable | The series sets `recurrence.episodes = 3` | A room used in 2 episodes | Not recurring: review optional | Review demanded | low | auto |
| QA-H-01 | Height states | Narin `heightCm 162, verified`; Eunho `unknown` | A WS with both near the desk | Narin's scale is checked; Eunho's is not, and no finding is raised for him | A finding from Eunho's missing height | low | auto |

## 16. Implementation roadmap

Every phase:
- ships behind its own gate, and in a quality profile only after its validation;
- starts in **shadow mode**: it computes and records, but changes no prompt and blocks nothing;
- keeps the old path working.

Profile `rc3.v5` would be `rc3.v4` plus the phases validated so far.

| Phase | Delivers | Depends on | Priority | Validation (cost) |
|---|---|---|---|---|
| **E0a Inventory (read-only)** | Scope set on 2026-11-15: **M1 inventory** of every existing background and **M2 recurrence ranking** (distinct episodes; copies of one episode counted once); candidate relationships between backgrounds with evidence and confidence, never merged; completeness per place; migration recommendations. No write of any kind: no background, scene or shot is changed, no identity is merged, no binding is written | — | P0 | Free. Run on the sandbox on 2026-11-15 (`docs/audit/rc4/`, local); production waits for read-only access (T4). The optional vision read of existing pictures is about $0.002–$0.005 per image and needs approval |
| **E0b Data model and draft migration** | After E0a is reviewed (D8 adopted): Background Bible collections (series and project scope); **M3** draft reconstruction of the recurring RC3 places as new draft environments, rooms, layout versions and views; **draft Bible bindings** (4.12) with versions and a run record; every distinct picture kept as its own evidence group, no master selected; resolution (4.11, 4.12) as a pure function and a shadow report only. Writes go only to the Bible's collections: no background, place record, scene, shot or clip is written; nothing is approved; no identity is merged; Pipeline A places wait (§12, E0a §7.1) | E0a, review | P0 | Free. Before/after check of every protected record in the scope |
| **E1 Scene State engine (S0 monitor) and constrained staging** (D6) | The four state layers (5.0); episode-wide `walk` across scenes; snapshots by layer; transitions by layer (6.3); room zones; the staging `room_context` and `initial_state` payload, the rule block and the schema additions (`cross`, `reblock`, `interaction`), all behind the gate (6.5); findings CT01–CT07, CT10, CT12–CT18, CT22–CT25 recorded, not shown. Uses E0b's **draft** rooms only | E0b | P0 | Free: run over every stored direction (no re-staging); one paid re-staging of the sandbox episode (about $0.20) for the new prompt; owner labels ≥ 50 transitions |
| **E2 Layout review and coverage** (D3, T1, T2) | The owner's review in the sheets step (4.10): select master, approve, approve a change, reject a recommendation, revert, with the decision log; the impact assessment shown before a change; the configurable recurrence threshold; object placement by vision read plus owner correction; coverage map; view proposals; view registration and checks; **M4 and M5** for the first environment. Needs no E1 output | E0b | P1 | Paid: about 4 views per recurring room (about $0.17 each); the owner's review time |
| **E3 Camera solver and visible set** | Shot state (layer 4): pose from the ShotSpec; visibility; `VISIBLE SET` prompt block; covering-view choice by yaw; out-of-frame questions in the keyframe check; the optional character `heightCm` / `heightStatus` field (T3) for scale | E0, E2 | P1 | Paid: about 12 keyframes on the bedroom fixture (about $2), compared with today's plates |
| **E4 Continuity checks shown (S1 warn, S2 review)** | E1 findings in the StagingPanel as warnings; review items gate on the owner's answer; the transition decision with its evidence; vision kinds CT08, CT09, CT11, CT21 (warn); per-rule enforcement configuration and the calibration record | E1, E3, P2.3 calibration | P1 | Free for the engine; vision checks are about $0.002 each |
| **E5 Connected rooms** | Environments with several rooms; connections; one global frame; paths; look-through doorways; stairs and floors | E0, E3 | P2 | Paid: hall and living room views (about $1) |
| **E6 Cross-episode versions** | Room versions from approved ledger facts; version choice by the story timeline; the episode exit state replaces `rc3EndState`; series reuse carries rooms (P2.5) | E1, W3, W6 | P2 | Free plus one ep.2 run (about $0.30) |
| **E7 Blocking (S3)** (D4, T4) | Only deterministic rules that passed calibration on **production** examples (≤ 5 % false alarms on ≥ 50 real examples) move to block, one by one, with the override; vision findings block only with deterministic confirmation; `rc3.v5` | E4 calibrated; the read-only production inspection done (T4) | P2 | owner labels on production examples; no spend |
| **E8 3D for complex environments** (D1, optional) | A per-environment 3D representation, registered to the layout, for multi-storey or irregular spaces or for camera moves through rooms; a sanity render; depth or edge guides where a provider accepts them | E2, E5; a complex environment that needs it | P3 | Probe on one complex environment |

**Adopted sequence** (D7):
1. **E0** first: the inventory and ranking tell where to start, and they are free.
2. **E1** (the engine at S0, with D6's constrained staging behind its gate) and **E2** (review and coverage for the top-ranked environment) in parallel. **No dependency between them:** E1 runs on draft rooms, and E2 needs no engine output. They meet in E3 and E4.
3. **E3**, once E2 has registered views for that environment.
4. **E4** (S1/S2) after E1 and E3, while labels accumulate for calibration.
5. **E5** (connected rooms) and **E6** (cross-episode versions).
6. **E7** rule by rule, as each passes calibration on production examples (T4). It is a switch, not a build.
7. **E8** only if a complex environment needs it.

Existing business processes stay as they are throughout. Each phase changes production only for approved environments (D3, D5) and only for rules at a reached stage (D4).

**Effort (rough):** E0 medium; E1 large; E2 large (frontend); E3 medium; E4 medium; E5 medium; E6 medium; E8 large.

**Exit criteria**
- **E0b:** every protected record of the scope is byte-identical before and after the run; every binding is `draft` and unverified; a re-run writes nothing; legacy resolution holds for every sheet.
- **E1:**
  - ≥ 90 % of stored scene transitions classified correctly against owner labels;
  - ≤ 5 % false alarms on location jumps.
- **E3:** in the bedroom fixture, ≥ 90 % of frames contain their visible set and none of their out-of-frame fixed objects (vision, calibrated). Today's baseline is measured first.
- **E5:** QA-ENV-05..13 pass.
- **E6:** QA-BG-11 and 18 pass.

## 17. Remaining questions

**Settled** (section 14):
- **D1–D7:** the representation, the Bible, the review, enforcement, migration, constrained staging, the phase order.
- **T1:** the Environment Owner decides (the series' or project's owner); no other roles (revised 2026-11-15).
- **T2:** the recurrence threshold, configurable.
- **T3:** optional character height in centimetres.
- **T4:** production inspection before calibrated enforcement.

**Still open: technical questions answered by measurement or with a default.** None blocks E0 or E1.

1. **Layout precision.** Is the qualitative level (objects against walls, in order) enough for most shots, or are coordinates needed? *Measured* by E3's paid run, before any floor-plan editor is built.
2. **Object placement UI.** A vision read the owner corrects, or a drag-and-drop floor plan? *Default:* read plus correction. The editor is built only if E3 shows coordinates matter.
3. **Exteriors and large sites** (a street, a forest). Does an open room with zones and no walls cover the series' outdoor scenes? *Answered by a free read* of episodes 1–10 in M1.
4. **Staging payload size.** Does `room_context` plus `initial_state` stay within the staging schema budget (`rc3-staging-schema-too-large`)? *Measured* in E1. The fallback is to send only the scene's rooms and essential objects.
5. **Reblock frequency.** How often does staging need a reblock in real scenes, and is CT23's default (warn) right? *Measured* in E1 (S0) on stored directions.
6. **Provider support for geometry** (depth or control maps). Unknown for Gemini image and Seedance; only E8 depends on it.
7. **Production access** (T4). Calibrated enforcement waits for the read-only production inspection (`docs/audit/PROD_READONLY_INSPECTION_CHECKLIST.md`). E0–E4 do not.

Nothing in this list is assumed true. Each has a default that does not block E0–E1, and the point where it gets answered.
