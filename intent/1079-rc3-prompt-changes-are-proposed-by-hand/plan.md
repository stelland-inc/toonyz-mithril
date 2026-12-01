# Plan: RC3 prompt changes are proposed by hand

Source: intent/1079-rc3-prompt-changes-are-proposed-by-hand/intent.md, spec.md
Issue: #1079
Status: draft
Date: 2026-12-01

## Context

Every 02 change is proposed by a person, one at a time. This plan adds an offline optimizer in
`mithril-backend/scripts/rc3_optimizer/` that:

1. Proposes new versions of #1077's `LEARNED_RULES` block by reflecting on train failures with a stronger Gemini
   model (spec S1–S4).
2. Throws away candidates that name a story, mention the eval, exceed the limits or contradict the package (S8).
3. Picks parents from a noise-aware Pareto front, merges now and then, and evaluates in stages through #1078's
   `run_local` (S5–S7).
4. Runs a 5-generation pilot within a budget, logs every candidate, and prepares the promotion checklist (S9–S12).

No production code changes. Three prompt templates are registered and locked. Coding is about 6–8 days in weeks 8
and 11.

**Needs, before the first real run:** #1075's objective and noise (validated against the PD), #1076's held-out set,
#1077's `LEARNED_RULES` and candidate switch with at least two kept manual rules, and #1078's local mode with parity
passed. Steps 1–7 (week 8) don't need any of these to be finished; they're built and tested with fakes.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/app/prompts/rc3_opt_reflect.py`, `rc3_opt_merge.py`, `rc3_opt_conflict.py` (new) | Templates and schemas | T1–T3, S3 |
| `mithril-backend/app/prompts/registry.py` + `prompts.lock.json` | Register; relock | T1 |
| `mithril-backend/scripts/rc3_optimizer/__init__.py`, `__main__.py` (new) | Package; `run`, `report`, `promote` commands | L1, L5, L6 |
| `mithril-backend/scripts/rc3_optimizer/candidate.py` (new) | `Candidate`, store, `to_template` | C1, S11 |
| `mithril-backend/scripts/rc3_optimizer/guards.py` (new) | Size, names, eval words, conflict | G1–G4, S8 |
| `mithril-backend/scripts/rc3_optimizer/reflect.py` (new) | Reflection input, calls to reflect and merge | C2, S4, S6 |
| `mithril-backend/scripts/rc3_optimizer/loop.py` (new) | Front, generations, staging, budget, fixed inputs | L1–L4, S5, S7, S9, S10 |
| `mithril-backend/scripts/rc3_optimizer/promote.py` (new) | Report and promotion checklist; draft rule entries | L5, L6, S12 |
| `mithril-backend/scripts/rc3_eval/heldout.py` | `names` command | G3 |
| `mithril-backend/scripts/rc3_corrections/rules.py` | Optional `source` (`manual`, `optimizer`); trials may be `E…` or `O…` | S12.3 |
| `mithril-backend/tests/test_rc3_candidates.py` (#1077's) | A line's kept trial may be an `O` file with a `keep` decision | S12.3 |
| `mithril-backend/tests/test_rc3_optimizer.py` (new) | Guards, front, merges, staging, budget, fixed inputs | §5 |
| `eval/experiments/O<NNN>.yaml` | One per optimizer run | S11 |
| `eval/README.md` | Running the optimizer and reading its report | — |

## Order of work

Each step leaves the tree green. After every step: `.venv/bin/ruff check app scripts tests` and
`.venv/bin/python -m pytest tests/test_rc3_optimizer.py -q`. After step 1: `tests/test_prompt_lockfile.py` and
`tests/test_prompt_version_guard.py`.

### Week 8 (Jan 25–29): templates, guards, candidates

1. **Templates** (T1–T3, S3). Three modules in the same `PromptTemplate` form as `rc3_rule_draft.py`:
   - `rc3_opt_reflect` `v1`: renders the parent block, the failures (neutral labels), the log summary, the limits and
     the rule standard; schema `{edit: add|reword|remove, line_id?, text?, hypothesis}`, hypothesis ≤ 300 characters.
   - `rc3_opt_merge` `v1`: two blocks and the cases each won; schema `{lines: [{line_id, text}]}`.
   - `rc3_opt_conflict` `v1`: 02's package text and one line; schema `{contradicts: bool, instruction?: str}`.
   - Register and relock.

   Done when: the lockfile tests pass.

2. **Candidate model and store** (C1, S11).
   - `Candidate`: `id` (`O<run>-c<n>`), `generation`, `parents`, `edit`, `lines`, `hypothesis`, `guard`, `batch`,
     `full`, `on_front`, `status`.
   - `Store` over `.rc3_eval/optimizer/<run>/candidates.jsonl` with append and load; `seed_from(LEARNED_RULES)`.
   - `to_template(candidate)`: the two 02 templates with the candidate's block, built the way #1077's `rc3_candidates`
     builds them, IDs `…_opt_<candidate id>`, never registered.
   - `apply_edit(parent, edit)`: add (new provisional ID `O<run>-<n>`), reword (same ID), remove.

   Done when: tests round-trip candidates, apply each edit kind, and render a template whose text contains the
   candidate's lines in order.

3. **Held-out names** (G3). `heldout.py names`: loads the current held-out version into a temporary directory,
   collects glossary names and entity IDs, writes `.rc3_eval/heldout_names.json` with the held-out version, removes
   the cases. Counts as no use of the budget, since no scores are produced; recorded in `held_out_uses.jsonl` with
   0 points and kind `names`.

   Done when: on a fake held-out version, the file holds the names and version, and no case file is left.

4. **Guards** (G1, G2, G4, S8). `guards.py`:
   - `size_ok(lines)` with #1077's `MAX_LINES` and `MAX_CHARS`.
   - `names(lines, train_names, heldout_names)` using `scripts.rc3_corrections.draft.names_in`; refuses when the
     held-out names file is missing or older than the current held-out version.
   - `eval_words(lines)`: a word list in Korean and English (심사, 채점, 질문, 점수, 평가, 정답, 테스트; judge, grade,
     question, score, eval, answer key, test), matched on word boundaries for English and as substrings for Korean.
   - `conflicts(lines, package_text, ask)`: `rc3_opt_conflict` per new or reworded line.
   - `check(candidate, parent, …) -> GuardResult` in order, stopping at the first failure.

   Done when: tests reject a 16-line block, a line with a train name, a line with a held-out name, a line saying
   "questions", and a line the fake conflict call flags; and pass a clean one.

5. **Train names** (G2). `train_names(results)`: glossary names of the train cases, StoryPack names from the run
   results (`entity_names`), and entity IDs from the glossaries.

   Done when: names from a fixture result are found, including a variant name not in the glossary's top-level name.

6. **Reflection input** (C2, S4). `reflect.py`:
   - `failures(result)`: per case, partial or wrong answers with the judge's reason, missed moments, missed or
     wrong-speaker locked lines, a lost ending, check and fidelity codes, the objective and the nearest guardrail.
   - `neutralise(text, names)`: names and entity IDs replaced with labels (`인물A`, `장소A`, …), consistently per
     case, as #1072's `neutral_case` does.
   - `log_summary(store)`: past edits' hypotheses with their full-score change against their parent, newest first,
     capped.
   - `reflect_input(parent, batch_results, store)`; it takes no held-out argument.

   Done when: tests show no name or entity ID survives `neutralise`, and the input builder's signature has no
   held-out names.

7. **Reflect and merge calls** (S3, S6). `propose(parent, input, model)` and `merge(a, b, wins_a, wins_b, model)`
   through the eval key, with `meta={"prompt_version": …}`, returning an edit or a block; malformed replies are
   retried once, then logged as `reflect_failed`.

   Done when: with a fake model, a proposal becomes a child candidate, and a malformed reply is logged, not raised.

### Week 11 (Feb 15–19): the loop and promotion

8. **Front and parents** (S5). `loop.front(candidates, per_case_scores, noise)`: a candidate is on the front when,
   on some case, its mean over repeats beats every other full-evaluated candidate by more than that case's noise
   (#1075 `stats`). `pick_parents(front, k, rng)`: weighted by cases won.

   Done when: tests show a candidate that wins one case by more than noise is on the front, and one that wins by
   less than noise isn't.

9. **One generation** (S7, S6). `loop.generation(n, state)`:
   - redraw the batch (10 train cases, seeded, balanced across genres);
   - 10 proposals: from parents by reflection, and every third generation one merge;
   - guards; survivors run on the batch through `run_local` (1 repeat, cached);
   - the 2 with the largest gain over their parent on the batch go to full (all train, 3 repeats, cached); every
     third generation one full slot goes to a random batch failure instead;
   - update the front; append to the store.

   Done when: with a fake `run_local`, a generation produces 10 candidates, the right number of batch and full runs,
   and the sampled batch failure every third generation.

10. **Budget, fixed inputs, stop** (L2, L3, S9, S10).
    - Before each `run_local` call, estimate its cost from #1078's per-run mean; stop before a call that would cross
      the budget.
    - Record the fixed inputs at start; recheck before each generation; stop with `inputs_changed` naming what moved.
    - Stop at `--generations`.

    Done when: tests stop on budget mid-generation and on a changed case digest.

11. **Experiment file and run command** (L1, L4, S11). `python -m scripts.rc3_optimizer run …` wires steps 8–10,
    writes `eval/experiments/O<NNN>.yaml` after every generation (inputs, budget, candidates with their block text,
    hypotheses, guard results, scores, front membership, stop reason), and refuses to start without parity passed
    unless `--exploratory` (S14).

    Done when: a 2-generation run on fakes writes a valid O-file after each generation, and a run killed after the
    first keeps its log.

12. **Report** (L5). `python -m scripts.rc3_optimizer report O<NNN>`: the winner's block and its diff against the
    seed; its train scores with noise; the front by generation; guard rejections by reason; the batch filter's miss
    rate (sampled failures that did well on full); cost and time.

    Done when: the report renders from step 11's O-file.

13. **Promotion checklist** (L6, S12). `python -m scripts.rc3_optimizer promote O<NNN>`:
    - prints the five steps of S12 with what's done, read from the O-file and `held_out_uses.jsonl`;
    - writes draft `rules.yaml` entries for each new or reworded line (`source: optimizer`, category from the failures
      the line's hypothesis targeted, evidence as counts, trial `O<NNN>`) to a file for review, not into
      `rules.yaml`;
    - prints the `rc3_candidates.py` entry to paste into the registration PR (S12.1).
    - `rules.py` accepts `source` and `O…` trials; #1077's block test accepts an O-file trial with decision `keep`.

    Done when: on step 11's fake O-file, the checklist and draft entries are written, and `rules.py` validates a
    rule with `source: optimizer`.

**Data and people, around week 11:**
- Name the reflector model (Q7) and the pilot's budget from #1078's measured generation cost (L7).
- Run `heldout.py names` after each held-out refresh.
- **The pilot** (S9), once everything in Context is in: 5 generations. If a winner comes out, walk the S12 checklist:
  the registration PR and sandbox deploy, the held-out run (2 points), the PD batch, the review of each line with the
  quality owner and package authors (Q9), then shipping through #1077.

## Risks

- **Everything it depends on.** The pilot needs four other issues finished. Weeks 8 and 11 build and test the
  optimizer with fakes; the pilot runs when they're in, probably April.
- **The guards miss a nickname.** `names_in` knows glossary and StoryPack names and IDs, not nicknames; the line
  review (S12.3) is the backstop, as in #1072.
- **The conflict check is a model call.** It can miss a contradiction or flag a harmless line. Flagged lines are
  logged with the instruction named, so false flags are visible; the authors' review catches misses.
- **The batch stage is noisy.** 10 cases × 1 repeat drops good candidates; the sampled failures measure how often,
  and the report says so.
- **No second judge** (Q6). A winner that fooled the judge costs PD time. If a PD check rejects a winner the judge
  liked, add a second judge before the next run.
- **Cost.** A 5-generation pilot is about 1,700 local runs plus 50 reflection calls and conflict checks. The budget
  stops it; the report gives the cost.

## Rejected alternatives

- **Random mutation of lines.** Wastes runs; reflection on failures proposes edits with a reason to test.
- **Ranking only by the mean.** Loses candidates that fix one genre; the front keeps them.
- **Letting `promote` run held-out or register the candidate.** Each step stays a deliberate act by a person.
- **A second judge in the gate** (Q6.B). Left out for now; added if the PD check catches a judge-fooling winner.
