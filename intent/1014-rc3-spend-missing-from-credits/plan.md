# Plan: RC3 spend reaches the credits ledger

Source: intent/1014-rc3-spend-missing-from-credits/intent.md, spec.md
Issue: #1014
Status: done (sandbox-verified by Rafi 2026-11-16)
Date: 2026-11-09

## Context
RC3 has been the main text-to-video pipeline since 2026-11-06, but its handlers never call
`CreditsService.record_credit`. That was a test-lane decision (#980 D5, #982 D10, #983 D11) that
was never revisited, so Credits / Cost by Stage show $0 for RC3. The fix: one fail-open helper,
called at each point where a paid call returns (LLM, frame image, Seedance render, fresh TTS). RC3
records and the clip cost cap stay unchanged. Spec accepted 2026-11-09.

Fact 12 checked during planning: RC3 Taskiq tasks (`workers/tasks.py:1525+`) are plain
`@broker.task` + `@isolate_job_scope` with no retry and no `retry_failed_*`, so a job is never
re-run behind the handler's back. No dedup key needed.

## Files that change

Backend (`mithril-backend/`)
| File | Change | Req |
|------|--------|-----|
| app/services/credits.py | `record_credit(..., estimated=False)` writes `estimated: true` only when set; new `SEEDANCE_ESTIMATE_PER_SECOND = 0.121968` with source comment | R4, R10 |
| app/workers/handlers/rc3_calls.py | new `book_rc3_cost(job, provider_id, cost_usd, *, estimated=False)` (fail-open); `CallRecorder(..., job=None)`; `call_stage` books `get_text_cost` once usage is in hand, before the schema check | R1, R2, R6 |
| app/workers/handlers/rc3_script_generation.py, rc3_direction_generation.py, rc3_storyboard_generation.py, rc3_video_request_generation.py | pass `job=job` to `CallRecorder`; docstring "no credit calls" fixed | R1 |
| app/workers/handlers/rc3_frame_generation.py | book `get_credit_cost("image","gemini")` right after `generate_image` returns; docstring | R3 |
| app/workers/handlers/rc3_clip_generation.py | book each completed render (in `render()` and the plain branch) via a local `book_render(tokens)`; build the TTS `book` callback and pass it to `prepare` and `plain_mux`; docstring | R4, R5, R7 |
| app/workers/handlers/rc3_lipsync.py | `prepare(..., on_tts=None)` forwards it to `v3_line` and `reference_url`; `plain_mux(..., on_tts=None)` forwards it to `v2_line`; docstring | R5 |
| tests/test_credits_estimated.py (new) | `estimated` flag shape; default call unchanged | R4, R10 |
| tests/test_rc3_calls_booking.py (new) | `call_stage` booking: ok / schema-fail / provider-raise; `book_rc3_cost` swallows errors | R1, R2, R6 |
| tests/test_rc3_frame_handler.py, test_rc3_clip_handler.py, test_rc3_clip_lipsync.py, test_rc3_script_handler.py | add booking assertions with a fake credits service | R1, R3–R7 |

Frontend (`src/`)
| File | Change | Req |
|------|--------|-----|
| src/components/Mithril/CreditsPage.tsx | six `rc3_*` entries in `STAGE_ORDER` (after `image`, before `video`; renumber the order) and `STAGE_LABELS` | R9 |

Docs (`intent/`)
| File | Change | Req |
|------|--------|-----|
| intent/980-…/spec.md, 982-…/spec.md, 983-…/spec.md | "Superseded by #1014 (credits are booked)" under D5 / D10 / D11 | D11 |

## Order of work
Each step is one commit and leaves `pytest` green.

1. **Baseline (R8).** On sandbox Firestore, read-only: count `credit_transactions` where
   `job_type` starts with `rc3_`. Done when: the count is written in the plan (expected 0).
   **Baseline (2026-11-09, project `toonyz-mithril-sandbox`): 0 `rc3_*` transactions of 5347 in total.**
2. **Ledger flag + estimate constant (R4, R10).** `credits.py` only. Done when:
   `tests/test_credits_estimated.py` passes with a fake batch: `estimated` is absent by default
   and `True` when passed, and the existing callers' positional/keyword calls are unchanged.
3. **Helper + LLM booking (R1, R2, R6).** `book_rc3_cost` and the `CallRecorder.job` keyword
   (default `None` = no booking, so the frame and clip code compiles untouched). `call_stage`
   books when `usage` is set, whether or not the schema check passes. Wire `job=job` in the four
   LLM handlers. Done when: `test_rc3_calls_booking.py` + `test_rc3_script_handler.py` pass, with
   two rows for one script job whose cost equals `get_text_cost` of the recorded `calls[].usage`,
   one row for a schema-fail, none for a provider raise, and the same job result when the fake
   service raises.
4. **Frame booking (R3, R6).** Done when: `test_rc3_frame_handler.py` shows one `rc3_frame` /
   `gemini` $0.039 row on success and on an upload failure after the image returned, and none
   when `generate_image` raises.
5. **Clip render booking (R4, R6, R7).** `book_render(tokens)` next to both `renders.append`
   sites. Cost from tokens, else `durationSec × SEEDANCE_ESTIMATE_PER_SECOND` with
   `estimated=True`. Clip doc writes are not touched. Done when: `test_rc3_clip_handler.py` and
   `test_rc3_clip_lipsync.py` show N rows for N completed renders, an estimated row for
   `tokens=None`, no row for a failed poll, clip doc fields and cap outcomes identical to before,
   and the chain unaffected when booking raises.
6. **TTS booking (R5).** `on_tts` through `prepare` and `plain_mux`; the clip handler passes
   `lambda chars: record_tts_credit(job, chars)`. Done when: `test_rc3_clip_lipsync.py` shows
   one `elevenlabs` row per fresh synthesis (v3 line, v2 reference, plain-mux v2) and none on a
   full cache hit; `trailer_lipsync` tests still pass unchanged.
7. **Credits page labels (R9).** Done when: `npx tsc --noEmit` and `npm run lint` exit 0.
8. **Docstrings + superseded notes (D11).** Done when: `grep -n "no credit\|No credit" mithril-backend/app/workers/handlers/rc3_*.py` returns nothing.
9. **Sandbox run (R8, R9).** Deploy to sandbox; one RC3 run, script to last clip, on an
   existing sandbox project (paid run, about $1–5; ask the user first). Done when: the `rc3_*`
   ledger sum for that project matches RC3 doc costs + TTS rows within $0.01, and the Credits
   page shows the six rows in order.

## Risks
| Risk | Why it matters | Mitigation |
|------|----------------|------------|
| **Riskiest: step 5, clip handler.** Hot path with the cap, chain, lip-sync and history logic | A booking error or reorder could break the cap or stop a chain | Booking is a fire-and-forget call through `book_rc3_cost` placed next to `renders.append`; no clip doc line changes; tests assert doc fields before vs after |
| `CallRecorder` signature change | Every RC3 LLM handler builds one | Keyword-only with default `None`; existing tests unchanged |
| `plain_mux` / `prepare` signature change | `trailer_lipsync` also calls `rc3_lipsync` functions | New params are keyword args with `None` defaults; trailer calls untouched |
| Estimate wrong for audio-on renders | Lip-sync clips send `generate_audio=True` | Flagged `estimated`; counted after a week (spec §5) |
| Ledger write adds latency | One Firestore batch per paid call | Negligible against seconds-to-minutes calls; not measured |

## Rejected alternatives
- **Book from doc writes** (when `costUsd` lands on the frame/clip doc): misses paid calls
  that fail later (spec fact 5) and fires again on history rewrites, so it double-counts.
- **Book in `CallRecorder.record_call`**: it runs for failed calls with no usage too, and it is a
  logging seam, not a pricing one; `call_stage` has the model and usage in hand.
- **Add `seedance` to `VIDEO_COST_PER_SECOND`**: would leak into `get_video_cost` callers;
  pipeline A deliberately books Seedance by tokens only.
- **Dedup key on transactions (task id)**: no retry path exists (fact 12), so it would be unused
  complexity.
- **Feature gate**: record-only and fail-open; a gate would only hide spend (spec D10).

## Proof
- R1, R2: `tests/test_rc3_calls_booking.py`, `tests/test_rc3_script_handler.py`
- R3: `tests/test_rc3_frame_handler.py`
- R4: `tests/test_rc3_clip_handler.py`, `tests/test_credits_estimated.py`
- R5: `tests/test_rc3_clip_lipsync.py`
- R6: raising fake credits service in each of the handler tests above
- R7: clip-doc and cap assertions in `test_rc3_clip_handler.py` (existing cap tests stay green)
- R8: sandbox query, baseline from step 1 (expect 0) against the run in step 9, $0.01 tolerance
- R9: Credits page on sandbox; `npx tsc --noEmit`, `npm run lint` exit 0
- R10: full `pytest` in `mithril-backend` green; `test_credits_estimated.py` default-shape case
- All: `cd mithril-backend && pytest` and `npm run lint` exit codes reported

## Out of scope
Backfill; speech-to-text cost; billing/balances; price changes beyond the estimate constant;
RC3 sheet booking (already booked through prop design / background); pipeline A. Deferred:
counting `estimated` rows after a week (follow-up, not this issue).
