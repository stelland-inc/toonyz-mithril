# Stream C (render hand-off): switch and activation register

Stream C's own register (master plan §3: each stream keeps its own register file; the integrator links it from
`activation-register.md`). Contract K-9: every switch here is new, off by default, and in no quality profile. The
statuses are the ones defined in `activation-register.md`, kept apart. A status is never inferred from a passing test.

## Switches (wave 0, branch `claude/rc4-render-wave0-6d39ea`)

| Switch | Item | Default | What it turns on | Read by | Status |
|---|---|---|---|---|---|
| `rc4_hidden_face_rules_enabled` | C-01 (S3-208 part, PC-12) | off | A face the identity record hides gets no expression in PERFORMANCE (keyframes, clips) and no expression question in either check | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Implementation complete on the branch; free validation complete (step report C-01); awaiting independent review; awaiting paid validation |
| `rc4_rc3_reference_roles_enabled` | C-02 | off | The #967 role legend for RC3 keyframes only (`reference_roles_always`) | `rc3_frame_generation.py` | Same |
| `rc4_clip_keyframe_refs_enabled` | C-03 (S3-409, D3) | off | A clip is sent its keyframe's actual references (frame doc `references`), the shot's own first and never trimmed | `rc3_clip_generation.py` | Same; PV-6 paid validation required before acceptance (D3) |
| `rc4_request_record_enabled` | C-04 (K-5) | off | One `rc3.request_record.v1` per distinct keyframe or clip request in `projects/{id}/rc3RequestRecords` | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Same; **must not be activated before AP-1** |
| `rc4_video_request_keyframes_enabled` | C-08 (D9, the 06 part; delegated decision 2026-11-30) | off | The video-instruction step (06) is shown each shot's approved keyframe (scaled, as a reference) and an `approved_keyframes` payload input; Gemini runs only. Not first-frame mode | `rc3_video_request_generation.py` | Implementation complete on the branch; free validation complete; awaiting independent review; awaiting paid validation |
| `rc4_approved_room_text_enabled` | C-05 (S3-309, S3-305; CD-36 option A) | off | With `rc3_place_sets_enabled` and `rc3_room_rules_enabled` on: a keyframe's SET block is built from the approved room of its background (K-4), wall by wall, and its clip is sent the same block (W-3). The room comes through the resolver seam `rc3_approved_rooms.room_key_for`, wired to Stream B's K-4b (`approved_room_for_background`, `production=True`, never `enabled`) and asked only for a project on `rc4_room_records_projects` (never the frozen evidence project). K-4b answers None today (no record states the Bible-faced convention, K4B-Q1), so requests are unchanged. Rooms not approved, or not on the Background Bible's walls, keep today's text | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Implementation complete on branch `claude/rc4-render-c05`; free validation complete; awaiting independent review; seam wired to K-4b after the merge of integration `0fdda692`; **inert until a record can state the Bible-faced convention (K4B-Q1, the owner's) and a project is opted in**; awaiting paid validation (PV-4) |
| `rc4_render_pins_enabled` | C-07 (S3-407A, M7) | off | Each keyframe and clip records `renderPins`: the views, identity crops and sheets it was sent (normalized addresses, sheet documents, crop keys) and, from the Step 3 package (K-3, A-19, read only through `rc3_step3_package.build_for_episode`, no settings argument), the record, version, digest and sheet card of each entity it shows. A clip checks the pins of the picture its keyframe holds now against the documents now and records what changed (`renderPins.keyframe.changed`): reported, never redrawn. No request changes; the package's gate (Step 3 records switch, opt-in list, never the frozen project) refuses before anything is read | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Implementation complete on branch `claude/rc4-render-c07`; free validation complete; awaiting independent review; **inert until the Step 3 records switch and a project's opt-in are on (G-5, SA-4)** |
| `rc4_approved_look_text_enabled` | C-06 (S3-205, M7) | off | With `rc3_scene_graph_enabled` and `rc3_sheet_look_enabled` on: in a keyframe's LOOK block, each character with an approved Step 3 record version for its state in the shot's scene gets that version's look line (shared traits, then its age state, then at most one outfit or condition state the scene cites; the owner's correction counts; English only, Question B proposed), in the card line's form, in place of its card or sheet line; its clip is sent a LOOK block with the same approved lines and no other. A hidden face (source constraint or a visibility rule in the scene) gets no eyes, face or marks. Read only through C-07's gated package reader (`rc4_render_pins.package_for`), then the identity records. A character with no usable approved version keeps today's line exactly; any refusal or fault keeps today's text. Each draw records `approvedLook` (record key, state, version, digest of each look used; why each other character kept today's line) | `rc3_frame_generation.py`, `rc3_clip_generation.py` | Implementation complete on branch `work/c06-approved-look`; free validation complete; awaiting independent review; **inert until the Step 3 records switch and a project's opt-in are on (G-5, SA-4)**; awaiting the owner's confirmation of Question B; awaiting paid validation (PV-3, PV-6) |
| `rc4_sheet_from_record_enabled` | C-12 (S3-202, M2) | off | With `rc3_step3_foundation_enabled` and `rc3_step3_records_enabled` on (the page reads `sheetFromRecord` ANDed with both): the RC3 sheets step draws a character sheet from its script ID's approved Step 3 record version, through a new template function (`getCharacterSheetFromRecordPrompt`, `PropDesigner/types.ts`; the old ones unchanged) whose description is that version's look alone: shared traits, then the ID's own state (never a state applied by paragraphs), the owner's correction counted, in C-06's words, English only (Question B, proposed). No card line, glossary text, gender word, PD-edited prompt or #1071 edit instruction; the layout, the identity anchor, the genre and the style as today. A hidden face (the source's constraint, an approved rule for every scene, or an undecided rule) gets no eyes, face or marks. The looks come from `GET /api/v1/rc4-sheet-looks` (RC3 router; the switch, then the Step 3 gate and opt-in list, then owner or admin), read only through C-07's gated package reader, when the step opens and again at each character draw. A character with no usable approved version, or any refusal or fault, is drawn exactly as today. Each character draw with it on records `fromRecord` (record key, state, version, digest, why the face is hidden; or why it was drawn as today) on its pending record and its landed `sheetDraw` | `useRc3Sheets.ts` (page), `app/api/routes/rc4_sheet_looks.py`, `app/services/rc4_sheet_from_record.py` | Implementation complete on branch `work/c12-sheet-from-record`; free validation complete (step report C-12); awaiting independent review; **inert until the Step 3 records switch and a project's opt-in are on (G-5, SA-4)**; awaiting the owner's confirmation of Question B; awaiting paid validation (PV-1) |

**Deferred:** the "blocks" half of D9 (06 also receives the shot's actor blocking) depends on SC-2 (actor blocking),
which waits for coordination with Rafi (E12). Not built; C-08 covers the approved keyframe only.

## Activation preconditions (review `C-wave0-phase-2026-11-29`, round 1)

None of these is met yet. Each must be done before the named switch is turned on in any environment.

| # | Switch | Precondition | Source |
|---|---|---|---|
| AP-1 | `rc4_request_record_enabled` | **Must be done before any activation:** Firestore rules for `projects/{id}/rc3RequestRecords` that deny every client SDK read and write (the rules file is not in this repository; Stream A, then F2). The emulator test of `create()` / `AlreadyExists` exists (`tests/test_rc4_request_record_emulator.py`) and runs in the phase gate's emulator step | review M-5; OI-C04-1 |
| AP-2 | `rc4_hidden_face_rules_enabled` | Turn on together with `rc3_identity_assets_enabled`. Alone, PERFORMANCE says "face not shown" while the full sheet is sent and no SOURCE CONSTRAINTS block is added | review L-4 |
| AP-3 | `rc4_hidden_face_rules_enabled` | Paid validation checks that a face-hidden character still acts the feeling: its line keeps gaze and intent but no nuance | review L-5 |
| AP-4 | `rc4_clip_keyframe_refs_enabled` | PV-6 paid validation on its own run card (D3) | D3 |
| AP-5 | `rc4_video_request_keyframes_enabled` | Paid validation that 06's instructions continue the approved keyframe (and that one 06 call with the attached keyframes stays within the model's request size on a full episode); its own run card | C-08 |
| AP-6 | `rc4_approved_room_text_enabled` | K4B-Q1 answered (a record can state the Bible-faced convention) and the render's `production` reading confirmed (OQ-3), then PV-4 paid validation (one room: wall views, about twelve start frames with room text from the approved record); its own run card | C-05 |
| AP-7 | `rc4_render_pins_enabled` | The Step 3 records switch's own conditions (A-09 rules live, G-5, SA-4, opt-in), and the per-draw cost checked once on a real episode: per keyframe and clip one run read, one text read and one store transaction (the package), per clip the sheet lists and one crop cache read per pinned crop. No paid validation (no request changes) | C-07 |
| AP-8 | `rc4_approved_look_text_enabled` | The owner confirms Question B (the language of model text; `rc4_approved_look.LOOK_LANGUAGE` / `model_text` change if the answer differs from English only); the Step 3 records switch's own conditions (A-09 rules live, G-5, SA-4, opt-in); condition 4 of the approver rule (an approval marked `unverified` is re-confirmed before it is trusted for production use); then PV-3 (hidden face) and PV-6 (look text in clips) paid validation on their own run cards, and the per-draw cost checked once (the package is built once for C-06 and once for C-07 when both are on) | C-06 |
| AP-9 | `rc4_sheet_from_record_enabled` | The owner confirms Question B (the language of model text; the sheet uses C-06's `LOOK_LANGUAGE` / `model_text`, so one answer changes both); the Step 3 records switch's own conditions (the A-09 rules deployed, G-5, SA-4, the project on the opt-in list); condition 4 of the approver rule (an approval marked `unverified` is re-confirmed before it is trusted for production use); then PV-1 paid validation on its own run card (the test cast's sheets drawn twice from approved records: does a record make the look repeat?); the per-read cost checked once (each read builds the package: the run, its stored text, one store transaction, the identity records; once when the step opens and once per character draw); and the page parts of G-06 say that a sheet is drawn from the approved record (the PD's edited prompt is not used while one is) | C-12 |

Notes:
- "The shot's own face crops are never dropped" (D3 condition 3) means that S3-409 never causes the drop: a
  keyframe-only character is added only while it fits (two crops each). When the shot's own characters alone exceed
  the clip's 8 references, `fit_limit` still drops own face crops, as it did before S3-409 (review L-6).
- The background-binding check reads the plan job's IDs, while W-3 and the request read the keyframe's (C-03 on). The
  binding check is about the plan, so this is deliberate; a change needs its own decision (review L-7).
- S3-409's measure: `keyframeRefs.measured` is false (and `mismatches` null) in first-frame mode and for a keyframe with
  no recorded references. The shot's own assets the keyframe lacks are listed as `ownNotDrawn`, not counted.
  Through the request records: `rc3_request_record.compare` (keyframe record against clip record, both ways).

## Configuration records

The four switches are in `rc3_env_config.EXTRA_KEYS` (review M-4, integrator's decision 2026-11-29); C-08's and
C-05's (`rc4_approved_room_text_enabled`), C-07's (`rc4_render_pins_enabled`), C-06's (`rc4_approved_look_text_enabled`) and C-12's (`rc4_sheet_from_record_enabled`) were added there the same way. So every stage
`envConfig` and every frame, clip and job `runConfig` records them as four new keys
(`rc4_hidden_face_rules_enabled`, `rc4_rc3_reference_roles_enabled`, `rc4_clip_keyframe_refs_enabled`,
`rc4_request_record_enabled`), with their values and sources. The requests are unchanged:
`tests/test_rc4_render_off_baseline.py` holds them equal to the base `c4f2d27a`. Documents written before this change
read as "differs from its stage" on these keys only.

## Listed apart (K-9)

- `rc3_frame_refs_in_clip_enabled` (R-5): **declined, off, not read by C-03.** Its storyboard-text source is not used.
- The global `image_reference_roles_enabled`: unchanged by C-02.

## Not authorized

No switch here is approved for activation in any environment. Turning one on (local stack, sandbox or production) is
a separate act on the owner's instruction.
