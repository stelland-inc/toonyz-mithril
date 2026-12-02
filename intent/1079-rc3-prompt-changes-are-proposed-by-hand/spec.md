# Spec: RC3 prompt changes are proposed by hand

- **Issue:** #1079
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-12-01

No production code changes. The optimizer is a script in `mithril-backend/scripts/rc3_optimizer/` that drives
#1078's local runner. Three new prompt templates are registered and locked. 02 changes only when a winner ships
through #1077's route. The coding is about 6–8 days, in weeks 8 and 11 of the timeline (S15).

---

## 1. Summary

1. **What it changes:** new versions of #1077's `LEARNED_RULES` block, the Mithril-owned lines appended to 02. At
   most 15 lines and 2,000 characters. Package text and `RC3_PURPOSE_RULES` are not touched.
2. **How:** each generation picks parents from a Pareto front across train cases, asks a stronger Gemini model to
   reflect on a parent's failures and propose one edit with its hypothesis, sometimes merges two parents, and
   evaluates candidates in stages through #1078's `run_local`.
3. **Guards:** no names from any case, no mention of the eval, the size limit, no contradiction with package text.
   The reflector sees train only.
4. **Pilot run first:** 5 generations, with a budget from #1078's measured cost per generation.
5. **Promotion:** held-out on sandbox (2 points of #1076's budget), a blind PD check, review of each line as a rule
   with its evidence, then shipping through #1077. Nothing ships automatically.
6. **Everything is logged:** one experiment file per optimizer run, with every candidate and its lineage.

## 2. Facts (from code and the other specs, `sandbox` at `bc359d42a`)

1. **The block.** #1077 S2 adds `app/prompts/rc3_learned_rules.py` with `LEARNED_RULES`, a tuple of
   `(rule_id, text)` appended after `RC3_PURPOSE_RULES` in both 02 variants, limited to 15 lines and 2,000
   characters, each line's rule ID `accepted` in `rules.yaml` with a kept trial (unit test).
2. **Local runs.** #1078 L5 gives `run_local(cases, templates, switches, repeats, budget, cache=True) -> results`,
   taking unregistered `PromptTemplate`s; the 01 cache makes a 02-only change cheap (#1078 S10).
3. **A staged generation** is 10 variants on a 10-case batch × 1, then the best 2 on all train cases × 3; about 340
   runs; target 2 hours cached (#1078 S13). Its measured cost comes from #1078 L7.
4. **Scores.** #1075 gives the objective (guardrails, then a weighted score), the noise table, verdicts and the
   protocol's PD agreement threshold (75%). Its comparison page and verdict import are reusable for any pairs.
5. **Held-out.** #1076: cases in a sandbox S3 prefix, loaded only by `run.py` and `heldout.py` (unit test); a
   promotion costs 2 of 10 points per held-out version.
6. **Candidates on sandbox** are registered in code (`app/prompts/rc3_candidates.py`, #1077 S4) and run through
   `run.py --candidate` on eval projects only.
7. **The name filter.** `scripts/rc3_corrections/draft.py` `names_in(text, names)` finds StoryPack names (at least 2
   characters, case-insensitive) and entity IDs in a text; #1072 O4 throws away drafts that contain one.
8. **Trials and rules.** #1077 S9: one experiment file per trial in `eval/experiments/`; `rules.yaml` lists each
   rule's trials; shipping moves a line into `LEARNED_RULES` with a version bump and relock (#1077 W2), then a new
   baseline (S10) and monthly watching (S11).
9. **Models.** The writer is `gemini-3.8-flash` (`story_adaptation_llm_model`). The eval has its own Gemini key
   (#1078 S11).

## 3. Decisions

From the intent: nothing ships automatically; held-out used once per run, for promotion; fixed inputs during a run;
package governance and prompt rules hold; candidates generic; budget enforced.

New here:

- **S1: The search space is `LEARNED_RULES` (Q1, 2026-12-01).** A candidate is a full version of the block: an
  ordered list of `(line_id, text)`. The seed is today's `LEARNED_RULES` (manual rules kept by #1077). The optimizer
  may add, reword or remove lines, within #1077's limits. Lines it adds get provisional IDs `O<run>-<n>`. Package
  text, `RC3_PURPOSE_RULES` and `CANON_RULE` are fixed. Both 02 variants get the same block (Fact 1).
- **S2: The reflector is a stronger Gemini model (Q2, 2026-12-01).** On the eval's own key, named by
  `--reflector-model` and recorded in the run. Default: the strongest Gemini text model the key can call, chosen when
  the first run is set up and written in the plan. Client text goes only to the provider it already goes to.
- **S3: Three new templates.** Registered, versioned and locked like any other (`guides/prompt-management.md`):
  - `rc3_opt_reflect` (`v1`): a parent block, its failures on a batch of train cases, a summary of what earlier
    edits did, and the limits; returns one edit (add, reword or remove a line), the new line text, and a hypothesis
    of at most 300 characters.
  - `rc3_opt_merge` (`v1`): two parent blocks and the cases each won; returns one merged block within the limits.
  - `rc3_opt_conflict` (`v1`): 02's package text and one candidate line; returns whether the line contradicts an
    instruction there, and which.
- **S4: What the reflector reads.** For each case of the batch, from train results only:
  - the judge's reasons for answers graded partial or wrong;
  - required moments missed, locked lines missed or with the wrong speaker, the ending if lost;
  - check and fidelity codes;
  - the objective, and which guardrail was closest to being crossed.

  Names and entity IDs are replaced with neutral labels first (as #1072's `neutral_case` does), so the reflector has
  no names to copy. It never sees held-out cases, their names, the answer keys' text of held-out cases, or the judge's
  prompts. The experiment log summary it reads lists past edits' hypotheses and their score changes, from train.
- **S5: Picking parents.** The Pareto front over train cases: a candidate is on it when, on at least one case, its
  mean objective over repeats beats every other candidate's by more than that case's noise (#1075). Parents are drawn
  from the front, weighted by the number of cases each one wins. Candidates evaluated only on the batch aren't on the
  front.
- **S6: Merging.** Every third generation, one of the 10 proposals is a merge of two front members that won
  different cases (`rc3_opt_merge`).
- **S7: Evaluating in stages** (#1078 S13).
  - **Batch:** each new candidate runs on a 10-case batch of train, 1 repeat, 01 cached. The batch is redrawn each
    generation, seeded, balanced across genres.
  - **Full:** the 2 candidates that beat their parent by the most on the batch run on all train cases, 3 repeats,
    01 cached.
  - **Checking the filter:** in every third generation, one of the 2 full slots goes to a randomly chosen candidate
    that failed the batch, to measure how often the batch drops a good one (intent).
- **S8: Guards, in order, before any evaluation.** A candidate that fails one is logged with the reason and not run.
  1. **Size:** within #1077's limits.
  2. **Names:** `names_in` (Fact 7) against the names of every case, train and held-out. Train names come from case
     glossaries and the train runs' StoryPacks. Held-out names come from `heldout.py names`, which writes a names-only
     file to `.rc3_eval/` (#1076 allows `heldout.py` to read held-out cases). Only the guard module reads that file.
  3. **No mention of the eval:** a fixed list of words in Korean and English (judge, question, score, eval, answer
     key, test, grade, and the like) is refused.
  4. **No contradiction:** `rc3_opt_conflict` on each new or reworded line; a contradiction throws the candidate away.
- **S9: Pilot run (Q3, 2026-12-01).** The first run is 5 generations. Budget: 5 times #1078's measured cost of one
  cached generation, plus 20%. It stops at the cap or the budget. How later runs are sized is decided from the pilot
  (intent Q3 option C: up to 10 generations, stopping after 3 without a gain beyond noise).
- **S10: Fixed inputs.** At start, the run records the case set (digests), the noise table and objective versions,
  the judge model and templates, the writer model, the switches and the reflector model. Before each generation it
  checks them again and stops, logged, if any changed.
- **S11: The experiment file.** `eval/experiments/O<NNN>.yaml`, committed, generic text only (every block and
  hypothesis has passed the name guard):
  - inputs (S10), budget, generations run, why it stopped;
  - every candidate: ID, generation, parents, edit, block text, hypothesis, guard result, batch score, full score
    with noise, front membership;
  - the winner, and the promotion steps with their results and people's time;
  - the decision and who made it.

  Reflector inputs and outputs (which hold train case text) stay under `.rc3_eval/optimizer/<run>/`.
- **S12: Promotion (intent item 6), in order.**
  1. **Held-out on sandbox.** The winner is registered as a #1077 candidate in a small PR and deployed to sandbox;
     then one uncached held-out run with `run.py --held-out --use promotion --candidate …` (2 points). It must improve
     the objective beyond noise and cross no guardrail.
  2. **Blind PD check.** Pairs of the winner's and the current 02's scripts on held-out cases, through #1075's page
     and import, judged by #1075's PD. It must reach the protocol's threshold (75%) on at least 20 decisive pairs.
  3. **Review of each line as a rule (Q5, 2026-12-01).** Each new or reworded line becomes a `rules.yaml` entry with
     `source: optimizer`, its failure category, its hypothesis as the rule's reasoning, its evidence (the train
     failures it targeted, as counts), and the O-file as its trial. The quality owner and the package authors read
     each one for wording and for whether it is a sensible general rule (the #1072 standard). An edit sends the
     block back to step 1.
  4. **Ship** through #1077: lines into `LEARNED_RULES`, version bump, relock, new baseline.
  5. **Watch** through #1077's monthly rates.
- **S13: No second judge (Q6, 2026-12-01).** The blind PD check (S12.2) is the guard against tuning to one judge.
  The cost is that PD time can be spent on a winner that only fooled the judge; the PD check's result says how often
  that happens, and a second judge can be added after a run where it did.
- **S14: Exploratory runs.** Before #1078's parity check passes, the optimizer may run on train only, marked
  `exploratory`; such runs are logged but never promoted.
- **S15: Order of work** (the timeline's weeks):
  - **Week 8:** templates, guards, candidate model and store, reflection input builder (T1–T3, G1–G5, C1–C2).
  - **Week 11:** the loop, staging, budget and stopping, the experiment file, the promotion report (L1–L6).

## 4. Requirements

### 4.1 Templates (week 8)

- **T1.** `app/prompts/rc3_opt_reflect.py`, `rc3_opt_merge.py`, `rc3_opt_conflict.py`, each with its response schema
  in `_hash_extra`, registered in `registry.py`; relock.
- **T2.** Calls pass `meta={"prompt_version": …}` and use the eval key.
- **T3.** The reflect template states the block's limits and that lines must be general rules with no names; the
  guards still check, since the template can't enforce it.

### 4.2 Guards (week 8)

- **G1.** `scripts/rc3_optimizer/guards.py`: `check(candidate) -> GuardResult` in the order of S8.
- **G2.** Train names from case glossaries (`glossary_entries` names) and StoryPacks in the run's results; held-out
  names from `.rc3_eval/heldout_names.json`, refused if older than the current held-out version.
- **G3.** `heldout.py names` writes that file (names and entity IDs only).
- **G4.** The eval-word list in the module, covered by tests with Korean and English examples.
- **G5.** Tests: each guard rejects a crafted bad candidate and passes a good one; the reflector input builder (C2)
  never reads the held-out names file (it isn't passed in, and a test checks the builder's inputs).

### 4.3 Candidates and reflection (week 8)

- **C1.** `Candidate` model (S11 fields) and a store in the run directory; `to_template(candidate)` renders the two
  02 templates with the candidate's block, as #1077's candidates do, without registering them.
- **C2.** `reflect_input(parent, batch_results, log_summary)` per S4, with neutral labels.

### 4.4 The loop (week 11)

- **L1.** `python -m scripts.rc3_optimizer run --generations 5 --budget-usd … [--reflector-model …] [--seed N]
  [--exploratory]` per S5–S10, through `run_local`.
- **L2.** Budget: the run stops before a step that would exceed it, and records what finished.
- **L3.** Fixed inputs checked per generation (S10).
- **L4.** `O<NNN>.yaml` written after every generation, so a stopped run keeps its log.
- **L5.** `python -m scripts.rc3_optimizer report O<NNN>`: the winner's block and its diff against the seed, its
  scores with noise, the front over time, guard rejections by reason, the batch filter's measured miss rate (S7), cost
  and time.
- **L6.** `python -m scripts.rc3_optimizer promote O<NNN>` prints the S12 checklist with what's done, and writes the
  draft `rules.yaml` entries (S12.3) for review. It does not run held-out or register anything itself.

## 5. Risks and proof

| Risk | Proof |
|---|---|
| The optimizer climbs the judge's bias | S12.2: blind PD check before shipping; #1075's validated objective |
| It tunes to the train stories | S12.1: held-out on sandbox, uncached, paid from #1076's budget |
| A line names a story or hints at the eval | S8: name guard over every case, eval-word guard; S4: reflector sees neutral labels only |
| The block grows into story-specific fixes | S8 size limit; S12.3 each line reviewed as a general rule with evidence |
| A line contradicts the package | S8 conflict check; S12.3 authors review |
| Held-out leaks into the reflector | S4, G5: the reflector input builder has no held-out input; only the guard reads held-out names |
| Noise picks the winner | S5: front membership needs a gain beyond noise; S7: full runs with 3 repeats; S12.1 held-out |
| The batch stage drops good candidates | S7: rejected candidates sampled into full runs; the miss rate is reported |
| Inputs change mid-run | S10: checked every generation; the run stops |
| Overspending | S9, L2: budget enforced |
| Nothing is found | Intent Measurement: the run still counts as complete, and the log says where it stopped |

Tests: `tests/test_rc3_optimizer.py` covers the guards, the Pareto front with noise, merge scheduling, the batch
filter sample, budget stops and the fixed-input check, with a fake `run_local` and a fake model. CI's two prompt
tests cover the three templates.

## 6. Open questions

Settled on 2026-12-01: Q1 (S1), Q2 (S2), Q3 (S9), Q4 (by #1076 S13: 2 points), Q5 (S12.3), Q6 (S13).

- **Q7:** The reflector's default model (S2), named when the first run is set up.
- **Q8:** After the pilot, the size of later runs (S9).
- **Q9:** Will the package authors review optimizer lines the same way as #1077's (its D2a)?
