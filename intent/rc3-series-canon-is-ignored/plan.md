# Plan: series canon and cross-episode evaluation

Source: intent/rc3-series-canon-is-ignored/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `RC3_SERIES_CANON_ENABLED` | off (on in `rc3.v4`) | The canon in 01 and 02, and the canon sheet offer. |

## Data

| Where | What |
|---|---|
| 01 and 02 payload `series_canon` | `[{id, ids, name, role, facts:[{kind, value, evidence}], relationships:[{to, type, evidence}], masterId}]`. |
| Run `seriesCanon` | `{characters, ids}`. |
| Character prop from a canon sheet | `masterCharacterId`, `identitySheetSource: "series"`, `seriesSource.canon`. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/core/rc3_canon.py` (new) | `match_ids`, `rows`, `sheet_offers`, `CANON_RULE`. |
| `app/core/rc3_series_eval.py` (new), `scripts/rc3_series_eval.py` (new) | `recurring`, `cosine`, `evaluate`; the CLI. |
| `app/prompts/rc3_templates.py`, `registry.py`, `prompts.lock.json` | `rc3_story_understanding_canon` v1, `rc3_adaptation_script_canon` v1. |
| `app/workers/handlers/rc3_script_generation.py` | `_series_canon`; the canon templates and payload. |
| `app/services/rc3_series_assets.py`, `app/core/rc3_series_assets.py`, `app/api/routes/rc3_series_assets.py` | Canon offers, `canon_fields`; `from_project_id` optional. |
| `app/config.py`, `rc3_profiles.py` | The setting and `rc3.v4`. |
| `src/lib/rc3/rc3SeriesAssets.ts`, `SeriesSheetOffer.tsx`, `public/translations.csv` | The canon label. |

## Verification

- **Backend:**
  - `tests/test_rc3_series_canon.py`: 8 tests.
  - The series, profile, lockfile, script, place ID and canon suites: 280 passed.
- **Free, live:** the evaluation on the sandbox's ep.1 series (3 episodes). It found 3 recurring entities, each with a sheet in every episode:
  - place reuse is 0 of 2 (each episode drew the room again);
  - voice continuity is 0 of 2 (no Voice Bible profile linked);
  - identity similarity is not measured (no local face weights staged).
- **Pending (paid):** an ep.2 script on `rc3.v4` with canon. The run records `seriesCanon`, and no recurring character contradicts a `source` fact (SER-T06).
