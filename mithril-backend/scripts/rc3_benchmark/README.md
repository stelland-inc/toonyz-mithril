# Same-script benchmark harness (D-02, contract K-8): offline

Scores a **recorded pass** of the D11 QA-S1 slice and writes a scoring sheet. It reads files only and never makes a
provider call: it imports only the standard library and has no paid mode. A paid pass is produced elsewhere, on its
own D2 run card, which the owner approves card by card (`RUN_CARD_TEMPLATE.md`; `run-card` writes a copy).

| | |
|---|---|
| Slice (D11 c.1) | QA-S1 E1 S01 (kitchen, morning), E1 S05 (kitchen, night), E1 S04 (silver forest, sunset to night, with the scarred Taeo); about 12 shots (`slice.py`, read from `tests/fixtures/qa_s1/oracle.json`) |
| Measures (D11 c.2) | `measures.py`: `auto` (computed from the documents), `owner` (the owner scores the picture; an uncalibrated model answer is shown beside it), `blocked` (needs an owner input), `gap` (not measurable on QA-S1; listed, never scored) |
| Must-stay list (D11 c.3) | `inputs/kitchen_must_stay.draft.json`: **draft, not approved, not an oracle.** While it is not approved (status, approver and date), B-MUST-STAY is reported as blocked. An approved list only adds owner rows, never automatic scores |
| Material | A pass whose manifest does not name QA-S1 and the D11 slice is refused (exit 2), and nothing is written |

## Commands (from `mithril-backend`)

```bash
python -m scripts.rc3_benchmark slice
python -m scripts.rc3_benchmark dry-run --pass <recorded pass folder> --out <output folder>
python -m scripts.rc3_benchmark compare <a/summary.json> <b/summary.json>
python -m scripts.rc3_benchmark run-card --pass-id <ID> --out <card.md>
```

`dry-run` writes `scoring_sheet.csv` (one row per measure, shot and subject; `ownerScore` always empty), `summary.json`
(the input digests, the slice with the fixture digests, the must-stay status, counts per measure) and `REPORT.md`. The
same inputs give byte-identical outputs.

## A recorded pass

A folder with `manifest.json` (`schema` `mithril-benchmark-pass/v1`, `pass`, `material` `QA-S1`, `sourceDigest` (the SHA-256 of the run's source text, which must be QA-S1's `e1.txt`), `slice`
`D11-QA-S1-v1`, `synthetic`, `sceneMap` from the run's scene IDs to the slice keys, `cast` from the run's entity IDs to
the QA-S1 names), `frames.json` and `clips.json` (the stored frame and clip documents). Exporting a real pass from a
benchmark project needs that project and its opt-in first (D11 c.4), each separately authorized.

An offline pass (real handlers, faked providers, placeholder pictures, `synthetic: true`):

```bash
python -m tests.contracts.switch_matrix.offline_pass --out <folder>
```
