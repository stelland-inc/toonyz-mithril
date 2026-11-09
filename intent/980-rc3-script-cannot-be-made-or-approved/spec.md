# Spec: Run RC3 story understanding and script on a project, and approve the script

- **Issue:** #980 (child 1 of epic #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-10-29

Branch `rc3-test` only. Additive: no existing stage, prompt or document changes behavior.

---

## 1. Summary

An admin enters a brief, picks the source text, and runs RC3 prompt 01 (story understanding)
then 02 (adaptation script). The result is checked with the package's own schemas and
`check_script`, rendered as a synopsis view and a screenplay view from the same beats, and
approved by the PD.

What the code showed:

1. **Source text is already on the Story Adaptation page.** It reads Story Splitter
   `parts[i].text`, or the chapter content when Story Splitter is skipped
   (`StoryAdaptation/index.tsx:227-252`), and posts that text to the backend
   (`useStoryAdaptationOrchestrator.ts:167`). RC3 takes the same text.
2. **Existing IDs live in the glossary.** `projects/{id}/idConverter/data.glossary` holds
   entities of type `CHARACTER` / `ITEM` / `LOCATION`, each with `variants[].id`
   (`idConverter.ts:120`, `types.ts:2380`). The backend already has the doc ref
   (`IdConverterService._doc_ref`, `app/services/firestore.py:3291`). RC3 01 says "reuse
   existing IDs": these are they.
3. **Model selection is one call away, and already per project.** Story Adaptation sends the
   project's `settings/pipeline.llmProvider` (`StoryAdaptation/index.tsx:155`, `:502`) as the
   job's `llm_provider` (`job.py:1537`). `resolve_stage_llm("story_adaptation", ...)`
   (`app/core/llm_stage_selection.py:37`) turns that into a provider and model: the deploy
   default (`config.py:77-78`) when unset, or that provider's preset model for the stage
   (`gemini` / `openai` / `anthropic`). Story Adaptation also sets `thinking_budget` per model
   (`_thinking_budget_for`, `story_adaptation_generation.py:110`) and
   `resolve_max_output_tokens`. `copyProject` copies `settings/pipeline`, so an A copy and a B
   project resolve to the same model.
4. **The Gemini provider only sends `response_schema`** (`providers/llm/gemini.py:173`), the
   OpenAPI-subset field. RC3's schemas are JSON Schema 2020-12 with `$defs`, `$ref`, `anyOf`,
   `allOf`, `if`/`then`, `const`. The installed SDK (google-genai 2.7.0) also has
   `response_json_schema`, which takes JSON Schema directly. Which keywords Gemini honours there
   is not verified.
5. **The package's checks import `jsonschema`** (`rc3/contracts.py:4`), which the backend does
   not depend on yet. The package pins `jsonschema==4.26.0` (`rc3/requirements.txt`).
6. **`PromptTemplate.content_hash` covers the render function's source plus `_hash_extra`**
   (`app/prompts/base.py`). RC3 text loaded from a `.txt` file must go into `_hash_extra`, or
   the lockfile won't see a text change.
7. **Anthropic takes JSON Schema already.** `AnthropicProvider.generate_structured` sends the
   schema as a tool's `input_schema` (`providers/llm/anthropic.py:222`), lowercasing `type`
   values (`_normalize_schema`). Tool input schemas are JSON Schema, so RC3's schema can go as
   is. Without `strict: true` the reply is not guaranteed to match it, and the provider is being
   changed on the working tree (preset `claude-sonnet-5-5`, `tool_choice: auto`, so a reply
   without a tool call is possible and raises).
8. **No AI-call log keeps the request or response body.** `log_ai_call` prints stage, model,
   latency and tokens only (`gemini.py:23`). Raw bodies for RC3 must be saved separately.

---

## 2. Decisions

Confirmed by Rafi 2026-10-29 (D1 and D2 revised the same day to add Anthropic).

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | Structured output | Gemini: send the package schema through `response_json_schema`, with `allOf` / `if` / `then` removed in code at call time (the file is not edited). Anthropic: send the schema unchanged as the tool `input_schema`, through the existing provider. Both: validate the reply against the **full** schema afterwards. | Removed keywords only tie `status` to `payload`; full validation still catches a violation. First plan step probes both providers (§7). |
| D2 | Providers | Gemini and Anthropic, resolved exactly as Story Adaptation does: project `llmProvider` → `resolve_stage_llm("story_adaptation", …)`. OpenAI fails the job with a clear message. | Same provider and model as A by construction; no new picker. OpenAI's schema path is untested and wasn't asked for. |
| D3 | 01 → 02 flow | One job runs 01 then 02. `blocked` from 01 stops the job. `review` from 01 continues to 02 and shows 01's issues next to the script. | The PD sees the script either way; issues aren't hidden. |
| D4 | Source citations | The source text is split into paragraphs with IDs `P0001`, `P0002`… The paragraph list is the `source_bundle` and the `source_ids` for `check_script`. | RC3 needs source locations by ID; paragraphs are what a web novel has. |
| D5 | Cost | No credit charge (admin test). Token usage and model are recorded per call. | The guide asks for cost records, not billing. **Superseded by #1014 (credits are booked):** each call is now booked on the credits ledger. |
| D6 | Where the page lives | A hidden `tool` stage `rc3-script` in `text-to-video` only, opened from an admin-only link on the Story Adaptation page. | Same pattern as other tool stages; no stepper change; admin gate as #978. |

---

## 3. Requirements

- R1. An admin on a `text-to-video` project can open the RC3 Script page. Non-admins can't see
  the link or use the page.
- R2. The admin picks a source part (or the chapter text), fills the brief, and runs.
- R3. The run uses the provider and model Story Adaptation would use on this project (project
  `llmProvider`, else the deploy default), recorded on the run. Gemini and Anthropic are
  supported; OpenAI is refused with a message.
- R4. The prompt for each call is 00_common once + that stage's text once; the schema is sent
  once, as the structured-output schema. No other instruction text is added.
- R5. 01's reply and 02's reply are validated against the full package schemas. A reply that
  fails is stored with its errors and the run is `failed`, never shown as a script.
- R6. A `ready` script is checked with `check_script` against: paragraph IDs; story pack
  entity, location and event IDs; `required_events=()`, `locks=()`. Errors are shown.
- R7. Synopsis and screenplay views are rendered on the server with `render_story` /
  `render_screenplay`, using story pack `display_name`s, and stored with the script digest.
- R8. The PD can approve a run's script. The approval records the script digest, the approver
  and the time. A new run is a new script; its approval starts empty.
- R9. Each call's full request (system text, user payload, schema sent) and full reply are
  saved and listed on the page.
- R10. Nothing in Story Adaptation, Storyboard, Direction Analysis or `copyProject` changes.

---

## 4. Data

New Firestore subcollection `projects/{projectId}/rc3Runs/{runId}`, one doc per run:

| Field | Content |
|---|---|
| `status` | `running` / `blocked` / `failed` / `ready` |
| `source` | `{ partIndex | null, textDigest, paragraphCount }` (text itself in S3) |
| `brief` | the brief as entered (§5.1) |
| `model` | `{ provider, model }` actually used |
| `storyPack` | 01 payload, or null |
| `storyIssues` | 01 issues |
| `script` | 02 payload, or null |
| `scriptIssues` | 02 issues |
| `checkErrors` | `check_script` result |
| `views` | `{ story, screenplay, scriptDigest }` |
| `approval` | `{ scriptDigest, approvedBy, approvedAt } | null` |
| `calls` | `[{ stage, s3Key, promptVersion, usage, latencyMs, status }]` |
| `jobId`, `createdBy`, `createdAt` | |

Raw source text and every call's request/response go to S3 as JSON
(`rc3/{projectId}/{runId}/...`), not Firestore. A 60-second test source plus two full prompts
and replies can approach the 1 MiB document limit.

Old projects have no `rc3Runs`; nothing reads it outside this page. `copyProject` does not copy
it (R10).

---

## 5. Design

### 5.1 Brief

The package's `brief.example.json` fields, with test values pre-filled from the guide, plus one
added key:

- `production_conditions` (string): the PD's conditions as plain sentences: must-keep events,
  what stays hidden, what must not be added.

`provider_profile` and `limits` are sent as in the example (unverified, budget null); they
don't affect 01/02.

### 5.2 Inputs per call

| Call | User payload (JSON) |
|---|---|
| 01 | `brief`; `source_bundle` = `{ paragraphs: [{id, text}], glossary: [{id, type, name, description}] }`; `previous_state` = null |
| 02 | `brief`; `StoryPack` = 01 payload; `editorial_contract` (below); `source` = the paragraphs; `timing_feedback` = null |

`editorial_contract` = `{ source_ids, entity_ids, location_ids, event_ids, required_events: [],
locked_dialogue: [], allowed_disclosures: [], reorder_policy: null, design_policy: null }`. ID
lists come from the paragraphs and 01's story pack. Disclosures and policies are carried by
`brief.production_conditions` (intent, answered question 3).

System instruction = `00_common.txt` + the stage's `.txt`, joined by a blank line.

### 5.3 Prompt templates

Two `PromptTemplate`s in a new `app/prompts/rc3_templates.py`, `rc3_story_understanding` and
`rc3_adaptation_script`, each `version="v1"`, rendering the system text above. `00_common` has
no template of its own; it is part of both. File contents of `00_common.txt` and the stage file go into `_hash_extra`.
Registered in `ALL_PROMPT_TEMPLATES`, locked with `python -m scripts.prompts lock`.

### 5.4 Backend job

- `JobType.RC3_SCRIPT`, route `/api/v1/rc3-script-jobs/{submit,status,cancel}`, Taskiq task,
  handler `app/workers/handlers/rc3_script_generation.py`, following the CLAUDE.md
  "adding a job type" list.
- Submit takes `project_id`, `part_index`, `text`, `brief`. The backend reads the glossary
  itself.
- Handler: split paragraphs → save source to S3 → 01 → validate → (stop on `blocked`) →
  02 → validate → `check_script` → render views → write the run doc.
- Package code is imported from `app/prompts/rc3/contracts.py` as it is. `jsonschema==4.26.0`
  is added to `requirements.txt`.
- Gemini provider: add an optional `response_json_schema` path to
  `generate_structured_with_client`; existing callers pass nothing and are unchanged.
- Anthropic provider: no change; RC3 calls `generate_structured` with the package schema.
  Settings follow Story Adaptation (no `temperature`, no thinking config, as the provider
  already does).

### 5.5 Frontend

- Stage `{ key: 'rc3-script', visibility: 'tool' }` added to `TEXT_TO_VIDEO_STAGES` only, with
  an unused ID (40).
- Admin-only link on the Story Adaptation page, hidden unless `isAdmin`.
- Page: source picker (same list as Story Adaptation), brief form, Run button, run list.
  For a run: status, model, issues from 01 and 02, `checkErrors`, synopsis and screenplay
  views, Approve button (shows approver and time once approved), raw call list linking to the
  S3 JSON through the existing proxy.
- Proxies `/api/rc3-script/orchestrator/{submit,status,cancel}` and a `useRc3ScriptOrchestrator`
  hook with the standard snapshot-race and lost-on-navigation handling.
- All copy through `translations.csv` and typed `t()`; Korean first.

---

## 6. Security

- Submit is admin-only on the frontend proxy (session role), plus `X-Internal-Secret` to the
  backend as for every job.
- Approval is written with the session user's ID, never a value from the request body or the
  model.
- The brief's `production_conditions` is user text placed in the user payload as data, the
  same exposure as Story Adaptation's custom instruction. RC3 00_common already says source
  and inputs are data, not instructions.
- No `firestore.rules` exist in the repo; client-side writes are not further restricted here
  (same as #978, C1).

---

## 7. Risks and proof

| Risk | Proof |
|---|---|
| Gemini rejects or ignores the RC3 schema | Plan step 1: one paid call per prompt per provider on a short source with D1's schema; record accept / reject and full-schema validity. If Gemini rejects it, fall back to JSON mode with the schema in the user payload (still "schema once"). |
| Anthropic rejects `$defs` / `$ref` / `if` in a tool schema, or replies without a tool call | Same probe. A missing tool call is a `failed` call with the raw reply saved. If the schema is rejected, inline `$ref`s and drop `allOf` / `if` / `then` as for Gemini. |
| Anthropic provider is mid-change (uncommitted on the working tree: `claude-sonnet-5-5`, `tool_choice: auto`) | RC3 uses whatever version is on `rc3-test` when the probe runs; the run records the model actually used. |
| Model invents IDs not in the glossary | `check_script` reports `UNKNOWN_*`; shown, not hidden. |
| Long source exceeds output budget | Measure tokens on the test source; record truncation as `failed` with the raw reply saved. |
| `contracts.py` reads schemas with `read_text()` and no encoding | Linux worker default is UTF-8; Windows local test runs set `PYTHONUTF8=1`. |
| A/B unfair through model settings | Same `resolve_stage_llm`, `_thinking_budget_for` and `resolve_max_output_tokens` as Story Adaptation; model recorded per run. |

Done (intent measurement): one sandbox run on the test web novel ends `ready`, passes the full
schemas and `check_script` with no errors, both views render, and an approval is recorded.
Any `blocked` / `review` / `failed` result on the way is kept on the run.

---

## 8. Open questions

- ~~D1–D6~~ Confirmed 2026-10-29.
- Does the PD approve on this page, or in a test log (epic open question)? This spec builds the
  button; it's harmless if unused.
