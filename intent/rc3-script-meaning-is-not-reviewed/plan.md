# Plan: A meaning review of an RC3 script before the PD approves it

Source: [intent.md](intent.md), [spec.md](spec.md)
Issue: #1059
Status: draft
Date: 2026-11-25

## Context

RC3 prompt 07 compares a script's meaning with its source; nothing calls it. This adds a job that runs it once when a
script becomes `ready`, stores the result in its own document, and shows it beside the approval. Advisory, behind
`RC3_SEMANTIC_REVIEW_ENABLED` (default off). Tags (D, R) are the spec's.

## Step 0: probes before code

Both can change the design, so they come first.

1. **Firestore rules** (spec §8). Answered for sandbox 2026-11-25 (user): the only rule is
   `allow read, write: if request.time < timestamp.date(2026, 11, 28)`. The page can read the new path while it lasts; no
   rules change or GET route is needed for this work. After that date every browser read and write fails, here and on
   the existing pages, unless the rule is replaced. When rules are tightened, `semanticReviews` should be readable by the
   project's owner or an admin, and never writable from the browser. Prod's rules are not known.
2. **Gemini and `review.schema.json`.** One paid call (about $0.06 plus thinking) on one existing script, by a probe script
   that writes nothing to Firestore. Record whether the schema is accepted, tokens, time and cost. **Needs the user's
   go-ahead.** If refused, send a schema without the `anyOf`, and still validate the reply with the package schema.
   **Result 2026-11-25** (sandbox, project `jZainzhHkkXknSUkKk5H`, run `eaad81a5-939e-4ade-b6d8-93696474722c`,
   `gemini-3.8-flash`, one request): Gemini accepted the schema, `anyOf` included. The reply **failed our validation**
   (`SCHEMA:$.issues`): `status: "review"` with 2 findings and `issues: []`, but the package `allOf` wants at least one
   issue for `review`. That block is not sent to Gemini. Tokens 24,854 in, 556 out, 3,134 thinking; 34 s; $0.065.
   Other replies may differ: this is one sample, with no fidelity contract. Resolved by spec D15:
   such a reply is accepted.

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `app/prompts/rc3_language.py` | `SEMANTIC_REVIEW` stage: Korean fields of the review reply | D2 |
| `app/prompts/rc3_templates.py`, `registry.py`, `prompts.lock.json` | `ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT` v1; register; `python -m scripts.prompts lock` | D1, R4 |
| `app/config.py` | `rc3_semantic_review_enabled`, `rc3_semantic_review_llm_provider`, `rc3_semantic_review_llm_model` | D3, R1, R10 |
| `app/core/rc3_semantic_review.py` (new) | Pure: build the payload (§4), pick previous findings, turn a reply into document fields, decide whether a manual start is allowed | D8, D11, D12, D14, R8 |
| `app/core/credit_limit.py` | `JOB_ESTIMATE_USD["rc3_semantic_review"] = 0.10` | D10 |
| `app/core/rc3_auto_start.py` | `"semantic_review"` in `AutoStage` | D6 |
| `app/models/job.py` | `JobType.RC3_SEMANTIC_REVIEW`; job fields for digest and trigger; submit and status models | D4, D8 |
| `app/services/firestore.py` | create / update / list for `semanticReviews`; `create_rc3_semantic_review_job` | D5 |
| `app/workers/handlers/rc3_semantic_review_generation.py` (new) | The job | D4, D5, D12, R5 |
| `app/workers/handlers/rc3_script_generation.py` | Fail-open automatic start, after the job is marked completed | D6, D7, R2, R3, R6 |
| `app/workers/tasks.py` | `process_rc3_semantic_review_job` with `job_lease` | D4 |
| `app/runtime/reaper.py` | `RC3_TYPES`, `enqueue`, `_stage_status`, `fail_stage_doc`, `FINISHED` (`superseded`) | D4 |
| `app/api/routes/rc3_semantic_review_jobs.py` (new), router registration | submit and status | D8, D9 |
| `app/api/routes/rc3_approvals.py` | The gate in the existing config response | R1 |
| `scripts/rc3_prompt_map/` | 07 is called | §9.9 |

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `app/api/rc3-semantic-review/orchestrator/{submit,status}/route.ts` (new) | Proxies through `requireRc3Session`, like `rc3-script` | D9 |
| `services/firestore/types.ts`, `rc3Runs.ts` | `Rc3SemanticReview` type and reader | D5 |
| `Rc3Script/utils/semanticReview.ts` (new) | Pure: newest review, out of date, group by severity, find beat and scene IDs in `location` | §6, R7 |
| `Rc3Script/hooks/useRc3SemanticReview.ts` (new) | Listen, start a review | §6 |
| `Rc3Script/components/SemanticReview.tsx` (new), `RunDetail.tsx` | The section, every state | §6, D13 |
| RC3 config proxy and its hook | Pass the gate through | R1 |
| `public/translations.csv` and the generated module | Keys, ko first | §6 |

Not changed: package files under `app/prompts/rc3/`, `call_stage`, `rc3_workflow.py`, `utils/reviewItems.ts`.

## Order of work

One commit per step, tests green at each. Pushing to `sandbox` deploys, so ask first.

1. **Template.** Language stage, template, registry, lock. Extend the checksum test to 07 and `review.schema.json`.
   Done when: `_system_text` order is tested and every other template's hash is unchanged.
2. **Settings, type and price.** Three settings, `JobType`, estimate, `AutoStage`.
   Done when: `committed_usd` prices the new type and the gate defaults to off.
3. **Pure module.** Payload, previous findings, reply to fields, manual-start rule.
   Done when: unit tests cover a contract chosen / skipped / absent, previous findings present / absent / same digest,
   a `blocked` reply, and no `direction` key in the payload.
4. **Storage and job creation.** Documents, job, ID rules.
   Done when: a `not_run` document can be written without a job, and no write touches the run.
5. **Handler and task.** Read run and source → compare digest (else `superseded`) → `call_stage(schema_name="review")`
   with a `CallRecorder` whose `update` writes the review document → save → complete. Catch `RunStoppedError`: the review
   is already `failed`; fail the job. A missing key or provider outside `SUPPORTED_PROVIDERS` fails before any call.
   Done when: every case in spec §9.2 passes, and a test asserts the run document is never written.
6. **Route.** Submit and status; refusals in D8; spend check; same session check as script submit, no project check.
   Done when: each refusal and a repeat of a finished review are tested.
7. **Automatic start and reaper.** Claim the lock before creating the job; on a low balance write `not_run`; release
   nothing. If queueing fails after the claim, mark the document `failed` so the page offers **Review again**.
   Done when: R2, R3 and R6 are tested, and the gate-off writes of the script handler are identical to before.
8. **Page.** Type, reader, proxies, util, hook, section, translations.
   Done when: each state in §6 has a test and the approve button is unchanged in all of them.
9. **Docs.** Prompt map; note in `guides/prompt-management.md` only if its #979 text needs the new template named.
10. **Sandbox.** With the gate on for sandbox: one script end to end, an edit, **Review again**, a low-balance account, a
    forced provider failure. Turning the gate on is a deploy setting, done by its owner.
11. **Measurement** (intent). Paid: at least 5 scripts plus planted copies, 3 runs each. Estimate from step 10 and ask
    before running. Re-tune D10 from the result.

## Verification

- Backend: full `pytest`; `python -m scripts.prompts check`; ruff and mypy as CI runs them.
- Frontend: `npx tsc --noEmit`, `npm run test`, `npm run lint` (exit code), `npm run i18n:generate -- --check`.
- Gate off: the script handler's recorded writes match a fixture made before step 7.

## Rollback

Turn the gate off: no new review starts and the section disappears. Existing review documents stay, unread. Revert needs
no data change.

## Not in this plan

Checkpoints B and C, blocking on findings, applying fixes, dismissing findings, OpenAI support.
