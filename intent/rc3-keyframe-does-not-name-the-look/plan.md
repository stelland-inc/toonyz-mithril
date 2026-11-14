# Plan: a keyframe names each character's look from their sheet

Source: intent/rc3-keyframe-does-not-name-the-look/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; checked offline against the Q2 direction; redraw of SH006, SH010 and SH012 pending)
Date: 2026-11-14

## Setting

There is no new setting. This extends `RC3_SHEET_LOOK_ENABLED` (intent `rc3-staging-text-overrides-the-sheets`): the sheet sets the look, and the text now says what that look is.

## Changes

| File | Change |
|---|---|
| `app/core/rc3_scene_graph.py` | `identity_text(description, only)`: the description's phrases about hair, eyes, face or marks, in English and Korean. `HAIR` narrows them to hair. `sheet_descriptions(direction_doc)`: character entity id to the sheet description. `look_for_shot(direction_doc, shot_id, first_frame)`: the LOOK block. |
| `app/core/rc3_visual_qa.py` | `keyframe_checklist(..., sheet_ids)`: with `sheet_look`, an `identity` question about hair for each character in frame whose sheet went to the check. |
| `app/workers/handlers/rc3_frame_generation.py` | Appends the LOOK block after PERFORMANCE. Passes the frame's character sheet ids to the checklist. |
| `tests/test_rc3_keyframe_look.py` | Identity phrases from the Q2 sheets, the block, a sourced hair change, and the question. |

The prompt lock is unchanged (77 templates).

## Verification

- **Offline, free,** on direction `1cde2dd4…`:
  - SH010 and SH012 now carry "Narin: Long straight black hair; dark brown eyes." SH009 and SH010 carry "Baek Eunho: 은발에 가까운 회색 머리; 흑주 같은 새까만 눈동자."
  - Each of these shots gets a hair question per character.
  - The dream shots carry "Baek Eunho (Child): 얼굴이 보이지 않음."
- **Tests:** backend 4,192 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 77.
