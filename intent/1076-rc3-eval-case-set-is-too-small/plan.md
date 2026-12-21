# Plan: RC3 eval case set is too small

Source: intent/1076-rc3-eval-case-set-is-too-small/intent.md, spec.md
Issue: #1076
Status: draft
Date: 2026-12-01

## Context

The #1073 eval has 14 hand-picked chapter-1 cases and no held-out set. This plan adds, in
`mithril-backend/scripts/rc3_eval/`:

1. Coverage fields per case, a committed coverage matrix and a gap report (spec S1, S2).
2. A cheaper review: two drafts compared, a review page with names and each item beside its paragraph, internal
   reviewers, PD spot checks, and a reviewer agreement check (S7–S10, S16).
3. A train/held-out split by series, held-out cases in a sandbox S3 prefix, a points budget for every held-out use,
   and totals-only reporting (S11–S14).
4. Case digests in the baseline, so a changed case is flagged, not compared (S15).
5. Context snapshots for later chapters, rebuilt in eval-owned sandbox docs and checked per run (S3–S6).

No production code changes. Coding is about 5–8 days, in weeks 1, 2 and 9 of the timeline. The case intake (30–45
new cases, sourcing, studio setup, review) runs the whole time and sets the end date.

Depends on #1075's plan step 2 (`case.case_digest`, week 1). Step 4 here creates `render.py`, which #1075 step 10
extends.

## Files that change

| File | Change | Req |
|------|--------|-----|
| `mithril-backend/scripts/rc3_eval/case.py` | Optional `series`, `chapter`, `sub_genre`, `stresses`, `brief_id`; checks against the matrix; context folder check and digest | R1, X2 |
| `mithril-backend/scripts/rc3_eval/coverage.py` (new) | Matrix model, per-case values, gap report | R2, R3 |
| `mithril-backend/scripts/rc3_eval/report.py` | Baseline records case digests; changed cases left out of the diff; held-out reports totals only | V1, V2, H6 |
| `mithril-backend/scripts/rc3_eval/render.py` (new) | `source_html(case)`: paragraphs with numbers and names; shared with #1075 | W3 |
| `mithril-backend/scripts/rc3_eval/draft_case.py` | `--out-name`; later-chapter context export | W1, X1 |
| `mithril-backend/scripts/rc3_eval/compare_drafts.py` (new) | Merge two drafts; `compare.json` marks | W2, S7 |
| `mithril-backend/scripts/rc3_eval/review.py` (new) | `page`, `apply`, `spot`, `agreement`; review log | W3–W6, S16 |
| `mithril-backend/scripts/rc3_eval/split.py` (new) | `split.yaml` model, `propose`, `check` | H1, S11 |
| `mithril-backend/scripts/rc3_eval/heldout.py` (new) | `put`, `list`, `load`, `refresh`; budget and uses log | H2, H4, H7, S12, S13 |
| `mithril-backend/scripts/rc3_eval/run.py` | `--held-out --use --reason`, `--show-held-out-cases`; context check | H3, H6, X4 |
| `mithril-backend/scripts/rc3_eval/sandbox_client.py` | Eval-owned predecessor project and series for later chapters; context mismatch | X3, X4 |
| `mithril-backend/tests/test_rc3_eval_cases.py` (new) | Coverage, split rules, budget, draft compare, review apply, import scan | — |
| `eval/data/rc3/coverage.yaml` (new) | Matrix v1, placeholders until Q9 | S2 |
| `eval/data/rc3/GUIDELINE.md` (new) | Review guideline with worked examples | S9 |
| `eval/data/rc3/split.yaml`, `held_out_uses.jsonl`, `review_log.jsonl` (new) | Split, held-out uses, review times and spot checks | S11, S13, S16 |
| `eval/data/rc3/<case_id>/case.yaml` (14 phase-1 cases) | Coverage fields | R4 |
| `eval/README.md` | Review, coverage and held-out sections | — |

`.rc3_eval/` (git-ignored) holds review pages and the temporary held-out folder. Nothing new needs ignoring.

## Order of work

Each step leaves the tree green. After every step, run `.venv/bin/ruff check app scripts tests` and
`.venv/bin/python -m pytest tests/test_rc3_eval_cases.py -q`. Pure logic gets unit tests (spec §5); sandbox and S3
steps are checked by a manual run.

### Week 1 (Dec 7–11): coverage and case versions

1. **Coverage fields** (R1, S1). In `case.py`, `Case` gets `series: str | None`, `chapter: int | None`,
   `sub_genre: str | None`, `stresses: list[str]`, `brief_id: str | None`, all defaulted. `load_case` checks
   `stresses` and `brief_id` against `coverage.yaml` when the file exists, and that `brief` doesn't contradict the
   named brief's fields.

   Done when: `narin_ep01` loads unchanged; with `stresses: [nonsense]` it's refused, naming the value.

2. **Matrix and gap report** (R2, R3, S2). `coverage.yaml` v1 with the placeholder genres, length bands and briefs.
   `coverage.py`:
   - `values(case)`: genre, position (`first` if `chapter == 1`), length band from `len(source_text)`, split, brief.
   - `report(cases, split=None)`: counts per required value, per side with a split, below-minimum values marked,
     and cases missing coverage fields.
   - CLI `python -m scripts.rc3_eval.coverage [--split] [--include-drafts]`.

   Done when: tests cover a value below its minimum, a named combination, and per-side counts; the CLI prints a table
   for the current cases.

3. **Case digest in the baseline** (V1, V2, S15). After #1075 step 2. `report.baseline_content` adds each case's
   `case_digest` (from its run records; all repeats must agree). `diff_rows` leaves out a case whose digest differs
   from the baseline's, and the report lists it as "changed since the baseline".

   Done when: tests show a changed case left out of the diff and overall comparison and listed; an old baseline
   without digests still compares, with one line saying digests aren't recorded.

**Data, week 1:** fill `series`, `chapter: 1`, `sub_genre` and `brief_id` in each phase-1 case as it's approved
(R4). Send the text and consent request for the new series, asking for later chapters too (Q10). Ask someone with
production access for production's `/config` values of `rc3_series_canon_enabled` and `rc3_carry_forward_enabled`,
and the genres and briefs in use (Q9).

### Week 2 (Dec 14–18): drafts and review

4. **Source rendering** (W3). `render.py`:
   - `source_html(case)`: one block per paragraph with its `P` number; entity IDs replaced by names from
     `glossary_entries` (the variant's name, plus the start of its description when two variants share a name, as
     #1073 C5 does).
   - `paragraph_anchor(ref)` so items can link to their paragraphs. Everything HTML-escaped.

   Done when: the narin source renders with no entity IDs left in text, and two variants with the same name are told
   apart.

5. **Two drafts and comparison** (W1, W2, S7).
   - `draft_case.py --out-name draft-a.yaml` writes beside the case, and doesn't need `--force` for that name.
   - `compare_drafts.py <case_id>`: loads both drafts, matches items per S7 (moments by mostly shared refs, lines by ref,
     normalised text and `speaker_id`; questions by overlapping refs; ending by `ending_ref`), writes `case.yaml`
     (union of items, A's wording where matched, `draft: true`) and `compare.json` (`{item key: agreed | only_a |
     only_b}`).

   Done when: tests on two small drafts give the expected marks, including a question in both with different wording
   (agreed) and a locked line with a different speaker (not agreed); the merged case loads.

6. **Review page** (W3, S8). `review.py page <case_id>` writes `.rc3_eval/review/<case_id>.html`, self-contained:
   - Source (step 4) on one side; items on the other, `only_a`/`only_b` first, each linking to its paragraphs and
     showing its mark.
   - Per item: keep, edit (text box prefilled), drop; locked-line speaker as a select of glossary variants; the
     guideline's checklist for that item type (from `GUIDELINE.md` headings, once it exists).
   - Reviewer label, time on page (counting only while the tab is visible), the case digest embedded.
   - Choices kept in `localStorage`; "Download review" saves `review-<case_id>-<reviewer>.json`.

   Done when: opened in a browser, choices survive a reload and download; the page has no run IDs or scores.

7. **Apply a review** (W4, S16). `review.py apply <file>`:
   - Refuses when the embedded digest differs from the case's current digest.
   - Applies keep, edit and drop; re-runs `load_case` on the result before writing, so a bad ref stops it.
   - Sets `draft: false`, `labeled_by`, `checked_by`; deletes `compare.json` and the two drafts.
   - Appends to `review_log.jsonl`: case, reviewer, minutes, counts kept, edited, dropped, date.

   Done when: tests cover keep, edit, drop, a stale digest and an edit that breaks a ref (refused, nothing written).

8. **Spot checks and agreement** (W5, W6, S9, S10).
   - `review.py spot [--seed N]`: picks 1 in 5 approved, not yet spot-checked cases; `review.py spot-result <case>
     ok|sent-back --reason …` records it; `sent-back` sets `draft: true`.
   - `review.py agreement <file>…`: for the same case reviewed by two reviewers, the share of items with the same
     decision, per item type and overall, across the shared sample; prints pass or fail at 80%.

   Done when: tests give the expected rate for two hand-made review files, and a sent-back case is a draft again.

**Data, week 2 onward:**
- Train the reviewers on the page with the first cases.
- Draft `GUIDELINE.md` after about 3 approved cases, with worked examples from them; a PD lead reviews and owns it.
- Shared sample: two reviewers review the same 6 cases independently; run `review.py agreement`. Below 80%, fix the
  guideline and review 6 new cases by both.
- From then on, one reviewer per case; `review.py spot` after every 5 approvals.

### Week 9 (Feb 1–5): split and held-out

Starts when about 40 cases are approved.

9. **Split** (H1, S11). `split.py`:
   - `Split` model for `split.yaml` (spec S11), including per-case coverage for held-out series.
   - `propose --seed N`: phase-1 series and series with `[R…` items to train; the rest assigned to reach about a
     third held-out with every required value at `min_per_side` on both sides, seeded; prints coverage per side.
     Writes a proposal file; a person reviews it before it becomes `split.yaml`.
   - `check`: the H1 rules.

   Done when: tests cover each `check` refusal and a seeded proposal that meets the minimums on a fake set.

10. **Held-out store** (H2, H4, H5, S12). `heldout.py`:
    - `put <case_dir>`: uploads the case's files under `rc3-eval/held-out/v<N>/<case_id>/` with the sandbox S3
      helpers, downloads them back and compares the case digest, then deletes the local folder. Refuses a case whose
      series isn't held-out in `split.yaml`.
    - `list`: case IDs and digests of the current version.
    - `load(tmpdir)`: downloads the current version into `tmpdir` and loads the cases with `load_case`.
    - Unit test: scans `scripts/**/*.py` for imports of `heldout` and fails outside `run.py` and `heldout.py`.

    Done when: one test case is put, listed and loaded back from sandbox S3 with the same digest, and the local copy
    is gone.

11. **Held-out runs and budget** (H3, S13). `run.py --held-out --use decision|promotion|per_case --reason "…"`:
    - Computes points left for the current version from `held_out_uses.jsonl`; refuses when the cost is more.
    - Appends the use before any RC3 run (a failed run still used the set).
    - Loads cases with `heldout.load` into a `tempfile.TemporaryDirectory`, so they're removed on exit and on error.
    - `--show-held-out-cases` requires `--use per_case`.

    Done when: tests cover the points arithmetic and a refusal at the limit; a manual run leaves no case files behind
    after a forced error.

12. **Held-out report** (H6, S14). For a held-out run, `report.render` writes overall and per-genre means (and the
    objective's verdict when #1075's is in place), and no per-case rows, details or beat files unless
    `--show-held-out-cases`. `results.json` keeps per-case scores only.

    Done when: a held-out report has no case IDs in it; with `--show-held-out-cases` it reads like a train report.

13. **Refresh** (H7). `heldout.py refresh`: copies version N's cases into `eval/data/rc3/` (after checking consent
    as for any case), records each series' move in `split.yaml`, and starts version N+1 with a full budget. New
    held-out cases are then `put` into N+1.

    Done when: a dry run on a fake version lists the moves and the new version without changing anything.

**Data, week 9:** run `split.py propose`, review the proposal with the quality owner, commit `split.yaml`, then
`heldout.py put` each held-out case. Run the first full baseline on train, then one held-out run
(`--use decision --reason "first held-out baseline"`), reported separately (intent Measurement).

### Later-chapter context (week 9, or earlier when needed)

Gated on Q9. If production has neither switch on, skip steps 15–17: later-chapter cases count for coverage and run
without context (S6).

14. **Read production's switches** (Q9, S6). Record the answer in the spec. Decide whether steps 15–17 run.

15. **Context export** (X1, X2). In `draft_case.py --from-run`, for `chapter > 1`:
    - Read the run's 01 call (`calls[]` with stage `rc3_story_understanding`), download its request from `s3Key`,
      and write `context/inputs.json` with `user.previous_state` and `user.series_canon`.
    - Read, through the backend's run service (read-only), the predecessor's `rc3EndState` and the ledger facts
      `_previous_state` uses, and the series masters `_series_canon` uses, into `context/raw/`. Read
      `firestore.py` and `character_canon._load_masters` first for the exact collections and fields.
    - Write `context/switches.json` from the run's config snapshot.
    - The loader checks `context/` per X2 and includes it in the case digest.

    Done when: exported from a sandbox later-chapter run with the switches on, `inputs.json` matches what the run's
    01 request held, and the case loads.

16. **Eval-owned context** (X3, S4). `SandboxClient.ensure_context(case)`:
    - Creates `eval-<case_id>-prev` (a project owned by the eval admin) with `rc3EndState` and the ledger facts, and
      `eval-<case_id>-series` with the masters, from `raw/`.
    - Sets the case project's `predecessorId` and `seriesId` to them; never writes an episode order.
    - Records the context digest in the case project's `rc3Eval` map (`rc3Eval.context_digest`, by field path, like
      the priming state since #1086 S4; `projects.json` is retired); rewrites only when it changes.

    Done when: a later-chapter case runs on sandbox with the switches on, and its 01 request's context equals
    `inputs.json`.

17. **Context check** (X4, S5). In `sandbox_client.input_mismatch`, for cases with `context/`: download the run's
    01 request and compare the digest of `previous_state` and `series_canon` with `inputs.json`; a difference is
    `context`.

    Done when: changing one ledger fact in the eval-owned predecessor makes the next run `input_mismatch (context)`.

## Risks

- **Case intake is slow.** Sourcing text and consent, studio setup and ID conversion are manual per case. The split
  (week 9) waits for about 40 approved cases; if they're late, it moves with them. Weeks 1–2 don't depend on it.
- **Placeholder matrix.** Until Q9 is answered, the gap report may chase the wrong genres or briefs. Revise
  `coverage.yaml` as soon as production's genres and briefs are known; cases aren't invalidated by a new version.
- **Two drafts cost twice.** About double the drafting calls per case. Small next to review time; drop to one draft
  for a case type if disagreements turn out rare.
- **Reviewers don't reach 80%.** Fix the guideline, review 6 new cases by both, and keep PDs reviewing until they do.
- **Held-out is only as separate as the sandbox credentials.** Accepted (Q6.D). The import scan and the uses log are
  the guard; a leak shows up as a held-out read without a log entry.
- **The context rebuild doesn't reproduce the original.** The handler derives context with switches and identity
  annotations. Step 17 refuses any run whose context differs, so a bad rebuild shows as `input_mismatch`, not as a
  wrong score.
- **Held-out results land on laptops.** `results.json` of a held-out run is written to the local run folder. #1086
  stores run results in sandbox S3, held-out under the held-out prefix; land it before or with step 10.
- **Later-chapter text isn't supplied** (Q10). Later chapters stay a coverage gap; the report shows it.

## Rejected alternatives

- **Marks inside `case.yaml`.** The case model forbids extra keys, and marks are temporary. A side file
  (`compare.json`) keeps the format unchanged.
- **Running earlier chapters first to build context** (Q3.C). Slow, and each case would depend on others' noise.
- **Copying context into a real series.** Would put eval projects in a series PDs see. Eval-owned copies only.
- **Held-out in a separate repo** (Q6.C). Stronger separation, but Q6 chose the sandbox S3 prefix.
- **Splitting by episode.** Characters and style would cross sides (intent).
