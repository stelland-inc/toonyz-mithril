# CI Policy

## Overview

Three test layers protect the codebase:

| Layer | Location | Blocking |
|---|---|---|
| Contract tests | `src/test/routes/*.test.ts` | Yes |
| Workflow / harness tests | `src/test/workflows/*.test.ts` | Yes |
| Prompt guards | `src/lib/ai/prompts/__tests__/`, `mithril-backend/tests/test_prompt_*.py` | Yes |
| Eval regression | `evals/` | No (informational) |

---

## What runs on every PR

Triggered by every pull request targeting `main` (see `.github/workflows/ci.yml`).

1. **Lint** — `npm run lint` (ESLint, must pass to proceed)
2. **Unit + contract + workflow tests** — `npm test` (runs all vitest tests: route contracts, workflow harnesses, AI validators, and the frontend prompt lockfile + version guards)
3. **Prompt guards (backend)** — job `prompt-guards` runs `pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py`

All steps are blocking. A PR cannot merge while any of these fail.

A failing prompt guard usually means a prompt's text was edited without bumping its `version`. See [prompt-management.md](prompt-management.md) for the edit workflow — regenerating the lockfile alone is the wrong fix.

---

## What runs on prompt / AI changes only

Triggered by pull requests targeting `main` that touch any of these paths (see `.github/workflows/eval.yml`):

- `src/utils/prompts.tsx`
- `src/constants/masterprompt.ts`
- `src/constants/eventprompts.ts`
- `src/lib/ai/**`
- `evals/**`

Steps:

1. **Prompt eval** — `npm run eval` (golden fixtures + scorers, non-live)
2. **Route eval** — `npm run eval:route` (vitest runner over route eval fixtures)

The job is marked `continue-on-error: true`. Failures appear in the checks panel as warnings and do not block the merge. This is intentional during the rollout period while baselines are being stabilised.

---

## Running checks locally

```bash
# Lint
npm run lint

# All vitest tests (contract + workflow + validators + prompt guards)
npm test

# Prompt lockfiles (see prompt-management.md)
npm run prompts:lock:check
cd mithril-backend && python -m pytest tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py -q

# Prompt eval (golden fixtures, no network calls)
npm run eval

# Route eval via vitest
npm run eval:route
```

---

## When to update baselines

After an intentional prompt improvement:

1. Verify the new output shape is correct.
2. Update the relevant golden fixture file if the response shape changed.
3. Run `npm run eval -- --save-baseline` to write the new baseline scores.
4. Commit the updated fixture and baseline file in the same commit as the prompt change.

Do not update baselines to silence a regression you have not diagnosed.

---

## When a regression should block a merge

The eval job is currently non-blocking. Promote it to blocking once all of the following are true:

- The baseline has been stable for several days with no unexpected noise.
- The noise threshold (acceptable score variance between runs) is understood and agreed on.
- The team has aligned on the promotion in a team discussion.

To promote: remove `continue-on-error: true` from `.github/workflows/eval.yml`.

---

## Investigating a failed eval

1. Check the correlation IDs printed in the job log to identify which sample failed.
2. Review the scorer breakdown output (each scorer emits a per-sample score row).
3. Compare against the baseline file in `evals/baselines/` to see which scores regressed and by how much.
4. Inspect the golden fixture for the failing sample ID to understand the expected input/output.
5. If the regression is caused by a deliberate prompt change, update the baseline (see above). Otherwise, revert or fix the prompt change.
