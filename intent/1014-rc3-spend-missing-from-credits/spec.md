# Spec: RC3 spend reaches the credits ledger

- **Issue:** #1014 (child of #979)
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** accepted (2026-11-09)
- **Date:** 2026-11-09

Backend only, plus six label lines on the Credits page. No prompt, schema, RC3 doc field or
clip cost cap changes. No feature gate (D10).

---

## 1. Summary

Every RC3 paid provider call books one `credit_transactions` row at the moment it returns,
through one fail-open helper. LLM calls book from `call_stage`, the one place every RC3 LLM
call goes through. Frame images book after the Gemini image call. Clip renders book per Seedance
task, with a flagged duration estimate when Seedance returns no tokens. Freshly synthesized
lip-sync speech books through the same callback pipeline A already uses. RC3 docs and the cap
keep reading their own `costUsd` fields, untouched.

## 2. Facts (from code, 2026-11-09)

1. `CreditsService.record_credit(user_id, project_id, job_id, job_type, provider_id, cost_usd,
   update_job_doc=True)` (`services/credits.py:173`) writes the transaction, increments
   `user_credits/{user}` and `credit_stats/global_stats` (`stages.{job_type}`,
   `providers.{provider_id}`), then increments `job_queue/{job_id}.cost_usd`. Record only: no
   balance check or deduction. It has no field for extra metadata.
2. RC3 jobs are ordinary `job_queue` docs with `user_id`, `project_id` and `type`
   (`rc3_script`, `rc3_direction`, `rc3_storyboard`, `rc3_frame`, `rc3_video_request`,
   `rc3_clip`; `models/job.py:51-56`). Every RC3 handler loads `job` first
   (`rc3_script_generation.py:45`, `rc3_direction_generation.py:40`,
   `rc3_storyboard_generation.py:50`, `rc3_video_request_generation.py:48`).
3. **All RC3 LLM calls go through `call_stage`** (`workers/handlers/rc3_calls.py:146`): script
   (2 calls, 01 and 02), direction, storyboard, video request. It knows `provider_id`, `model`
   and token usage, and records them on the RC3 doc via `CallRecorder.record_call`. A call whose
   reply fails the schema still returned usage, so it was paid. A provider exception leaves
   `usage = None`.
4. `get_text_cost(model, in, out)` (`credits.py:124`) prices from `TOKEN_PRICING`; an unknown
   model falls back to `DEFAULT_COST_USD = 0.01`.
5. Frame: one `gemini_image_provider.generate_image` call per job
   (`rc3_frame_generation.py:135`). The doc gets `costUsd = get_credit_cost("image", "gemini")`
   only on success (`:182`); a paid image followed by an aspect, upload or "script changed"
   failure records nothing anywhere.
6. Clip: Seedance renders happen in `render()` (lip-sync path, possibly several attempts,
   `rc3_clip_generation.py:395`) and in the plain branch (`:470`). Each completed poll appends
   `{taskId, tokens, costUsd}` to `renders`; `costUsd` is `None` when Seedance returns no tokens.
   Polls that fail (moderation, provider error) append nothing. The cap reads the clip doc's
   `costUsd` / `costUnknown` and `history[]` (`:289-300`, `:520-545`).
7. `get_video_cost` (`credits.py:138`) has no `seedance` entry; it would return $0.01/s.
   Measured Seedance 2.0 fast rate: $0.60984 per 5s clip = $0.121968/s (sandbox project
   `vrG2mskV3K6cQf1A4UlH`, `credit_transactions`). RC3 uses the same model
   (`SEEDANCE_MODEL = "dreamina-seedance-2-0-fast-260128"`, `providers/seedance.py:39`).
8. Pipeline A books Seedance only when tokens come back (`video_generation.py:510`); no
   estimate.
9. RC3 TTS: three synthesis sites, none booked.
   - `rc3_lipsync.prepare` calls `v3_line(...)` and `reference_url(...)` without `on_tts`
     (`rc3_lipsync.py:105`, `:110`).
   - `rc3_lipsync.plain_mux` calls `v2_line(...)` with no `on_tts` and has no parameter for one
     (`:210`, `:226`).
   - Both `v3_line` and `v2_line` call `on_tts(chars)` only on a fresh synthesis (`:138`, `:160`).
   - `trailer_lipsync.py:89-108` passes `book = record_tts_credit(job, chars)` to the same
     functions; `dialogue_mux.record_tts_credit` is already fail-open.
10. RC3 sheets are drawn through `/api/prop-design/orchestrator/submit` and
    `/api/generate_bg_sheet/generate-image` (`Rc3Script/hooks/useRc3Sheets.ts:432`, `:454`),
    which already book under `prop_design_sheet` / `background`. Not part of this change.
11. Credits page: an unknown `job_type` still renders, labelled `job_type.replace(/_/g, " ")`
    and sorted last (`CreditsPage.tsx:524-532`, `STAGE_ORDER`/`STAGE_LABELS` at `:74`, `:95`).
12. RC3 Taskiq tasks are plain `@broker.task` (`workers/tasks.py`); verify in plan step 1 that
    none sets a retry, since a retried job would re-run paid calls (correctly booked again) but
    must not re-book calls it did not re-make.

## 3. Decisions

| # | Decision | Recommended | Why |
|---|---|---|---|
| D1 | One helper | New `book_rc3_cost(job, provider_id, cost_usd, *, estimated=False)` in `rc3_calls.py`: calls `record_credit` with `job.user_id`, `job.project_id`, `job.id`, `job.type.value`; catches every exception and logs a warning. Never raises. | Intent constraint: a ledger failure never fails or re-runs a job. One place for the fail-open rule. |
| D2 | `estimated` flag | `record_credit` gains `estimated: bool = False`; when true the transaction doc gets `estimated: true`. Absent otherwise. Existing callers unchanged. | Fact 1: no metadata field today. Intent: flagged estimate. Absent-when-false keeps old rows and new rows the same shape. |
| D3 | LLM calls | `CallRecorder` takes the `job` (new keyword arg). `call_stage` books `get_text_cost(model, inputTokens, outputTokens)` under `provider_id` right after the provider returns usage, before the schema check. No usage (provider exception) → nothing booked. | Fact 3: one choke point covers all five LLM calls. A schema-failed reply was still paid. |
| D4 | Frame images | `rc3_frame_generation` books `get_credit_cost("image", "gemini")` under `gemini` right after `generate_image` returns bytes, before output validation, repair, upload and the change checks. The doc's `costUsd` stays as is. | Fact 5: the image is paid once it returns, whatever fails after. Same price the doc already shows. |
| D5 | Clip renders | Book once per completed Seedance poll, at the same two points `renders` is appended (fact 6), under `seedance`. Tokens → `get_seedance_token_cost(tokens)`. No tokens → `durationSec × SEEDANCE_ESTIMATE_PER_SECOND` with `estimated=True`. Failed polls book nothing. | Intent Q3 answer. Each Seedance task is one row, so regenerations count and nothing counts twice. Failed polls: same rule as the doc and pipeline A. |
| D6 | Estimate rate | New `SEEDANCE_ESTIMATE_PER_SECOND = 0.121968` in `credits.py`, commented with its source (fact 7). Not added to `VIDEO_COST_PER_SECOND`. | Fact 7: `get_video_cost("seedance")` would give $0.01/s. A separate constant keeps pipeline A's token-only path (fact 8) unchanged. |
| D7 | Lip-sync TTS | `rc3_clip_generation` builds `book = record_tts_credit(job, chars)` and passes it to `prepare`, which passes it to `v3_line` and `reference_url`; `plain_mux` gains `on_tts: OnTts \| None = None` and passes it to `v2_line`. Booked under `job_type = rc3_clip`, provider `elevenlabs`. Cache hits book nothing. | Intent Q4 answer. Fact 9: same callback and helper as pipeline A, so cost rules match. |
| D8 | RC3 docs and cap | No RC3 doc field, `history[]`, `costUsd`, `costUnknown` or cap logic changes. The ledger is written beside them, never read by RC3. | Intent constraint: cap behaves as today. |
| D9 | Credits page | Add the six `rc3_*` job types to `STAGE_ORDER` (after `image`, before `video`, in pipeline order) and `STAGE_LABELS` ("RC3 Script", "RC3 Direction", "RC3 Storyboard", "RC3 Frame", "RC3 Video Request", "RC3 Clip"). | Intent Q2: one row per job type. Fact 11: rows would show without this, but as "rc3 video request" sorted last. Labels stay English like their neighbours. |
| D10 | Gate | None. Ships on. | Record only, fail-open, nothing user-visible changes; a gate would only hide spend. |
| D11 | Old decisions | Add a line "Superseded by #1014 (credits are booked)" under #980 D5, #982 D10 and #983 D11, and fix the "no credits" sentences in the seven RC3 handler docstrings. | Intent constraint: those docs say the opposite of the new behavior. |

## 4. Requirements

- R1. One RC3 script job books exactly two rows (`rc3_script`, the LLM provider), one per
  `call_stage` call, with cost equal to `get_text_cost` of the usage recorded in the run doc's
  `calls[]`. Direction, storyboard and video request jobs book one row each the same way.
- R2. A `call_stage` call whose reply fails the schema books a row; one whose provider raises
  books none.
- R3. One frame job that returns an image books one `rc3_frame` / `gemini` row of $0.039, even
  when the job then fails on upload or "script changed".
- R4. A clip with N completed Seedance renders books N `rc3_clip` / `seedance` rows, one per
  `taskId`. A render without tokens books `durationSec × 0.121968` with `estimated: true`.
- R5. A clip whose line is freshly synthesized books one `rc3_clip` / `elevenlabs` row per
  synthesis (v3 line, v2 reference, plain mux v2); a fully cached line books none.
- R6. When `record_credit` raises, every RC3 job ends with the same status, doc fields and
  chain behavior as when it succeeds.
- R7. RC3 clip docs, frame docs and the cap (`BUDGET_REACHED`, `COST_UNKNOWN`) are identical
  before and after this change for the same renders.
- R8. On one sandbox RC3 run, script to last clip: the project's `credit_transactions` sum for
  `rc3_*` rows equals the sum of RC3 doc costs (LLM usage priced with `get_text_cost`, frame
  `costUsd`, clip `costUsd` and `history[].costUsd`) plus TTS rows, within $0.01.
- R9. The Credits page shows the six RC3 rows with their labels, between Image Generator and
  Video Generator.
- R10. Pipeline A booking is byte-for-byte unchanged (no new arg passed, no new constant read).

## 5. Risks and proof

- **Risk: estimate is wrong for audio-on renders.** The $0.121968/s rate was measured on silent
  pipeline A clips; RC3 lip-sync clips send `generate_audio=True`. Accepted: rows are flagged
  `estimated` and the case is rare (fact 8: Seedance usually returns tokens). Proof: count
  `estimated` rows after a week.
- **Risk: non-Gemini models in `TOKEN_PRICING` miss.** An unlisted model books $0.01 per call
  (fact 4). Same behavior as every other stage; not fixed here.
- **Risk: Seedance charges for failed or moderated tasks.** Unknown. Booking nothing matches the
  doc and pipeline A; a later measurement can change it.
- **Risk: a ledger write slows a job.** One Firestore batch per paid call; LLM and render
  latencies are seconds to minutes. Not measured, judged negligible.
- **Proof:** unit tests with a fake credits service for D3–D7 and R6 (raising service).
  Sandbox: query `credit_transactions` for RC3 rows before (expect zero, intent baseline) and
  after one full run, then check R8 and R9 by hand.

## 6. Out of scope

Backfill; speech-to-text cost; billing or balances; price table changes beyond D6; RC3 sheet
booking (already booked, fact 10); pipeline A.
