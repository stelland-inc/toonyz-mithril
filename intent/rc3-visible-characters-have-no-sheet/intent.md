# Intent: A character the RC3 storyboard draws gets no sheet in the clip

- **Author:** mizan
- **Issue:** none yet (batch 1 of the production-workflow redesign, phase R0; RC-4)
- **Type:** bug
- **Status:** draft
- **Date:** 2026-11-14

## Problem

A direction shot's `asset_ids` are rebuilt by the server from its beats' actors, its in-scope acting notes, items by
source paragraph, and the scene background (`link_asset_ids`). Three rules together mean that a character who is on
screen but isn't the beat's actor never gets a reference sheet:
- a dialogue beat has exactly one actor (`DIALOGUE_SPEAKER_COUNT`);
- acting notes may only name the beat's actors (`ACTING_SCOPE`);
- the server ignores the model's own `asset_ids`.

The listener in a dialogue shot and the person seen in a point-of-view shot are both affected.

The storyboard stage already handles this: since #1004 a frame may name any asset the direction holds. But the video
plan builds each clip's references from the direction shot only (`build_plan`: `reference_ids = asset_ids`), so what the
frame fixed is lost at the clip.

In the 2026-11-13 run:
- **S01_SH01:** the child heroine was off-model; the frame's list had her, the clip's did not.
- **S03_SH02:** the visitor's reveal, seen from the heroine's point of view, showed a different, black-haired man; only
  a description in words fixed the frame.
- **S01_SH04:** the clip prompt said "show a young girl watching him", with no girl referenced, and Seedance invented one.
- **Plans blocked:** the storyboard (05) and video (06) reviewers flagged the missing references
  (`MISSING_ASSET_REFERENCE`, `INCONSISTENT_ASSET_LIST`), which helped put both in "Needs review".

## Proposed outcome

Behind a default-off gate (`RC3_FRAME_REFS_IN_CLIP_ENABLED`), a new video plan gives each clip the storyboard frame's
assets that its direction shot lacks, after the shot's own:
- the frame and the clip then draw from the same sheets;
- the shot's own assets are never trimmed (#999 D7);
- extras beyond the reference limit (8 sheets) are listed on the plan (`frameRefDropped`), not silently lost;
- what was added is recorded (`frameRefExtras`).

The RC3 package files and checks are unchanged:
- `REQUIRED_REFERENCE_MISSING` still requires every direction asset;
- the extras only add to that.

## Out of scope

- **Letting direction (03) list non-speaking visible characters itself** (a `visible` list, redesign R2's `ShotSpec`).
  This change reuses what 05 already decided.
- **Removing an asset the frame dropped** (the leaked phone). The package check requires every direction asset; the
  paragraph fix (`rc3-citations-cover-whole-scenes`) removes that leak at its source.
