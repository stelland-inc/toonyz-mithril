# Intent: a place is one camera-relative picture

- **Author:** mizan
- **Issue:** none yet. Roadmap task P1.4 of the 2026-11-14 audit (`docs/audit/MITHRIL_IMPLEMENTATION_ROADMAP.md`, local; RC-04).
- **Type:** feature (gated: `RC3_PLACE_SETS_ENABLED`, on in `rc3.v2`)
- **Status:** draft
- **Date:** 2026-11-15

## Problem

On the 2026-11-14 run, every room shot of S02 reproduced the background's wide composition (VIS-15). Angles the background does not show were invented: the door changed type and colour, and a second door appeared (VIS-16). Backgrounds also still contained people (VIS-02).

Four signals told the image model to copy the picture, and nothing code-written outranked them:

1. `KEEP_THE_PLACE`.
2. Place cards with screen positions ("on the left wall").
3. A place check that flagged anything the picture did not show.
4. The previous-shot note "keep the place … and who is where".

## Proposed outcome

1. **A place record.** The record is camera-independent. For each fixed element (door, window, large furniture) it holds:
   - how the element looks;
   - which wall it is on: far, left, right, or behind the master picture's camera.

   It records no screen positions. One cheap vision read writes it, the PD edits it, and keyframes print it as the SET block.
2. **Plates by geometry.**
   - The PD tags each background view with the wall it faces. A shot's camera looks toward a character, whose zone maps to a wall: first through the PD's zone links, then through the element the zone names.
   - The plate facing that wall is sent.
   - A far-facing shot gets the master.
   - When no plate faces the wall, the word match stands, and the frame says `no_plate_for_wall` so the PD can draw one.
3. **Framing first; no copy signals.** FRAMING (P1.2) already leads. The changes are:
   - `KEEP_THE_PLACE` becomes `SET_RULE`, which says the background is the set, not the frame.
   - Card place blocks with positions are not printed.
   - The previous shot is sent with a continuity note: light, clothes and held objects; nothing about the place or who is where.
   - The place check asks against the record's elements instead of the picture.
4. **People checks.**
   - Every plate is checked for people when it is drawn.
   - The background image a keyframe sends is checked once (cached).
   - A plate with people is never picked.
   - The master and plates can be checked from the page.

## Deviations from the audit design

- **Plates are not drawn automatically.** "Drawn on first need" stays a PD action, the existing view draw, so no frame triggers an unreviewed paid draw.
- **Records are per background doc,** not series-level (P2.5).
- **A master with people is reported, not blocked.** There is no other picture to fall back to.

## Out of scope

- A zone-link editor in the UI. Zone links can be set through the API.
- A vision check of composition against FRAMING. That belongs to P2.3.
