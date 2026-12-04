# Plan: RC3 accepted rules are never tried

Source: intent/1077-rc3-accepted-rules-are-never-tried/intent.md, spec.md
Issue: #1077
Status: draft
Date: 2026-12-01

## Context

#1072 ends with rules accepted on paper. This plan closes the loop:

1. An experiment log, one YAML file per trial, with a script that starts, runs, judges and summarises trials (spec
   S8, S9, S13).
2. Offline trials for checks and 07 items, against stored scripts and PD corrections (S1, S7).
3. A sandbox-only switch that lets an eval project run a candidate 02 text, with Mithril-owned blocks for 02 and 07
   that start empty (S2–S6).
4. 02 trials end to end, shipping with a new baseline, and monthly watching (S7, S10, S11).

**Production change:** steps 6–10 (the switch, the empty blocks, candidate templates and one lookup in the script
handler). Behaviour is unchanged unless `RC3_CANDIDATES_ENABLED` is on, which only the sandbox allows. Everything
else is in `mithril-backend/scripts/`.

Coding is about 6–8 days, in weeks 1, 3, 4–5 and 9. The first real trials wait for corrections (D9); the package
authors agreed to the blocks on 2026-12-03 (D2a).

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/rc3_eval/trial.py` (new) | `Trial` model; `start`, `run`, `verdict`, `check`, `shipped`, `watch`, `summary` | T1–T2, C2–C5, V1–V3, R1–R4 |
| `mithril-backend/scripts/rc3_corrections/rules.py` | Optional `trials`, `trial_thresholds` | T3 |
| `eval/experiments/` (new) | One `E<NNN>.yaml` per trial | S9 |
| `mithril-backend/app/core/rc3_candidate_checks.py` (new) | Candidate check functions, by name; pure; not called by the handler | C1 |
| `mithril-backend/app/config.py` | `rc3_candidates_enabled`; refused outside the sandbox | P1 |
| `mithril-backend/app/prompts/rc3_learned_rules.py` (new) | `LEARNED_RULES = ()`, block renderer, size limit | P2, S2 |
| `mithril-backend/app/prompts/rc3_review_items.py` (new) | `REVIEW_ITEMS = ()`, same | P2, S2 |
| `mithril-backend/app/prompts/rc3_templates.py` | Append the blocks when non-empty | P2 |
| `mithril-backend/app/prompts/rc3_candidates.py` (new) | `Candidate`, `CANDIDATES` (`no_purpose_rules`), two templates each | P3, S4, S6 |
| `mithril-backend/app/prompts/registry.py` + `prompts.lock.json` | Register candidate templates; relock | P3 |
| `mithril-backend/app/workers/handlers/rc3_script_generation.py` | Candidate lookup after the template choice | P4 |
| `mithril-backend/scripts/rc3_eval/sandbox_client.py`, `run.py` | `--candidate`; set or clear `rc3Candidate`; mismatch check | P5 |
| `mithril-backend/tests/test_rc3_candidates.py` (new) | Validator, unchanged hashes, size limit, rule IDs, handler lookup | P6 |
| `mithril-backend/tests/test_rc3_eval_trials.py` (new) | Trial model, verdicts, threshold freezing, `check` | — |
| `eval/README.md` | How to run a trial | — |

## Order of work

Each step leaves the tree green. After every step: `.venv/bin/ruff check app scripts tests` and
`.venv/bin/python -m pytest tests/test_rc3_eval_trials.py tests/test_rc3_candidates.py -q`. After steps that touch
prompts: `tests/test_prompt_lockfile.py` and `tests/test_prompt_version_guard.py`. After the handler step, the whole
backend suite.

### Week 1 (Dec 7–11): experiment log

1. **Trial model** (T1, S9). `trial.py` holds `Trial` (spec S9), `load_trial`, `save_trial` and `next_id()` over
   `eval/experiments/`. YAML written with stable key order so diffs stay small.

   Done when: tests round-trip a full trial, and a trial with an unknown `kind` or `status` is refused.

2. **Rules fields** (T3). `rules.py` `check_rule` accepts optional `trials` (list of `E…` IDs) and
   `trial_thresholds` (`catch`, `false_alarm`, `min_positive`, `min_negative`, each in range).

   Done when: the existing `rules.yaml` still loads; a bad threshold is named.

3. **Start a trial** (T2). `trial.py start --rule R001 --kind check|review_item|rule_02 --change <name>`:
   - Refuses a rule that isn't `accepted`, or a `--change` that isn't registered (C1 checks, P3 candidates).
   - Thresholds from the rule's `trial_thresholds`, else the defaults (70%, 5%, 10, 200).
   - `times.rule_accepted` from `decided_at`, `times.started` now; adds the ID to the rule's `trials`.

   Done when: tests show the defaults and an override recorded; a `rejected` rule is refused.

### Week 3 (Dec 21–24): offline trials and verdicts

4. **Candidate checks and the detector run** (C1, C2, C4, C5).
   - `app/core/rc3_candidate_checks.py`: `CHECKS: dict[str, Callable]`, each `(script, paragraphs, story_pack,
     brief) -> list[beat_id]`. Start with one example check written for the first accepted rule; none ships here.
   - `trial.py run E<NNN>` for `check`:
     - reads `corrections.jsonl` and `labels.jsonl`, then each run doc read-only from sandbox, and the source text
       from `source.s3Key`, split with the run's `source.paragraphSplit`;
     - runs the check on `modelScript`;
     - **catch:** of the beats labelled with the rule's category, how many fired;
     - **false alarm:** of beats with no correction, in runs that aren't the rule's own (its evidence projects), how
       many fired; plus the same on the latest scored train run of each approved eval case;
     - skips runs without `modelScript` and counts them (C5);
     - writes the counts, the corrections file's digest and row count.

   Done when: on today's 10 corrections, a trial of a trivial check (fires on every dialogue beat) records full
   catch, a high false-alarm rate and `too_few`.

5. **07 item run** (C3). `trial.py run E<NNN>` for `review_item`:
   - Renders 07 with `REVIEW_ITEMS` plus the candidate line (a local `PromptTemplate` registered like the 02
     candidates in step 9, so its version is locked).
   - For each corrected run: `build_payload` with `script` replaced by `modelScript`, one call with the template's
     version in `meta`, then counts a catch when a finding cites a corrected beat and names the item's rule ID.
   - Prints the number of calls and asks for `--yes` before running.

   Done when: on one corrected run, the call is made with the candidate's version and findings are counted.

6. **Verdict, check and drop** (V1–V3, S7, S8).
   - `trial.py verdict E<NNN>`: `too_few` below the minimums; else `keep` when both rates pass, `drop` otherwise.
     02 rules: see step 11.
   - `trial.py check`: every trial file valid; `decision` needs `decided_by`; `decision != verdict` needs
     `override_reason`; thresholds equal to those recorded at `started`.
   - On a signed `drop`, `trial.py check --fix` sets the rule to `withdrawn` with the trial ID.

   Done when: tests cover each verdict, an unsigned decision, an unexplained override and a moved threshold.

**Data, weeks 1–3:** ask the package authors about Mithril-owned blocks (D2a) and name the quality owner (D8). Keep
#1072's collection running; check the correction count weekly (D9).

### Weeks 4–5 (Dec 28–Jan 8): the switch (production change)

7. **The setting** (P1, P7). `rc3_candidates_enabled: bool = False` in `app/config.py`. In
   `_apply_rc3_quality_profile`, after the sandbox defaults, `_refuse_candidates_outside_sandbox(self)` raises
   `ValueError` naming the setting when it's on and `is_sandbox(self)` is false. It's in no profile. Both entry points
   build `Settings`, so `main.py` and `broker.py` are covered.

   Done when: a test with the switch on and no sandbox confirmation fails to build `Settings`; off, it builds.

8. **Empty blocks** (P2, S2). `rc3_learned_rules.py` and `rc3_review_items.py`: `LEARNED_RULES = ()`,
   `REVIEW_ITEMS = ()`, `render_block(lines)` (numbered, each line ending with its rule ID), `MAX_LINES = 15`,
   `MAX_CHARS = 2000`. `_render_adaptation_script`, `_render_adaptation_script_canon` and `_render_semantic_review`
   append the block only when it's non-empty; the blocks join `_hash_extra` only when non-empty.

   Done when: the lockfile tests pass without relocking: no existing hash changed.

9. **Candidates** (P3, S4, S6). `rc3_candidates.py`:
   - `Candidate(name, version, lines=None, variant=None)`; `variant` is `"no_purpose_rules"` or `None`.
   - For each candidate, two `PromptTemplate`s like `_world_variant`: IDs `rc3_adaptation_script_cand_<name>` and
     `rc3_adaptation_script_canon_cand_<name>`, rendering package text, language block, purpose rules (unless the
     variant drops them), then `render_block(lines)` instead of `LEARNED_RULES`, then `CANON_RULE` for canon.
   - `CANDIDATE_PROMPTS` registered in `registry.py`; relock.
   - Tests (P6): size limit on each candidate's lines; each line's rule ID `accepted` in `rules.yaml`, and for
     `LEARNED_RULES` and `REVIEW_ITEMS`, also with a kept trial.

   Done when: lockfile tests pass with `no_purpose_rules` registered, and its rendered 02 lacks the purpose block.

10. **Handler lookup** (P4, S5). In `_run_script`, right after `script_template` is chosen:
    - If `settings.rc3_candidates_enabled`: read the project's `rc3Candidate` (the project is already read for the
      series; reuse that read where it's in scope).
    - If set: look it up in `CANDIDATES`; missing → `fail("unknown_candidate", …)` before any model call; else use
      its template of the same variant and add `candidate: {name, version}` to the first recorder update.
    - Nothing else in the handler changes.

    Done when: a handler test with a fake project and fake provider shows the candidate's template version in the 02
    call only when the switch is on and the field is set; with the switch off, the field is ignored; an unknown name
    fails the job. The whole backend suite passes.

11. **Runner opt-in** (P5). `run.py --candidate <name>`: `SandboxClient.set_candidate(project_id, name)` writes or
    deletes `rc3Candidate` on eval projects it created (refuses others). The run record keeps `candidate`;
    `input_mismatch` refuses a run whose recorded `candidate` differs from the one asked for (`candidate`). Without
    `--candidate`, the field is cleared first.

    Done when: on sandbox with the switch on, `run.py --case narin_ep01 --candidate no_purpose_rules` runs, the run
    doc shows the candidate and the candidate's 02 version, and the next plain run clears it.

**Deploy, weeks 4–5:** deploy steps 7–10 to sandbox with `RC3_CANDIDATES_ENABLED=true` in `sandbox/.env`, and to
production with nothing set. Confirm production's `/config` shows the switch off. #1075's cross-version runs can start
once this is on sandbox.

### Week 9 (Feb 1–5): 02 trials, shipping and watching

12. **02 trial run and verdict** (R1, S7, S10, S14).
    - `trial.py run E<NNN>` for `rule_02`: refuses when the baseline's prompt versions differ from those the sandbox
      reports for a plain run; runs train with `--candidate` at #1075's default repeats; computes the objective
      verdict and guardrails with #1075's `objective.py`; counts the rule's tagged `must_not` violations in baseline
      and trial runs; then, if #1076's split exists, one held-out run with `--use decision --reason "E<NNN>"`, else
      marks `held_out: pending`.
    - `verdict` for `rule_02`: keep only when all four conditions of S7 hold.

    Done when: a trial of `no_purpose_rules` (as a stand-in, not shipped) produces a full trial file with objective,
    guardrails, violations and a verdict.

13. **Ship and baseline** (R2, W1, W2, S10, S12). `trial.py shipped E<NNN> --pr <link>` after the deploy: runs all
    train cases at the default repeats, writes the baseline with `--set-baseline`, and records the run and
    `deployed_at`. The shipping PR itself moves the line into `LEARNED_RULES` or `REVIEW_ITEMS` with a version bump
    and relock, or adds the check behind its own switch, joining `checkErrors` as the fidelity codes do.

    Done when: on a dry run, the command refuses while the deployed prompt versions don't yet include the change.

14. **Watch and summary** (R3, R4, S11, S13).
    - `trial.py watch`: per shipped trial, its category's corrections per 100 corrected runs by month, from
      `labels.jsonl` joined to `corrections.jsonl`, before and after `deployed_at`; any other category that rose by
      more than half.
    - `trial.py summary`: every trial's status, verdict, decision, overrides and times; the median days per step
      (drafting, authors, eval, deciding).

    Done when: tests on a fake log and fake correction rows give the expected months, rates and medians.

**Data, from week 9:** the first real trials, as rules are accepted and corrections allow. At least 5 trials end to
end, logged, is the intent's first measure.

## Risks

- **Too few corrections.** With 10 today, check and 07 trials will be `too_few` for a while. The tooling can be
  built and tested on them; real verdicts wait (D9).
- **The package authors decline Mithril-owned blocks.** Then 02 and 07 lines go into package text by the authors,
  slower; the switch and candidates still work, with a candidate carrying package text instead of a block.
- **The handler change.** Small, behind a setting that can't be on outside the sandbox, with a test for each path.
  The first sandbox deploy is checked with a plain run that shows no candidate and unchanged prompt versions.
- **Sandbox users see a changed 02.** Only projects with `rc3Candidate` do, and only the runner sets it, on its own
  projects.
- **A 02 trial costs a lot.** Train at the default repeats plus a held-out run per trial. #1075's noise table sets
  the repeats; if it's 5, a 40-case train set is 200 runs per trial. Budget trials accordingly.
- **Baseline drift between trials.** Step 12 refuses a trial when the deployed versions don't match the baseline.

## Rejected alternatives

- **A second sandbox backend or branch deploys** (D1 B, C): more to run, or blocks other sandbox users.
- **Checks and 07 items through the switch.** They only read a script, so running RC3 again adds cost and noise
  without changing what's measured.
- **Candidate IDs with `@`.** The registry already names variants with a suffix (`_world`); candidates follow it.
- **Generating `LEARNED_RULES` from `rules.yaml` at import.** It would make prompt text depend on a script's data
  file; lines are copied in by the shipping PR, and a test ties each to its rule.
