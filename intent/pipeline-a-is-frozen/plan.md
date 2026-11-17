# Plan: freeze Pipeline A

Source: intent/pipeline-a-is-frozen/intent.md
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`)
Date: 2026-11-15

## Settings

| Setting | Default | Effect |
|---|---|---|
| `PIPELINE_A_FROZEN` (backend) | off, in no profile | The guard on the generation routers. |
| `NEXT_PUBLIC_PIPELINE_A_FROZEN` (frontend) | off | The picker stops offering Pipeline A types when RC3 is off. |

## Changes

| File | Change |
|---|---|
| `mithril-backend/app/api/pipeline_a.py` (new) | `PIPELINE_A_TYPES`, `project_ids`, `refuses`, `pipeline_a_guard`. |
| `app/main.py` | `dependencies=_PIPELINE_A` on 13 generation routers. |
| `app/config.py` | `pipeline_a_frozen`. |
| `src/lib/pipelineAFrozen.ts` (new), `src/components/Mithril/config/projectTypes.ts` | The picker filter. |

## Verification

- **Backend:** `tests/test_pipeline_a_freeze.py`, 4 tests. They cover:
  - the guard refuses a Pipeline A project's write;
  - it passes RC3 and other projects, a cancel and a read;
  - the endpoint still receives its body after the guard;
  - the switch is in no profile.
- **Frontend:** `src/lib/pipelineAFrozen.test.ts`, 3 tests.
- **To roll out:**
  1. Enable RC3 in the deployment.
  2. Set both switches.
  3. Check that a Pipeline A project's generate is refused (VIS-T36, VOX-T28, DUR-T24..T25 no longer apply), and that its export still works.
