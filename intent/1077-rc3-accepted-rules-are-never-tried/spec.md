# Spec: RC3 accepted rules are never tried

- **Issue:** #1077
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-12-01

One small production change: a sandbox-only switch that lets eval projects run a candidate 02 text (S3–S6). It is off
everywhere by default and refused outside the sandbox. Everything else is in `mithril-backend/scripts/`. The coding is
about 6–8 days, in weeks 1, 3, 4–5 and 9 of the timeline (S16).

---

## 1. Summary

The loop, run by hand:

```
accepted rule (#1072) → candidate → trial → verdict → sign-off → ship → new baseline → watch
```

1. **Three kinds of candidate**, each tried where it can be measured:
   - **Check:** a pure function over a script, tried **offline** against stored scripts and PD corrections. No deploy.
   - **07 item:** a line added to 07 in a Mithril-owned block, tried **offline** by calling 07 on stored scripts.
   - **02 rule:** a line in a new Mithril-owned block appended to 02, `RC3_LEARNED_RULES`, written by Mithril and
     reviewed by the package authors. Tried on **sandbox** through a per-project switch that only eval projects use.
2. **A verdict per kind**, computed by a script, signed off by the quality owner, who may override with a reason.
3. **An experiment log**, one YAML file per trial in `eval/experiments/`, kept whatever the outcome.
4. **After shipping:** a new train baseline at once, and the rule's category in PD corrections counted monthly.

## 2. Facts (from code, `sandbox` at `d70f55433`)

1. **02's system text** is the package's `02_adaptation_script.txt`, the language block, then `RC3_PURPOSE_RULES`
   appended in Python; the canon variant adds `CANON_RULE` (`rc3_templates.py:66-87`). The handler picks the canon
   variant when the episode has series canon (`rc3_script_generation.py`, near `script_template = …`).
2. **07** (`ACTIVE_RC3_SEMANTIC_REVIEW_PROMPT`) is the package's `07_semantic_review.txt` plus the language block,
   with no Mithril block. Its input is built by the pure `app/core/rc3_semantic_review.build_payload(run, paragraphs,
   contract, previous)`. It runs after the script, advisory only (`_start_semantic_review`).
3. **Checks.** `check_script` is the package's (`contracts.check_script` via `rc3_script.run_check_script`). Mithril's
   own codes are merged after it in the handler, as the fidelity codes are (`check_errors = sorted(set(…) | set(…))`).
4. **The sandbox is provable.** `app/core/app_environment.is_sandbox(settings)` is true only when the sandbox guard
   confirmed the process on the sandbox's Firebase project and nothing says production or staging. Production's image
   doesn't contain the `sandbox` package.
5. **Run docs** keep both the model's script (`modelScript`) and the PD-edited one (`script`), and each call's
   `promptVersion` (`calls[]`).
6. **#1072 data.** `scripts/rc3_corrections/collect.py` writes one row per corrected beat to
   `.rc3_corrections/corrections.jsonl` (project, run, beat, text before and after); `label.py` adds a category per
   correction in `labels.jsonl`. Both read sandbox only (#1072 S10). Today there are **10 corrections**.
7. **`rules.yaml`** (#1072 S8) has `id`, `status` (`accepted`, `rejected`, `withdrawn`), `category`, `rule`,
   `exceptions`, `evidence`, `decided_by`, `decided_at`, and `check` (`none`, `planned` or a code). It is empty today.
   `rules.py` validates it.
8. **#1072 export** prefixes each exported item with `[<rule id> <beat id>]` (`export.tag`), so a case's items from a
   rule can be found by text.
9. **Eval projects** are created by `SandboxClient.ensure_project`, named `eval-<case_id>`, owned by the eval admin.
10. **From the other specs:** #1075 gives the objective, noise and verdicts; #1076 gives the train/held-out split, the
    held-out budget (`run.py --held-out --use decision`, 1 point) and case digests.

## 3. Decisions

From the intent: one change per trial; every trial logged; held-out not consulted while drafting; new checks
warn-only; new behaviour behind a switch, default off; candidates never reach production or a project that didn't opt
in.

New here:

- **S1: Where it is tried, per kind.** Only 02 changes need RC3 to run with them; checks and 07 items only read a
  script. So checks and 07 items are tried offline on stored scripts, and only 02 rules use the sandbox switch.
- **S2: Mithril-owned blocks (D2, D3, 2026-12-01).**
  - **02:** `app/prompts/rc3_learned_rules.py` holds `LEARNED_RULES`, a tuple of `(rule_id, text)`, rendered as a
    short numbered block and appended after `RC3_PURPOSE_RULES` in both 02 variants. Empty at first, and then nothing
    is appended, so today's 02 text and its hash don't change.
  - **07:** `app/prompts/rc3_review_items.py` holds `REVIEW_ITEMS` the same way, appended to 07. Empty at first.
  - **Size limit:** each block at most 15 lines and 2,000 characters, enforced by a unit test. The optimizer's
    block (rc3-prompt-changes-are-proposed-by-hand) has the same limit.
  - Each line carries its rule ID. A unit test checks every ID is `accepted` in `rules.yaml` with a kept trial.
  - **Package authors** review every 02 and 07 line before it ships, and may reword it; a reworded line is tried
    again. Their review is recorded in the trial (S9). This needs their agreement, asked this week.
  - Shipping a line bumps the template version and relocks, as any prompt change (`guides/prompt-management.md`).
- **S3: The candidate switch (D1, 2026-12-01).** `RC3_CANDIDATES_ENABLED` (setting `rc3_candidates_enabled`,
  default off).
  - The `Settings` validator **refuses to start** when it's on and `is_sandbox(settings)` is false (Fact 4). In
    production it can't be on at all.
  - It's in no quality profile.
- **S4: Candidates are registered in code.** `app/prompts/rc3_candidates.py` holds `CANDIDATES: dict[str,
  Candidate]`. A candidate has a name, a version and the 02 lines to use **instead of** `LEARNED_RULES` (or a named
  variant, S6). Each candidate renders two `PromptTemplate`s (base and canon), registered and locked like any other,
  with IDs `rc3_adaptation_script_cand_<name>` and `rc3_adaptation_script_canon_cand_<name>`, following the
  `<base>_world` variants in `rc3_staging.py`.
- **S5: A project opts in.** The project doc's `rc3Candidate` field names a candidate. The handler uses it only when
  the switch is on, and then:
  - an unknown name fails the job (`unknown_candidate`), rather than silently running the deployed text;
  - the run records `candidate: {name, version}`, and the 02 call's `promptVersion` is the candidate template's;
  - only 02's template changes; 01, checks and 07 run as deployed.

  Only `SandboxClient` sets the field, and only on projects it created (`eval-*`, owned by the eval admin). PD
  projects never have it.
- **S6: #1075's cross-version variant is a candidate.** `no_purpose_rules`: 02 without `RC3_PURPOSE_RULES` (#1075
  S9). Registered like any candidate, never shipped.
- **S7: Keep-or-drop, per kind (intent item 4).**
  - **02 rule:** kept when, against the current train baseline (#1075):
    1. the objective is better beyond noise on train;
    2. no guardrail is crossed;
    3. on one held-out run (#1076, `--use decision`, 1 point), the objective is not worse beyond noise;
    4. on the rule's exported cases (items tagged with its ID, Fact 8), its `must_not` violations fall.
  - **Check or 07 item (D7, 2026-12-01):** kept when, on the correction data (Fact 6):
    1. **catch:** it fires on at least 70% of the beats corrected in the rule's category;
    2. **false alarms:** it fires on at most 5% of beats no PD corrected, in runs other than the rule's own and in
       train eval cases' scripts;
    3. **enough data:** at least 10 corrected beats in the category and 200 uncorrected beats. Below that, the trial
       is recorded as `too_few` and waits for more corrections. It isn't kept or dropped.
  - **Per-rule thresholds:** a rule may set its own rates in `rules.yaml` (`trial_thresholds`) before its first trial
    runs. The trial records the thresholds it used, and refuses ones changed after it started.
- **S8: Who decides (D5, 2026-12-01).** The script writes the verdict (`keep`, `drop`, `too_few`). The quality owner
  signs off in the trial file, in a PR. An override (`decision` different from `verdict`) needs
  `override_reason`, and the report lists overrides.
- **S9: The experiment log (D4, 2026-12-01).** One file per trial, `eval/experiments/E<NNN>.yaml`. Scores, counts and
  IDs only, no text:

  ```yaml
  id: E004
  rule: R001
  category: speech_level_wrong
  kind: check                     # check | review_item | rule_02
  change: speech_level_drop       # check name, or candidate name and version
  diff: <commit or PR link>
  status: decided                 # started | waiting_authors | run | decided | abandoned
  thresholds: { catch: 0.70, false_alarm: 0.05, min_positive: 10, min_negative: 200 }
  inputs:                         # what makes the result comparable (#1073 N5, #1076 digests, #1075 objective)
    prompt_versions: {...}
    objective: v1
    case_digests: {...}           # 02 trials only
    corrections: { file_digest: ..., rows: 10 }
  results:                        # per kind
    catch: { fired: 7, of: 9 }
    false_alarm: { fired: 6, of: 214 }
  held_out_use: null              # line in held_out_uses.jsonl, for 02 trials
  authors_review: null            # 02 and 07: who reviewed, when, reworded or not
  verdict: keep
  decision: keep
  decided_by: <quality owner>
  override_reason: null
  times: { rule_accepted: 2026-12-08, started: ..., authors_done: ..., eval_done: ..., decided: ... }
  shipped: null                   # { pr, deployed_at, baseline_run }
  ```

  `rules.yaml` gets a `trials: [E004]` list per rule. A dropped rule is set to `withdrawn` with the trial's reason.
- **S10: After a kept change ships (D6, 2026-12-01).** Once it's deployed to sandbox, a new train baseline is run
  and written at once (`run.py --set-baseline`), and the trial records it. Held-out gets no new baseline; it's
  compared at its next paid decision. The next 02 trial refuses to start until the baseline's prompt versions match
  the deployed ones.
- **S11: Watching.** `trial.py watch` reports, per shipped trial, its category's corrections per 100 corrected runs
  by month, from `labels.jsonl`, for the months before and after shipping, and any category that rose. It runs on the
  data #1072 collects, from sandbox, where PDs work (Fact 6).
- **S12: Shipped checks.** A kept check ships behind its own switch, default off, warn-only: its code joins
  `checkErrors` after `check_script`, as the fidelity codes do (Fact 3). The function is the same one the trial ran.
- **S13: Cycle time.** The trial file's `times` give drafting, waiting for authors, running the eval and deciding.
  `trial.py summary` prints them per trial and the median per step.
- **S14: Trials before the held-out set exists** (intent dependency). A 02 trial before #1076's split is decided on
  train only, marked `held_out: pending`, and re-run on held-out once it exists.
- **S15: Drafting sees train only.** `trial.py` loads cases through `load_cases` only; held-out comes in through
  `run.py --held-out` alone (#1076 S12).
- **S16: Order of work** (the timeline's weeks):
  - **Week 1:** experiment log model and `trial.py start` (T1–T3).
  - **Week 3:** detector test for checks and 07 items, verdicts, sign-off (C1–C5, V1–V3).
  - **Weeks 4–5:** the switch, candidates, the learned-rules and review-item blocks, the runner's opt-in (P1–P7).
  - **Week 9:** 02 trials end to end, ship and baseline, watch, summary (R1–R4, W1–W2).

## 4. Requirements

### 4.1 Experiment log (week 1)

- **T1.** `scripts/rc3_eval/trial.py` with a `Trial` Pydantic model for S9. `eval/experiments/` holds the files.
- **T2.** `trial.py start --rule R001 --kind check|review_item|rule_02 --change <name>` refuses a rule that isn't
  `accepted`, takes the next free ID, records thresholds (S7) and `times.started`, and adds the ID to the rule's
  `trials` in `rules.yaml`.
- **T3.** `rules.py` accepts the new optional fields `trials` and `trial_thresholds`.

### 4.2 Checks and 07 items offline (week 3)

- **C1.** Candidate checks are functions in `app/core/rc3_candidate_checks.py`: `(script, paragraphs, story_pack,
  brief) -> list[beat_id]`, pure, registered by name. Not called by the handler.
- **C2.** `trial.py run E<NNN>` for a check: for each run in `corrections.jsonl`, read the run doc, run the check on
  `modelScript`, and count catches (beats labelled with the rule's category) and false alarms (beats with no
  correction), excluding the rule's own runs from false alarms. Also count false alarms on the latest train run of
  each approved eval case.
- **C3.** For a 07 item: render 07 with `REVIEW_ITEMS` plus the candidate line, build the input with `build_payload`
  on `modelScript`, call the provider with the 07 template's version, and count a catch when a finding cites the
  corrected beat and names the item. One 07 call per run; the cost is printed before running.
- **C4.** Results are written to the trial file, with the corrections file's digest and row count.
- **C5.** A run whose `modelScript` is missing is skipped and counted.

### 4.3 Verdict and sign-off (week 3)

- **V1.** `trial.py verdict E<NNN>` computes `keep`, `drop` or `too_few` per S7 and writes it.
- **V2.** `trial.py check`, run before each PR that changes a trial file, refuses a trial with `decision` set and no
  `decided_by`, or `decision != verdict` without `override_reason`, or thresholds changed after `started`.
- **V3.** On `drop`, the rule becomes `withdrawn` in `rules.yaml` with the trial ID as the reason.

### 4.4 The candidate switch (weeks 4–5; production change)

- **P1.** `rc3_candidates_enabled: bool = False` in `app/config.py`; the validator raises at startup when it's on and
  `is_sandbox(settings)` is false.
- **P2.** `app/prompts/rc3_learned_rules.py` (`LEARNED_RULES`, empty) and `rc3_review_items.py` (`REVIEW_ITEMS`,
  empty), appended by `_render_adaptation_script`, `_render_adaptation_script_canon` and `_render_semantic_review`
  only when non-empty. With both empty, every rendered text and lockfile hash is unchanged.
- **P3.** `app/prompts/rc3_candidates.py`: `Candidate(name, version, lines | variant)`, `CANDIDATES` with
  `no_purpose_rules` (S6), and the two templates per candidate, registered in `registry.py` and locked.
- **P4.** In the handler, after the template choice: if the switch is on and the project has `rc3Candidate`, look it
  up (fail `unknown_candidate` when missing), use its template of the same variant, and record `candidate`. Nothing
  else changes.
- **P5.** `SandboxClient` sets or clears `rc3Candidate` on eval projects only (`run.py --candidate <name>`); the run
  records it; `input_mismatch` refuses a run whose `candidate` differs from the one asked for.
- **P6.** Unit tests: the validator refusal; unchanged hashes with empty blocks; the size limit; rule IDs in blocks
  must be accepted and kept (S2); a handler test with a fake project showing the candidate template used only with
  the switch on and the field set.
- **P7.** The guard runs in both `main.py` and `broker.py` paths (the worker never imports `app.main`).

### 4.5 02 trials, shipping and watching (week 9)

- **R1.** `trial.py run E<NNN>` for `rule_02`: runs train with `--candidate` at #1075's default repeats, compares
  with the baseline using #1075's objective and noise, counts the rule's tagged `must_not` violations before and
  after, then (when #1076's split exists) one held-out run with `--use decision`. Refuses to start if the baseline's
  prompt versions differ from the deployed ones (S10).
- **R2.** `trial.py shipped E<NNN> --pr <link>` records the deploy, runs and writes the new train baseline, and
  records it.
- **R3.** `trial.py watch` per S11.
- **R4.** `trial.py summary` per S13: every trial's status, verdict, decision and times, and the median per step.
- **W1.** A shipped check (S12) gets its switch and handler line in the PR that ships it.
- **W2.** A shipped 02 or 07 line moves from the candidate into `LEARNED_RULES` or `REVIEW_ITEMS`, with a version
  bump and relock, in the PR that ships it.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| A candidate runs in production | P1: the setting refuses to start outside the sandbox; production's image lacks the sandbox package (Fact 4) |
| A candidate runs in a PD's sandbox project | S5: only `SandboxClient` sets `rc3Candidate`, on eval projects; P6 test |
| An unknown candidate silently runs the deployed text | S5: the job fails with `unknown_candidate` |
| The empty blocks change today's prompts | P2: appended only when non-empty; P6 checks hashes are unchanged |
| Thresholds moved after seeing results | S7: recorded at start; V2 refuses changes |
| A detector "kept" on a handful of corrections | S7: `too_few` below 10 positives and 200 negatives |
| A check looks good on its own source | S7: false alarms counted on other runs and on eval cases |
| A 02 rule helps its category and hurts the story | S7: objective and guardrails come first; the category is only the last test |
| Mithril's block undermines package governance | S2: authors review every line before shipping |
| The block grows into story-specific fixes | S2: 15 lines and 2,000 characters; each line tied to an accepted rule |
| The next trial compares with a stale baseline | S10: new baseline at once; R1 refuses a mismatch |
| Held-out read while drafting | S15: trials load train only; held-out only through `run.py --held-out` |

Tests: `tests/test_rc3_candidates.py` (P6) runs in the backend suite; `tests/test_prompt_lockfile.py` and
`tests/test_prompt_version_guard.py` (CI) cover the new templates. `tests/test_rc3_eval_trials.py` covers the trial
model, verdicts per kind, threshold freezing and `check`. Sandbox runs are checked by hand.

## 6. Open questions

Settled on 2026-12-01: D1 (S3–S5), D2 (S2), D3 (S2), D4 (S9), D5 (S8), D6 (S10), D7 (S7).

- **D2a:** Will the package authors agree to Mithril-owned blocks for 02 and 07, and to reviewing each line? Asked
  this week; until they agree, only check trials run.
- **D8:** Who is the quality owner who signs off trials (#1072 D2 names "an admin")?
- **D9:** With 10 corrections today, the first detector trials will be `too_few`. How long to collect before the
  first trial (#1072 decides how fast corrections come in)?
