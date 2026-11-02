# Plan: Run RC3 story understanding and script on a project, and approve the script

Source: intent/980-rc3-script-cannot-be-made-or-approved/intent.md, spec.md
Issue: #980 (child 1 of epic #979)
Status: accepted
Date: 2026-10-29
Branch: `rc3-test` (additive only)

## Context
The PD wants to compare today's pipeline (A) with the RC3 package (B) by final video (#979).
This child is the first link: run RC3 prompt 01 (story understanding) and 02 (adaptation
script) on a project's source text, check the result with the package's own schemas and
`check_script`, render the synopsis and screenplay views from the same beats, and let the PD
approve. Spec decisions D1–D6 are confirmed (Gemini + Anthropic resolved like Story
Adaptation; OpenAI refused; one job 01→02; paragraph IDs; no credits; hidden `rc3-script` tool
stage). Accepted by Rafi 2026-10-29.

## Files that change

**Backend** (`mithril-backend/`)

| File | Change | Req |
|---|---|---|
| `requirements.txt` | pin `jsonschema==4.26.0` (already installed transitively via chromadb, same version) | R5 |
| `app/core/rc3_script.py` (new) | pure: paragraph split, source bundle, editorial contract, Gemini schema strip, validate, check, render views + digest | R4–R7 |
| `app/prompts/rc3_templates.py` (new) | 2 `PromptTemplate`s (`rc3_story_understanding`, `rc3_adaptation_script`, `v1`), RC3 `.txt` contents in `_hash_extra` | R4 |
| `app/prompts/registry.py` | add both to `ALL_PROMPT_TEMPLATES` | R4 |
| `prompts.lock.json` | relock (new entries only) | R4 |
| `app/providers/llm/gemini.py` | optional `schema_format="json_schema"` → sends `response_json_schema`; default unchanged | R4 (D1) |
| `app/models/job.py` | `JobType.RC3_SCRIPT`; `Rc3ScriptJobSubmitRequest` (`project_id`, `part_index`, `text`, `brief`, `llm_provider`) + status response | R2, R3 |
| `app/services/firestore.py` | `create_rc3_script_job`; `Rc3RunService` writing `projects/{id}/rc3Runs/{runId}` | R5–R9 |
| `app/api/routes/rc3_script_jobs.py` (new) + `routes/__init__.py` + `main.py` | `/api/v1/rc3-script-jobs/{submit,status,cancel}` | R2 |
| `app/workers/tasks.py` | `process_rc3_script_job` | R2 |
| `app/workers/handlers/rc3_script_generation.py` (new) | orchestration only: glossary read → S3 source → 01 → 02 → checks → views → run doc | R3–R9 |
| `tests/test_rc3_package.py`, `test_rc3_script_core.py`, `test_rc3_templates.py`, `test_gemini_json_schema.py`, `test_rc3_script_handler.py` (new) | see Proof | all |

**Frontend** (`src/`)

| File | Change | Req |
|---|---|---|
| `components/Mithril/services/firestore/types.ts` | `Rc3Run` type | R7–R9 |
| `components/Mithril/services/firestore/rc3Runs.ts` (new) | subscribe runs; `markRc3ScriptApproved` (same shape as `markAdaptationReviewed`, `storyAdaptation.ts:635`) | R8 |
| `components/Mithril/services/firestore/jobQueue.ts` | add `'rc3_script'` to `JobType` | R2 |
| `app/api/rc3-script/orchestrator/{submit,status,cancel}/route.ts` (new) | proxies; `isAdmin()` (`lib/mithrilAuth.ts:168`) → 403 otherwise | R1 |
| `components/Mithril/Rc3Script/hooks/useRc3ScriptOrchestrator.ts` (new) | standard hook (`initialSnapshotRef`, `processedJobIdsRef`, `pendingUpdates`, `clearPendingUpdates`, reset on `projectId`) | R2 |
| `components/Mithril/Rc3Script/index.tsx` + components (new) | source picker, brief form, run list, issues, views, approve, raw-call links | R2, R6–R9 |
| `components/Mithril/config/projectTypes.ts` | `{ id: 40, key: 'rc3-script', component: 'Rc3Script', visibility: 'tool' }` in `TEXT_TO_VIDEO_STAGES` only | R1 |
| `components/Mithril/Mithril.tsx` | map `'Rc3Script'` component | R1 |
| `components/Mithril/StoryAdaptation/index.tsx` | admin-only link: `setCurrentStage(getStageIdByKey(type, 'rc3-script'))`, same pattern as `videoScriptStageId` (`:1774`) | R1 |
| `public/translations.csv` + `src/lib/i18n/translations.generated.ts` | new keys, ko + en | R1 |
| tests: `Rc3Script/*.test.tsx`, `rc3Runs.test.ts`, proxy route test | see Proof | R1, R8 |

## Order of work
Each step is its own commit and leaves the tree green. Backend first (additive contract).
Steps 1–4 committed 2026-10-29: `715ca74f`, `47c72fdc`, `b3fd4ec9`, `f2b68d8b`.

1. **Package wiring** (R5). Pin `jsonschema`; test imports `app.prompts.rc3.contracts` (namespace package, no `__init__.py` added inside the package) and runs the package's `tests/run_checks.py` (93/93) plus `SHA256SUMS.txt`. Done when: `pytest tests/test_rc3_package.py` passes.
2. **Pure core** `app/core/rc3_script.py` (R4–R7, D4): `split_paragraphs(text)` → `P0001…` on blank-line boundaries; `build_source_bundle(paragraphs, glossary)`; `build_editorial_contract(paragraphs, story_pack)` (ID lists, empty required/locked/disclosures, policies null); `gemini_schema(stage)` (removes `allOf`/`if`/`then` from a loaded copy); `validate(stage, reply)` (wraps `contracts.schema_errors`); `run_check_script(script, paragraphs, story_pack)`; `render_views(script, story_pack)` → `{story, screenplay, scriptDigest}` using `contracts.render_*`, `contracts.digest`, `display_name`s. Done when: `pytest tests/test_rc3_script_core.py` passes.
3. **Templates** (R4): `rc3_templates.py` renders `00_common.txt + "\n\n" + stage.txt`, read as UTF-8; file contents in `_hash_extra`; register; `python -m scripts.prompts lock`. Done when: `pytest tests/test_rc3_templates.py tests/test_prompt_lockfile.py tests/test_prompt_version_guard.py` passes and `python -m scripts.prompts check` is clean.
4. **Gemini `response_json_schema` path** (D1): optional `schema_format` on `GeminiProvider.generate_structured` and `generate_structured_with_client`. Base class and Anthropic/OpenAI untouched. Done when: new test shows `response_json_schema` sent only when asked; existing Gemini tests unchanged and green.
5. **Paid probe — SKIPPED (Rafi, 2026-10-29).** The PD runs the real thing anyway, so step 11 is the first live call. Safety net built into step 6 instead: a provider schema rejection or a truncated reply ends the run `failed` with the provider error and raw request/reply kept in S3; `schema_format` is one handler constant (fallbacks: Gemini JSON mode with schema in the prompt; Anthropic with `$ref` inlined).
6. **Backend job** (R2, R3, R5–R9): `JobType.RC3_SCRIPT` + models; Firestore create/update + `Rc3RunService`; route + router registration; Taskiq task; handler. Handler resolves provider/model with `resolve_stage_llm("story_adaptation", settings.story_adaptation_llm_provider, settings.story_adaptation_llm_model, request.llm_provider)`, `_thinking_budget_for`-equivalent and `resolve_max_output_tokens`; refuses `openai`; reads glossary via `IdConverterService._doc_ref`; uploads source + each call's request/response with `upload_json_object` (`services/s3.py:407`) under `rc3/{projectId}/{runId}/`; stops on 01 `blocked`; marks run `failed` on schema errors with the raw reply kept. No credit calls. Done when: `pytest tests/test_rc3_script_handler.py` passes (fake provider: ready path, 01 blocked, 01 review → continues, invalid reply → failed, openai refused, model + call keys recorded).
7. **Frontend data layer** (R2, R8): `Rc3Run` type, `rc3Runs.ts`, `JobType` union. Done when: `npx tsc --noEmit` clean, `rc3Runs.test.ts` passes.
8. **Proxies** (R1): submit/status/cancel copying the Story Adaptation proxy (`getCurrentSession`, `X-Internal-Secret`, correlation headers) plus `isAdmin()` gate. Done when: route test returns 403 for non-admin, forwards for admin.
9. **Hook** (R2): `useRc3ScriptOrchestrator` with the four standard refs/state. Done when: hook test covers initial-snapshot queueing and re-tracking an in-flight job after remount.
10. **Page, stage, link, copy** (R1, R2, R6–R9): `Rc3Script` page; stage id 40 in `TEXT_TO_VIDEO_STAGES` only; admin link in Story Adaptation; translations + `npm run i18n:generate`. Approve writes `{scriptDigest, approvedBy: {id, name}, approvedAt}` from `useMithrilAuth()`; button hidden once approved; a new run has no approval. Done when: `npx tsc --noEmit`, `npm run lint` (exit code 0), `npm run test`, `npm run i18n:generate -- --check` pass.
11. **Sandbox end-to-end** (intent measurement). Deploy `rc3-test` backend then frontend to sandbox; one run on the test web novel. **Paid; needs go-ahead.** Done when: run ends `ready`, full-schema valid, `check_script` clean, both views render, approval recorded; any `blocked` / `review` / `failed` result kept and reported.

## Risks

| Risk | Why it matters | Mitigation |
|---|---|---|
| **Riskiest: Gemini or Anthropic rejects / ignores RC3's schema** (probe skipped, step 5) | Whole child depends on getting schema-valid replies; first live call is step 11 | Failure is a `failed` run with provider error + raw call in S3; one-constant switch to the fallbacks named in step 5; accepted by Rafi |
| 02 output truncated on a 60 s source | `failed` runs, no script | Run records tokens; `resolve_max_output_tokens`; raw reply kept for diagnosis |
| Anthropic provider has uncommitted changes on the working tree (`claude-sonnet-5-5`, `tool_choice: auto`) | Behaviour depends on which version is committed; a reply without a tool call raises | RC3 records model used; missing tool call = `failed` call with raw reply |
| Model invents IDs outside glossary / story pack | `check_script` errors | Shown on the page, not hidden |
| Namespace import of `app.prompts.rc3` | Import fails in container if path handling differs | Step 1 test runs in the same layout as the worker image |
| `contracts.py` uses `read_text()` without encoding | Breaks on Windows local runs only | Linux worker is UTF-8; local tests set `PYTHONUTF8=1` |
| Approval written client-side | No `firestore.rules`; anyone with client access could write | Same as #901 / #978 (C1); admin-only page; acceptable for an internal test |
| Run doc near 1 MiB | Write fails | Source and raw calls in S3; doc holds payloads only |

## Rejected alternatives
- **Port `render_story` / `render_screenplay` to TypeScript** — two copies drift; RC3 says render on the server.
- **Edit RC3 schemas to Gemini's OpenAPI subset** — breaks "as delivered" and SHA256SUMS; stripping at call time keeps the file intact.
- **Add `response_json_schema` to the `LLMProvider` base** — touches Anthropic/OpenAI (Anthropic has uncommitted work); Gemini-only kwarg is enough.
- **Backend approve endpoint** — stronger, but #901 approvals are client writes; consistency wins for a test. Revisit if RC3 is adopted.
- **Reuse Story Adaptation's job/doc** — mixes B data into A's documents; violates additive-only.

## Proof
- R1: proxy route test (403 non-admin); `Rc3Script` render test hides link for non-admin; stage present only in `TEXT_TO_VIDEO_STAGES`.
- R2: `test_rc3_script_handler.py` submit → run doc; hook test.
- R3: handler test — provider/model from `resolve_stage_llm("story_adaptation", …)` with and without project `llmProvider`; `openai` refused.
- R4: `test_rc3_templates.py` — system text = `00_common` + stage text exactly once; hash changes when `.txt` bytes change; lockfile check clean.
- R5: `test_rc3_script_core.py` + handler test — invalid reply → `failed`, errors stored, no views.
- R6: core test — `check_script` with paragraph and story-pack IDs; an unknown actor reported.
- R7: core test — dialogue edit changes both views and the digest (mirrors package case "both views update after dialogue edit").
- R8: `rc3Runs.test.ts` — approval stores digest, approver, time; new run has `approval: null`.
- R9: handler test — S3 keys for source, 01 and 02 request/response recorded on the run.
- R10: `git diff sandbox...rc3-test` touches no Story Adaptation / Storyboard / Direction Analysis handler or `copyProject`; existing test suites green.
- Lint: `npm run lint` exit code 0; `npm run i18n:generate -- --check`.
- Measurement: step 11 run (step 5 probe skipped), recorded in this plan. No baseline exists (RC3 never ran on a real LLM).

## Out of scope
- Editing dialogue on the page; RC3 03 onward (children 2–4); audio, presets, assembly.
- Production hardening (hash state machine, stale tracking, idempotency, budget reservation).
- OpenAI; credit charging; `copyProject` changes.
- Ticking required events after 01 (possible follow-up).
