# Spec: RC3 eval case set is too small

- **Issue:** #1076
- **Intent:** [intent.md](intent.md)
- **Author:** Rafi Ramadhan
- **Status:** draft
- **Date:** 2026-12-01

No production code changes. Code goes in `mithril-backend/scripts/rc3_eval/`, cases in `eval/data/rc3/` (train) and
a sandbox S3 prefix (held-out). The coding is about 5–8 days, in weeks 1, 2 and 9 of the timeline (S17). Most of the
work is data: sourcing, setting up and reviewing 30–45 new cases.

---

## 1. Summary

1. **Coverage.** Each case records what it covers (series, chapter, sub-genre, stresses, brief). A committed matrix
   says which values are required and how many cases each needs on each side of the split. A script shows the gaps.
2. **Later chapters are fair.** A later-chapter case carries a snapshot of the series canon and previous-episode
   state RC3 received, and the runner rebuilds that context in eval-owned sandbox docs.
3. **Cheaper review.** Two drafts per case are compared, and a review page shows each item next to its paragraph with
   names, not IDs, disagreements first. Trained internal reviewers approve; PDs spot-check. Two reviewers review the
   same 6 cases, and they must agree on at least 80% of items.
4. **Train and held-out.** Split by series. The 14 phase-1 cases and every #1072 source project go to train.
   Held-out cases live in a sandbox S3 prefix, are fetched only by `run.py --held-out`, are reported as totals only,
   and every use costs points from a budget of 10 per held-out version.
5. **Versioned cases.** Each case has a digest; the baseline records it; a changed case is flagged, not compared.

## 2. Facts (from code, `sandbox` at `beaf87760`)

1. **Case model.** `scripts/rc3_eval/case.py` `Case` has `case_id`, `genre`, `media_type`, `draft`, `labeled_by`,
   `checked_by`, `consent`, `provider`, `paragraph_split`, `exported_from`, `brief`, `contract`, `answer_key`, with
   `extra="forbid"`. New fields must be added to the model, with defaults, so existing cases still load.
2. **Drafting.** `draft_case.py` takes `--from-run` or `--source/--glossary`, `--labels` and `--model`, and refuses
   to overwrite an existing `case.yaml` without `--force`.
3. **Earlier-chapter context reaches 01 in two ways** (`app/workers/handlers/rc3_script_generation.py`):
   - **Series canon** (`_series_canon`): only with `rc3_series_canon_enabled` (profile `rc3.v4`). It reads the
     project's `seriesId` and that series' master characters (`character_canon._load_masters`), and also picks the
     canon variants of the 01 and 02 templates.
   - **Previous state** (`_previous_state`): only with `rc3_carry_forward_enabled` (in no profile) and
     `rc3_scene_graph_enabled`. It reads the predecessor project's `rc3EndState`, the approved ledger facts, and
     optionally identity annotations and world state.
   - The predecessor is the episode before in the series order, or the project's `predecessorId` when the project
     isn't in an order (`firestore.previous_episode`).
4. **The exact context a run used is stored.** `CallRecorder.record_call` uploads each call's request, including the
   01 payload's `previous_state` and `series_canon`, to S3 at `calls[].s3Key` (`rc3_calls.py`). The run doc records
   `seriesCanon` (count and IDs) and `previousStateFrom`.
5. **Sandbox profile.** #1073's runs used sandbox's `legacy` profile, plus `RC3_FIDELITY_CONTRACT_ENABLED=true`. In
   that setup neither canon nor previous state reaches 01. Production's values for these switches decide whether
   later-chapter context matters at all.
6. **Sandbox S3.** `app/services/s3.py` has `upload_text_object`, `upload_json_object`, `download_text_object` and
   `download_json_object`. The sandbox guard (`scripts/_sandbox.py`, `sandbox.guard.enforce`) checks the buckets
   before any `app` import.
7. **#1072 export.** `scripts/rc3_corrections/export.py` (#1072 O5) adds items to a project's draft case in
   `eval/data/rc3/<case_id>/case.yaml`, or creates the case from the project's run. Each item's text starts with
   `[<rule id> <beat id>]` (`export.tag`), which is how a case with rule items is recognised.
8. **Baseline.** `baseline.json` holds means per case and the run's inputs, but no case digest.
9. **#1075 adds `case.case_digest(dir)`** (its plan, step 2) and records it per run.
10. **Today:** one case (`narin_ep01`, draft). The 14 phase-1 cases (#1073 S9) are all chapter 1, `blank` split, one
    brief (60-second trailer, no voiceover).

## 3. Decisions

From the intent: split by series; #1072 source projects to train; held-out reported as totals only and never loaded
by tools that propose changes; cases versioned; consent per case; the case format only grows.

New here:

- **S1: Coverage fields in `case.yaml` (all optional, so old cases load).**

  ```yaml
  series: narin                 # one ID per series; the split unit (S9)
  chapter: 1                    # episode position in the series
  sub_genre: comedy
  stresses: [dream_vs_reality, promise_terms]   # from the matrix's list; recorded, not required
  brief_id: trailer_60_no_vo    # a named brief from the matrix; `brief` must match it
  ```

  Length isn't entered: it's computed from `source.txt` and banded by the matrix. Chapter position (`first` or
  `later`) is computed from `chapter`.

- **S2: The coverage matrix (Q2, 2026-12-01).** `eval/data/rc3/coverage.yaml`:

  ```yaml
  version: 1
  min_per_side: 2               # each required value, on train and on held-out
  dimensions:
    genre:     { required: [romance-fantasy, modern-romance, martial-arts, fantasy, horror], min_per_side: 3 }
    position:  { required: [first, later] }
    length:    { bands: { short: [0, 4000], typical: [4000, 9000], long: [9000, null] }, required: [short, typical, long] }
    split:     { required: [blank, line] }
    brief:     { values: { trailer_60_no_vo: {...}, ... }, required: [trailer_60_no_vo] }
  stresses: [dream_vs_reality, flashback, time_jump, speech_levels, tone_lock, many_characters, dialogue_heavy, narration_heavy]
  ```

  - Requirement is **per value of each dimension**, never per combination. A combination is required only if listed
    by name under `combinations:`.
  - Launch genres need 3 per side. The genres, length bands (characters of `source.txt`) and briefs above are
    placeholders, set from production where known (production genres and briefs in use) before the first split.
  - The matrix is versioned; a new version doesn't invalidate cases, only the gap report.

- **S3: Later chapters carry their context (Q3, 2026-12-01).** A case with `chapter > 1` has a `context/` folder:
  - `inputs.json`: the 01 request's `previous_state` and `series_canon`, read from the source run's stored request
    (Fact 4). This is the truth the case is scored against, and what the local runner of
    intent/1078-rc3-eval-runs-take-minutes-each passes in.
  - `raw/`: what the handler derives those from: the predecessor's `rc3EndState`, its approved ledger facts, and the
    series' master characters, as stored in sandbox.
  - `switches.json`: the source run's values of the switches in Fact 3.
- **S4: The runner rebuilds the context in eval-owned docs.** For a later-chapter case, the runner creates and owns:
  - a predecessor project `eval-<case_id>-prev` holding `raw/`'s end state and ledger facts;
  - a series `eval-<case_id>-series` holding `raw/`'s masters;
  - and sets the case project's `predecessorId` and `seriesId` to them.

  No real series or project is touched, and the eval project is never placed in a real series order (Fact 3).
- **S5: Context check before scoring.** Extends #1073 N7. The runner reads each run's 01 request (Fact 4) and
  compares the digest of its `previous_state` and `series_canon` with `inputs.json`. A mismatch is `input_mismatch`
  (`context`) and isn't scored. This also catches a sandbox whose switches differ from the case's `switches.json`.
- **S6: Later chapters wait for the switches question.** If production has neither canon nor carry-forward on
  (Fact 5), later-chapter cases still count for coverage, but their context is empty and S4 is skipped. Which is the
  case is checked once, against production's `/config`, before the first later-chapter case is exported.
- **S7: Two drafts, compared.** `draft_case.py` is run twice per case, with the script model and a second Gemini model
  (`--model`), into `draft-a.yaml` and `draft-b.yaml`. `compare_drafts.py` merges them into `case.yaml` (still a
  draft), and writes each item's mark (`agreed`, `only_a`, `only_b`) to a side file, `compare.json`, so the case
  format doesn't change:
  - moments agree when the refs they share are at least half of the smaller moment's refs (amended 2026-12-03:
    on the first `line`-length texts, 97–174 paragraphs, the same moment never cited exactly the same refs);
  - locked lines agree when they cite the same ref, with the same text and speaker;
  - questions agree when their refs overlap;
  - the ending agrees when `ending_ref` is the same.

  Agreement only orders the review. Agreed items are still reviewed (intent).
- **S8: The review page.** `review.py page <case_id>` writes `.rc3_eval/review/<case_id>.html`, built on #1075's
  `render.py`:
  - the source with paragraph numbers and names in place of IDs;
  - each item next to the paragraphs it cites, `only_a`/`only_b` items first;
  - per item: keep, edit (text box) or drop; for a locked line, the speaker as a choice of glossary variants;
  - the guideline's checklist beside each item type;
  - a timer (time on page) and the reviewer's label.

  "Download review" saves `review-<case_id>-<reviewer>.json`. It goes through the same Drive folder as #1075 (its
  Q7). `review.py apply <file>` writes the edits into `case.yaml`, re-validates refs with the loader, and sets
  `draft: false`, `labeled_by` and `checked_by`.
- **S9: Who reviews (Q5, 2026-12-01).** Trained internal reviewers approve cases. External contractors aren't used:
  client text stays inside the team. A PD checks 1 in 5 approved cases (drawn at random by `review.py spot`) and can
  send any back. The guideline (`eval/data/rc3/GUIDELINE.md`) is drafted by the engineer from the first approved
  cases, with worked examples; a PD lead owns it.
- **S10: Reviewer agreement (Q4, 2026-12-01).** Two reviewers review the same 6 cases independently.
  `review.py agreement` compares their decision (keep, edit, drop) per item. They must agree on at least 80% of
  items. Below that, the guideline is fixed and 6 new cases are reviewed by both.
- **S11: The split (Q7, 2026-12-01).** `eval/data/rc3/split.yaml`:

  ```yaml
  held_out_version: 1
  series:
    narin: { side: train, reason: "phase 1 (Q7)", since: 2026-12-01 }
    harbor: { side: held_out, since: 2027-02-05,
              cases: { harbor_ep03: { genre: modern-romance, position: later, length: typical, split: line, brief: trailer_60_no_vo } } }
    ...                         # held-out coverage is kept here, so R3 counts it without fetching the cases
  moves: []                     # {series, from, to, reason, date}; held_out -> train only
  ```

  - All 14 phase-1 series are train.
  - Any series with a case that holds #1072 rule items (an item starting `[R…`, Fact 7) is train, and
    `split.py check` refuses otherwise.
  - The rest are assigned by `split.py propose`: about a third held-out, balanced so each required coverage value
    meets `min_per_side`, seeded. A person reviews the proposal before it's committed.
  - A series moves only held-out → train, recorded in `moves` with a reason, and never back.
- **S12: Held-out lives in sandbox S3 (Q6, 2026-12-01).** Under
  `s3://<sandbox bucket>/rc3-eval/held-out/v<N>/<case_id>/`, same three files (plus `context/`).
  - `heldout.py put` uploads a case and deletes the local copy. Only the quality owner runs it.
  - `run.py --held-out` fetches the current version into a temporary directory, deleted when the run ends, even on
    error.
  - Weaker than a separate repo, because the optimizer runs with the same sandbox credentials. Two rules make up for
    it: only `run.py` and `heldout.py` may import the held-out loader, checked by a unit test that scans
    `scripts/`; and every fetch is recorded as a use (S13).
- **S13: The held-out budget (Q8, 2026-12-01).** 10 points per held-out version. Each use costs:
  - **1:** a set-level decision (a #1072 trial, a baseline);
  - **2:** an optimizer promotion;
  - **3:** a look at per-case results (`--show-held-out-cases`).

  `run.py --held-out --use <kind> --reason "<text>"` refuses when the points left are fewer than the cost. Uses are
  appended to `eval/data/rc3/held_out_uses.jsonl` (date, version, kind, points, reason, who). When the budget is
  spent, about a third of new held-out cases are added as version N+1, and version N's cases move to train
  (committed to the repo, S11 `moves`).
- **S14: Held-out in the report.** A held-out run's report shows overall and per-genre means only, plus the objective
  verdict (#1075) when there is one. Per-case rows, judge reasons and beat files are not written for held-out cases
  unless `--show-held-out-cases` was paid for. `results.json` for a held-out run keeps per-case scores (needed for
  noise-aware comparison) but no reasons or answers.
- **S15: Case versions (intent 6).** The baseline records each case's digest (Fact 9). The report compares a case
  only when its digest matches the baseline's; otherwise it lists the case as "changed since the baseline" and
  leaves it out of the diff and the overall comparison. `--set-baseline` sets it again.
- **S16: Review time is measured.** The review page records time on page; `review.py apply` stores it in
  `eval/data/rc3/review_log.jsonl` (case, reviewer, minutes, items kept, edited, dropped). The median is compared with
  #1073's 15–20 minutes.
- **S17: Order of work** (the timeline's weeks):
  - **Week 1:** coverage fields, matrix and gap report; case digest in the baseline and report (R1–R4, V1–V2).
  - **Week 2:** two drafts and comparison; review page, apply, spot check, agreement; review log (W1–W6).
  - **Week 9:** split, held-out store and fetch, budget, held-out reporting; later-chapter context export and
    rebuild (H1–H7, X1–X4). Later-chapter context can move earlier if those cases arrive sooner.

## 4. Requirements

### 4.1 Coverage (week 1)

- **R1.** `Case` gets optional `series`, `chapter`, `sub_genre`, `stresses`, `brief_id` (S1). The loader refuses a
  `stresses` value or `brief_id` not in `coverage.yaml`, and a `brief` that contradicts its `brief_id`'s fields.
- **R2.** `coverage.py` loads `coverage.yaml` and computes, per case: genre, position, length band, split, brief.
- **R3.** `python -m scripts.rc3_eval.coverage [--split]` prints counts per required value (per side with `--split`),
  marks values below their minimum, and lists cases missing coverage fields. Held-out cases are counted from
  `split.yaml` without fetching them (their coverage is recorded in `split.yaml` per series).
- **R4.** The 14 phase-1 cases get `series`, `chapter: 1`, `sub_genre` and `brief_id` filled in.

### 4.2 Case versions (week 1)

- **V1.** `baseline.json` records `case_digest` per case (from #1075's run records).
- **V2.** The report leaves changed cases out of the diff and lists them (S15).

### 4.3 Drafting and review (week 2)

- **W1.** `draft_case.py --out-name draft-a.yaml|draft-b.yaml` writes a draft beside the case instead of `case.yaml`.
- **W2.** `compare_drafts.py <case_id>` merges two drafts per S7 into `case.yaml` and writes `compare.json` with a
  mark per item (`agreed`, `only_a`, `only_b`). The marks are a review hint; `review.py apply` deletes
  `compare.json` and both drafts.
- **W3.** `review.py page <case_id>` per S8. No scores; no run IDs.
- **W4.** `review.py apply <file>` per S8. It refuses a file for a case whose digest changed since the page was
  made (the page embeds the digest).
- **W5.** `review.py spot` picks 1 in 5 approved cases not yet spot-checked, seeded, and records the PD's result
  (`ok` or `sent back`, with a reason) in `review_log.jsonl`. A case sent back returns to `draft: true`.
- **W6.** `review.py agreement <file-a> <file-b>…` per S10, printing per-item and per-type agreement and the 80%
  verdict.

### 4.4 Split and held-out (week 9)

- **H1.** `split.py propose --seed N` per S11, printing coverage per side. `split.py check` refuses: a series on both
  sides, a #1072 source series on held-out, a held-out → train move undone, a required value below
  `min_per_side` on either side.
- **H2.** `heldout.py put <case_dir>` uploads per S12, verifies the upload by digest, then deletes the local folder.
  `heldout.py list` lists case IDs and digests of the current version.
- **H3.** `run.py --held-out --use <kind> --reason <text>` fetches per S12, charges the budget per S13 before any
  RC3 run, and runs held-out cases only. Without `--held-out`, `run.py` never reads the held-out prefix.
- **H4.** `load_cases` gets no held-out path. Held-out cases load through `heldout.load(tmpdir)` only.
- **H5.** A unit test scans `mithril-backend/scripts/` and fails if any module other than `run.py` and `heldout.py`
  imports `heldout`.
- **H6.** Reports for held-out runs per S14.
- **H7.** `heldout.py refresh` starts version N+1: it moves version N's cases into `eval/data/rc3/` (with consent
  checked as for any case), records the moves in `split.yaml`, and resets the budget.

### 4.5 Later-chapter context (week 9, or earlier if needed)

- **X1.** `draft_case.py --from-run` on a later chapter reads the run's 01 request from S3 (Fact 4) and writes
  `context/inputs.json`, and reads the predecessor's end state, approved ledger facts and series masters into
  `context/raw/`, using the backend's own service methods (read-only). It writes `context/switches.json`.
- **X2.** The loader checks that a case with `chapter > 1` has `context/` when `switches.json` has canon or
  carry-forward on, and computes the context digest.
- **X3.** `SandboxClient` creates the eval-owned predecessor project and series per S4, writing only `raw/`'s content,
  and links the case project to them. It rewrites them only when the context digest changed.
- **X4.** Before scoring, the run's 01 request context must match `inputs.json` (S5).

## 5. Risks and proof

| Risk | Proof |
|---|---|
| Held-out leaks into a tool that proposes changes | H4: no loader path; H5: import scan test; S13: every fetch is a recorded use |
| Held-out files left on a laptop | S12: fetched into a temp dir removed at exit; `put` deletes the local copy |
| The same story on both sides | S11: split by series; H1 `check` |
| A rule graded on its own source | S11: #1072 source series forced to train; H1 refuses otherwise |
| Later-chapter cases scored without the context they need | S3–S5: snapshot, rebuild, and a digest check that refuses mismatched runs |
| The eval touches a real series | S4: eval-owned predecessor and series only; the project is never placed in a real order |
| A case edited after the baseline is compared as if unchanged | S15, V1–V2 |
| Cheaper review lowers quality | S10: 80% agreement on a shared sample; S9: PD spot checks that can send cases back |
| Agreed draft items are trusted blindly | S7: agreement only orders the review |
| The matrix explodes | S2: per value, never per combination unless named |
| Client text sent outside the team | S9: internal reviewers only; pages through the team's Drive folder |

Tests: `tests/test_rc3_eval_cases.py` covers the coverage counts and gap report, `split.py check` rules, the budget
arithmetic, draft comparison, the review-file apply (keep, edit, drop, stale digest), and the H5 import scan. Sandbox
and S3 steps are checked by a manual run.

## 6. Open questions

Settled on 2026-12-01: Q2 (S2), Q3 (S3–S6), Q4 (S10), Q5 (S9), Q6 (S12), Q7 (S11), Q8 (S13).

- **Q1:** Target size, from #1075's noise table: the held-out side's smallest detectable change on the objective.
- **Q9:** Production's values for `rc3_series_canon_enabled` and `rc3_carry_forward_enabled` (S6), and its genres
  and briefs in use (S2). Needs someone with production access.
- **Q10:** Where later-chapter text comes from. The labeled series files cover chapters 1–10 but hold no text
  (#1073 S9), so the text has to be supplied, as for chapter 1.
