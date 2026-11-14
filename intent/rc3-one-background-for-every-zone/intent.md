# Intent: one background image for every zone of a place

- **Author:** mizan
- **Issue:** none yet. Found in QA step Q2 on 2026-11-14 (`docs/test-runs/2026-11-14-qa-q1-sabangsin-ep1-comparison.md`, local). The PD asked "pintunya kok tipe nya berubah?" and chose "Per-zone backgrounds".
- **Type:** feature
- **Status:** draft
- **Date:** 2026-11-14

## Problem

An RC3 location has one background image, its `medium` angle. Staging, however, splits a place into zones. In 사방신 ep.1 those are the flat (`z_apt`) and the hallway outside its door (`z_hall`).

- **What frames receive:** every frame of the location gets the room image, which faces the flat's grey door with its glass upper panel.
- **What happened in Q2:**
  - The three hallway shots (SH008, SH009, SH011) each invented their own hallway and door.
  - SH008 put the visitor inside the room, with the bed and window behind him.
- **Why a new location is not the answer:** a separate "hallway" location would not help, because the script and the direction treat the hallway as part of the flat.

## Proposed outcome

Gate `RC3_ZONE_VIEWS_ENABLED`, default off:

1. **A background can carry more views.** A view is an `angles` entry with `rc3View: true`, a `description` of what it shows, and an `imageRef`.
   - It is drawn from the medium image as its reference, so the door, materials and light stay the same.
   - The PD manages views on the RC3 sheets page: under each drawn background, "Views for other zones".
     - Drawing or redrawing a view costs one paid image.
     - Changing a view's description is free.
     - Removing a view takes a confirmation.
     - A view drawn from an earlier version of the background is flagged.
   - `scripts/rc3_draw_background_view.py` performs the same draw.
2. **A keyframe is sent the view that fits the zone on screen.**
   - "On screen" means the same zone STAGING prints as the place: the first in-frame character's zone.
   - The view chosen is the one whose description shares the most words with that zone's description.
   - The medium angle, described by the background's own description, wins ties, so a place with no fitting view keeps today's image.
   - The background list is read when the frame is drawn, so a view added after the direction counts. The frame records which view it was sent (`references[].view`).
3. **Directions do not go stale.** The sheet pin covers the description and the medium angle's stamp. Adding a view changes neither.

## Out of scope

- **A history of a view's earlier images,** and restoring one. Redrawing a view replaces it.
- **Clips.** They start from the keyframe image.
- **Matching across languages.** A view described in Korean will not match staging's English zone text.
