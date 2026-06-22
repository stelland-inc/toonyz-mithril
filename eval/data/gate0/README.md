# Gate 0 — Human deliverables

These files are filled in **by hand** (no coding needed). Each one is the human
half of a Gate 0 task. An engineer later adds a small script that reads them.

| File | Task | What you do |
|---|---|---|
| `rubric.md` | #312 | Read/agree the scoring guide. Don't change the 1/3/5 anchors lightly — they exist so different reviewers score the same way. |
| `rubric_scores.csv` | #312 | 3 reviewers each score the same 30–50 items, one row per (item, reviewer). |
| `diversity_audit.csv` + findings | #313 | Tag each episode's genre/tone/structure, then write 2–3 sentences on whether the set is too one-sided. |
| `heldout_split.json` | #314 | Decide which episodes are "exam-only" and list them. Balance across genres. |

Analogy for #314: held-out episodes are the **exam**. Mithril is never allowed
to "study" them (they don't go into its examples or templates). We test Mithril
only on these. If it studied the exam first, a good score means nothing.

> Tip: the `rubric_scores.csv` you fill for #312 doubles as the "gold set" used
> later to calibrate the Gate 1 LLM judge — so finishing #312 well unlocks Gate 1.
