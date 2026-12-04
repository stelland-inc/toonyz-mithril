# Stream D (quality checks and measurement): switch and activation register

Stream D's own register (master plan §3: each stream keeps its own register file; the integrator links it from
`activation-register.md`). Contract K-9: every switch here is new, off by default, and in no quality profile. The
statuses are the ones defined in `activation-register.md`, kept apart. A status is never inferred from a passing test.

Stream D wave 0 (D-01 switch matrix, D-02 benchmark harness, D-03 calibration stamp; merged `d0c199fb7`) added no switch:
D-03 stamps the calibration record with the model and prompt version it measured, and `rc3_qa_calibration_enabled`
(existing) is what reads it.

## Switches

| Switch | Item | Default | What it turns on | Read by | Status |
|---|---|---|---|---|---|
| `rc4_record_check_questions_enabled` | D-04 (S3-316, M10; coordinator decision CD-72: build checkpoint for S3-316 only) | off | With `rc3_visual_qa_enabled`, `rc3_scene_graph_enabled` and `rc3_sheet_look_enabled` on: the keyframe and clip checks also ask, per shot, about each character in the frame whose script ID has a usable approved Step 3 look in the shot's scene (C-06's `look_of`, read with C-06's reader through C-07's gated package reader: the Step 3 records switch with the foundation switch, the opt-in list, never the frozen evidence project): the approved hair (colour, then style), the approved outfit where LOOK prints the costume, the approved marks (never for a hidden face), and, for a face the record hides, that it is hidden; a face the record hides gets no face or expression question. English only (Question B, proposed). New kinds `record_hair`, `record_outfit`, `record_marks`, `record_face_hidden`, all **soft**: they never redraw, escalate or block, whatever `rc3_visual_qa_redraw_kinds` and the calibration say. They share the check's one vision call with the card questions, so where a card kind can act they can change a card answer and so whether an automatic redraw is queued (AQ-7, D04-R-M1). Each check records `visualQa.recordQuestions` (the looks used, why each other character had none, the question IDs, or why nothing was read). Not in `rc3_env_config.EXTRA_KEYS`: it changes no generation request directly, so no `envConfig` or `runConfig` digest moves | `rc3_visual_qa_check.record_looks` (from `rc3_frame_generation._check_frame` and `rc3_clip_generation._check_clip`); the four checklists (`rc3_visual_qa`, `rc3_state_v2`); the builder `app/core/rc4_record_check_questions.py` | Implementation complete on branch `work/d04-record-check-questions`; free validation complete (step report D-04, `docs/audit/d04-record-check-questions-2026-12-04/`, git-ignored); awaiting independent review; **inert until the Step 3 records switch and a project's opt-in are on (G-5, SA-4)**; awaiting the owner's confirmation of Question B; awaiting paid validation (PV-5); not eligible for activation (M10: S3-316) |

## Activation conditions

None of these is met. Each must be done before the named switch is turned on anywhere.

| # | Switch | Precondition | Source |
|---|---|---|---|
| AQ-1 | `rc4_record_check_questions_enabled` | **PV-5** paid validation on its own run card: the record questions asked of existing keyframes and clips, to measure whether each kind can be trusted (about $0.002 per small vision call); each run needs the owner's own yes | Step 3 proposal M10, PV-5; activation table ("S3-306, S3-315, S3-316: each check asks a paid vision model → Off, PV-5") |
| AQ-2 | `rc4_record_check_questions_enabled` | **D-07 calibration** of each record kind before it may do more than warn: at least 50 PD labels per kind (`record_hair`, `record_outfit`, `record_marks`, `record_face_hidden`), κ ≥ 0.6, under the D-03 stamp (the model and prompt version the check uses then). Until D-07 builds that gate the questions stay soft whatever is configured; turning the switch on adds warnings only | Master plan D-07; proposal §7.7 ("A kind of question moves up only after it has been calibrated"), M10 |
| AQ-3 | `rc4_record_check_questions_enabled` | The Step 3 records switch's own conditions: the A-09 rules deployed, G-5, SA-4, the project on the opt-in list (the reads go only through the shared Step 3 gate) | C-06 / C-07 (AP-7, AP-8) |
| AQ-4 | `rc4_record_check_questions_enabled` | **Question B** confirmed by the owner: the questions carry the record's English text to a vision model (C-06's `LOOK_LANGUAGE` / `model_text`; one answer changes C-06, C-12 and D-04 together) | Question B (proposed, CD-47) |
| AQ-5 | `rc4_record_check_questions_enabled` | Approver-rule condition 4: an approval marked `unverified` is re-confirmed before it is trusted for production use (the questions treat what the package counts as approved as the canon) | As AP-8 / AP-9 |
| AQ-6 | `rc4_record_check_questions_enabled` | The per-check cost checked once on a real episode: one package build (the run, its stored text, one store transaction) and one identity-record read per keyframe check and per clip check, on top of C-06's and C-07's own builds when they are on | D-04 step report, D04-D3 / AD-9 |
| AQ-7 | `rc4_record_check_questions_enabled` | Before the switch is turned on in an environment where any card kind can act (`rc3_visual_qa_redraw_kinds` not empty, with or without the calibration switch): either keep the record questions off there, or have PV-5 measure how often the card questions get the same answers with and without the record questions in the same call. In either case, any D-03 / D-07 calibration of the existing kinds keeps checks with `visualQa.recordQuestions` apart from checks without it (the calibration stamp alone cannot tell them apart) | Independent review D04-R-M1; D04-D4 |

## Configuration records

`rc4_record_check_questions_enabled` is deliberately **not** in `rc3_env_config.EXTRA_KEYS`: it changes no request sent
to make a picture or a clip directly (the indirect path through a shared check call is AQ-7), so the stage `envConfig` and the draw and job `runConfig` records (and their digests, which
E-04c's off-baseline pins) are unchanged. Whether a check asked record questions is recorded on the check itself
(`visualQa.recordQuestions`, present only with the switch on).
