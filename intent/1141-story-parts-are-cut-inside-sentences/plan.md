# Plan: A story part ends after a whole sentence

Source: intent/1141-story-parts-are-cut-inside-sentences/intent.md, spec.md
Issue: #1141
Status: draft
Date: 2026-12-16

## Context

The splitter cuts after a cliffhanger sentence it finds in the source. Line breaks inside words push it to an approximate
match that ends early, so parts lose a final `.` or `”` to the next part. The spec adds a whitespace-free match (D1),
includes the closing punctuation (D2), and settles fuzzy ends on a sentence end (D3).

## Files that change

All in `mithril-backend/`.

| File | Change | Req |
|---|---|---|
| `app/core/episode_slicing.py` | New pure helpers: `extend_over_closers` (D2), `is_whole_cut` (D4), `nearest_sentence_end` (D3) | R4, R7, R10 |
| `app/workers/handlers/story_splitter_generation.py` | Whitespace-free step in `find_split_point` (D1); the helpers applied to its results; the WARNING where parts are cut (D5) | R1–R11 |
| `tests/test_story_splitter_cut_points.py` (new) | R1–R11 | R1–R11 |
| `scripts/audit_split_cut_points.py` (new) | Read-only count for spec §6.1 and §6.2 | — |

`core/episode_splitting.py`, `core/story_splitter.py`, the prompts and the frontend do not change.

## Order of work

Each step leaves the tests green. One commit per step. Run with `.venv/bin/python -m pytest`.

1. **Baseline script.** `audit_split_cut_points.py`, with the sandbox guard (`scripts/_sandbox.py`). For each stored split it
   reads the source and the cliffhanger sentences, and counts ends that are whole, not whole and not found. It prints
   counts, project IDs and offsets, never story text. Keep the "before" output.
   Done when: it gives 16 wrong of 27 for the two projects in the spec.
2. **Failing tests.** R1–R11, with short made-up Korean text in the same shapes, not the client's story. R1–R4 fail today;
   R5, R6, R8 and R12 pass today and guard against regressions.
   Done when: the failures are the expected ones.
3. **Helpers** in `episode_slicing.py`, with their own cases. `ends_at_sentence_boundary` is not touched.
4. **The fix** in `find_split_point`:
   1. exact, then normalized, as today;
   2. whitespace-free: drop the spaces from the normalized text and its index map, search, map the end back;
   3. fuzzy, then `nearest_sentence_end`;
   4. `extend_over_closers` on every result except -1.
   Done when: R1–R9 pass.
5. **The warning** in `_split_story_with_gemini`, at each chosen boundary.
   Done when: R10 and R11 pass.
6. **Regression run:** the four existing splitter and episode test files (59 tests pass today), then the full backend suite.
   Lint the changed files only.
7. **After numbers:** rerun the script and compare with step 1. Check by hand every offset that changed on a source without
   breaks inside words.
8. **Sandbox check** after deploy: re-split `Ti6STiVFalJJxwo7mErx` (spec §6.3). Ask its owner first, because it replaces the
   current split.

## Risks

| Risk | Handling |
|---|---|
| The whitespace-free match finds an earlier, wrong place | Needs an identical run of at least 6 characters; search only moves forward; step 7 checks changed offsets |
| Slow on long novels in episode mode | The normalized text is already built for each sentence today; this adds one pass over it. Time it on the longest stored source in step 7 |
| Cuts differ from before on a re-split | Expected (spec §4); say so in the pull request |

## Needs a decision before step 2

- **D8, no switch.** Confirm, or ask for a gate.

## Afterwards

Freeze the new split of `Ti6STiVFalJJxwo7mErx` as the test input for `1143-rc3-parts-forget-the-part-before`.
