# Plan: Q0, a known answer and the tools to compare against it

Source: intent/rc3-qa-has-no-known-answer/intent.md
Master QA plan: docs/audit/MITHRIL_MASTER_QA_PLAN.md §7, §8.3, §10.1 (local)
Issue: none yet
Status: draft (implemented on `feat/rc3-batch3`; needs the PD's review of QA-S1)
Date: 2026-11-14

There are no settings: this is test infrastructure and a CLI. Nothing calls a provider.

## QA-S1 (FX-1..3), `mithril-backend/tests/fixtures/qa_s1/`

**`build.py`** holds the story as annotated paragraphs `(label, scene, kind, speaker, language, text)`, plus:
- the cast (aliases, variants);
- places and items;
- relationships, abilities and identity states;
- scenes with timelines and anchors;
- 19 events with their expected facts;
- `LEDGER_MATCH`: who adds each fact, and the words its value may use;
- snapshots and five mutations.

It writes these files:
- `e1.txt` and `e2.txt`. Paragraphs are separated by blank lines, so RC3's `blank` and `line` rules number them the same.
- `e2.mut1.txt` and `e2.mut3.txt` (the text-level mutations).
- `oracle.json`.

**`tests/test_qa_s1_fixture.py`** checks:
- the files are current;
- both paragraph rules match the oracle;
- the oracle is consistent: speakers, actors and places known, scenes contiguous, at least 12 critical events;
- each mutated text differs in one paragraph only;
- each mutation's code at the graph level: MUT-1 `WRONG_ADDRESS` (and no flag on "엄마가 다 해줄게"), MUT-2 `SCRIPT_SEES_WHILE_BLIND`, MUT-3 `ABILITY_UNAVAILABLE` (and none for a failed attempt), MUT-4 `LEDGER_POSSESSION`, MUT-5 `ITEM_DESTROYED`;
- the oracle's snapshots, through `story_state.resolve` and `resolve_as_of`, when its facts are approved.

**Learned while writing these tests:**
- **A lasting condition reaches a character only through their sheet in the shot (W4).** A blind character with no sheet asset is not checked.
- **`resolve` trusts its caller to pass earlier episodes only.** The handlers do.

## Media and export validator (INF-2, INF-6)

**`app/core/media_validator.py`** is pure. It holds:
- **arguments:** probe, decode, one analysis pass (blackdetect, freezedetect, silencedetect, ebur128), contact sheet, chained-join SSIM, 8×8 thumbnails;
- **parsers:** spans with an open end, loudness summary, top-level atoms (faststart);
- **duplicate detection:** an average hash per segment;
- **`evaluate`.** Its codes are `EXPORT_UNREADABLE`, `EXPORT_NO_VIDEO`, `EXPORT_NO_AUDIO`, `EXPORT_SPEC_MISMATCH`, `EXPORT_AV_LENGTH`, `EXPORT_DURATION`, `EXPORT_DECODE_ERRORS`, `EXPORT_BLACK`, `EXPORT_FREEZE`, `EXPORT_SILENCE`, `EXPORT_LOUDNESS`, `EXPORT_TRUE_PEAK` and `EXPORT_NOT_FASTSTART`. Planned dips, pauses and freezes are not findings. It reuses `video_technical_qc` parsers.

**`scripts/qa_validate_media.py`** runs ffprobe and ffmpeg and writes the JSON report. `--segments` adds `EXPORT_DUPLICATE_SEGMENT`, and `--chain A B` gives the SSIM of a chained join.

**`tests/test_media_validator.py`** covers:
- the parsers;
- each defect planted in ffmpeg-made media (black, freeze, clipping, no audio, late moov, wrong fps, a silent gap, truncation, a duplicate segment);
- **a real local cut:** 25 flash-and-beep clips through `video_cut.build_cut_render` (two graphs joined), validated clean, with every flash and its beep within 50 ms after the join.

## PD forms (INF-4)

**`app/core/qa_forms.py`:**
- **`split(spec)`** gives a form with no answers (items and options shuffled, seeded) and a separate key.
- **`render(form)`** gives a self-contained HTML page. Its item types are yes/no, choice, ABX, order, rating, timing mark and note. It refuses the spec itself, escapes all text, keeps a draft in local storage when allowed, and downloads the answers as JSON.
- **`score(key, answers)`** scores per item and per catalog test: accuracy, mean and minimum rating, share of yes, notes.

**`scripts/qa_forms.py`** provides `make` and `score`.

**Checked:** in the browser it renders and collects answers, with no console errors.

## QA runner (INF-1, INF-3)

**`app/core/qa_oracle.py`** indexes a run (glossary IDs to Korean names, the paragraphs each beat cites) and checks:
- **story and cast:** SCR-003, 004, 005, 006, 007, 008, 009, 010, 011;
- **dialogue:** DLG-001 and 002, SCR-012 and 013;
- **timelines and the carried state:** SCR-014 and 015, CHR-009, TML-002;
- **lasting facts:** TML-003 and 010, REL-013;
- **direction:** DIR-001, ABL-002, REL-003 and 004, ABL-006, TML-006.

Missing data is `not_run`, never a pass. `spend()` sums a step's credit rows by provider, with the estimated share and the rows at the $0.01 fallback.

**`scripts/qa_run.py`:**
- **Reads:** the run, the direction and the ledger through `Rc3RunService`; the glossary from Firestore; `previous_state` from the 01 request in S3; credit rows per project.
- **Records:** the RC3 gates and the model names in force, never secrets or URLs.
- **Writes:** `<step>-e<n>[-MUT].json` and `.md`.

**`tests/test_qa_oracle.py`:**
- **A run built from the oracle** passes every check in both episodes. The only `not_run` checks are the episode-specific ones.
- **Planted mistakes:** each one fails its own check (a wrong speaker, narration spoken, a thought spoken, a dropped critical event, two places in one scene, an alias or a phantom character, a missing or misscoped fact, an emotion proposed as a fact, a flashback on the main timeline, the adult variant in the childhood flashback, a missing time skip, an empty `previous_state`, the mutation codes).
- **The report:** the CLI's report keeps secrets out.

## Verification

- **Backend:** 4,179 passed (37 new across this plan and the evidence intent). The 8 known environment failures were skipped as before.
- **ruff:** no new errors.
- **Prompt lock:** unchanged at 77.
- **Not done:**
  - the PD's review of the QA-S1 story;
  - running the runner on a real sandbox run (Q1, paid);
  - INF-0 (CI) and INF-5 (shared fakes).
