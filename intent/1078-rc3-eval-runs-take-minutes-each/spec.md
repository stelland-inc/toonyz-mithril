# Spec: RC3 eval runs take minutes each

- **Issue:** #1078
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-12-01
- **Revised:** 2026-12-04, against `sandbox` at `c3444ef9b`: #1080 removed the workflow-contract and scene-text
  switches, #1077 added the candidate lookup, and the source checks gained `rc4_adaptation_rules_enabled`. Fact 1, Facts
  8 and 10, S3, S9 and F1 changed; see section 7.

A production refactor meant to change no behaviour: the script step's logic moves out of
`app/workers/handlers/rc3_script_generation.py` into `app/core/`, and the handler becomes I/O around it. Replay tests
prove the run doc is the same for the same model replies. Then a local mode for the eval runner, a 01 cache, budgets
and a parity check. The coding is about 10–14 days, in weeks 6–10 of the timeline (S14).

---

## 1. Summary

1. **Three functions, no Firestore, S3 or job-queue I/O:**
   - `prepare(inputs)`: paragraphs, item refs, source bundle, the source fields the run doc gets before 01.
   - `understand(inputs, prepared, ask)`: the 01 call, then the place remap from data passed in.
   - `adapt(inputs, prepared, understood, ask)`: the 02 call and everything after it, up to the fields of a ready run.

   `ask` is the only way out to a model. The handler passes one that records, books credits and uploads to S3; the
   eval passes one that calls Gemini and keeps the reply locally.
2. **Switches are one typed object** passed in, never read from `settings` inside.
3. **The handler reads, calls, writes**, in the same order and with the same fields as today: the cancellation check
   and progress marks stay between the functions, and 07 still starts after.
4. **Local eval runs** (`run.py --local`) build the inputs from the case files, take templates as arguments, reuse
   cached 01 results, stay within a budget, and use the eval's own Gemini key.
5. **Parity first:** replay tests for the code path; then local and sandbox scores must agree within #1075's noise
   before local results count.

## 2. Facts (from code, `sandbox` at `c3444ef9b`; first written at `176231808`)

1. **The handler.** `_run_script` (`rc3_script_generation.py:257-537`) does, in order:
   1. download the text from S3; resolve provider and model (`resolve_stage_llm`); set the job to generating;
   2. split paragraphs (`rc3_line_paragraphs_enabled` picks the mode);
   3. read the fidelity contract and choose it (`select_contract`, needs the run doc), if `rc3_fidelity_contract_enabled`;
   4. read the glossary (`load_id_converter_doc`, failing the job if unreadable);
   5. with `rc3_candidates_enabled` (#1077, sandbox only), read the project doc once, failing the job if unreadable;
   6. series canon (`_series_canon`, if `rc3_series_canon_enabled`, reusing that project doc), which also picks the
      canon templates; then the project's candidate, if any, replaces the 02 template (an unknown name fails the job);
   7. voice-over override of the brief; item refs (`rc3_span_tagging_enabled`);
   8. run doc updates: `seriesCanon`; then `model`, brief fields, `candidate`, `source.*` (s3 key, paragraph count,
      split mode, glossary digest), `sourceItemRefs`;
   9. source binding (`rc3_source_binding_enabled`): writes the run's text binding, fail-open, before any model call;
   10. previous state (`_previous_state`), and `previousStateFrom`. Gated on `rc3_carry_forward_enabled` and
       `rc3_scene_graph_enabled`; what it reads depends on `rc3_story_timeline_enabled`,
       `rc3_continuity_fixes_enabled`, `rc3_entity_registry_mode` and the 12 settings of `rc3_derived.FLAGS`, passed
       whole through `rc3_derived.flags_from(settings)`;
   11. progress `understanding`; 01 through `call_stage`; blocked → `storyIssues`, done; else `storyPack`,
       `storyIssues`;
   12. place remap (`_remap_places`, if `rc3_series_assets_enabled`), which reads earlier runs and backgrounds;
   13. cancellation check; progress `writing`; 02 through `call_stage`; blocked → `scriptIssues` and source checks;
   14. progress `checking`; speaker repair; voice-over repair (always, when `voiceover_allowed` says no; its switch
       went with #1080); locked-line repair; `check_script` and refs; fidelity; views; speech load
       (`rc3_duration_planner_enabled`); scene text (always, since #1080); source checks
       (`rc3_source_checks_enabled`, in a thread; with `rc4_adaptation_rules_enabled` they add the adaptation rules);
   15. one final update with every ready field; job completed; `_start_semantic_review`.
2. **`call_stage`** (`rc3_calls.py:348`) renders the template, calls the provider, books credits, validates the reply
   against the schema, records the call (request and reply to S3, entry in `calls[]`), and raises `RunStoppedError` on
   failure. Recording isn't optional.
3. **Core helpers that read settings:** `rc3_script.voiceover_allowed` reads `rc3_voiceover_enabled`, and is called by
   `run_check_script`, `run_check_error_refs` and the handler. `rc3_fidelity` and `rc3_workflow` say "no settings".
4. **Where the place remap's data comes from:** earlier runs of the project, its background sheets, and the current
   run's text record. Eval projects have no sheets (#1076), so for them it does nothing today.
5. **The eval today** (#1073) submits sandbox jobs, polls every 10 seconds for up to 15 minutes, 3 at a time
   (`sandbox_client.py`). Judge calls use the sandbox key (`get_settings().gemini_api_key`).
6. **Context for later chapters** is snapshotted into the case by #1076 S3 (`context/inputs.json`: `previous_state`,
   `series_canon`), which settles this intent's Q3.
7. **Candidates** are registered templates in `app/prompts/rc3_candidates.py` (#1077 S4).
8. **Profiles** are named switch sets in `app/core/rc3_profiles.py`. `/config` returns the switches the page needs,
   not the script's: of S3's seven it has only `durationPlanner` and `seriesAssets`. The run's `qualityProfile`
   record lists only switches some profile sets, which leaves out `span_tagging`, `voiceover`, `source_checks` and
   `adaptation_rules`.
9. **Costs.** `app/services/credits.get_text_cost(model, input, output, thinking)` prices a call.
10. **Every run records its configuration.** The run doc's `envConfig` (`app/core/rc3_env_config.py`, written at
    creation) holds every scalar `rc3_*` setting plus `EXTRA_KEYS`, each with its source (env, profile, default). It
    describes the run itself, not today's deploy. `EXTRA_KEYS` doesn't hold `rc4_adaptation_rules_enabled`, so that
    one switch is in no record today.

## 3. Decisions

From the intent: one implementation; no behaviour change in production; switches explicit; candidates stay offline;
secrets as today; sandbox runs remain the reference; 07 not in local mode.

New here:

- **S1: Two model stages, three functions (Q2, 2026-12-01).** In `app/core/rc3_script_step.py`:
  - `prepare(inputs) -> Prepared` (pure, sync);
  - `understand(inputs, prepared, ask) -> Understood` (async, 01 and remap);
  - `adapt(inputs, prepared, understood, ask) -> Adapted` (async, 02 to the end).

  The split lets the handler check cancellation and mark progress between them, and lets the eval cache
  `Understood`.
- **S2: Inputs are data.** `ScriptInputs` (frozen) holds: text, brief (after the voice-over override), glossary, the
  chosen contract and its skip reason, canon rows, previous state, place inputs (earlier runs' known places, sheet
  IDs, same-text known places), the two templates, provider ID and model, and the switches (S3). The handler reads
  each from where it reads it today; the eval reads them from the case.
- **S3: One typed switch object (revised 2026-12-04).** `ScriptSwitches` (frozen dataclass), the seven switches that
  change what the functions compute: `line_paragraphs`, `span_tagging`, `series_assets`, `voiceover`,
  `duration_planner`, `source_checks`, `adaptation_rules` (`rc4_adaptation_rules_enabled`).
  - `ScriptSwitches.from_settings(settings)` for the worker; `from_env_config(record)` for a run's `envConfig`
    (Fact 10), so a local run uses the switches of the sandbox run it's compared with; `from_profile(name)` for a
    named profile, with field defaults for keys the profile doesn't set. `from_env_config` refuses a record missing
    one of the seven, naming it.
  - `rc3_env_config.EXTRA_KEYS` gains `rc4_adaptation_rules_enabled`, so every run records all seven (an additive
    production change to the record; no behaviour changes).
  - The handler-side switches stay in the handler: they decide what it reads or writes, and their result is already
    in `ScriptInputs`. They are fidelity contract, candidates, series canon, source binding (a write before 01), and
    the previous-state reads: carry-forward, scene graph, story timeline, continuity fixes, entity registry mode,
    and `rc3_derived.FLAGS`.
  - A unit test lists every `rc3_*` and `rc4_*` setting the handler reads (`settings.X` and `get_settings().X`) and
    fails if one is neither in `ScriptSwitches` nor on the handler-side list, so a new switch can't be added to one
    place and forgotten in the other. Settings read by name through `flags_from` are covered by listing
    `rc3_derived.FLAGS` as handler-side.
- **S4: Core helpers take the switch.** `voiceover_allowed`, `run_check_script` and `run_check_error_refs` get an
  optional `voiceover_enabled: bool | None = None`; given, it's used; `None` keeps today's settings read for other
  callers. The new functions always pass it. A test runs them with `get_settings` patched to raise.
- **S5: `ask` is injected, and `call_stage` is split.** `rc3_calls.ask_stage(provider, provider_id, model, api_key,
  template, stage, schema_name, payload, …) -> StageCall` does the provider call and schema check and returns the
  request, reply, usage, latency and error, without recording or booking. `call_stage` becomes `ask_stage` plus
  today's booking, recording and `RunStoppedError`, unchanged for its other callers. The functions take
  `ask(template, stage, schema_name, file_name, payload) -> reply`, which raises `RunStoppedError` on failure:
  - the handler's `ask` wraps `call_stage` with its recorder;
  - the eval's `ask` wraps `ask_stage`, keeps the call in memory, and raises the same error.
- **S6: Outputs are the run doc's fields.** `Prepared.fields`, `Understood.fields` and `Adapted.fields` are the dicts
  the handler writes today, with the same keys, at the same points; `Understood.blocked` and `Adapted.blocked` say
  when the run stops. The source checks run in `asyncio.to_thread` inside `adapt`, as today.
- **S7: The handler, after.** Read as today → `prepare` → write `seriesCanon`, model and source fields → previous
  state (already in inputs) → progress → `understand` → write → cancellation check → progress → `adapt` → write →
  completed → 07. Field names, values and the order of updates stay the same (Fact 1).
- **S8: Replay tests prove it.** Before the refactor, a test drives today's handler with a fake run service, fake job
  queue, fake S3 and a fake provider that returns recorded 01 and 02 replies, and saves every `update_run` call as a
  golden file. After the refactor the same test must produce the same calls, ignoring only timestamps, run and job
  IDs and latency. Fixtures come from recorded sandbox runs of committed eval cases (consent per #1073 S2), covering:
  ready; 01 blocked; 02 blocked; locked-line repair; voice-over repair; fidelity skipped; cancellation; canon.
- **S9: Local mode.** `run.py --local [--profile NAME | --switches-from RUN_DIR] [--candidate NAME] [--no-cache]`:
  - inputs from the case: `source.txt`, `glossary.json`, `brief`, the contract (applied directly, since there's no
    stamping offline), and `context/inputs.json` for later chapters (Fact 6);
  - switches from a profile, or by default from the `envConfig` of the latest sandbox run of the same case (Fact 10),
    so local and sandbox match;
  - templates from the registry, or a candidate's (#1077), or any `PromptTemplate` passed in by the optimizer's
    in-process API `run_local(cases, templates, …)`;
  - runs `prepare`, `understand`, `adapt`, then the same scoring as today. No sandbox project, priming or polling.
  - Every result records `mode: local`, the switches, the templates' IDs and versions, and whether 01 was cached.
- **S10: The 01 cache (Q4, 2026-12-01).** Per machine, in git-ignored `mithril-backend/.rc3_eval/cache/01/`.
  - Key: SHA-256 over the case digest (#1076), the 01 template's ID and version, model, the switches that affect 01
    (`line_paragraphs`, `span_tagging`, `series_assets`), and the context digest.
  - Value: `Understood`. Written only for a successful, non-blocked 01.
  - Cached results compare only with cached results; the report refuses to mix them in one comparison, and a kept
    change is confirmed uncached and on sandbox (intent).
- **S11: The eval's own key (Q5, 2026-12-01).** `RC3_EVAL_GEMINI_API_KEY` in `.env.sandbox`, a key in its own Google
  Cloud project, used by local runs and by the judge. Sandbox jobs keep the backend's key. The runner refuses local
  mode without it.
- **S12: Throughput and budget.**
  - Concurrency starts at `--concurrency` (default from the key's measured limit), halves on a rate-limit error,
    and adds one after 20 calls without one. Retries: up to 5, exponential backoff with jitter. Retries and
    rate-limit errors are counted per experiment.
  - `--budget-usd`, `--budget-calls`: estimated from usage with `get_text_cost` (Fact 9). When the next run would
    cross it, no new runs start; finished ones are reported, and the report says the budget stopped it.
  - Time and cost per run and per experiment in `results.json` and the report.
- **S13: The target (Q1, 2026-12-01).** One staged generation: 10 variants on a 10-case batch × 1 repeat, then the
  best 2 on all train cases × 3 repeats; about 340 runs. It must finish in **2 hours with the 01 cache** and **4
  hours without**. The concurrency this needs comes from the key's real limits (S11), measured first.
- **S14: Order of work** (the timeline's weeks):
  - **Week 6:** switches object and core helpers' switch; replay fixtures and golden files of today's handler
    (F1–F4).
  - **Week 7:** `ask_stage` split; the three functions; the handler rewritten around them; replay tests green
    (F5–F8).
  - **Week 8:** deploy and compare on sandbox (F9).
  - **Weeks 9–10:** local mode, cache, own key, concurrency, budget; score parity (L1–L7).

## 4. Requirements

### 4.1 Before the refactor (week 6)

- **F1.** `ScriptSwitches` with the three constructors (S3), the switch-coverage test, and
  `rc4_adaptation_rules_enabled` in `rc3_env_config.EXTRA_KEYS`.
- **F2.** `voiceover_enabled` parameter on the three helpers (S4), callers unchanged.
- **F3.** Replay fixtures: a script `scripts/rc3_replay_fixture.py <project>/<run>` reads a sandbox run's recorded
  01 and 02 requests and replies (S3, Fact 2) and the inputs the handler read, and writes a fixture under
  `tests/fixtures/rc3_replay/`. Text is from committed eval cases only.
- **F4.** `tests/test_rc3_script_replay.py` drives today's handler on each fixture with fakes (S8) and writes or
  compares golden files of the `update_run` calls and the job status calls.

### 4.2 The refactor (week 7; production change)

- **F5.** `ask_stage` and `call_stage` per S5; `call_stage`'s behaviour for every other caller is unchanged (its
  tests pass).
- **F6.** `rc3_script_step.py`: `ScriptInputs`, `Prepared`, `Understood`, `Adapted`, `prepare`, `understand`,
  `adapt` per S1, S2, S6. No import of `app.services`, `app.workers` or `get_settings` (checked by a test that
  imports the module with those patched to raise).
- **F7.** The handler per S7. The place-remap reads move into the handler's input reading, and only happen when
  `series_assets` is on, as today.
- **F8.** Replay tests (F4) pass against the new handler, with no golden file changed.

### 4.3 Deploy and compare (week 8)

- **F9.** Deploy to sandbox. Run `run.py` on every approved case once before and once after, from the same
  checkout of cases: each pair must show the same run doc field names, the same `source.*` values, and scores within
  #1075's noise. Then production, through the normal route.

### 4.4 Local mode (weeks 9–10)

- **L1.** `run.py --local` per S9, sharing scoring and reporting with sandbox mode.
- **L2.** The cache per S10, with `--no-cache` and `cache clear`.
- **L3.** The own key per S11; judge calls use it too.
- **L4.** Concurrency, retries and budget per S12.
- **L5.** `run_local(cases, templates, switches, repeats, budget) -> results` as an in-process API for the optimizer
  (rc3-prompt-changes-are-proposed-by-hand). It never registers or writes a template.
- **L6.** Score parity: on all approved train cases, 5 repeats each, local (uncached) and sandbox scores agree within
  #1075's noise for every metric and the objective. Until this passes, local reports say "not yet checked against
  sandbox", and #1077 trials keep using sandbox.
- **L7.** The target check (S13): one staged generation with a stand-in candidate set, timed and costed, cached and
  uncached; the result goes in the plan.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| The refactor changes what PDs see | S8, F8: golden update sequences from today's handler; F9: sandbox before/after |
| A switch is read in one place and forgotten in the other | S3: the switch-coverage test |
| The new functions quietly read settings | S4, F6: tests with `get_settings` patched to raise |
| Other `call_stage` callers break | F5: `call_stage` unchanged on top of `ask_stage`; their tests pass |
| Local and sandbox disagree | L6: score parity within #1075's noise before local results count |
| A cached 01 hides 01's variation | S10: cached compared only with cached; kept changes confirmed uncached on sandbox |
| A stale cache entry is reused | S10: the key covers case, template version, model, switches and context |
| The eval slows PDs in sandbox | S11: its own key and quota for local runs and the judge |
| A run overspends | S12: the budget stops new runs |
| A candidate reaches production | S9, L5: templates are arguments; nothing is registered or deployed |
| Fixtures hold client text | F3: only committed, consented eval cases |

Tests: `test_rc3_script_replay.py` (F4, F8), `test_rc3_script_step.py` (functions, no settings, no I/O imports),
`test_rc3_switches.py` (coverage), plus the existing backend suite. CI's two prompt tests are unaffected.

## 6. Open questions

Settled on 2026-12-01: Q1 (S13), Q2 (S1, S2, S7), Q3 (by #1076 S3, Fact 6), Q4 (S10), Q5 (S11).

- **Q6:** The eval key's real rate limits (requests and tokens per minute), measured before setting concurrency
  (S11, S13). A data task: look them up in the Google Cloud console for the new project.
- **Q7:** Does the timeline still need this before the optimizer? #1077's cycle-time numbers (its S13) say whether
  running the eval is the bottleneck for manual trials; the optimizer needs this either way.

## 7. Revisions

- **2026-12-04.** Re-read against `sandbox` at `c3444ef9b` before step 1.
  - S3's list went from eight switches to seven: `workflow_contract` and `scene_text` were removed by #1080 (both
    always on), and `adaptation_rules` (`rc4_adaptation_rules_enabled`, F1-02) is new in the source checks.
  - `from_config` (a `/config` snapshot) became `from_env_config` (the run's `envConfig`): `/config` has two of the
    seven (Fact 8), while `envConfig` has six and, with the `EXTRA_KEYS` addition, all seven (Fact 10). S9's default
    switches follow.
  - The handler-side list grew: candidates and source binding are named, and the previous-state reads now depend on
    story timeline, continuity fixes, entity registry mode and `rc3_derived.FLAGS`. The coverage test also reads
    `rc4_*` names.
  - Fact 1 rewritten for the handler as it is now (candidate lookup, source binding, the removed gates).
- **2026-12-07.** Weeks 9–10's code (L1–L5). S10's cache stores the 01 reply under a key over the exact 01 request
  plus S10's fields, rather than `Understood` under S10's fields alone: the same result, and a brief changed by the
  voice-over switch can't hit a stale entry. S9's default switches are read from `env_config`, which sandbox results
  now record per run, with the case's sandbox project as the fallback. See the plan's step 14 note.
