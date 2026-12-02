# Intent: An accepted correction rule can't be tried and measured before it ships, so the #1072 loop never closes

- **Author:** Rafi Ramadhan
- **Issue:** #1077 (#1072 phase 2; follows #1072 phase 1, #1073, #1075 and #1076; needed by the prompt optimizer)
- **Type:** improvement
- **Status:** draft
- **Date:** 2026-11-30

## Problem

#1072 phase 1 stops at a decision on paper. Corrections are collected, labelled and counted, a rule is drafted, an
admin accepts it in `rules.yaml` (#1072 spec S8), and its cases are exported to the eval (O5). Nothing after that is
built:

- **No way to try a change before shipping it.** The eval runs RC3 as deployed on the sandbox backend (#1073 P1).
  Trying a new check or new 02 wording means deploying it to sandbox first, where it changes every sandbox user's
  runs, and only one trial can run at a time. There's no way to say "run the eval with this candidate" and leave
  everything else as it is.
- **"Using a rule" is undefined.** #1072's intent names three forms: a deterministic check in `check_script`, an item
  for 07, or wording for 02 written by the `rc3/` package authors, possibly as a failure list passed in as data (D3,
  still open). Phase 1 postponed all three. `check` in `rules.yaml` stays `none`.
- **The keep-or-drop test is not the eval's.** #1072's Measurement uses each category's rate before and after. Since
  then, intent/1075-rc3-eval-score-is-not-trusted defines an objective and measured noise, and
  intent/1076-rc3-eval-case-set-is-too-small a held-out set. A rule should be kept by those, not by its own category alone.
- **Attempts aren't recorded.** When a change is tried and dropped, nothing keeps what was tried, how it scored and
  why it was dropped. The next person tries it again. The future optimizer has no history of which kinds of change
  helped.
- **The loop has never run once end to end.** Until it has, nobody knows how long a cycle takes, where it stalls, or
  whether the eval can tell a good rule from a bad one in practice.

## Proposed outcome

The full loop, run by hand a few times, with every step recorded:

```
corrections → candidate (#1072) → accepted rule → candidate change → trial on the eval → keep or drop → ship → watch
```

1. **A trial path.** The eval can run against a candidate change without it reaching any non-eval run:
   - the candidate is identified by a name and version, recorded in every run it takes part in;
   - eval projects opt in to the candidate; every other sandbox project keeps the deployed behaviour;
   - production never reads candidates.
   How this is done is D1.
2. **Three kinds of candidate change.**
   - **Check:** a new code in `check_script`, warn-only (as #1072 requires), shown with other check errors. A
     warn-only check doesn't change the script: its codes only go into `checkErrors` (no repair, no retry), so it
     can't move the eval's script scores.
   - **07 item:** a new item for the semantic review, reported and not scored until 07 is calibrated (#1073). Like a
     check, it reports on a script and doesn't change it.
   - **02 wording:** proposed by the package authors from the rule and its evidence, tried as a candidate, and
     committed to `app/prompts/rc3/` only after it is kept, with the checksum, version and lockfile updated together.
     Whether a failure list passed in as data is also allowed is #1072 D3.
3. **One change per trial.** A trial changes one thing, so its effect can be attributed. Bundled changes are tried
   one by one first.
4. **Keep-or-drop rule.** Which test applies depends on whether the change alters the script.
   - **02 wording** (changes the script) is kept when:
     - the objective improves on train by more than its measured noise;
     - it doesn't get worse on held-out, within noise;
     - no metric's guardrail is crossed;
     - the rule's own category drops on its exported cases (#1072 Measurement).
   - **A check or 07 item** (reports, doesn't change the script) is judged as a detector, against PD corrections:
     - **Catches the failure:** it fires on the scripts whose PD corrections fall in the rule's category (the
       exported cases and the correction data the rule came from), at or above a rate set in advance.
     - **Few false alarms:** it rarely fires on scripts, or parts of scripts, that PDs left uncorrected in that
       category, at or below a rate set in advance. Measured on train eval cases and on corrected runs other than the
       rule's own.
     - **Changes nothing else:** the eval's script scores are unchanged within noise, as a check that the candidate
       really is warn-only.
     A check runs on stored scripts, so its trial needs no new RC3 runs. A check or item that later gets a repair or
     retry, and so changes the script, is a new trial under the 02 test above.
   A person decides with these results in front of them; a kept rule's `rules.yaml` entry records the trial, and a
   dropped one is set to `withdrawn` with the reason.
5. **An experiment log.** One entry per trial, kept whatever the outcome:
   - rule ID and category, change kind, a link to the candidate's diff;
   - the run inputs (#1073 N5), the case set version (case digests) and the objective's version;
   - scores on train and held-out, with noise, and per category (for a check or 07 item, its catch and false-alarm
     rates);
   - whether held-out was used, and the held-out version it counted against;
   - the decision, who made it, and why.
   It's machine-readable, because it's the optimizer's starting knowledge of what has worked.
6. **After shipping, watch.** For each shipped change, the category's rate in PD corrections per month, before and
   after (#1072 Measurement), and whether PDs see new kinds of error.

## Affected users and systems

- Users: the quality owner (an admin, #1072 D2) who decides trials; the `rc3/` package authors (write 02 wording and
  agree to trials of it); PDs (their corrections are watched after shipping).
- Backend: a sandbox-only way to run a candidate (D1); new `check_script` codes and 07 items as rules need them.
  Production behaviour is unchanged unless a kept change ships, through its own PR.
- Scripts: `mithril-backend/scripts/rc3_eval/` (run with a candidate, the keep-or-drop summary) and
  `scripts/rc3_corrections/` (link rules to trials, after-shipping rates).
- Prompts: `app/prompts/rc3/` changes only when a 02 candidate is kept, through its authors.
- Data: the experiment log; `rules.yaml` gets trial references and the `check` field filled in.

## Constraints

- **Candidates never reach production**, and never reach a sandbox project that didn't opt in.
- **Package governance holds.** 02 wording is written by the package authors. A trial of their wording is not a
  commit to the package.
- **Held-out is not consulted while drafting.** Changes are drafted and tuned on train only; held-out is run once
  per 02 trial, for the decision, and each run counts against the shared held-out budget
  (intent/1076-rc3-eval-case-set-is-too-small). Check and 07 trials don't use held-out.
- **New checks are warn-only** until their rule is kept and shipped (#1072).
- **Every trial is logged**, including dropped and abandoned ones.
- **New behaviour behind a switch**, default off (#1072 constraint).
- **Sandbox cost and capacity.** Trials share the sandbox backend with other work; they run at the eval's
  concurrency limit.

## Out of scope

- Proposing changes automatically (the optimizer).
- A faster, in-process runner. This work measures how slow the current one is, which decides whether one is needed.
- Rules from direction, sheet, storyboard or video edits (#1072 out of scope).
- Moving the existing story-specific rules out of 02 and 07, unless the package authors take that on as a trial.
- New signal sources (#1072 D5): re-runs, abandoned runs, 07 outcomes, comments.

## Measurement

- **The loop runs:** at least 5 trials completed end to end, from accepted rule to a logged keep-or-drop decision.
- **It finds real wins:** at least 2 kept changes, shipped. At least one of them is 02 wording that improved the
  objective on train and held on held-out; if the package authors can't supply 02 wording in time (D2), that is
  recorded and the result rests on checks and 07 items. If fewer than 2 are kept after the first 5 trials, that is
  a result too, not a failure of this work: the log says for each drop whether the rule was wrong or the eval couldn't
  tell, and the next step (better rules from #1072, or a better eval) follows from that.
- **It catches bad ones:** at least one trial was dropped by the eval that would have looked fine on its own category.
  If none was, the keep-or-drop rule is checked for being too lenient.
- **After shipping:** each shipped change's category rate in PD corrections, monthly, for at least two months.
- **Cycle time:** the time from accepted rule to decision, split into drafting, waiting for package authors, running
  the eval and deciding. The eval-running share decides whether a faster runner comes next.
- **The log is complete:** every trial has an entry with every field above.

## Dependencies

- #1072 phase 1: categories, labels, counts, `rules.yaml`, export to eval cases.
- #1073: the runner and report. Trials run through the sandbox backend (D1); this work doesn't wait for the offline
  runner of intent/1078-rc3-eval-runs-take-minutes-each.
- intent/1075-rc3-eval-score-is-not-trusted: the objective and measured noise (the keep-or-drop rule uses both).
- intent/1076-rc3-eval-case-set-is-too-small: the held-out set. Trials run before it exists are logged as "train only"
  and re-run on held-out once it does.
- The package authors' agreement on trials of 02 wording (D2).
- Enough accepted rules. If #1072 phase 1 finds none (its D6), this waits.

## Open questions

Settled on 2026-12-01 in [spec.md](spec.md) §6: D1 a sandbox-only per-project switch; D2 Mithril writes 02 lines
in its own block, the package authors review them; D3 kept rules go into that block as a versioned list; D4 one YAML
file per trial; D5 a computed verdict with the quality owner's sign-off; D6 a new train baseline right after
shipping; D7 70% catch and at most 5% false alarms by default. The original questions follow.

- **D1:** How does the eval run a candidate without deploying it to all of sandbox? For example: a sandbox-only switch
  that eval projects set to pick a candidate template version or check; a second sandbox backend for trials; or a
  branch deploy, one trial at a time. Production must not be able to read candidates in any of them. Suggested: the
  sandbox-only switch. It needs no refactor, so this work doesn't depend on the offline runner, and it is the same
  path a kept change's confirmation runs on later. The offline runner's "templates as arguments" is not an answer to
  D1; it serves the optimizer.
- **D2:** Will the package authors write 02 wording for trials, and how quickly? Their turnaround may decide the cycle
  time.
- **D3:** (#1072 D3) Can a kept rule reach 02 as a versioned failure list passed in as data, instead of package
  wording?
- **D4:** Where does the experiment log live and in what format (for example `eval/experiments/*.yaml` in the repo,
  scores only, like the baseline)?
- **D5:** Is the keep-or-drop rule automatic with a person's sign-off, or advisory?
- **D7:** The rates for a check or 07 item: how often must it catch the failure, and how rarely may it fire falsely,
  to be kept? Set before its first trial.
- **D6:** When a kept change ships, is the baseline reset to it straight away, so the next trial compares with the
  new state?
