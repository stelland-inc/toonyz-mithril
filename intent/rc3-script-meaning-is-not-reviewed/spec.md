# Spec: A meaning review of an RC3 script before the PD approves it

- **Issue:** #1059
- **Intent:** [intent.md](intent.md)
- **Author:** mizan
- **Status:** draft
- **Date:** 2026-11-25

Checkpoint A only. Behind `RC3_SEMANTIC_REVIEW_ENABLED` (default off, in no quality profile). Advisory: nothing
downstream reads the result.

---

## 1. Summary

When a script run becomes `ready`, the script worker queues a new job, `rc3_semantic_review`. It makes one model call
with RC3 prompt 07 and writes the reply to its own document under the run. The script step shows it beside the
approval. After an edit the review shows as out of date, and the PD can start another with a button.

## 2. Facts (from code, 2026-11-25)

1. 07 is not loaded. `rc3_templates.py` renders `00_common` + stage text + language block (`_system_text`). The
   `.txt` contents go into each template's hash, and `prompts.lock.json` locks it.
2. `SHA256SUMS.txt` lists 07 at `aafdb7a4…`, which matches the file today.
   `test_prompt_files_match_delivered_checksums` covers 00–03 and 05 only.
3. `review.schema.json` is a package schema, so `call_stage(schema_name="review")` sends and validates it as is
   (`rc3_script.gemini_schema` strips its conditional blocks for Gemini). Probed
   2026-11-25: Gemini accepts it, but a `review` reply with findings and no `issues` failed the `allOf` Gemini never saw
   (see D15).
4. `call_stage` (`rc3_calls.py:348`) books the usage, then on an error writes `status: "failed"` through
   `recorder.update` and raises `RunStoppedError`. `CallRecorder` writes to whatever `update` it is given.
5. A script becomes `ready` in `rc3_script_generation.py` at the `recorder.update` after `render_views`; the job is
   marked completed just after. The PD edit route (`rc3_script_jobs.py`) is synchronous and makes no model call.
6. The run stores `storyPack`, `brief`, `script`, `views` (with `scriptDigest`) and `source.s3Key`. It does **not**
   store the paragraphs (re-split with `paragraph_split_mode(run)`) or the fidelity contract (re-chosen with
   `select_contract`, as the edit route does).
7. `editorial_inputs(contract)` gives `locked_dialogue`, `must_keep_source_refs` and `dialogue_policy`. It never gives
   `required_events`, which 07 names. With no contract it gives nothing.
8. Submit-time spend check: `enforce_spend` (402). Worker-time check: `spend_decision(user_id, estimate, exclude_job_id)`.
   `committed_usd` counts every unfinished `rc3_*` job at its `credit_limit` estimate.
9. `autoStarts/{key}` under a run is the existing once-only lock, with `rc3_auto_start.lock_key(stage, upstream, digest)`.
10. The language rule (#1010, `rc3_language.py`) writes every non-provider field in Korean, for every stage. It is
    static text inside a locked template, so it cannot follow the UI language of one PD.
11. `resolve_stage_llm("story_adaptation", …)` picks the script's model. RC3 text calls accept Gemini and Anthropic
    (`SUPPORTED_PROVIDERS`). Anthropic resolves its own API key.
12. `app/runtime/reaper.py` holds the RC3 job types it recovers (`RC3_TYPES`, `enqueue`, `_stage_status`).
13. The page reads run documents through Firestore. The Firestore rules are not in this repo.
14. `SourceChecks.tsx` already hides a result whose digest is not the script's. `RunDetail.tsx` holds the approve button;
    `utils/reviewItems.ts` builds its list, where `blocking` means "the server refuses".

## 3. Decisions

| # | Decision | Choice | Why |
|---|---|---|---|
| D1 | Template | `rc3_semantic_review` v1: `00_common` + 07 + `language_lines("semantic_review")`. Package files unchanged. | Fact 1; #979 exception. |
| D2 | Language | Korean for `observation`, `suggested_fix`, `unverified_items[]` and `issues[].message`; names and quotes as written. IDs and enums unchanged. | Fact 10. Accepted 2026-11-25. |
| D3 | Model | Settings `rc3_semantic_review_llm_provider = "gemini"`, `rc3_semantic_review_llm_model = "gemini-3.8-flash"`. The script's per-job `llm_provider` is not used. Any provider outside `SUPPORTED_PROVIDERS`, or a missing key, fails the review with `invalid_request`. | Owner: Gemini first, change later by configuration. |
| D4 | Job | New `JobType.RC3_SEMANTIC_REVIEW`, handler `rc3_semantic_review.py`, task with `job_lease`, added to the reaper (fact 12). | Own failure, own retry. |
| D5 | Document | `rc3Runs/{runId}/semanticReviews/{jobId}`. The handler's `CallRecorder.update` writes here, never to the run. | Fact 4: this keeps a failure off the script. |
| D6 | Automatic start | After the script job is marked completed, in a fail-open block: gate on → claim `autoStarts` with `lock_key("semantic_review", runId, scriptDigest)` → `spend_decision` → create job and document → queue. Any exception is logged and never changes the script job. | Facts 5, 8, 9. The lock survives a replayed script job. |
| D7 | Balance too low | No job. The document is written as `not_run` with the refusal code. The script run is unaffected and its submit estimate is unchanged. | The review must not make a script unaffordable. |
| D8 | Manual start | `POST /rc3-semantic-review-jobs/submit` `{project_id, run_id, script_digest}`. Uses `enforce_spend`. Refuses: gate off (404), run not found (404), not ready (409), digest changed (409), a review of this digest already running (409). A finished one may be run again. | Intent 1 and 6. |
| D9 | Who may start | Every user who can submit an RC3 script: the same session check as script submit, no project check. The user who starts it pays. The status route answers the job's own user only. | Owner decision 2026-11-25. |
| D10 | Estimate | `JOB_ESTIMATE_USD["rc3_semantic_review"] = 0.10`, provisional; re-tuned from the measurement. | Rough estimate is $0.06 on Flash before thinking tokens. |
| D11 | Input | See §4. No direction, assembled request or `rc3_source_checks` candidates. | Checkpoint A; intent Q4. |
| D12 | Stale result | Digest is read when the job runs. Queued digest no longer current → status `superseded`, no model call. Edited during the call → result kept with the digest it reviewed. | An old result never passes as new, and no call is paid for a script already replaced. |
| D13 | Visible only | `checkErrors`, `status`, `approval`, `reviewItems` blocking counts and every downstream stage ignore the review. Approval stays available while a review runs. | Intent 7. |
| D14 | `status` in the reply | Stored as `replyStatus`. A `blocked` reply (null payload) shows its `issues` as "could not review", not as no findings. | Intent constraint. |
| D15 | Reply validation | `core.reply_errors`: the schema as sent to Gemini, null payload if and only if `blocked`, and `blocked` needs an issue. The package rules that `review` needs an issue and `ready` has none are not checked. The reply is stored as it came. | Fact 3: those rules discard usable findings. Approved 2026-11-25. |

## 4. Request

```
{
  "brief":              run.brief,
  "source":             paragraphs,             # [{id, text}] as 02 received them
  "StoryPack":          run.storyPack,
  "editorial_contract": {**build_editorial_contract(paragraphs, storyPack), **editorial_inputs(contract)},
  "script":             run.script,
  "story_view":         the run's rendered story view,
  "previous_findings":  [...]                   # only when they exist, see below
}
```

- `contract` is chosen with `select_contract` under `rc3_fidelity_contract_enabled`, as the edit route does. Its digest,
  or why it was skipped, is stored on the review.
- `previous_findings` are those of the newest finished review of the same run with a **different** `scriptDigest`. The
  key is left out when there are none.
- The key names match 02's. `direction` and the assembled request are absent, not null, so 07 puts them under
  `unverified_items`.

## 5. Stored document

`semanticReviews/{jobId}`:

| Field | Value |
|---|---|
| `status` | `running`, `done`, `failed`, `not_run`, `superseded` |
| `scriptDigest` | the script reviewed |
| `trigger` | `auto` or `manual` |
| `requestedBy` | user ID |
| `provider`, `model`, `promptVersion` | what ran |
| `replyStatus`, `findings`, `unverifiedItems`, `issues` | the reply; `findings` in the model's order |
| `contractDigest`, `contractSkipped` | fidelity contract used, or why not |
| `previousReviewId` | when previous findings were sent |
| `calls`, `error`, `refusalCode` | as other RC3 documents |
| `createdAt`, `finishedAt` | server times |

A `not_run` document has no job, so it has a generated ID. No existing field or document changes.

## 6. Page (`rc3-script`)

- A "Meaning review" section in the review panel, shown when the run is `ready` and the gate is on (through the existing
  RC3 config response).
- States: running; done; out of date; failed, not run or could not review, each with its reason and **Review again**;
  never reviewed (older runs), with **Review**.
- Done: findings by severity (`critical`, `major`, `minor`), each with location, observation, repair stage and suggested
  fix. `location` is free text. Beat and scene IDs found in it that exist in the script link to that line; otherwise it
  is shown as plain text.
- `unverifiedItems` in their own collapsed list: "Not checked".
- No findings: "The review reported nothing. This does not replace your own check."
- Out of date: digest differs from the run's. Findings stay readable, greyed, with **Review again**.
- The newest document is shown. Its findings are never added to the `blocking` or `warning` counts.
- Copy in `public/translations.csv` (ko first, en), typed `t()`, `interpolate` for counts.

## 7. Requirements

- R1. Gate off: no job, document, lock, model call, page section or changed request. The submit route answers 404.
- R2. Gate on: one `ready` run queues exactly one automatic review, also when the script job is replayed.
- R3. A provider error, an invalid reply, a crash, a failed queue or a low balance leaves the script run `ready`, its job
  completed, and approval working.
- R4. The system text is `00_common` once, 07 byte for byte, then the language block.
- R5. Usage is booked under `rc3_semantic_review`, including a reply that fails the schema.
- R6. A `blocked` script run starts no review.
- R7. After an edit the review shows as out of date. No review starts by itself.
- R8. Previous findings are sent only as §4 says.
- R9. No approval, direction, storyboard, frame or clip path reads `semanticReviews`.
- R10. Provider and model can be changed through settings alone, among the supported providers.

## 8. Risks

- **Writer and reviewer share a model.** Accepted by the owner; measured (intent).
- **False findings cost PD attention.** Advisory, and off until the measurement passes.
- **`required_events` is never sent** (fact 7). 07 will compare `must_keep_source_refs` instead, or report it as not
  verified. Package wording is not changed for this.
- **No fidelity contract on most runs.** Locked-line checks then have nothing to compare; 07 should say so.
- **Firestore rules** (fact 13) may not allow the page to read the new subcollection. **Check before building.** If they
  don't, change the rules or serve the review from a backend GET route.
- **Gemini and the schema** (fact 3): `payload` is `anyOf` a `$ref` and null. Probe one real call first.
- **1 MiB limit:** the request and reply go to S3 through `CallRecorder`; the document keeps findings only.

## 9. Proof

1. Template: text order and hash; 07 and `review.schema.json` against `SHA256SUMS.txt`; `prompts.lock.json` updated; the
   language block names only this stage's fields. Extend the checksum test to 07.
2. Handler: done, schema failure, provider failure, `blocked` reply, superseded before the call, edited during it,
   contract chosen / skipped / absent, previous findings present / absent, unsupported provider, missing key.
3. Script handler: gate off makes identical writes; automatic start once; each R3 failure; R6.
4. Route: every refusal in D8 and D9, spend refusal, second run of a finished review.
5. Reaper and `committed_usd`: the new job type is recovered, counted and priced.
6. Page: each state in §6; approve button unchanged in all; out-of-date display; unknown location.
7. Full backend and frontend tests, `npx tsc --noEmit`, `npm run lint`, `npm run i18n:generate -- --check`.
8. One paid sandbox call, then the intent's measurement before the gate is turned on for PDs.
9. Update `scripts/rc3_prompt_map`, which says 07 is not called.

## 10. Open questions

Answered 2026-11-25 (user): Korean findings are fine (D2); all users may start a review by hand (D9); the measurement bar
is accepted. The PDs are the users.

None open.
