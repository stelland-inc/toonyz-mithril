# The three arms (task P0-2)

Status: **approved 2026-12-23.**

The PoC asks one thing: does reading the whole novel before writing a script help, and is RLM worth more than plain RAG?

| Arm | `source_analyzer` | What it is |
|---|---|---|
| C0 | `none` | The PoC baseline: the script pipeline with the settings below, reading one episode at a time |
| C | `rag` | C0 + the RAG analyzer: the 8 best-matching passages of the episodes so far, one model call |
| D | `rlm` | C0 + the RLM analyzer: the model reads the episodes so far with code and sub-calls |

`source_analyzer` is the only setting that differs. In the smoke test (`p2-11/summary.json`) the recorded settings of
the three arms are equal except for it.

**C0 is not production** (decision 2026-12-23, replacing "C0 = production as it is" of 2026-12-22). Production may have
layers on that C0 has off. D vs C is unaffected. C vs C0 shows a gain over this baseline only, so production's values
must be checked before the CEO decides (P5-3).

## The same in every arm

- **Settings:** `rc3_quality_profile` = `legacy`; the 7 RC3/RC4 flags off; `rc3_continuity_fixes_enabled` and
  `rc3_line_paragraphs_enabled` on; everything else at its code default. Full list: `c0-flags.md`.
- **Starting data:** the same reset before each run (`scripts/rlm_poc_reset.py`), checked by its digest.
- **Script:** `gemini-3.8-flash`, prompts 01 `v10` and 02 `v11`, 60 s, 9:16. With facts, C and D add the same rule block
  (`v10.facts-v1`, `v11.facts-v1`).

## The same in C and D

- **Input:** all episodes up to the one being written, never a later one.
- **Question:** the one fixed question in `source_analyzer.SCRIPT_QUESTION` for scripts; the T01–T07 questions for analysis.
- **Model and prompt:** `gemini-3.8-flash`, `rlm-analyzer.v0-draft` (to be frozen in P0-3), the same output schema.
- **Caps per episode:** $2, 600 s, 80 model calls. Any cap hit gives STOPPED and no facts.
- **What reaches the script:** facts whose quote code found in the text, without owner approval. Facts that conflict
  under one subject and field are all held back.
- **Invalid runs:** a run with a fallback is re-run, not scored (P4-5).

RAG only: chunks of up to 800 characters, `gemini-embedding-2`, top 8, not tuned. RLM only: `max_depth` = 1.

## The runs (decided 2026-12-23)

- **Title:** 전생의 프로 for everything, scripts included. 사방신의 수호자 is out of the test.
- **T01–T07 (P4-1):** C and D only, 3 runs each. C0 has no analyzer, so nothing in it answers a question.
- **Scripts (P4-3):** all three arms, 3 runs each, for EP1 and one later episode the PD picks: 18 scripts. The two are
  scored as independent scripts: in these settings nothing of one episode's script reaches another in any arm. The later
  episode is the real test, since EP1 has no earlier story to read.
- So C vs C0 is read from the scripts only, and D vs C from T01–T07 first, then the scripts.

Still to do before the runs: freeze the analyzer prompt version and record the `prompts.lock.json` hash (P0-3).

Approved by: the dev lead, 2026-12-23
