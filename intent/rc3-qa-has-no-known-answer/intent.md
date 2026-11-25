# Intent: RC3 QA has no known answer to compare with

- **Author:** mizan
- **Issue:** none yet. This is step Q0 of the master QA plan (`docs/audit/MITHRIL_MASTER_QA_PLAN.md` §7, §8.3 and §10.1, local), which the user approved on 2026-11-14 ("Yes, start Q0").
- **Type:** test infrastructure (no product behaviour changes)
- **Status:** draft
- **Date:** 2026-11-14

## Problem

The paid QA must say whether an episode is faithful to its story and whether the episode is continuous. Today nothing can produce that answer.

- **No known answer.** RC3 has no fixture whose characters, speakers, events and states are known in advance. The `eval/` gold sets are Pipeline A's, and they have no source text. Without an oracle, story fidelity (omitted, invented or reordered events, wrong speakers) cannot be measured at all. The product does not check it either.
- **The exported file is never looked at.** Nothing runs ffprobe, a full decode, or black, freeze or silence detection on the final cut. Its length is computed, not measured.
- **Judgements by people have no form.** About 66 of the catalog's tests are judged by the PD (identity, emotion, voice, timing), but there is no fixed question set and no place to record the answers.
- **Run results are read by hand.** Each paid step leaves its documents in Firestore and S3. Comparing them with an expectation, and recording the spend per step, is manual.

## Proposed outcome

1. **QA-S1** (`mithril-backend/tests/fixtures/qa_s1/`). A synthetic two-episode Korean mini-series written for QA, with no client material.
   - **Oracle:** generated from the annotated text, so it cannot drift. It holds characters with aliases and variants, relationships, abilities, identity states, scenes with timelines and anchors, dialogue lines with speaker, kind and language, events with their expected facts, snapshots, and five mutations.
   - **Free tests:**
     - the files are current;
     - both paragraph rules number them as the oracle does;
     - each mutation raises its code at the graph level;
     - the resolver gives the oracle's snapshots when its facts are approved.
2. **A media and export validator.** It is pure parsing plus ffmpeg arguments, with a CLI. It checks:
   - streams and spec against the requested canvas;
   - a full decode;
   - black, freeze and silence spans outside planned dips and pauses;
   - loudness and true peak;
   - audio and video length;
   - faststart;
   - the measured duration against the target.

   It is tested on synthetic media made with ffmpeg (F-AV), and on a real local cut render of synthetic clips.
3. **PD forms.** A generator for a self-contained HTML form. It supports per-item questions, blind identification, ABX, ordering, rating and timing marks, and the answers are saved as JSON. A scorer compares the answers with a separate answer key.
4. **A QA runner.** It reads a run's stored documents and compares them with the QA-S1 oracle for the Q1 tests: characters, speakers, lines, scenes, order, citations, flashbacks, facts, check codes. It fills each test's `actual`, and records the gates, models and spend of the step.

## Out of scope

- **Product changes.** These are separate intents: the evidence and budget fixes are in `rc3-qa-evidence-can-mislead`, and the story-fidelity checks (G-SCR, G-DLG) are decided after Q1.
- **Paid calls.** Nothing here calls a provider.
- **The CI job for the backend suite (INF-0).** It cannot be verified without a push.
