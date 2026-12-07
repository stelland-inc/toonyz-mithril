# Plan: RC3 eval runs take minutes each

Source: intent/1078-rc3-eval-runs-take-minutes-each/intent.md, spec.md
Issue: #1078
Status: draft
Date: 2026-12-01
Revised: 2026-12-04 with the spec (its section 7): step 1's switch list, constructors and handler-side list; steps 3
and 15 read switches from the run's `envConfig`.

## Context

Every eval run is a full sandbox job taking minutes, 3 at a time. This plan:

1. Pins today's script handler with replay tests and golden files (spec S8).
2. Moves its logic into `prepare`, `understand` and `adapt` in `app/core/rc3_script_step.py`, with switches as one
   typed object and model calls through an injected `ask` (S1–S7).
3. Deploys that to sandbox and compares before and after (F9).
4. Adds a local mode to the eval runner, with a 01 cache, the eval's own Gemini key, adaptive concurrency and a
   budget, then checks local against sandbox (S9–S13, L1–L7).

**Production change:** steps 1–9 (weeks 6–8). Meant to change no behaviour, proven by the replay tests and the
sandbox comparison. Steps 10–16 are scripts only.

Coding is about 10–14 days. It can start as soon as there are recorded sandbox runs of approved eval cases (from
#1073) to build fixtures from.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/core/rc3_switches.py` (new) | `ScriptSwitches`, `from_settings`, `from_env_config`, `from_profile`, `HANDLER_SIDE` list | F1, S3 |
| `mithril-backend/app/core/rc3_env_config.py` | `rc4_adaptation_rules_enabled` added to `EXTRA_KEYS` | F1, S3 |
| `mithril-backend/app/core/rc3_script.py` | `voiceover_enabled` parameter on `voiceover_allowed`, `run_check_script`, `run_check_error_refs` | F2, S4 |
| `mithril-backend/scripts/rc3_replay_fixture.py` (new) | Build a replay fixture from a sandbox run | F3 |
| `mithril-backend/tests/fixtures/rc3_replay/` (new) | Fixtures and golden files | F3, F4 |
| `mithril-backend/tests/test_rc3_script_replay.py` (new) | Drive the handler on fixtures; compare goldens | F4, F8 |
| `mithril-backend/tests/test_rc3_switches.py` (new) | Switch coverage | S3 |
| `mithril-backend/app/workers/handlers/rc3_calls.py` | `ask_stage`, `StageCall`; `call_stage` on top of it | F5, S5 |
| `mithril-backend/app/core/rc3_script_step.py` (new) | `ScriptInputs`, `Prepared`, `Understood`, `Adapted`, the three functions | F6, S1, S2, S6 |
| `mithril-backend/tests/test_rc3_script_step.py` (new) | Functions with fake `ask`; no settings or I/O imports | F6 |
| `mithril-backend/app/workers/handlers/rc3_script_generation.py` | Read inputs, call the functions, write | F7, S7 |
| `mithril-backend/scripts/rc3_eval/local.py` (new) | Inputs from a case, eval `ask`, cache, `run_local` | L1, L2, L5 |
| `mithril-backend/scripts/rc3_eval/limits.py` (new) | Adaptive concurrency, retries, budget, cost | L4, S12 |
| `mithril-backend/scripts/rc3_eval/run.py`, `report.py` | `--local` and its options; mode, cache, time and cost in results and report | L1, L4 |
| `mithril-backend/scripts/_sandbox.py` | Read `RC3_EVAL_GEMINI_API_KEY` | L3, S11 |
| `mithril-backend/scripts/rc3_eval/score.py` | Judge calls with the eval key | L3 |
| `eval/README.md` | Local mode, cache and budget | — |

## Order of work

Each step leaves the tree green. After every step: `.venv/bin/ruff check app scripts tests` and the whole backend
suite (`.venv/bin/python -m pytest`), since steps 1–9 touch production code. `test_rc3_script_handler.py` (38 tests)
must pass unchanged throughout; it pins behaviour the goldens don't.

### Week 6: pin today's behaviour

1. **Switches** (F1, S3). `app/core/rc3_switches.py`:
   - `ScriptSwitches` frozen dataclass with the seven fields of S3, each mapped to its setting name
     (`adaptation_rules` → `rc4_adaptation_rules_enabled`).
   - `from_settings(s)`; `from_env_config(record)` (a run doc's `envConfig`, refusing a record that lacks one of the
     seven, by name); `from_profile(name)` (via `rc3_profiles`, with field defaults for keys the profile doesn't set).
   - `HANDLER_SIDE`: `rc3_fidelity_contract_enabled`, `rc3_candidates_enabled`, `rc3_series_canon_enabled`,
     `rc3_source_binding_enabled`, `rc3_carry_forward_enabled`, `rc3_scene_graph_enabled`,
     `rc3_story_timeline_enabled`, `rc3_continuity_fixes_enabled`, `rc3_entity_registry_mode`, plus
     `rc3_derived.FLAGS` (read by name through `flags_from`).
   - `rc3_env_config.EXTRA_KEYS` gains `rc4_adaptation_rules_enabled`.
   - `tests/test_rc3_switches.py`: parses `rc3_script_generation.py` with `ast`, collects every `rc3_*` and `rc4_*`
     attribute of `settings` and `get_settings()`, and fails on one that's in neither list. Also: each field's
     setting exists on `Settings`; `from_env_config` round-trips a real `rc3_env_config.record()` and names a missing
     key.

   Done when: the coverage test passes today, and fails when a fake `settings.rc3_new_thing` or
   `settings.rc4_new_thing` read is added; `rc3_env_config`'s tests pass with the new key.

2. **Core helpers take the switch** (F2, S4). Add `voiceover_enabled: bool | None = None` to `voiceover_allowed`,
   `run_check_script` and `run_check_error_refs`; pass it down; `None` reads settings as today. No caller changes.

   Done when: tests show the explicit value wins over settings, and the existing core tests pass.

3. **Replay fixtures** (F3). `scripts/rc3_replay_fixture.py <project>/<run> --name <fixture>`, read-only against
   sandbox:
   - the run doc; the 01 and 02 calls' recorded requests and replies from S3 (`calls[].s3Key`);
   - what the handler read: the text, glossary doc, contract and run story, project doc (series), canon masters,
     previous-state reads, and the remap's earlier runs and backgrounds;
   - the settings the run used, from the run's `envConfig`; `rc4_adaptation_rules_enabled`, absent from runs made
     before step 1 is deployed, stated by hand in the fixture.

   Writes `tests/fixtures/rc3_replay/<fixture>/` as JSON. Only runs of committed eval cases.

   Done when: one fixture is written from a `narin_ep01` sandbox run and loads.

4. **Replay test and goldens** (F4, S8). `tests/test_rc3_script_replay.py`, reusing the fakes of
   `test_rc3_script_handler.py` (`FakeProvider` and the fake services) extended to serve the fixture's reads:
   - patches settings to the fixture's values; drives `process_rc3_script`;
   - captures every `update_run` call, job status update and the 07 start, in order;
   - normalises timestamps, run and job IDs and latency;
   - with `--update-goldens` writes `golden.json`, else compares.

   Fixtures (built or hand-adjusted from real ones): ready; 01 blocked; 02 blocked; locked-line repair; voice-over
   repair; contract skipped; cancellation between 01 and 02; canon; place remap with a sheet.

   Done when: goldens are written for all nine on today's handler and the test passes; changing one field name in
   the handler fails it, naming the field.

   As built (2026-12-04): goldens are written with `RC3_UPDATE_GOLDENS=1` (an environment variable, not a pytest
   flag). Eleven scenarios, all derived in code from the one narin fixture: the nine above plus `switches_on` and
   `previous_state`. The narin sandbox run had most script switches off, so without those two a broken speech load,
   source check, adaptation rule, span tagging, source binding or previous state passed every test. Goldens also hold
   the 01 and 02 payloads, and `test_fixture_reproduces_the_recorded_requests` checks that the `ready` replay sends
   exactly what the sandbox run sent.

### Week 7: the refactor

5. **Split `call_stage`** (F5, S5). In `rc3_calls.py`:
   - `StageCall` (request, reply, usage, latency_ms, error) and `ask_stage(...)`: render, provider call, schema check;
     no booking, recording or raise.
   - `call_stage` = `ask_stage` + booking + `record_call` + `RunStoppedError`, with the same signature and order of
     side effects as today.

   Done when: `test_rc3_calls_booking.py` and every other `call_stage` caller's tests pass unchanged; the goldens
   still match.

6. **The functions** (F6, S1, S2, S6). `app/core/rc3_script_step.py`:
   - `ScriptInputs`, `Prepared`, `Understood`, `Adapted` as frozen dataclasses; `fields` dicts carry exactly the keys
     the handler writes at each point (Fact 1, steps 7, 9, 10, 11 and 13).
   - `prepare`: split mode from `switches.line_paragraphs`, paragraphs, item refs, source bundle, glossary digest,
     the source fields.
   - `understand`: 01 via `ask` with the story template; blocked → `Understood(blocked=True)`; else remap with
     `rc3_place_remap` on the passed place inputs when `switches.series_assets`.
   - `adapt`: 02 via `ask`; blocked → fields with `scriptIssues` and source checks; else every step of Fact 1.12 in
     the same order, `voiceover_enabled=switches.voiceover` passed down, source checks in `asyncio.to_thread`.
   - `tests/test_rc3_script_step.py`: each function with a fake `ask`; a test importing the module with
     `app.services`, `app.workers` and `get_settings` patched to raise.

   Done when: the step tests pass. The handler isn't changed yet.

7. **The handler around them** (F7, S7). `_run_script` becomes:
   - the same reads as today (text, provider and model, contract and story, glossary, canon, voice-over override,
     previous state), plus the remap's reads when `series_assets` is on;
   - `ScriptInputs` with `ScriptSwitches.from_settings(settings)` and the chosen templates (and #1077's candidate,
     if in place);
   - `prepare` → writes → progress → `understand` (its `ask` wraps `call_stage`) → writes → cancellation → progress
     → `adapt` → write → completed → `_start_semantic_review`.
   - `_remap_places` is reduced to the reads; `RunStoppedError` handling stays where it is.

   Done when: the replay test (F8) passes with **no golden changed**, and `test_rc3_script_handler.py` passes
   unchanged. Any golden change is a behaviour change and is fixed, not re-recorded.

8. **Review pass.** Run `/code-review` on the refactor; read the diff of `_run_script` against Fact 1's order line
   by line.

   Done when: no finding changes behaviour, or each is fixed with the goldens still matching.

### Week 8: deploy and compare

9. **Sandbox before and after** (F9).
   - Before deploying: `run.py` on every approved case, `--repeats 2`, results kept.
   - Deploy to sandbox (api and worker restarted).
   - After: the same command from the same cases checkout.
   - Compare: the same run doc field names per run; the same `source.*` values; scores within #1075's noise (or, if
     its table isn't in yet, the 10% rule, noted).
   - Then production through the normal route, watched for `internal_error` failures on RC3 script jobs for a week.

   Done when: the comparison is written up in the PR, and production shows no new failure codes.

### Weeks 9–10: local mode

10. **The eval key** (L3, S11). Create the Google Cloud project and key; put `RC3_EVAL_GEMINI_API_KEY` in
    `.env.sandbox`; `_sandbox.prepare` exposes it; `score.py` uses it for judge calls when present. Look up its
    rate limits (Q6) and write them in the spec.

    Done when: a judge call runs on the eval key, visible in that project's usage.

11. **Inputs from a case and the eval `ask`** (L1, S9). `scripts/rc3_eval/local.py`:
    - `inputs_for(case, switches, templates, model)`: text, glossary, `full_brief()` with the voice-over override,
      the contract from `contract_payload(case)` applied directly, canon and previous state from
      `context/inputs.json` (later chapters), empty place inputs.
    - Template choice as the handler's: canon templates when canon rows exist; a candidate's when given.
    - `eval_ask`: `ask_stage` with the eval key; keeps each `StageCall`; raises `RunStoppedError` on error.
    - A local "run doc": `Prepared.fields | Understood.fields | Adapted.fields`, with `calls` holding prompt versions
      and usage, so `score.py` and `report.py` read it as they read a sandbox run.

    Done when: `narin_ep01` runs locally once, is scored, and its report reads like a sandbox one, marked `local`.

12. **The 01 cache** (L2, S10). In `local.py`: key per S10; `Understood` stored as JSON under
    `.rc3_eval/cache/01/<key>.json`; read before `understand`, written after a successful non-blocked one;
    `--no-cache`; `python -m scripts.rc3_eval.local cache clear`. Results record `cached_01`.
    `report.py` refuses a baseline comparison between cached and uncached runs.

    Done when: a second local run of the same case skips 01 (no 01 call made), and changing the 01 template version
    misses the cache.

13. **Concurrency, retries and budget** (L4, S12). `scripts/rc3_eval/limits.py`:
    - `AdaptiveLimiter(start, floor=1, ceiling)`: halves on a rate-limit error, adds one after 20 clean calls.
    - Retries: up to 5, exponential backoff with jitter, on rate-limit and transient errors only.
    - `Budget(usd, calls)`: estimated cost per call from usage with `get_text_cost`; `would_exceed(next_run_estimate)`
      using the running mean per run.
    - Results and report: time and cost per run and in total; retries and rate-limit errors; "stopped by budget"
      with what finished.

    Done when: tests cover the limiter's halving and recovery, retry counts, and a budget that stops before the
    last run; a local run with `--budget-usd 0.5` stops early and says so.

14. **`run_local` for the optimizer** (L5). `local.run_local(cases, templates, switches, repeats, budget, cache=True)
    -> results`, the same code path as `run.py --local`. It takes `PromptTemplate` objects and never registers,
    locks or writes them.

    Done when: a test passes an unregistered template and the 02 call's recorded version is that template's.

15. **Score parity** (L6). All approved train cases, 5 repeats, local uncached and sandbox, same switches (from
    the sandbox runs' `envConfig`), same templates. Compare each metric and the objective with #1075's noise. Write the result
    in `eval/data/rc3/study/parity.json` and the report header; until it passes, local reports say "not yet checked
    against sandbox".

    Done when: parity passes, or the differing metric is traced to a real difference in inputs and fixed.

    As built (2026-12-07, week 9, steps 10–14): code only. `_sandbox.prepare` reads `RC3_EVAL_GEMINI_API_KEY` from
    the environment or `.env.sandbox` and puts it in the environment; `score.py` judges on it when set (both modes);
    `.env.sandbox.example` names it. Creating the Google Cloud project and key, and Q6's limits, are still to do, so
    `LOCAL_CONCURRENCY` is a placeholder 8. Differences from the text above:
    - **The cache holds the 01 reply, not `Understood`.** The local `ask` serves 01 from the cache, and `understand`
      runs as usual on the reply, so the remap and the blocked check are never re-implemented. The key hashes the
      exact 01 request (template ID, version and rendered text, provider, model, payload) plus the case digest and
      S10's three switches; the payload covers the brief after the voice-over override, which S10's list missed.
    - **Switches.** Sandbox results now record each run's `envConfig` switches (`env_config`); `--local` takes them
      from the newest sandbox results that have them, then from the case's sandbox project (read only), so
      `--switches-from` names a results folder. `rc3_fidelity_contract_enabled` is read with them, since the handler
      applies the contract only when it is on.
    - **The budget** reserves the running mean for each run in flight and lets only one run in until the first
      finishes; runs are queued repeat-major so a stop leaves cases even. Judge calls go through the same limits and
      count toward the budget and each run's cost.
    - `--set-baseline` is refused with `--local`, and `report.py` refuses a baseline comparison when cached and fresh
      01 replies would meet (the baseline is fresh).
    - Tests: `tests/test_rc3_eval_local.py` (28), on the real `narin_ep01` case with the replay fixture's replies.
    Left for week 10: steps 15 and 16, which need the key and sandbox runs.

16. **Target check** (L7, S13). One staged generation with 10 stand-in candidates (for example #1077's
    `no_purpose_rules` plus nine trivial variants of the learned-rules block), cached and uncached, timed and
    costed. Record the numbers in the plan; if over 2 or 4 hours, the measured limits say whether more concurrency
    or a smaller batch is the fix.

## Risks

- **Fixtures don't cover a path.** The nine fixtures cover the known branches; `test_rc3_script_handler.py` covers
  more. A branch neither covers is found in step 8's line-by-line review.
- **The run doc's update order matters to the studio.** The goldens compare order, not just content.
- **Settings read through other helpers.** The coverage test catches handler reads; step 6's no-settings test
  catches reads inside the functions.
- **The production deploy.** Done after sandbox has run the new handler on every approved case, with a week's watch.
  Rollback is the previous image; nothing in Firestore changes shape.
- **Local and sandbox differ for reasons outside the code** (model version behind an alias, sandbox config drift).
  Step 15 takes the switches from each sandbox run's `envConfig` and records the model ID each side used.
- **Rate limits are lower than the target needs.** Measured in step 10; step 16 says whether the target holds.
- **#1077 lands in the same handler.** Its candidate lookup goes into the input reading of step 7; whichever lands
  second rebases onto the other, with the goldens as the check.

## Rejected alternatives

- **Copying the handler's order into the runner.** Two implementations would drift; the intent forbids it.
- **An injected Firestore reader inside the functions** (Q2.A). Tests would need fakes for every read; data in,
  data out is simpler to prove.
- **Keeping the remap in the handler between the stages** (Q2.C). The local runner would need its own copy.
- **A shared S3 cache** (Q4.B). Per machine until more than one person runs the optimizer.
- **Recording goldens after the refactor.** They'd prove nothing; they're recorded from today's handler first.
