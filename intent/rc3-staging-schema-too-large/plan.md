# Plan: a staging schema Gemini accepts with every gate on

Source: intent/rc3-staging-schema-too-large/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; verified in the sandbox)
Date: 2026-11-14

There are no settings: the fix applies wherever `RC3_NUANCE_PATH_ENABLED` is on.

## Changes

| File | Change |
|---|---|
| `app/prompts/rc3_staging.py` | `_with_expression`: `nuance_path[].nuance` becomes `{"type": "string"}` and `at` becomes `{"type": "number"}`. The docstring records why. |
| `app/prompts/rc3_performance_lexicon.py` | `known_path(path)`: steps with a lexicon nuance, with `at` clamped to 0..1, or None if it is not a number. |
| `app/core/rc3_scene_graph.py` | `check_performance` reports unknown nuances, and times outside 0..1, as `NUANCE_PATH`. `compile_performance` uses `known_path`. |
| `app/core/rc3_voice_performance.py` | `compile_line` uses `known_path`. |
| `tests/test_rc3_staging_schema_budget.py` | The size tripwire, plus the code-side guard. |
| `scripts/probe_staging_schema.py` | Acceptance per gate combination (paid, tiny). |

The prompt lock is unchanged (77 templates): the schema is built in code.

## Verification

- **Probe, before the fix** (2026-11-14, sandbox, Gemini 2.5 Pro):
  - accepted: staging only; with world; with performance; performance + transitions; + voice; + voice + world; + voice + world + ability and identity verbs; performance + transitions + world + expression without voice;
  - refused: performance + transitions + voice + expression, and the full set.
- **Probe, after the fix:** every combination is accepted, the full set included.
- **Live run.** Project `JxeExj1HOGNXoYYUm8S1`, direction `1db839d0…`, full gate set:
  - 3 of 3 scene graphs;
  - 12 shots;
  - 19 performances, 6 with voice line fields;
  - 6 nuance paths;
  - 2 `UNKNOWN_ZONE` errors left.

  Before the fix, direction `31d0e575…` had 0 of 3 graphs.
- **Tests:** backend 4,181 passed (8 known environment failures skipped). ruff clean. Prompt lock 77.
