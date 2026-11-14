# Plan: series assets and place ID stability

Source: intent/rc3-series-assets-are-redrawn/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_SERIES_ASSETS_ENABLED` | off (on in `rc3.v3`) | Everything in the intent. Exposed to the page as `seriesAssets`. |
| `RC3_ENTITY_REGISTRY_MODE` | off (`shadow` in `rc3.v3`) | W2's series report and decisions. |

## Data

| Where | What |
|---|---|
| Run `placeIdRepairs` | `[{from, to, by: slug \| source, overlap?}]`. |
| Run `placeIdQueue` | `[{id, candidates: [{id, overlap}]}]`. |
| Prop or background doc `seriesSource` | `{projectId, docId, episode, imageRef, by, at}` on a copied sheet. |
| Staging payload `relationships[]` | `evidence` (`source`, `pd` or `inferred`) and `source_refs`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_place_remap.py` (new) | `known_places`, `plan`, `apply`. |
| `app/core/rc3_series_assets.py` (new) | `sheet_index`, `offers` (with the join report), `own_entry`, `copy_fields`. |
| `app/services/rc3_series_assets.py` (new), `app/api/routes/rc3_series_assets.py` (new), `app/api/rc3_gate.py` | `GET /rc3-series-assets`, `POST /rc3-series-assets/use`. |
| `app/services/firestore.py` | `list_recent_runs`, `create_sheet_copy`. |
| `app/workers/handlers/rc3_script_generation.py` | `_remap_places` between 01 and 02. |
| `app/core/story_relations.py`, `rc3_direction_generation.py` | `scene_relationships(with_source)`. |
| `app/config.py`, `rc3_profiles.py`, `routes/rc3_approvals.py` | Settings, `rc3.v3`, `seriesAssets`. |
| `src/lib/rc3/rc3SeriesAssets.ts`, `src/app/api/rc3-series-assets/[[...action]]/route.ts`, `hooks/useRc3SeriesAssets.ts`, `components/SeriesSheetOffer.tsx`, `steps/Rc3SheetsStep.tsx`, `RelationsSections.tsx`, `useRc3Config.ts`, `public/translations.csv` | The offer, the join line, and candidate sources. |

## Verification

- **Backend:**
  - `tests/test_rc3_series_assets.py`: 10 tests.
  - The relations, entities, sheet alias, direction, place ID, series, script and profile suites: 260 passed.
- **Frontend:**
  - `SeriesSheetOffer.test.tsx`: 3 tests.
  - The RC3 and relations suites: 787 passed.
  - `tsc` is clean.
- **Pending:**
  - Free: the join report over the client's stored episodes (shadow), in the sandbox on `rc3.v3`.
  - Paid: 3 script reruns with 0 orphaned sheets (SER-T01). Episode 2's sheets step offers episode 1's sheets, and the direction binds them with no redraw (SER-T03, SER-T05, VIS-T35).
