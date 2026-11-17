# Intent: scenes have no physical world

- **Author:** mizan
- **Issue:** none yet. Product direction requested on 2026-11-15: a Background Bible, environment object intelligence, 360° environments, connected rooms, character blocking and a unified scene state.
- **Type:** design (official product direction). **Nothing is implemented.**
- **Status:** architecture adopted (the RC3 architecture review is complete). Decisions D1–D8 and technical decisions T1–T4 were adopted on 2026-11-15 (`design.md` §14). E0a (read-only inventory) is built and run on the sandbox; E0b (drafts in the Bible only) is built and run on the sandbox; awaiting review.
- **Date:** 2026-11-15

## Problem

Mithril knows **who** is in a story, but not **where** things are.

- A background is one picture. Every new camera angle re-imagines the room: the door colour changes, a second door appears, a desk switches sides.
- Furniture is free text on a wall. Nothing tracks an object's position or state: a moved chair returns, and a cup appears and vanishes.
- Zones are invented per scene, and rooms are unrelated to each other. The same doorway is drawn twice, differently.
- A scene starts from prompt context, not from the previous scene's end. A character who left the room can be inside it again. Doors are passed while closed. A camera change can swap who stands where.
- Across episodes, a broken window is a line in the ledger, not a change to the room the picture uses.

The audit is in `design.md` §1–3 (gaps G1–G15).

## Proposed outcome

1. **A Background Bible** (series-scoped):
   - environments made of rooms, joined by connections;
   - each room has one versioned layout: walls, openings, an object inventory with categories and permanence, persistent zones and a walkable area;
   - coordinates live in separate frames (world, building, room, object, camera, image), and relations are computed, not stored.
2. **A hybrid representation:** the structured layout is the truth, reference images are **registered views** with camera poses, and 3D is an optional derived guide. A panorama alone, or a 3D reconstruction, was evaluated and rejected as the source of truth.
3. **Camera-aware generation:**
   - a pose per shot, solved from the ShotSpec;
   - a computed visible set (full, partial, occluded, out of frame; fore, mid, back; screen side);
   - the covering view chosen by yaw;
   - a `VISIBLE SET` prompt block;
   - a vision check against it.
4. **One Scene State engine:** an episode-wide state timeline (characters' room, zone, position, posture, facing, holding; object positions and states; doors; clock), inherited across shots, scenes, timelines and episodes under explicit rules.
5. **Continuity validation:** 25 rules (CT01–CT25). A cut is told apart from an error by the transition kind, the time context and the source text, with the evidence recorded. Everything is warn-only until calibrated.
6. **Cross-episode continuity:** room versions (correction, persistent change, renovation, destruction, seasonal), chosen by story time. Flashbacks use the old version.
7. **Reuse before creation:** six outcomes, from reusing a room to making a new environment, with weighted matching and thresholds. The uncertain middle band goes to the owner, so no duplicate is created silently.

## Brief → design

| Requested deliverable | `design.md` section |
|---|---|
| Background Bible architecture | §4.1–4.4 |
| Environment object inventory | §4.5 |
| Spatial mapping and object relationships | §4.3, §4.6 |
| Camera-aware background generation | §4.8 |
| 360° environment, completeness | §4.2, §4.7 |
| Connected multi-room environments | §4.9 |
| Object state and persistence | §5 |
| Scene location and character position tracking | §6.4, §7 |
| Character blocking and spatial continuity | §7 |
| Scene transition and continuity validation | §8 |
| Unified scene state engine | §6 |
| Cross-episode environment consistency | §9 |
| Background reuse vs new background | §10 |
| Data models and relationships | §4.4–4.5, §4.9, §5.2, §6.2, §6.4, §11.1 |
| Integration with the Character Bible | §11 |
| End-to-end QA scenarios | §15 (QA-BG-01..20, QA-BLK-01..10, QA-ENV-01..13, QA-STG/STATE/ROLE/H) |
| Technical gaps | §1–3 |
| Migration | §12 |
| Implementation roadmap and priorities | §16 |
| Adopted decisions, with implications per decision | §14.1–14.8 |
| Layout review and approval | §4.10 |
| Canonical references for scenes, shots and episodes | §4.11 |
| Remaining technical questions | §17 |
| Four state layers (canonical, scene, character, shot) | §5.0, §6.2, §6.3 |
| Spatially constrained staging (D6): payload, rules, prompt, schema, validation | §6.5 |

## Out of scope (for now)

- 3D authoring tools.
- Pipeline A (frozen).
- Changing any business workflow before the §14 decisions.
