# Intent: Each RC3 eval run is a full sandbox job that takes minutes, so trying many prompt variants is too slow to do

- **Author:** Rafi Ramadhan
- **Issue:** #1078 (follows #1073 and #1077, needed by the prompt optimizer)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

#1073 runs every eval case as a real RC3 script job on the sandbox backend (#1073 P1). That was the right call for
phase 1: it uses the production code as deployed, with no refactor. It doesn't scale to trying many variants:

- **Every run is a full job.** The runner submits through the API, the worker downloads the text from S3, reads the
  contract, glossary, series canon and previous state from Firestore, writes progress to the run doc, and the runner
  polls that doc every 10 seconds for up to 15 minutes (#1073 plan step 5). A run takes minutes, and at most 3 run at
  a time.
- **Every case needs a sandbox project** and a priming run before its contract applies (#1073 S3).
- **Everything is re-run, even what didn't change.** A trial of 02 wording also re-runs 01 story understanding on
  every case and repeat, though 01 is unchanged.
- **Only what's deployed can run.** A candidate has to be deployed to sandbox, or reached through the trial path of
  intent/1077-rc3-accepted-rules-are-never-tried (D1).
- **The scale needed is far above this.** One optimizer generation is, for example, 10 variants × 40 train cases × 3
  repeats = 1,200 runs. At a few minutes each, 3 at a time, that's most of a day per generation, and an optimizer
  needs many generations.

The logic can't simply be called from a script today, because it isn't separate from the I/O.
`app/workers/handlers/rc3_script_generation.py` (`_run_script`, about 250 lines) interleaves the two:

- **I/O:** S3 download; Firestore reads (contract, run doc, glossary, series canon, previous state, place sheets);
  run doc updates through the recorder; cancellation checks; job status; starting 07.
- **Logic:** paragraph split; contract selection; source bundle; the 01 and 02 calls (`call_stage`, which also
  records through the recorder); place remapping; speaker, voice-over and locked-line repairs; `check_script`;
  fidelity; views; speech load; scene text.

Much of the logic already lives in `app/core/` (`rc3_script`, `rc3_fidelity`, `rc3_duration`, `rc3_workflow`), but
the order of steps, which switches apply and how results combine exist only in the handler. #1073's constraint
applies: if a runner re-implements that order, its scores mean nothing.

## Proposed outcome

The script step's logic runs as a function, called both by the worker and by an offline eval runner.

1. **Split the handler, don't copy it.** A function in `app/core/` takes every input the handler reads today:
   - the text and split mode, the glossary, the brief, the contract;
   - series canon and previous state;
   - the switches that change behaviour, as explicit values instead of reads of `settings`, in one typed object
     shared by the worker and the runner, so a new switch can't be added to one and forgotten in the other;
   - the provider, model and templates.

   It returns everything the handler writes: StoryPack, script, issues, repairs, check errors and refs, the fidelity
   record, views, speech load and scene text. It performs no Firestore, S3 or job-queue I/O.

   The handler then does three things: read the inputs, call the function, write the results. Its behaviour is
   unchanged: the same run doc fields, the same progress marks, cancellation still checked between 01 and 02, and 07
   still started after.
2. **Templates are arguments.** The function takes the 01 and 02 templates as arguments instead of importing the
   active ones. The worker passes the registry's; the offline runner can pass a candidate without deploying it. This
   is for the optimizer and for fast offline trials. It doesn't replace the sandbox trial path of
   intent/1077-rc3-accepted-rules-are-never-tried (D1), which stays the way a kept change is confirmed.
3. **An offline runner.** `scripts/rc3_eval/` gets a local mode that calls the function straight from the case files:
   - no sandbox project, priming run, polling or credits;
   - the contract and glossary are read from the case;
   - switches come from a named profile (`app/core/rc3_profiles.py`), recorded with every run;
   - model calls go to Gemini with the sandbox key, as today.
4. **Stage caching.** When only 02 changes, 01's StoryPack is reused from a cache keyed by the case digest, the 01
   template version, the model and the switches that affect 01. Cached runs are marked as such. Because caching also
   freezes 01's variation, results from cached runs are compared only with other cached runs, and a kept change is
   confirmed with full runs.
5. **Parity before trust.** Local results count only after a parity check:
   - **Same code path:** given the same model replies (recorded, and replayed through a fake provider), the handler
     and the offline runner produce the same results field for field. These are unit tests, because this work changes
     production code. The fields left out of the comparison (timestamps, run and job IDs, measured durations) are
     listed in the test, and nothing else is.
   - **Same scores:** on the same cases, prompts and switches, local and sandbox score distributions agree within the
     noise measured in intent/1075-rc3-eval-score-is-not-trusted.
6. **Throughput and cost control.**
   - Concurrency set by the provider's rate limits rather than a fixed 3.
   - Retries with backoff on rate-limit errors, counted in the report.
   - A budget per experiment (calls, tokens and estimated cost). The runner stops when the budget is reached and
     reports what it finished.
   - Time and cost recorded per run and per experiment.

## Affected users and systems

- Users: whoever runs trials (#1072 phase 2) and, later, the optimizer.
- Backend: `app/workers/handlers/rc3_script_generation.py` becomes I/O around a new function in `app/core/`. This is a
  production change, meant to change no behaviour. `call_stage` (`app/workers/handlers/rc3_calls.py`) is split so its
  recording is optional.
- Scripts: `mithril-backend/scripts/rc3_eval/` (local mode, cache, budget, parity check).
- Tests: new unit tests for the function and the handler with replayed model replies.
- Prompts: none change. `app/prompts/rc3/` is not touched.
- Data: a local cache of 01 replies under `mithril-backend/.rc3_eval/` (git-ignored).

## Constraints

- **One implementation.** The worker and the runner call the same function. Nothing in the order of steps, the
  repairs or the checks is duplicated in `scripts/`.
- **No behaviour change in production.** The same run doc fields and values for the same model replies, proven by the
  replay tests. Field names and order of updates that the studio reads stay as they are.
- **Switches are explicit.** The function never reads `settings` itself. The worker passes today's settings; the
  runner passes a recorded profile. This also makes every run's switches visible.
- **Candidates stay offline.** A template passed as an argument in the runner never reaches the registry or a
  deployed worker.
- **Secrets as today.** The runner uses the sandbox's Gemini key through `scripts/_sandbox.py`, and needs no
  Firestore or S3 credentials in local mode.
- **Sandbox runs remain.** Sandbox runs through the deployed backend stay the reference. Baselines that are compared
  with production behaviour, and the confirmation of a kept change, come from them.

## Out of scope

- 07 semantic review in local mode. It's reported and not scored (#1073), so it can come later.
- Stages after the script (direction, sheets, storyboard, video).
- The optimizer, and how candidates are proposed.
- Changing any RC3 prompt or check.
- Running the eval in CI.

## Measurement

- **Parity, code:** replay tests show the handler and the runner produce identical results on at least the 14 phase 1
  cases.
- **Parity, scores:** local and sandbox scores agree within measured noise on the full case set.
- **No production change:** sandbox runs on the same input before and after deploying the split produce the same run
  doc fields, and the existing backend suite passes.
- **Speed:** one generation (variants × train cases × repeats, sized in Q1) finishes within the time target set in
  Q1, with and without the 01 cache.
- **Cost known:** the cost per run and per generation is reported, with and without the cache.

## Dependencies

- #1073: case format and runner.
- intent/1075-rc3-eval-score-is-not-trusted: the noise used for score parity.
- intent/1077-rc3-accepted-rules-are-never-tried: its cycle-time measurement shows whether running the eval is the
  bottleneck for manual trials, which decides whether this starts before the optimizer is planned. That work doesn't
  depend on this one (its trials go through sandbox). The optimizer needs this work either way.
- Later-chapter cases (intent/1076-rc3-eval-case-set-is-too-small Q3) need series canon and previous state in the case
  for local mode to cover them.

## Open questions

Settled on 2026-12-01 in [spec.md](spec.md) §6: Q1 a staged generation of about 340 runs, 2 hours cached and 4
uncached; Q2 two model stages with place data passed in; Q3 by #1076's context snapshot; Q4 a per-machine cache; Q5 the
eval's own Gemini key with adaptive concurrency. The original questions follow.

- **Q1:** The target: how big is one generation, and how long may it take?
- **Q2:** Where does the function's boundary sit: does it include place remapping (which reads place sheets from
  Firestore), or does the handler pass the sheets in? Suggested: the handler passes them in, so the function keeps
  to "no I/O".
- **Q3:** Do series canon and previous state go into the case files, so later-chapter cases can run locally, or do
  those cases stay sandbox-only?
- **Q4:** Can the cache be shared across people (for example in S3), or is it per machine?
- **Q5:** What are the provider's real rate limits for the eval's key, and should the eval have its own key so it
  can't slow sandbox users down?
