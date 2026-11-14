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
| `app/core/rc3_zone_views.py` | Also `remove_view`, `describe_view`, `has_view`, `medium_angle`, `pd_views` (with `stale`), `view_prompt`, `style_of` and `NAME_PATTERN`. `add_view` records `baseImageRef`. |
| `app/services/rc3_background_views.py` (new) | `draw_view` (paid, booked as `rc3_background_view`) and `change_view` (remove or describe). Used by the route and the script. |
| `app/services/firestore.py` | `Rc3RunService.get_background` and `change_background_angles(project, background, change)`: one transaction, so a view and a medium redraw never overwrite each other. |
| `app/api/routes/rc3_world.py` | `POST /rc3-world/background-views` with the actions `list`, `draw`, `describe` and `remove`, behind `rc3_zone_views_enabled`. |
| `tests/test_rc3_background_views.py` (new) | Draw from the room image, an unchanged sheet pin, describe, redraw, stale, remove, and the refusals (gate off included). |
| `src/app/api/rc3-world/orchestrator/route.ts` (+ test) | The `backgroundViews` action, and `backgroundId`, `viewName` and `description`. |
| `src/lib/rc3/rc3World.ts` | `isRc3ZoneViewsEnabled()` (`NEXT_PUBLIC_RC3_ZONE_VIEWS_ENABLED`), plus the `Rc3BackgroundView` and `Rc3BackgroundViewList` types. |
| `src/components/Mithril/Rc3Script/components/BackgroundViewsPanel.tsx` (+ test) | The panel: views with their images, a stale note, an editable description (saved for free), redraw at the shown price, remove with a confirmation, and a new view (slug name, description). |
| `src/components/Mithril/Rc3Script/steps/Rc3SheetsStep.tsx` | Shows the panel under each drawn background. |
| `public/translations.csv` (+ generated) | 19 `rc3_bg_views_*` keys (ko, en). |

The prompt lock is unchanged (77 templates).

## Shots across a door (QA Q2 redraw, 2026-11-14)

- **What went wrong:** the first version chose the view by the first in-frame character's zone.
  - In SH009, 은호 is in the hallway and 나린 is inside the flat, with the door open between them. The frame got the hallway view and "Place: The hallway…".
  - So 나린 was drawn sitting in the hallway.
- **The fix:**
  - `places_for_shot` returns every zone on screen.
  - `pick_for_places` uses a non-medium view only when all of those zones agree on it. Otherwise it keeps the medium angle, the location's own picture, which shows the door.
  - With `RC3_ZONE_VIEWS_ENABLED`, `compile_staging(..., split_place=True)` prints "Place: Either side of the front door of the apartment: Baek Eunho in the hallway…; Narin in a cramped one-room studio apartment…".
- **Offline check on the Q2 direction:**
  - SH008 (the visitor alone) gets the hallway view.
  - SH009, SH010 and SH011 get the room view, with the split place.
  - SH004–SH007 and SH012 get the room view.

## Verification

- **Tests:**
  - Backend: 4,199 passed (known environment failures deselected). ruff reports nothing new. Prompt lock 77.
  - Frontend: 760 RC3 tests passed (55 files), and `tsc` is clean.
  - ESLint is clean when run with this worktree's own config.
- **Pending:**
  - drawing the hallway view of `나린의 자취방` (one paid image);
  - redrawing the hallway shots SH008, SH009 and SH011 with the gate on.
