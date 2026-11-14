# Plan: per-zone background views

Source: intent/rc3-one-background-for-every-zone/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; hallway view and redraws pending)
Date: 2026-11-14

## Setting

| Setting | Default | Effect |
|---|---|---|
| `RC3_ZONE_VIEWS_ENABLED` | off | A keyframe's background reference is the view whose description fits the zone on screen. |

## Changes

| File | Change |
|---|---|
| `app/core/rc3_zone_views.py` (new) | `views_of(background)`: the medium angle, then RC3 views. `pick_view(views, place)`: most shared content words, medium on ties. `sources_for_shot(sources, backgrounds, place)`: background sources swapped and marked with `view`. `add_view(...)`: add or replace a view. |
| `app/core/rc3_scene_graph.py` | `_on_screen` (shared with `compile_staging`) and `place_for_shot(direction_doc, shot_id, first_frame)`. |
| `app/core/rc3_storyboard.py` | `frame_request` copies a source's `view` into the reference. |
| `app/workers/handlers/rc3_calls.py` | `zone_view_sources(...)`: reads the backgrounds; fail-open. |
| `app/workers/handlers/rc3_frame_generation.py` | Swaps the sources before building the request. |
| `app/config.py` | `rc3_zone_views_enabled: bool = False`. |
| `scripts/rc3_draw_background_view.py` (new) | Dry run by default. `--write` draws one view from the medium image, books the cost, uploads it and stores the view. |
| `tests/test_rc3_zone_views.py` (new) | View choice on the Q2 texts, swapping and recording, replacing a view, the place a frame reads, gate off and an unreadable list. |

The prompt lock is unchanged (77 templates).

## Verification

- **Tests:** backend 4,196 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 77.
- **Pending:**
  - drawing the hallway view of `나린의 자취방` (one paid image);
  - redrawing the hallway shots SH008, SH009 and SH011 with the gate on.
