# Plan: keyframes that keep to their sheets

Source: intent/rc3-keyframes-drift-from-their-sheets/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; paid run pending)
Date: 2026-11-14

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_KEYFRAME_CONSISTENCY_ENABLED` | off | Parts 1–5 of the intent for keyframes. |
| `RC3_VISUAL_QA_REDRAW_KINDS` | empty | Set to `identity,place,crowd` in the sandbox for QA, so these hard findings redraw a frame once. |

## Changes

| File | Change |
|---|---|
| `app/providers/image/base.py`, `gemini.py` | `ImageGenerateRequest.reference_roles_always`; `role_references` honours it. |
| `app/prompts/image.py` | `PREVIOUS_SHOT_NOTE` says faces and hair always come from the sheets; `image_reference_roles` moves to v3. |
| `app/prompts/rc3_sheet_card.py` (new), `registry.py` | Template `rc3_sheet_card` v1. The lock now holds 78 templates. |
| `app/core/rc3_sheet_cards.py` (new) | `card_key`, `payload`, `reply_schema`, `reply_errors`, `clean`, `look_line`, `place_block`. |
| `app/services/rc3_sheet_cards.py` (new) | `card_for`: cached, or one booked vision call; fail-open. |
| `app/services/firestore.py` | `get_sheet_card` and `set_sheet_card` (`rc3SheetCards`). |
| `app/core/rc3_storyboard.py` | `continuing_shot(direction, shot_id)`; `strip_ids(text, names)`. |
| `app/core/rc3_scene_graph.py` | `changes_outfit_from_source`; `look_for_shot(..., cards)` reads cards, uses `first_frame_cast`, and drops the costume for a sourced outfit change. |
| `app/core/rc3_visual_qa.py` | `keyframe_checklist(..., cards, place_card)`: hair from the card, a costume question, a door question; identity and place are hard with cards. |
| `app/workers/handlers/rc3_frame_generation.py` | `_cards()`; name labels; the continuing previous shot; LOOK and PLACE first, with ids stripped; `reference_roles_always`; the cards go to the check. `_check_frame` and `_auto_redraw` report a queued redraw, and the redraw carries the chain, which then waits for it. |
| `app/config.py` | `rc3_keyframe_consistency_enabled`. |
| `tests/test_rc3_keyframe_consistency.py` | The Q2 texts without ids, the continuing shot, cards and blocks, the costume rule, the hard checks, roles with the flag, a prompt led by the cards, and a chain handed to an auto-redraw. |

## Verification

- **Tests:** backend 4,217 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 78.
- **Pending (paid, by the PD):**
  - the cards are read on first use, about $0.002 each;
  - all 12 keyframes are redrawn in order: SH001 → SH003, then SH004 → SH009, then SH010 → SH012 after SH009 is done.
