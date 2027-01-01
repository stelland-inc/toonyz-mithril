"""D-01 switch registry (contract K-9 for the switch matrix): every RC3 / RC4 switch, one line each.

**Adding a switch is one line** in ``SWITCHES``: ``S("rc4_my_part_enabled", "C", "what it changes")``. The stream letter
says who owns it (master plan §2); ``"existing"`` marks the switches that were on ``integration`` at ``c4f2d27a``.
``tests/test_rc3_switch_matrix.py`` fails while a boolean ``rc3_*_enabled`` / ``rc4_*_enabled`` field of ``Settings``
has no line here, and while a line names a field that does not exist. Then record the new switch's footprint, which
adds it and changes nothing already recorded:

    python -m tests.test_rc3_switch_matrix --write-new

Optional fields:
- ``needs``: switches that must also be on for this one to act (the matrix turns them on with it when the local set
  has them off). Config prerequisites (``V4_STAGING_PREREQUISITES``, ``DIRECTION_READING_PREREQUISITES``) are read
  from ``app.config`` and need not be repeated.
- ``interacts``: switches known to change what this one does. Each pair is also flipped together, and its footprint is
  recorded separately, so the interaction is explicit.

Never edit another stream's line except to fix its name.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class S:
    name: str
    stream: str
    note: str = ""
    needs: tuple[str, ...] = ()
    interacts: tuple[str, ...] = ()


# 2026-12-20: with ``rc3_place_plan_enabled`` every first picture's request ends with one line (no drawn shake, speed or sound
# marks: ``rc3_frame_prompt.NO_EFFECT_MARKS``) and its check asks two more questions, so it meets every part that changes a
# drawn request. The switches that need it bring the same.
_DRAWN_WITH_THE_PLAN = (
    "rc3_door_hands_off_enabled",
    "rc3_handoff_carry_enabled",
    "rc3_keyframe_gate_warn_enabled",
    "rc3_step45_consistency_enabled",
    "rc3_step5_request_fixes_enabled",
    "rc4_age_variants_enabled",
    "rc4_approved_crops_enabled",
    "rc4_clip_joins_enabled",
    "rc4_close_look_enabled",
    "rc4_fact_gate_enabled",
    "rc4_fact_sync_enabled",
    "rc4_picture_pins_enabled",
    "rc4_rc3_reference_roles_enabled",
    "rc4_render_contract_enabled",
    "rc4_request_record_enabled",
    "rc4_shot_contract_enabled",
    "rc4_story_in_clips_enabled",
    "rc4_visual_facts_enabled",
)

SWITCHES: tuple[S, ...] = (
    S("rc3_span_tagging_enabled", "existing"),
    S("rc3_source_checks_enabled", "existing"),
    S("rc3_enabled", "existing"),
    S("rc3_provider_readiness_enabled", "existing"),
    S("rc3_export_contract_enabled", "existing"),
    S("rc3_durable_runtime_enabled", "existing"),
    S("rc3_fidelity_contract_enabled", "existing"),
    S("rc3_shot_spec_enabled", "existing"),
    S("rc3_identity_assets_enabled", "existing"),
    S("rc3_step3_foundation_enabled", "existing"),
    S("rc3_step3_sheet_pin_enforcement_enabled", "existing"),
    S("rc3_step3_sheet_prompt_guard_enabled", "existing"),
    S("rc3_place_sets_enabled", "existing"),
    S("rc3_duration_planner_enabled", "existing"),
    S("rc3_voice_identity_enabled", "existing"),
    S("rc3_progress_enabled", "existing"),
    S("rc3_throughput_enabled", "existing"),
    S("rc3_assembly_enabled", "existing"),
    S("rc3_qa_calibration_enabled", "existing", "structured QA prompt; redraw gate", interacts=('rc3_visual_qa_enabled',)),
    S("rc3_series_assets_enabled", "existing"),
    S("rc3_voice_delivery_enabled", "existing"),
    S("rc3_series_canon_enabled", "existing"),
    S("rc3_scene_state_enabled", "existing"),
    S("rc3_constrained_staging_enabled", "existing"),
    S("rc3_constrained_staging_v4_enabled", "existing"),
    S("rc3_state_v2_readers_enabled", "existing"),
    S("rc3_door_model_v2_enabled", "existing"),
    S("rc3_camera_solver_enabled", "existing"),
    S("rc3_room_rules_enabled", "existing", "SET block by wall", interacts=('rc3_place_sets_enabled', 'rc3_camera_solver_enabled')),
    S("rc3_staging_guard_enabled", "existing"),
    S("rc3_background_binding_check_enabled", "existing"),
    S("rc3_reference_integrity_enabled", "existing"),
    S("rc3_line_paragraphs_enabled", "existing"),
    S("rc3_frame_refs_in_clip_enabled", "existing"),
    S("rc3_review_override_enabled", "existing"),
    S("rc3_neighbour_context_enabled", "existing"),
    S("rc3_first_frame_mode_enabled", "existing"),
    S("rc3_clip_checks_enabled", "existing"),
    S("rc3_scene_graph_enabled", "existing"),
    S("rc3_sequential_keyframes_enabled", "existing", "previous-shot reference on a first draw", interacts=('rc3_neighbour_redraw_enabled',)),
    S("rc3_neighbour_redraw_enabled", "existing"),
    S("rc3_performance_enabled", "existing", "PERFORMANCE block", interacts=('rc3_scene_graph_enabled',)),
    S("rc3_transitions_enabled", "existing"),
    S("rc3_visual_qa_enabled", "existing"),
    S("rc3_mouth_rules_enabled", "existing"),
    S("rc3_sound_bed_enabled", "existing"),
    S("rc3_foley_enabled", "existing"),
    S("rc3_jl_cuts_enabled", "existing"),
    S("rc3_audio_fixes_enabled", "existing"),
    S("rc3_master_loudness_enabled", "existing"),
    S("rc3_carry_forward_enabled", "existing"),
    S("rc3_continuity_fixes_enabled", "existing"),
    S("rc3_evidence_fixes_enabled", "existing"),
    S("rc3_sheet_look_enabled", "existing"),
    S("rc3_keyframe_fixes_enabled", "existing", "first-frame staging, keep-the-place line", interacts=('rc3_place_sets_enabled',)),
    S("rc3_zone_views_enabled", "existing"),
    S("rc3_keyframe_consistency_enabled", "existing", "named sheets, sheet and place cards", interacts=('rc3_place_sets_enabled', 'rc3_sheet_look_enabled')),
    S("rc3_story_timeline_enabled", "existing"),
    S("rc3_world_state_enabled", "existing"),
    S("rc3_state_refs_enabled", "existing"),
    S("rc3_world_checks_enabled", "existing"),
    S("rc3_nuance_path_enabled", "existing"),
    S("rc3_timeline_state_enabled", "existing"),
    S("rc3_abilities_enabled", "existing"),
    S("rc3_relationships_enabled", "existing"),
    S("rc3_series_voices_enabled", "existing"),
    S("rc3_voice_bible_enabled", "existing"),
    S("rc3_voice_stages_enabled", "existing"),
    S("rc3_voice_design_enabled", "existing"),
    S("rc3_voice_performance_enabled", "existing"),
    S("rc3_voice_language_enabled", "existing"),
    S("rc3_alignment_enabled", "existing"),
    S("rc3_closed_mouth_fallback_enabled", "existing"),
    S("rc3_audio_qa_enabled", "existing"),
    S("rc3_revoice_enabled", "existing"),
    S("rc3_dialogue_director_enabled", "existing"),
    S("rc3_voiceover_enabled", "existing"),
    S("rc3_vocal_layer_enabled", "existing"),
    S("rc3_no_lettering_enabled", "existing"),
    S("rc3_speech_timing_enabled", "existing"),
    S("rc3_clip_reuse_enabled", "existing"),
    S("rc3_per_shot_currency_enabled", "existing"),
    S("rc3_dialogue_1030_enabled", "existing"),
    # Stream C, render hand-off (wave 0; off sends byte-identical requests, tests/test_rc4_render_*).
    S("rc4_hidden_face_rules_enabled", "C", "C-01: no expression for a face the source never shows (keyframe, clip, checks)"),
    S("rc4_rc3_reference_roles_enabled", "C", "C-02: reference-roles legend on RC3 keyframes only"),
    S("rc4_clip_keyframe_refs_enabled", "C", "C-03 (S3-409): a clip is sent its keyframe's own references"),
    S("rc4_request_record_enabled", "C", "C-04 (K-5): one request record per keyframe or clip request, fail-open",
      # Its refused record writes renumber the calls after them, so it shares request names with every switch that
      # changes a keyframe request; the content is unchanged (test_the_request_record_changes_no_request).
      interacts=("rc4_rc3_reference_roles_enabled",)),
    S("rc4_video_request_keyframes_enabled", "C",
      "C-08 (D9, the 06 part): 06 sees each shot's approved keyframe as a reference; Gemini only",
      # With C-04 on, the 06 request record is written just before the 06 call, which renumbers that call.
      interacts=("rc4_request_record_enabled",)),
    S("rc4_approved_room_text_enabled", "C",
      "C-05 (S3-309, S3-305): the SET block from the approved room, wall by wall (K-4b answers None today)",
      # It acts only where the SET block exists (place sets) and is placed (room rules, W-1 to W-3); the camera
      # solver decides the wall the block is placed for.
      needs=("rc3_place_sets_enabled", "rc3_room_rules_enabled"), interacts=("rc3_camera_solver_enabled",)),
    S("rc4_render_pins_enabled", "C",
      "C-07 (S3-407A): keyframes and clips record the views, crops, sheets and record versions they used; a clip "
      "reports what changed since its keyframe (no request changes)"),
    S("rc4_approved_look_text_enabled", "C",
      "C-06 (S3-205): the LOOK lines of keyframes and clips from each character's approved Step 3 record version, "
      "in English only (Question B, proposed); no approved version keeps today's line",
      # It acts only where the LOOK block is built: the scene graph's staging with the sheet look.
      needs=("rc3_scene_graph_enabled", "rc3_sheet_look_enabled")),
    S("rc4_sheet_from_record_enabled", "C",
      "C-12 (S3-202): the RC3 sheets step draws a character sheet from its approved Step 3 record version (English "
      "only, Question B, proposed) through a new template function; no approved version draws as today",
      # The page reads the looks through GET /rc4-sheet-looks, which answers only with the Step 3 records switch on.
      needs=("rc3_step3_foundation_enabled", "rc3_step3_records_enabled")),
    # CD-105 (render hand-off, audit cd105-2026-12-08) and CD-106 (shot facts): off leaves every request byte-identical
    # (tests/test_cd105_handoff_off_baseline.py, tests/test_cd106_shot_facts_off_baseline.py); on,
    # tests/test_cd105_handoff_carry.py and tests/test_cd106_shot_facts.py.
    S("rc3_handoff_carry_enabled", "C",
      "CD-105: keyframe and clip STAGING say each person's side of a door, what lies through it and how far ajar is "
      "open (STAGING wins over the text above); the clip keeps the split place; FRAMING says the camera's side; a "
      "roomless zone described as outside gets the outside SET and a far-side warning; the keyframe check asks the "
      "sides. CD-106: 05 and 06 get each shot's facts (shot_facts, the *_facts templates); a held Step 3 item's sheet "
      "joins the keyframe; a close-up keeps its partner at the frame edge (STAGING, FRAMING, the check's count). "
      "Stamped scene graphs only",
      needs=("rc3_scene_graph_enabled",),
      # Both change the same keyframe image requests (the roles legend) and clip submits (the request record's id
      # line): the text each adds is independent of the other's.
      interacts=("rc4_rc3_reference_roles_enabled", "rc4_request_record_enabled")),
    # CD-109 (Step 4/5 consistency, 2026-12-09): off leaves every request and stored write byte-identical
    # (tests/test_cd109_off_baseline.py); on, tests/test_cd109_step4_gate.py, tests/test_cd109_step5_request.py and
    # tests/test_cd109_keyframe_acceptance.py.
    S("rc3_step45_consistency_enabled", "C",
      "CD-109: a deterministic Step 4 gate in the storyboard job (Direction vs STAGING before 05, 05's prose vs "
      "STAGING and shot_facts before any keyframe is queued); keyframe request fixes (edge partner's hair and outfit, "
      "the room's walls from the place record, a threshold SET and camera for a split shot, the interior picture "
      "demoted for a camera outside, FRAMING over the prose's shot size, first-frame gaze); a keyframe acceptance "
      "gate before Step 6 (a failed frame is never approved, a review frame needs acknowledged reasons)",
      needs=("rc3_handoff_carry_enabled", "rc3_scene_graph_enabled"),
      # The keyframe fixes add text to the same image requests as the roles legend, and the clip keeps the keyframe's
      # walls (its room set), which the request record also changes; a failed frame is kept out of Step 6 (the
      # keyframes-in-06 switch reads the same approved frames). Review reasons are reported, not blocking, until the
      # page writes acknowledgedReasons (rc3_keyframe_acceptance.REVIEW_BLOCKS_STEP6).
      interacts=("rc3_handoff_carry_enabled", "rc4_rc3_reference_roles_enabled", "rc4_request_record_enabled",
                 "rc4_video_request_keyframes_enabled")),
    # S2-A (output-first step 2, slice A, 2026-12-09): off leaves every request and stored write byte-identical
    # (tests/test_s2a_off_baseline.py); on, tests/test_s2a_request_fixes.py.
    S("rc3_step5_request_fixes_enabled", "C",
      "S2-A: with CD-109 on, a looking-out keyframe's room picture demoted to the door's look (or left out) with the "
      "looking-out rule; a blocked door worded as blocking (event, door state, STAGING, keyframe check, 05/06 facts); a "
      "prop description carried over a scene boundary without its momentary state (recorded)",
      needs=("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled"),
      # It changes the same keyframe image requests as CD-109's fixes and the roles legend, and the 05/06 facts the
      # request record digests.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc4_rc3_reference_roles_enabled",
                 "rc4_request_record_enabled")),
    # Hands off the door (2026-12-14): off leaves every request byte-identical (tests/test_rc3_door_hands_off.py); on,
    # the same file.
    S("rc3_door_hands_off_enabled", "C",
      "Hands off the door: with S2-A on, a door blocked by a foot or body (by staging's own words) worded 'foot in the "
      "gap, hands off the door' on STAGING's door line, in the 05/06 facts (blocked_with, KO rule) and the keyframe "
      "check; the STAGING-wins line covers how a door is blocked",
      needs=("rc3_step5_request_fixes_enabled", "rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled",
             "rc3_scene_graph_enabled"),
      # It changes the same keyframe, clip, 05 and 06 requests as S2-A's blocking wording, and the facts the request
      # record digests; with its needs on, the matrix's keyframe and clip requests that the render, roles, pins, crops
      # and fact-gate switches also change.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_first_frame_voiced_enabled",
                 "rc4_picture_pins_enabled", "rc4_rc3_reference_roles_enabled", "rc4_render_contract_enabled",
                 "rc4_request_record_enabled")),
    # Fact authority, Slice 1 (2026-12-10): off leaves every request and stored write byte-identical
    # (tests/test_rc4_fact_gate_off_baseline.py); on, tests/test_rc4_fact_gate.py. It removes requests (a held shot is
    # not drawn, a held storyboard makes no 05 call) and adds none.
    S("rc4_fact_gate_enabled", "C",
      "Fact authority: a shot whose visible places, people or objects are not approved by the owner, whose Direction/05 "
      "words contradict them, or whose pictures to send are not approved, is held before any paid call (keyframe, "
      "05, the 06 plan and each clip), with tasks per step",
      needs=("rc3_scene_graph_enabled",),
      # A held shot sends none of the keyframe, plan (06) or clip requests these switches change.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_request_record_enabled",
                 "rc4_video_request_keyframes_enabled")),
    # World model prototype (2026-12-10, SC002-SC003 first): off, nothing is read and every request is byte-identical
    # (tests/test_rc3_world_model.py, the CD-105/106/109 and S2-A off baselines); on, a place with no approved record
    # draws as before.
    S("rc3_world_model_enabled", "C",
      "World model: a place's approved rc4.world.v1 record (rooms, doors, furniture, the cast's heights in metres, the "
      "approved pictures with their camera) plans each keyframe: the camera solved from staging, WORLD and SCALE in "
      "place of SET, the room picture only for a camera looking its way (else crops of what is in view), the previous "
      "frame labelled when the view changes, soft layout and size questions, and a scene going on in the same place "
      "chained after the scene before",
      needs=("rc3_scene_graph_enabled",),
      # It replaces the SET forms of the place sets, room rules, CD-109 and C-05, adds references the roles legend and
      # the request record describe, adds questions to the keyframe check, and changes the sequential chain.
      interacts=("rc3_place_sets_enabled", "rc3_room_rules_enabled", "rc3_step45_consistency_enabled",
                 "rc4_approved_room_text_enabled", "rc3_sequential_keyframes_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_request_record_enabled", "rc3_visual_qa_enabled")),
    S("rc3_world_guide_enabled", "C",
      "World model: a flat layout guide image rendered from the record for the shot's camera (MS and wider)",
      needs=("rc3_world_model_enabled",)),
    # #1120: off leaves every request, refusal and stored write as before (tests/test_cd109_off_baseline.py); on,
    # tests/test_cd109_keyframe_acceptance.py and tests/test_rc3_frame_approval.py.
    S("rc3_keyframe_gate_warn_enabled", "C",
      "#1120: with the CD-109 gate on, only a missing or failed picture blocks a frame; every judgement is a review "
      "reason held until the director approves it; a background failing on doubled items alone is not 'people'; the "
      "refusal names shots, not codes",
      needs=("rc3_step45_consistency_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled"),
      # It acts inside CD-109's gate, so it shares what that gate shares. Sandbox sync 2026-12-16: driven with its needs
      # it changes exactly CD-109's 72 requests, so it also shares the clip requests of the integration switches added
      # since (hands off, age variants, crops, fact gate, fact sync, first-frame voice, pins, render contract, visual
      # facts); declared here so each pair is recorded together.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_request_record_enabled",
                 "rc3_door_hands_off_enabled", "rc4_age_variants_enabled", "rc4_approved_crops_enabled",
                 "rc4_fact_gate_enabled", "rc4_fact_sync_enabled", "rc4_first_frame_voiced_enabled",
                 "rc4_picture_pins_enabled", "rc4_render_contract_enabled", "rc4_visual_facts_enabled")),
    # #1121: read only by the page, through /rc3-approvals/config; no backend request changes. Its test is
    # tests/test_rc3_background_set_text_switch.py.
    S("rc3_background_set_text_enabled", "C",
      "#1121: a background's English copy is a set-only rewrite made by the page; the config says whether to"),
    # Stream F1, adaptation fidelity: stored source-check data only, no provider request.
    S("rc4_adaptation_rules_enabled", "F1", "F1-02: deterministic adaptation findings in sourceChecks",
      needs=("rc3_source_checks_enabled",)),
    # Stream A, M1 (on feat/rc4-m1-identity-foundation): the U3 binding writer, which keeps a run's textBinding/v1
    # sub-document and changes no request sent to a model.
    S("rc3_source_binding_enabled", "A", "M1 U3: binds a new run to its original text (textBinding/v1)"),
    # #1059 (the 07 meaning review), #1071 (sheet edit redraw) and #1072 (correction signals) had lines here; #1080
    # (intent/1080-rc3-switches-are-too-many-to-set) removed their switches, so they are always on and not registered.
    # #1077: Sandbox-only (Settings refuses it elsewhere); a project's rc3Candidate swaps 02's template. Sets no request itself.
    S("rc3_candidates_enabled", "existing", "#1077: a Sandbox eval project may run a candidate 02 text (rc3Candidate)"),
    # Stream B, environments: the room-record store only, no request (tests/test_rc3_bible_room_switch.py).
    S("rc4_room_records_enabled", "B", "B-01/B-02 (S3-301, S3-304): room records store and import dry run; no request"),
    # Stream E, planning and scenes (off sends byte-identical Direction requests, tests/test_rc4_direction_source_off.py).
    S("rc4_direction_source_paragraphs_enabled", "E", "E-02 (D9): Direction (03) is sent the source paragraphs its "
      "scenes cite, within a size budget"),
    # SC-2 / E-01 (owner decision E12; off everywhere, development included): off sends byte-identical staging
    # requests, tests/test_rc3_sc2_staging_off_baseline.py. SC-2c: on, it also runs the staging presence check
    # (rc3_presence; one repair call per scene at most). AC-SC2C-1: never turned on anywhere until the SC-2c paid check
    # on QA-S1 has run on the owner's yes and is not refuted; see the activation register, section "SC-2c".
    S("rc3_blocking_prompt_enabled", "E", "SC-2 / E-01 (E12): the BLOCKING rules on the v4 staging prompt and each "
      "shot's wanted faces (faces_seen) in its payload; v4's schema and calls",
      # It acts only on the verified v4 staging path; its config prerequisites come with it.
      needs=("rc3_constrained_staging_v4_enabled",)),
    # Spatial ownership, stage 2 (2026-12-23): off sends byte-identical v4 staging requests,
    # tests/test_rc3_sc2_staging_off_baseline.py. Never turned on anywhere before the owner's paid check.
    S("rc3_staging_first_picture_enabled", "E", "what is already so in a shot's first picture: at_cut and doorway on the "
      "v4 staging prompt and reply schema", needs=("rc3_constrained_staging_v4_enabled",)),
    # Spatial ownership, stage 2F (2026-12-23): no request to a model changes. Off and on: tests/test_rc4_staging_versions.py.
    S("rc4_staging_versions_enabled", "E", "a Direction's Staging has versions: the approval names the Staging it is of, and a "
      "picture or clip made from other positions than its shot has now is not used"),
    # Spatial ownership, stage 3 (2026-12-24): off and on, tests/test_rc4_direction_positions.py. Never turned on anywhere before the
    # owner's paid check.
    S("rc4_direction_positions_enabled", "E", "03 and its editor also write where people and doors are at each shot's start and end, as "
      "data beside the words; nothing reads it but a comparison nothing calls yet"),
    # Spatial ownership, stage 4A (2026-12-24): no request to a model changes. Off and on: tests/test_rc4_position_review.py.
    S("rc4_position_review_enabled", "E", "where Direction's positions and the staging differ, Step 4 asks a person, and a question "
      "nobody settled holds the approval"),
    # Spatial ownership, stage 4B (2026-12-25): off and on, tests/test_rc4_scene_restage.py. Never turned on anywhere before the owner's
    # paid check.
    S("rc4_scene_restage_enabled", "E", "a person has one scene staged again with what they decided, sees the price first, and "
      "approves what comes back or not"),
    # Spatial ownership, stage 4C (2026-12-28): off and on, tests/test_rc4_direction_rewrite.py. Never turned on anywhere before the
    # owner's paid check.
    S("rc4_direction_rewrite_enabled", "E", "a person has the words of the shots they decided about written again in Direction, sees the "
      "price first, and approves what comes back or not"),
    # Spatial ownership, stage 4D (2026-12-28): off and on, tests/test_rc4_scene_split.py. Never turned on anywhere before the owner's
    # paid check.
    S("rc4_scene_split_enabled", "E", "a person has one scene divided into shots again where a decision cannot be told inside a shot, has "
      "the new shots staged, and approves both together or not"),
    # Spatial ownership, stage 5 (2026-12-28): off and on, tests/test_rc4_approved_picture.py. Never turned on anywhere before the
    # owner's paid check.
    S("rc4_picture_from_approved_enabled", "E", "the first picture is laid out from the positions approved in Step 4, held before anything "
      "is paid where its plan differs, and Direction also says in which room its camera stands"),
    # Spatial ownership, stage 6 (2026-12-29): off and on, tests/test_rc4_approved_clip.py. Never turned on anywhere before the owner's
    # paid check.
    S("rc4_clip_from_approved_enabled", "E", "a clip is told by the positions its first picture was drawn from, held before anything is "
      "paid where its text would open otherwise, and waits for its own picture only"),
    # Consistency audit (2026-12-24): off and on, tests/test_rc4_position_names.py. Never turned on anywhere before the owner's paid
    # check.
    S("rc4_position_names_enabled", "E", "v4 staging also says which of its zones and openings the room and door names in Direction's "
      "positions are, which only the comparison of the two reads, and a repair asks for nobody whom those positions say a shot does not show"),
    # E-04 (S3-206; CD-61): off sends byte-identical Direction, staging and storyboard requests,
    # tests/test_rc4_e04_planning_off_baseline.py. It reads only through the Step 3 package's gate (the records switch
    # with the foundation switch and the opt-in list), which the matrix's local set keeps closed. AC-E04-1: never turned
    # on anywhere until E-04b (S3-110, the graded gate) exists; see the activation register, section "E-04". E-04b: the
    # same switch runs the graded gate on the Direction submit route (tests/test_rc3_step3_gate_route.py).
    S("rc3_step3_planning_enabled", "E", "E-04 (S3-206): Direction is sent each scene's approved people's behaviour "
      "facts, v4 staging each person's outfit from their state, the storyboard each person's approved look; English "
      "only, from the Step 3 package; never a role or a relationship (Q7). PV12-F2: v4 staging's evidence check treats "
      "the script IDs the package links to one approved person as one person for an inherited physical or permanent "
      "condition (no request text, a repair call may no longer be needed)"),
    # Stream G wave 1 (S3-201, M1-9): the character page on the Step 3 records and its K-2 routes; it changes no request
    # sent to a model or for a picture. E-03 (S3-107) uses the same switch, with the project opt-in, to store the Step 3
    # package beside each new direction: store reads and writes only, the 03 request is unchanged
    # (tests/test_rc3_direction_step3_package.py), and the matrix drives the 03 builder, not its handler.
    S("rc3_step3_records_enabled", "G", "G wave 1: the character page on the Step 3 records (K-2 routes); E-03: the "
      "Step 3 package stored beside each new direction (no request)",
      needs=("rc3_step3_foundation_enabled",)),
    # Stream D, quality checks (M10; CD-72): warn-only check questions; off leaves every check byte-identical
    # (tests/test_rc4_d04_record_questions_off_baseline.py).
    S("rc4_record_check_questions_enabled", "D", "D-04 (S3-316): the keyframe and clip checks also ask, soft, about "
      "each character's approved Step 3 record (hair, outfit, marks, a hidden face); English only (Question B)",
      # It acts only where the check runs and the LOOK system it checks against is on.
      needs=("rc3_visual_qa_enabled", "rc3_scene_graph_enabled", "rc3_sheet_look_enabled")),
    # Character consistency (audit 2026-12-11, roadmap CC-1..CC-14), work/character-identity.
    S("rc4_step3_staleness_enabled", "CC", "CC-3: a direction whose approved Step 3 records changed feeds nothing "
      "(approval, storyboard, frame, video plan, clip and cut refuse step3_changed, and the storyboard, frame, plan and "
      "clip jobs ask again before any paid call, Phase B review M-4); carry-over only between directions built from the "
      "same records"),
    S("rc4_record_voices_enabled", "CC", "CC-7: native clip voices are the Voice Bible voices the plan measured; gender "
      "and life stage from the approved Step 3 record; a voice the Bible refuses stops the clip",
      # Review M-1: the plan and its clips read the same approved records only while CC-3 refuses a changed one.
      needs=("rc4_step3_staleness_enabled",),
      # Both change the voiced clips' requests (the fact gate checks the clip's pictures; CC-7 picks its voices).
      interacts=("rc4_fact_gate_enabled",)),
    S("rc4_picture_pins_enabled", "CC", "CC-1: with the fact gate, a person's sheet picture is approved only by the "
      "owner's pin for the state's current approved version (the Direction no longer stands in)",
      needs=("rc4_fact_gate_enabled",),
      # It acts only inside the fact gate, so it meets every switch the gate meets: the gate's own interactions, the gate
      # itself, and CC-7 (both change the voiced clips' requests). Phase A review M-4: in the local set the gate holds
      # every shot, so this flip and its pairs equal the gate's footprint and reach no on-path; they prove the switch is
      # byte-identical off only. The on-paths are tested in tests/test_rc4_cc1_picture_pins.py.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_fact_gate_enabled", "rc4_rc3_reference_roles_enabled", "rc4_record_voices_enabled",
                 "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled")),
    S("rc4_approved_crops_enabled", "CC", "CC-2: with CC-1's pins, keyframes and clips send only the crops the owner "
      "approved for each person's pinned picture; none is cut while drawing, and a person without them holds the shot",
      needs=("rc4_picture_pins_enabled", "rc4_fact_gate_enabled", "rc3_identity_assets_enabled"),
      # Like CC-1 it acts only inside the fact gate, so it meets every switch the gate meets, the gate and CC-1 included.
      # Phase A review M-4: as for CC-1, the flip and pairs reach no on-path (the gate holds every shot in the local set);
      # the on-paths are tested in tests/test_rc4_cc2_approved_crops.py and tests/test_rc4_cc2_handlers.py. Its crop
      # labels meet CC-11 (rc4_record_names_enabled), which is NOT_REACHED here.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_fact_gate_enabled", "rc4_picture_pins_enabled", "rc4_rc3_reference_roles_enabled",
                 "rc4_record_voices_enabled", "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled")),
    S("rc4_render_contract_enabled", "C", "Fact authority Slice 4: with the fact gate and the shot's approved layout, "
      "keyframe requests are compiled as FACTS and SHOT with contradicting prose removed and each object's design "
      "picture sent; the clip repeats its keyframe's WORLD and holds when the keyframe is not current",
      needs=("rc4_fact_gate_enabled",),
      # Like CC-1 it acts only inside the fact gate, so it meets every switch the gate meets. In the local set the gate
      # holds every shot, so this flip and its pairs equal the gate's footprint and reach no on-path; the on-paths are
      # tested in tests/test_rc4_slice4_render_contract_jobs.py, the off paths in test_rc4_render_contract_off_baseline.
      # CC-1 and CC-2 act inside the gate too, so the clip's reads meet theirs.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_picture_pins_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_record_voices_enabled", "rc4_request_record_enabled",
                 "rc4_video_request_keyframes_enabled")),
    # Production overhaul (2026-12-18): the shot contract acts only inside the fact gate's shot check, so like CC-1 it
    # meets every switch the gate meets; in the local set the gate holds every shot, so the flip and its pairs equal the
    # gate's footprint and reach no on-path. On and off: tests/test_rc4_shot_contract.py.
    S("rc4_shot_contract_enabled", "C", "Shot contract: with the fact gate, a shot whose instructions contradict each "
      "other (two moments for one person, a door kept closed while people meet through it, a start already out of "
      "date, a door swung against the approved place, a person in frame sent no picture) is held before any paid draw",
      needs=("rc4_fact_gate_enabled",),
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled",
                 "rc4_first_frame_voiced_enabled", "rc4_picture_pins_enabled", "rc4_rc3_reference_roles_enabled",
                 "rc4_record_voices_enabled", "rc4_render_contract_enabled", "rc4_request_record_enabled",
                 "rc4_video_request_keyframes_enabled", "rc4_visual_facts_enabled")),
    S("rc4_visual_facts_enabled", "C", "Fact authority Slice 5 (with CC-9's hair anchors): each keyframe drawn through "
      "the render contract is checked against it (door swing and hinge, camera angle, approved hair, invented doors, "
      "windows, archways, leaves and wall finishes) and redrawn with corrections when a calibrated kind fails, then "
      "left to the owner; the solver keeps a camera within 40° down; a clip starts only from a keyframe that passed",
      needs=("rc4_fact_gate_enabled", "rc4_render_contract_enabled"),
      # Like Slice 4 it acts only inside the fact gate and the contract, so it meets every switch they meet. In the
      # local set the gate holds every shot, so this flip and its pairs equal the gate's footprint (its needs turn the
      # gate on) and reach no on-path of its own; the on-paths are tested in
      # tests/test_rc4_slice5_visual_facts.py, the off paths in tests/test_rc4_slice5_visual_facts_off_baseline.py. Its
      # hair questions read C-06's approved looks; its redraw is Batch 6's redraw job, next to Batch 6's own check. It
      # meets CC-13 (rc4_first_frame_voiced_enabled), the hands-off door (rc3_door_hands_off_enabled) and CC-5/CC-12
      # (rc4_age_variants_enabled) on the clip submit, which each of them changes as the gate does.
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc3_visual_qa_enabled", "rc3_qa_calibration_enabled", "rc4_approved_crops_enabled",
                 "rc4_age_variants_enabled", "rc4_approved_look_text_enabled", "rc4_fact_gate_enabled",
                 "rc4_first_frame_voiced_enabled", "rc4_picture_pins_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_record_voices_enabled", "rc4_render_contract_enabled",
                 "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled")),
    S("rc4_fact_sync_enabled", "C", "Fact authority Slice 6: what was made from an older approved version is listed as "
      "stale with its reasons (05 frames, keyframes, clips with their voices, cuts); the cut refuses a stale or "
      "unchecked take, a stale cut cannot be accepted as the final video, a 05 frame can be brought up to date at $0; "
      "redraws are only offered",
      needs=("rc4_fact_gate_enabled",),
      # It changes no request: it reads what the gate, the contract, CC-3 and the Voice Bible record, refuses at the cut
      # (not driven here) and copies a draw's gate record into its history entry. Its flip turns the gate on (``needs``),
      # so the flip and its pairs equal the gate's footprint. The on-paths are tested in
      # tests/test_rc4_slice6_fact_sync.py and tests/test_rc4_slice6_fact_sync_jobs.py, the off paths in
      # tests/test_rc4_slice6_fact_sync_off_baseline.py. Through the gate it meets every switch the gate meets, as Slices
      # 4 and 5 do (declared below so each pair is recorded).
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled",
                 "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled", "rc4_approved_crops_enabled",
                 "rc4_fact_gate_enabled", "rc4_first_frame_voiced_enabled", "rc4_picture_pins_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_record_voices_enabled", "rc4_render_contract_enabled",
                 "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled", "rc4_visual_facts_enabled")),
    S("rc4_cast_context_enabled", "CC", "CC-4: keyframes, storyboards (05), video plans (06), clips, their visual QA "
      "checks and the clip's voices store a cast context (profile, digest, versions) of what each was sent; the job's "
      "one-package memo opens with it or with CC-6, CC-7 or CC-11 (Phase B review M-3)",
      # Phase B review L-8: it records for 05 through the planning switch, for 06 through CC-6, for QA through D-04 and
      # C-06, and for the voices through CC-7; it labels as CC-11 sent. NOT_REACHED here (it changes no request).
      interacts=("rc3_step3_planning_enabled", "rc4_approved_look_text_enabled", "rc4_record_check_questions_enabled",
                 "rc4_record_names_enabled", "rc4_record_voices_enabled", "rc4_video_plan_look_enabled")),
    S("rc4_cast_integrity_enabled", "CC", "CC-8: a keyframe's references, identity crops and cast context travel with "
      "its picture into history and back on a restore; with the shot spec, no sheet of someone staging does not place "
      "in the shot is sent (slice 2)", needs=("rc3_reference_integrity_enabled", "rc3_shot_spec_enabled")),
    S("rc4_record_names_enabled", "CC", "CC-11: the reference labels of one person's pictures at two ages say which age, "
      "from the approved Step 3 record (names and prompt text unchanged)",
      # Phase B review L-8: its age words meet CC-2's crop labels and CC-7's native voice labels. NOT_REACHED here.
      interacts=("rc4_approved_crops_enabled", "rc4_record_voices_enabled")),
    S("rc4_video_plan_look_enabled", "CC", "CC-6: the video plan (06) describes each character by its approved Step 3 look "
      "(C-12's words) in place of the Korean sheet description; asset IDs unchanged",
      needs=("rc4_step3_staleness_enabled",)),
    S("rc4_trait_classes_enabled", "CC", "CC-5: with C-06's approved look text, each character's LOOK line is said in two "
      "lines by trait class (identity: anchors then state anchors; what they wear); the same words",
      # It acts only where C-06 found an approved look, so it needs C-06 and what C-06 needs.
      needs=("rc4_approved_look_text_enabled", "rc3_scene_graph_enabled", "rc3_sheet_look_enabled")),
    S("rc4_step3_outfit_states_enabled", "CC", "CC-5 (D-CC-1): the Step 3 page may add outfits to an age (each approved on "
      "its own) and the server refuses to approve a version that lacks a field a drawing needs",
      needs=("rc3_step3_foundation_enabled", "rc3_step3_records_enabled")),
    S("rc4_age_variants_enabled", "CC", "CC-12 (D-CC-2): one person at two ages is one identity from the approved record: "
      "the cast context carries each variant's base and shared anchors, its sheet is anchored on the base state's "
      "approved face crop, findings compare by record, and its keyframe adds the base face when the budget allows",
      needs=("rc3_step3_foundation_enabled", "rc3_step3_records_enabled", "rc3_identity_assets_enabled",
             "rc4_fact_gate_enabled", "rc4_picture_pins_enabled", "rc4_approved_crops_enabled"),
      # Like CC-1 and CC-2 its keyframe path acts only inside the fact gate with pins and approved crops, so it meets every
      # switch they meet, they and the render contract included; in the local set the gate holds every shot, so the flip
      # and its pairs equal their footprint and reach no on-path (byte-identical off only). The on-paths are tested in
      # tests/test_rc4_cc12_age_variants.py.
      # CC-13's flip turns first-frame mode on, and the hands-off door flip turns S2-A's blocking wording on, so with this
      # flip each changes every silent clip draw (no shared code).
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_first_frame_voiced_enabled",
                 "rc4_picture_pins_enabled", "rc4_rc3_reference_roles_enabled", "rc4_record_voices_enabled",
                 "rc4_render_contract_enabled", "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled")),
    S("rc4_first_frame_voiced_enabled", "CC", "CC-13 (D-CC-3): in first-frame mode a voiced shot also opens on its "
      "approved keyframe, sent with no reference audio; the approved voice is laid afterwards by a queued re-voice, and "
      "the cut refuses the render until then",
      needs=("rc3_first_frame_mode_enabled", "rc3_revoice_enabled"),
      # It decides the voiced clips' mode and voices with CC-7 (the voice gate and the record recorded on the mark). Its
      # flip turns first-frame mode on (``needs``), so it changes every clip submit, as the switches below do; on this
      # episode's local set its own part (no voice reference in first-frame mode) is reached only where a voice
      # reference would be made. The on-paths are tested in tests/test_rc4_cc13_first_frame_voice.py, the off path
      # against the base in tests/test_rc4_cc13_off_baseline.py.
      interacts=("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_picture_pins_enabled",
                 "rc4_record_voices_enabled", "rc4_render_contract_enabled", "rc4_request_record_enabled")),
    S("rc4_identity_drift_enabled", "CC", "CC-10 (G-20): a shadow identity drift metric; after a keyframe is kept, each "
      "person sent a face crop is found in it by the identity crop call, embedded and compared with that crop; the "
      "frame records identityScore and never blocks, redraws or gates",
      needs=("rc3_identity_assets_enabled",)),
    S("rc4_beat_shot_allocation_enabled", "C", "OpenAI migration Stream C: 03 and its editor get beat_plan (seconds, "
      "shots and lengths per scene by beat importance, before/now/next/why per shot, the climax); Step 6 sizes, fills "
      "and trims shots from the direction's beatAllocation, minor first, never the climax or resolution"),
    S("rc4_continuity_checks_enabled", "C", "OpenAI migration Stream C: 03 and its editor get story_continuity "
      "(knowledge timeline, emotion per beat, scene transitions, setups); the direction records continuity warnings"),
    S("rc4_narrative_plan_enabled", "B", "OpenAI migration Stream B: the script job reads the whole story after 01 and "
      "plans how to tell it in the chosen length (narrative analysis, one repair, stored on the run); 02 follows the plan "
      "and the script is checked against it, warn-only"),
    S("rc4_script_scene_rules_enabled", "B", "01, 02 and 07 get three rules the PD's edit of 2026-12-21 no longer says: places and times "
      "kept apart, spoken words as dialogue beats, the script written to its last required result"),
    S("rc3_place_plan_enabled", "C", "Place plan: the script's places worked out as world records; directing, staging, "
      "keyframes and their checks read them",  # the episode has no stored plan: reached only by the line of every picture
      interacts=(*_DRAWN_WITH_THE_PLAN, "rc3_room_check_enabled", "rc4_shot_agreement_enabled")),
    S("rc3_story_reasoning_enabled", "C", "Production overhaul: after Direction, one Gemini 4 Neon review of the whole "
      "plan lists material story problems with the stage that caused them; stored on the direction, warn-only"),
    S("rc4_qa_story_severity_enabled", "C", "Production overhaul: the keyframe and clip checks grade each finding by how "
      "much it breaks the story (critical/major/minor), apart from picture notes; no automatic redraw when the cause is "
      "upstream"),
    S("rc4_cast_gate_enabled", "C", "Audit G1a: with the fact gate off, a shot whose person is not approved, or whose "
      "sheet shows another version of them, is held before 05 and before its keyframe is paid for"),
    S("rc4_source_approvals_enabled", "C", "Owner 2026-12-19: with the people's check on, a shot is held while a place or an "
      "object in it waits for the person's approval in Step 3, and each shot lists what its picture is made from"),
    S("rc4_shot_intent_enabled", "C", "Audit G5: 05 is sent shot_intent (the moments that must land, their effect, the "
      "scene's tension, what not to show yet) from the reading Direction already wrote"),
    S("rc3_story_repair_enabled", "C", "Audit G6: with the story review and the editor pass on, the review runs before "
      "staging and what Direction itself got wrong goes to the editor once more"),
    # Steps 6-7 audit (2026-12-19): the video as one whole.
    S("rc4_native_line_wording_enabled", "C", "Steps 6-7 audit: the clip says whose mouth moves for each line (a person in "
      "the picture, a voice-over, someone out of the picture), and 06's own copy of the line is taken out",
      # It words the line part of every voiced clip submit, which each of these changes elsewhere.
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled",
                 "rc4_first_frame_voiced_enabled", "rc4_picture_pins_enabled", "rc4_render_contract_enabled",
                 "rc4_request_record_enabled", "rc4_shot_contract_enabled", "rc4_visual_facts_enabled",
                 "rc4_revoice_layers_enabled")),
    S("rc4_revoice_layers_enabled", "C", "Steps 6-7 audit: the voice step after the render also lays voice-overs and lines "
      "of people out of the picture, and covers clips drawn from their references",
      needs=("rc3_dialogue_director_enabled", "rc3_first_frame_mode_enabled", "rc4_first_frame_voiced_enabled",
             "rc3_revoice_enabled"),
      # Its flip turns first-frame mode on (``needs``), so it changes every clip submit, as CC-13's does.
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled",
                 "rc4_first_frame_voiced_enabled", "rc4_picture_pins_enabled", "rc4_render_contract_enabled",
                 "rc4_request_record_enabled", "rc4_shot_contract_enabled", "rc4_visual_facts_enabled")),
    S("rc4_cut_audio_joins_enabled", "C", "Steps 6-7 audit: in the final cut every join has a short sound fade, speaking "
      "clips are brought to one loudness, and a clip's own background steps back under a shared scene sound"),
    S("rc4_scene_joins_enabled", "C", "Steps 6-7 audit: two scenes meet by where and when they play (plain cut, 0.3 s dip, "
      "0.6 s for a dream) and one background sound crosses over into the next",
      needs=("rc3_transitions_enabled", "rc3_scene_graph_enabled")),
    S("rc4_on_screen_length_enabled", "C", "Steps 6-7 audit: a glance nobody speaks in is planned at about 2.5 s on "
      "screen while its clip is rendered at 4 s; the planner counts the seconds on screen",
      needs=("rc3_duration_planner_enabled", "rc3_transitions_enabled", "rc3_scene_graph_enabled"),
      interacts=("rc4_age_variants_enabled", "rc4_approved_crops_enabled", "rc4_fact_gate_enabled",
                 "rc4_fact_sync_enabled", "rc4_picture_pins_enabled", "rc4_render_contract_enabled",
                 "rc4_shot_contract_enabled", "rc4_video_request_keyframes_enabled", "rc4_visual_facts_enabled")),
    S("rc4_chain_match_enabled", "C", "Steps 6-7 audit: a continued shot opens on the last picture of the clip before "
      "only while it still looks like the shot's approved picture",
      needs=("rc3_first_frame_mode_enabled", "rc3_transitions_enabled", "rc3_scene_graph_enabled"),
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled",
                 "rc4_first_frame_voiced_enabled", "rc4_native_line_wording_enabled", "rc4_picture_pins_enabled",
                 "rc4_render_contract_enabled", "rc4_request_record_enabled", "rc4_revoice_layers_enabled",
                 "rc4_shot_contract_enabled", "rc4_visual_facts_enabled")),
    S("rc4_music_scene_times_enabled", "C", "Steps 6-7 audit: the music track's brief is told when each scene plays"),
    S("rc4_story_in_clips_enabled", "C", "Step 6 story audit: a clip is asked for in the approved Direction's own words, its "
      "picture leaves out what only comes in during the shot, and a clip whose picture is ahead of them is stopped",
      # It adds a block to the 06 request, which each of these changes elsewhere. The episode's shots have no opening words,
      # so its clip submits are unchanged: tests/test_rc4_clip_story.py. The check of a clip that speaks is not asked for
      # closed mouths, and the checks of a picture and of a clip hold a face against the approved acting (2026-12-19).
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled",
                 "rc4_age_variants_enabled", "rc4_approved_crops_enabled", "rc4_fact_gate_enabled",
                 "rc4_fact_sync_enabled", "rc4_on_screen_length_enabled", "rc4_picture_pins_enabled",
                 "rc4_render_contract_enabled", "rc4_request_record_enabled", "rc4_shot_contract_enabled",
                 "rc4_video_request_keyframes_enabled", "rc4_visual_facts_enabled")),
    S("rc4_end_picture_enabled", "C", "Step 6 story audit: where somebody comes in during a shot or stops a door in it, the "
      "picture the approved ending describes is drawn and checked first and sent as the clip's last frame (acts only with "
      "rc4_story_in_clips_enabled and rc3_first_frame_mode_enabled)"),
    S("rc4_close_look_enabled", "C", "Step 6 story audit: a drawn keyframe and a clip's last picture are looked at enlarged where "
      "hands are and where solid things meet, and what is drawn wrong is put right in the same picture",
      # It adds one sentence on hands to the keyframe's request, which each of these changes elsewhere.
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_clip_joins_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled",
                 "rc4_picture_pins_enabled", "rc4_rc3_reference_roles_enabled", "rc4_render_contract_enabled",
                 "rc4_request_record_enabled", "rc4_shot_contract_enabled", "rc4_story_in_clips_enabled",
                 "rc4_visual_facts_enabled")),
    S("rc4_shot_agreement_enabled", "C", "Story check 2026-12-19: one truth per shot: the approved words decide who is in the "
      "picture, where, and how the door stands; the storyboard shows those words; a hidden face is said and asked; a keyframe "
      "that still breaks the story stops the shots after it", needs=("rc3_place_plan_enabled",),
      interacts=_DRAWN_WITH_THE_PLAN),
    S("rc4_shot_record_enabled", "C", "Prompt optimization Slice 1: one structured record per shot kept on the Direction, with "
      "where its words and staging differ; shadow only, nothing reads it", needs=("rc3_scene_graph_enabled",),
      interacts=("rc4_shot_agreement_enabled",)),
    S("rc4_shot_record_v2_enabled", "C", "Shot record v2: the shot as the keyframe and clip workers resolve it (edits, the "
      "agreement, camera stands, the first frame, hidden faces, the place plan), with each value's source and staleness, "
      "kept apart from version 1; shadow only, nothing reads it", needs=("rc3_scene_graph_enabled",),
      interacts=("rc4_shot_agreement_enabled", "rc3_place_plan_enabled", "rc3_world_model_enabled")),
    S("rc4_clip_joins_enabled", "C", "Step 6 story audit: clips that follow each other at the same place and time belong "
      "together whatever the scene number, and the finished clip is compared with the one before",
      needs=("rc3_scene_graph_enabled", "rc3_transitions_enabled"),
      # A keyframe is also sent the first picture of the film that shows a worn or held thing Step 3 made no picture of
      # (``rc4_object_look``, 2026-12-19), which each of these changes elsewhere.
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled", "rc4_picture_pins_enabled",
                 "rc4_rc3_reference_roles_enabled", "rc4_render_contract_enabled", "rc4_request_record_enabled",
                 "rc4_shot_contract_enabled", "rc4_visual_facts_enabled")),
    S("rc4_story_music_enabled", "C", "Step 6 story audit: the music follows the approved tension and sound notes: scenes "
      "that go straight on share one piece that changes with them, and it stops where the direction asks for silence"),
    S("rc4_music_per_clip_enabled", "C", "Owner review 2026-12-21: the music has a part for every clip, read with more words, "
      "is asked to follow the picture, and steps back only to half under a line", needs=("rc4_story_music_enabled",)),
    S("rc4_music_sections_enabled", "C", "Owner 2026-12-31: the music is directed by sections of the story, only from what a note "
      "says of the music, peaks where a moment must land, and is silent at the line or moment the note says",
      needs=("rc4_story_music_enabled",)),
    S("rc4_music_songs_enabled", "C", "Owner 2026-12-31: the cut's own music is several pieces, a new one where the scene changes "
      "or after a long silence if another kind of music is wanted there", needs=("rc4_music_sections_enabled",)),
    S("rc4_final_mix_enabled", "C", "Owner 2026-12-31: the cut's last mix: every line measured and brought to one loudness, the "
      "music, the place and the effects a set distance under the voices, and the film at one target whoever made its music"),
    S("rc4_music_theme_enabled", "C", "Owner 2026-12-31: one theme through the songs of a cut: the others are made with a piece of the home song to "
      "listen to", needs=("rc4_music_songs_enabled",)),
    S("rc4_music_feelings_enabled", "C", "Owner 2027-01-01: the music follows what the viewer should feel: a text call names each shot's feeling, "
      "and each feeling has its own music", needs=("rc4_music_songs_enabled",)),
    S("rc4_sound_plan_enabled", "C", "Owner 2026-12-31: one plan of what is heard: the sounds a note or an action names are found in "
      "the finished clip and made clear, or made where the clip is silent; the clip check is asked when a blow happens",
      needs=("rc4_final_mix_enabled", "rc4_music_sections_enabled", "rc3_sound_bed_enabled")),
    S("rc3_room_check_enabled", "C", "Step 3: a drawn picture of a planned place is looked at against its plan, drawn again "
      "once when a thing that matters is wrong, and its card says how it stands", needs=("rc3_place_plan_enabled",),
      interacts=(*_DRAWN_WITH_THE_PLAN, "rc4_shot_agreement_enabled")),
    S("rc4_first_viewer_enabled", "C", "Step 6 story audit: on a person's press a finished cut is watched by a viewer who "
      "is told nothing of the story, and what they understood is compared with the approved one; it only informs"),
    S("rc4_mouth_voice_enabled", "C", "Owner review 2026-12-20: every mouth in the picture speaks with its approved voice on "
      "its own mouth's timing: two speakers are voiced together, a near warp is kept, a laid line starts at its mouth and "
      "ends inside the clip"),
    S("rc4_inner_cut_trim_enabled", "C", "Owner review 2026-12-20: the final cut keeps the one uncut part of a clip the video "
      "model cut inside, when that part holds every line"),
    S("rc4_child_voice_enabled", "C", "Owner review 2026-12-20: a young child or a pre-teen is never approved with a "
      "ready-made (adult) voice; the Voice Bible asks for a voice designed for that age, and says so in the design"),
    S("rc4_clip_review_words_enabled", "C", "Owner review of clips 3-3, 3-4, 3-5 2026-12-20: the long clip text says each door "
      "by its look and size, that it is the only door and swings once, that a push shut from the pull side is a pull, and "
      "that only the speaker's lips move",
      # The lips line is added to every voiced clip's request, which each of these changes elsewhere.
      interacts=("rc3_door_hands_off_enabled", "rc3_handoff_carry_enabled", "rc3_keyframe_gate_warn_enabled",
                 "rc3_step45_consistency_enabled", "rc3_step5_request_fixes_enabled", "rc4_age_variants_enabled",
                 "rc4_approved_crops_enabled", "rc4_chain_match_enabled", "rc4_fact_gate_enabled", "rc4_fact_sync_enabled",
                 "rc4_first_frame_voiced_enabled", "rc4_native_line_wording_enabled", "rc4_picture_pins_enabled",
                 "rc4_render_contract_enabled", "rc4_request_record_enabled", "rc4_revoice_layers_enabled",
                 "rc4_shot_contract_enabled", "rc4_visual_facts_enabled")),
    S("rc4_light_check_enabled", "C", "Owner review of clip 1-2 2026-12-20: the free clip checks also measure the picture's "
      "brightness and flag a sudden flicker of the light (warn-only)"),
    S("rc4_own_voice_duck_enabled", "C", "Owner review 2026-12-20 (\"suara double\"): under a re-voiced line the render's own "
      "track is turned down a little before and after the words heard, and wherever it holds a voice"),
    S("rc4_action_time_enabled", "C", "Owner review of clip 3-1 2026-12-20: a dialogue shot's planned length also holds "
      "what is done in it before its line (2 s per action beat), so the line is not cut off by the clip's end",
      needs=("rc3_duration_planner_enabled",)),
    S("rc4_clip_place_drawn_enabled", "C", "Owner review of clips 3-3, 3-4 2026-12-20: a clip that starts from its first picture "
      "is also told the PLACE list that picture was drawn from, and that all of it stays while the camera moves"),
    S("rc4_clip_out_of_picture_enabled", "C", "Research 2026-12-30: in a shot with a door that uncovers nothing new, a clip is not told "
      "by name of what its first picture does not show, only that more of the same place comes into view",
      needs=("rc4_clip_place_drawn_enabled",)),
    S("rc4_clip_sleeve_words_enabled", "C", "Research 2026-12-30: a short sleeve worn under a garment with sleeves is not named in a "
      "clip's clothes, so it is not drawn over the outer sleeve"),
    S("rc4_line_acting_enabled", "C", "Owner 2026-12-31: each line is voiced as its own approved acting note says, the second "
      "speaker's too, and out of breath ends after two shots", needs=("rc3_voice_performance_enabled",),
      interacts=("rc4_age_variants_enabled", "rc4_approved_crops_enabled", "rc4_fact_gate_enabled",
                 "rc4_fact_sync_enabled", "rc4_picture_pins_enabled", "rc4_render_contract_enabled",
                 "rc4_shot_contract_enabled", "rc4_visual_facts_enabled")),
    S("rc4_voice_melody_enabled", "C", "Owner review of 1-4, 2027-01-01: a line's voice goes up and moves as its feeling asks, and "
      "the best of up to three takes is used", needs=("rc4_line_acting_enabled",),
      interacts=("rc4_age_variants_enabled", "rc4_approved_crops_enabled", "rc4_fact_gate_enabled",
                 "rc4_fact_sync_enabled", "rc4_line_acting_enabled", "rc4_picture_pins_enabled",
                 "rc4_render_contract_enabled", "rc4_shot_contract_enabled", "rc4_visual_facts_enabled")),
    S("rc4_end_picture_long_enabled", "C", "Owner review of clips 3-3, 3-4, 3-8 2026-12-20: a clip of 10 s or more is also sent a "
      "last picture drawn from its first, so its room is held at both ends", needs=("rc4_end_picture_enabled",)),
    S("rc4_auto_remake_enabled", "C", "Owner decision 2026-12-20: a finished clip that cuts to another view partway through, or "
      "whose room changes, is made once more by the same job; the second take is kept"),
    S("rc4_end_picture_closer_enabled", "C", "Owner review of clip 3-4 2026-12-20: where the approved camera moves closer, the "
      "drawn last picture is cut closer around what it moves to before it is checked", needs=("rc4_end_picture_enabled",)),
    S("rc4_backlight_words_enabled", "C", "Owner review of clip 1-2 2026-12-20: where the approved words name a backlight, the "
      "clip is told it is glare around the person, and that the picture's brightness never flickers"),
    S("rc4_compact_prompt_enabled", "C", "Seedance research 2026-12-20: a first-frame clip is sent a short, single-language "
      "text built from the same approved facts, with the size and look of the place's doors; the long text is kept beside it"),
    S("rc4_door_in_picture_enabled", "C", "Seedance research P3 2026-12-20: a door that moves, is held or has somebody on each "
      "side of it is in the shot's first picture; a camera in its doorway is planned again, and the check asks for it"),
    S("rc3_video_storyboard_enabled", "C", "#1186: a project may fill its storyboard, video and final cut steps from one "
      "uploaded video; no model request reads it"),
)


# Review M-3: the switches whose flip changes no driven request on this episode. An empty footprint means **not
# reached**, never "no effect": the matrix drives the text-stage builders as S3-008 builds them (calls 01, 02, 03, 05,
# not their handlers), keyframe draws and redraws, the 06 video request and clip submits (silent, and voiced: since
# #1080 a voiced clip is Seedance's native audio, so it is driven to its submit). It does not drive sheet requests, the text-stage and direction-reading handlers, dispatch gates above
# the handlers, speech alignment, voice design, music, sound bed, assembly or the runtime. A switch moves out of this
# list when a driven request starts to read it; a new switch with an empty footprint is added here.
# ``test_the_switches_no_driven_request_reaches_are_declared`` keeps this list equal to the golden.
NOT_REACHED: frozenset[str] = frozenset({
    # Stream C (2026-12-17): both read the run's narrative plan in the direction handler (not driven) and act only when
    # one is stored; the 06 request reads rc4_beat_shot_allocation_enabled but only acts on a direction that stored a
    # beatAllocation, which the matrix's episode does not have. Off-baseline and on: tests/test_rc4_beat_allocation.py
    # and tests/test_rc4_continuity.py.
    "rc4_beat_shot_allocation_enabled",
    "rc4_continuity_checks_enabled",
    # Prompt optimization Slice 1 (2026-12-21): the shot record is built in the direction handler and the approval route
    # (neither driven) and nothing reads it. On and off: tests/test_rc4_shot_record.py.
    "rc4_shot_record_enabled",
    # Shot record v2 (2026-12-21): refreshed after the direction handler, the approval and storyboard routes and the
    # storyboard handler (none driven), in the background; nothing reads it. On and off: tests/test_rc4_shot_record_v2*.py.
    "rc4_shot_record_v2_enabled",
    "rc3_abilities_enabled",
    "rc3_alignment_enabled",
    "rc3_assembly_enabled",
    "rc3_audio_qa_enabled",
    "rc3_background_binding_check_enabled",
    "rc3_candidates_enabled",
    "rc3_carry_forward_enabled",
    "rc3_clip_checks_enabled",
    "rc3_clip_reuse_enabled",
    "rc3_closed_mouth_fallback_enabled",
    "rc3_constrained_staging_enabled",
    "rc3_constrained_staging_v4_enabled",
    "rc3_dialogue_1030_enabled",
    "rc3_dialogue_director_enabled",
    "rc3_door_model_v2_enabled",
    "rc3_durable_runtime_enabled",
    "rc3_enabled",
    "rc3_evidence_fixes_enabled",
    "rc3_export_contract_enabled",
    "rc3_fidelity_contract_enabled",
    "rc3_frame_refs_in_clip_enabled",
    "rc3_jl_cuts_enabled",
    "rc3_line_paragraphs_enabled",
    "rc3_master_loudness_enabled",
    "rc3_nuance_path_enabled",
    "rc3_per_shot_currency_enabled",
    "rc3_progress_enabled",
    "rc3_provider_readiness_enabled",
    "rc3_reference_integrity_enabled",
    "rc3_relationships_enabled",
    "rc3_review_override_enabled",
    "rc3_revoice_enabled",
    "rc3_scene_state_enabled",
    "rc3_series_assets_enabled",
    "rc3_series_canon_enabled",
    "rc3_series_voices_enabled",
    "rc3_sound_bed_enabled",
    "rc3_source_binding_enabled",
    "rc3_source_checks_enabled",
    "rc3_span_tagging_enabled",
    "rc3_staging_guard_enabled",
    "rc3_state_refs_enabled",
    "rc3_state_v2_readers_enabled",
    "rc3_step3_foundation_enabled",
    "rc3_step3_records_enabled",
    "rc3_step3_sheet_pin_enforcement_enabled",
    "rc3_step3_sheet_prompt_guard_enabled",
    "rc3_story_timeline_enabled",
    "rc3_throughput_enabled",
    "rc3_timeline_state_enabled",
    "rc3_transitions_enabled",
    "rc3_voice_design_enabled",
    "rc3_voice_identity_enabled",
    "rc3_voice_stages_enabled",
    "rc3_voiceover_enabled",
    "rc3_world_checks_enabled",
    "rc3_world_state_enabled",
    # The world model: the episode has no approved world record, so every draw is the switched-off one (fail-open).
    "rc3_world_guide_enabled",
    "rc3_world_model_enabled",
    "rc3_zone_views_enabled",
    "rc4_adaptation_rules_enabled",
    # C-05: reached by every keyframe draw and clip submit, but its seam asks K-4b only for an opted-in project and K-4b
    # answers None today (K4B-Q1), so no request changes. Its on requests are
    # tests/test_rc4_render_c05_approved_room.py; off, seam None and K-4b wired, tests/test_rc4_render_c05_room_off.py.
    # It leaves this list when a record can state the Bible-faced convention.
    "rc4_approved_room_text_enabled",
    "rc4_clip_keyframe_refs_enabled",
    # C-07: reached by every keyframe draw and clip submit, but it only records (renderPins) and changes no request, on
    # or off; with the Step 3 records switch off (the matrix's local set) it reads nothing either. Its on behaviour is
    # tests/test_rc4_render_c07_pins.py; off, gate closed, wired and broken, tests/test_rc4_render_c07_pins_off.py.
    "rc4_render_pins_enabled",
    # CC-3: read by the job creators, the Direction approval route and the carry-over (none driven here), and it reads only
    # through the Step 3 package's gate, which the matrix's local set keeps closed, so no request changes. Its on and off
    # behaviour is tests/test_rc4_cc3_step3_staleness.py.
    "rc4_step3_staleness_enabled",
    # CC-10: it changes no request. After a keyframe is kept it records an identity score (its own crop and embedding
    # calls, which change nothing the draw sent); the matrix records the draws' requests, not that shadow score. Its on and
    # off behaviour is tests/test_rc4_cc10_identity_drift.py.
    "rc4_identity_drift_enabled",
    # CC-6: reached by the 06 request, but it reads only through the Step 3 package's gate, which the matrix's local set
    # keeps closed (no opted-in project), so 06 is sent the sheet descriptions as before. Its on and off requests are
    # tests/test_rc4_cc6_video_plan_look.py. It leaves this list when a project is opted in to the Step 3 records.
    "rc4_video_plan_look_enabled",
    # CC-11: reached by every keyframe draw and clip submit, but it reads only through the Step 3 package's gate, which
    # the matrix's local set keeps closed, so no name or label changes. Its on and off behaviour is
    # tests/test_rc4_cc11_record_names.py. It leaves this list when a project is opted in to the Step 3 records.
    "rc4_record_names_enabled",
    # C-06: reached where a keyframe or clip builds a LOOK block, but it reads only through the Step 3 package's gate,
    # which the matrix's local set keeps closed (the Step 3 records switch off), so no request changes. Its on requests
    # are tests/test_rc4_render_c06_approved_look.py; off, gate closed, wired and broken,
    # tests/test_rc4_render_c06_look_off.py. It leaves this list when a project is opted in to the Step 3 records.
    "rc4_approved_look_text_enabled",
    # C-12: no backend request reads it. It gates the route GET /rc4-sheet-looks (which answers only after the Step 3
    # gate, kept closed by the matrix's local set) and the page's ``sheetFromRecord``; the sheet request is built on the
    # page. Its on answers are tests/test_rc4_sheet_from_record.py; its route, tests/test_rc4_sheet_looks_route.py; the
    # page's draws, off and on, src/components/Mithril/Rc3Script/hooks/useRc3Sheets.c12Off.test.ts.
    "rc4_sheet_from_record_enabled",
    # E-02: read by the 03 handler, which the matrix does not drive (S3-008 builds 03 from direction_payload alone).
    # Its on and off requests are tests/test_rc4_direction_source.py and tests/test_rc4_direction_source_off.py.
    "rc4_direction_source_paragraphs_enabled",
    # SC-2 / E-01: read by the 03 handler's staging pass on the v4 path, which the matrix does not drive (as
    # rc3_constrained_staging_v4_enabled). Its off requests are tests/test_rc3_sc2_staging_off_baseline.py; on, off the
    # v4 path and the engine's view of the rules, tests/test_rc3_blocking_wiring.py.
    "rc3_blocking_prompt_enabled",
    # Spatial ownership, stage 2: read by the same staging pass on the same path. Its off requests are the same baseline;
    # on, tests/test_rc3_first_picture.py.
    "rc3_staging_first_picture_enabled",
    # Spatial ownership, stage 2F: read by the handlers, but it compares only a Direction that has the record, which the
    # matrix's episodes do not; no request changes. On and off: tests/test_rc4_staging_versions.py.
    "rc4_staging_versions_enabled",
    # Asks a person and holds an approval: no request to a model.
    "rc4_position_review_enabled",
    # Its one request is made by its own task, on a person's press, which the matrix does not drive: tests/test_rc4_scene_restage.py.
    "rc4_scene_restage_enabled",
    # The same task and press: tests/test_rc4_direction_rewrite.py.
    "rc4_direction_rewrite_enabled",
    # And again: tests/test_rc4_scene_split.py.
    "rc4_scene_split_enabled",
    # Spatial ownership, stage 5: it acts only on a Direction with stage 3's positions, which the matrix's episodes do not have.
    # Its requests are tests/test_rc4_approved_picture.py.
    "rc4_picture_from_approved_enabled",
    # Stage 6: only with the one above, and for a picture drawn so. Its texts are tests/test_rc4_approved_clip.py.
    "rc4_clip_from_approved_enabled",
    # Spatial ownership, stage 3: read by the 03 handler, which the matrix does not drive. Its off and on requests are
    # tests/test_rc4_direction_positions.py.
    "rc4_direction_positions_enabled",
    # Read by the same handler, on the v4 path with those positions. Its off and on requests are tests/test_rc4_position_names.py.
    "rc4_position_names_enabled",
    # E-04: read by the 03 handler (03 and its staging pass) and the 05 handler, which the matrix does not drive, and only
    # through the Step 3 package's gate, which the local set keeps closed. Its off requests are
    # tests/test_rc4_e04_planning_off_baseline.py; on, tests/test_rc4_e04_planning.py.
    "rc3_step3_planning_enabled",
    # D-04: reached by every keyframe and clip check, but it reads only through the Step 3 package's gate (C-06's reader,
    # C-07's package_for), which the matrix's local set keeps closed, so no check question and no request changes. Its on
    # questions are tests/test_rc4_d04_record_questions.py; off, gate closed, wired and broken,
    # tests/test_rc4_d04_record_questions_off_baseline.py. It leaves this list when a project is opted in.
    "rc4_record_check_questions_enabled",
    "rc4_hidden_face_rules_enabled",
    "rc4_room_records_enabled",
    # CC-4: its memo is opened by app/workers/tasks.py, which the matrix does not drive; its castContext is written only
    # with a finished keyframe or clip (which the local set holds before), with 05's Step 3 looks (the planning switch,
    # off in the local set) and with CC-6's 06 looks (off in the local set). On: tests/test_rc4_cc4_cast_context.py.
    "rc4_cast_context_enabled",
    # CC-8: slice 1 is reached only by a redraw over an earlier picture (its history entry) and by the restore route,
    # which the matrix does not drive. Slice 2 is reached by every keyframe draw with the shot spec, but the local set's
    # storyboard names only people staging places in each shot, so no sheet is dropped and no request changes. On:
    # tests/test_rc4_cc8_cast_integrity.py and tests/test_rc4_cc8_strict_cast.py.
    "rc4_cast_integrity_enabled",
    # CC-5: reached where a keyframe or clip builds a LOOK block with C-06's approved looks, but those read only through
    # the Step 3 package's gate, which the matrix's local set keeps closed, so no look is found and no line changes. On:
    # tests/test_rc4_cc5_trait_classes.py (the keyframe and clip on C-06's real package).
    "rc4_trait_classes_enabled",
    # CC-5: read only by the Step 3 record routes and the config (the page), which the matrix does not drive. On and off:
    # tests/test_rc4_cc5_trait_classes.py and Step3CharacterRecords.outfits.test.tsx.
    "rc4_step3_outfit_states_enabled",
    # #1121: read only by the page, through the config answer; no backend request reads it. Its test is
    # tests/test_rc3_background_set_text_switch.py.
    "rc3_background_set_text_enabled",
    # Stream B (2026-12-17): read only by the script job's handler (rc3_script_generation._narrative_plan), which the
    # matrix does not drive; the 02 request the matrix builds from recorded inputs has no plan, so it is unchanged. Off
    # and on: tests/test_rc4_narrative_step2.py (the 02 request byte-identical off; the plan, its template and the
    # check on).
    "rc4_narrative_plan_enabled",
    # The three script rules (2026-12-28): added by the script job's and the review's handlers, which the matrix does not drive.
    # Off and on: tests/test_rc4_script_scene_rules.py.
    "rc4_script_scene_rules_enabled",
    # Production overhaul (2026-12-18): read only by the RC3 Direction job after its last write (one review call on
    # Gemini 4 Neon), which the matrix does not drive. Off and on: tests/test_rc4_story_reasoning_review.py (off: no
    # read, no call, no field).
    "rc3_story_reasoning_enabled",
    # Production overhaul (2026-12-18): read only by the visual checks of a drawn keyframe or clip (rc3_visual_qa_check,
    # rc4_visual_facts_check), after the draw the local set holds before. Off and on: tests/test_rc4_qa_story_severity.py
    # (off: no new field and the redraw choice unchanged).
    "rc4_qa_story_severity_enabled",
    # Direction and storyboard audit G1a (2026-12-19): the people-only check acts where the Step 3 records can be read and
    # the whole fact gate is off, which no driven request has. Off and on: tests/test_rc4_cast_gate.py.
    "rc4_cast_gate_enabled",
    # The same check for places and objects, read only where that one acts. Off and on: tests/test_rc4_source_approvals.py.
    "rc4_source_approvals_enabled",
    # G5: acts where the direction has a reading, which no driven request has. Off and on: tests/test_rc3_key_shots.py.
    "rc4_shot_intent_enabled",
    # G6: acts on the review's reply, after the Direction call a driven request ends at. Off and on:
    # tests/test_rc4_story_repair.py.
    "rc3_story_repair_enabled",
    # Steps 6-7 audit (2026-12-19): read only by the final cut's worker (ffmpeg on finished clips), which the matrix does
    # not drive. Off and on: tests/test_rc4_cut_joins.py (off: the same ffmpeg arguments and cut doc).
    "rc4_cut_audio_joins_enabled",
    "rc4_scene_joins_enabled",
    # Step 6 story audit: acts on a clip with approved words in which somebody comes in or stops a door; the episode's shots
    # have no such words. Off and on: tests/test_rc4_end_picture.py.
    "rc4_end_picture_enabled",
    # The same audit: read only by the music track's job, which the matrix does not drive. Off and on:
    # tests/test_rc3_music_handler.py and tests/test_rc3_music_prompt.py.
    "rc4_music_scene_times_enabled",
    # The same audit: read only by the final cut's worker, the music track's job and the final cut's page. Off and on:
    # tests/test_rc4_story_music.py and tests/test_rc3_music_handler.py.
    "rc4_story_music_enabled",
    # Owner review 2026-12-21: acts only where rc4_story_music_enabled does (a track or a cut), which no driven request makes.
    # Off and on: tests/test_rc4_music_per_clip.py.
    "rc4_music_per_clip_enabled",
    # Owner 2026-12-31: as the two before it. Off and on: tests/test_rc4_music_sections.py.
    "rc4_music_sections_enabled",
    # Owner 2026-12-31: acts only where the one before it does. Off and on: tests/test_rc4_music_sections.py.
    "rc4_music_songs_enabled",
    # Owner 2026-12-31: acts only where the one before it does. Off and on: tests/test_rc4_music_theme.py.
    "rc4_music_theme_enabled",
    # Owner 2027-01-01: read only where the cut's worker makes its songs. Off and on: tests/test_rc4_music_feelings.py.
    "rc4_music_feelings_enabled",
    # Owner 2026-12-31: read only by the final cut's worker, which the matrix does not drive. Off and on:
    # tests/test_rc4_final_mix.py.
    "rc4_final_mix_enabled",
    # Owner 2026-12-31: read by the final cut's worker, and by the check of a finished clip, whose questions the matrix does not
    # drive. Off and on: tests/test_rc4_sound_plan.py.
    "rc4_sound_plan_enabled",
    # The same audit: a route and a task of their own, and one field on a finished cut; no request of the episode reads it.
    # Off and on: tests/test_rc4_first_viewer.py.
    "rc4_first_viewer_enabled",
    # Owner review 2026-12-20: read only by the re-voice job and the lip-sync check of a rendered clip, which the matrix
    # does not drive. Off and on: tests/test_rc4_mouth_voice.py.
    "rc4_mouth_voice_enabled",
    # The same review: read only by the final cut's worker. Off and on: tests/test_rc4_inner_cut_trim.py.
    "rc4_inner_cut_trim_enabled",
    # The same review: read only by the Voice Bible's approve and design routes. Off and on: tests/test_rc3_voice_bible.py.
    "rc4_child_voice_enabled",
    # Owner review of clip 1-2 2026-12-20: read only by the free checks on a finished clip, which send no request. Off and
    # on: tests/test_rc3_clip_checks.py.
    "rc4_light_check_enabled",
    # The same review: read only by the bed under a re-voiced line, which the matrix does not drive. Off and on:
    # tests/test_rc4_own_voice.py.
    "rc4_own_voice_duck_enabled",
    # Owner review of clip 3-1 2026-12-20: read by the 06 plan, but the driven episode has no shot with an action before
    # its line, so the plan it records is the same. Off and on: tests/test_rc3_duration.py.
    "rc4_action_time_enabled",
    # Owner review of clips 3-3 and 3-4 2026-12-20: the driven episode's first pictures carry no request of their own
    # with a PLACE list, so its clips are told the same. Off and on: tests/test_rc4_clip_place_drawn.py.
    "rc4_clip_place_drawn_enabled",
    # Research 2026-12-30: acts only on that list. Off and on: tests/test_rc4_clip_out_of_picture.py.
    "rc4_clip_out_of_picture_enabled",
    # Research 2026-12-30: nobody in the driven episode wears a short sleeve under a garment with sleeves. Off and on:
    # tests/test_rc4_clip_sleeves.py.
    "rc4_clip_sleeve_words_enabled",
    # Owner review of clips 3-3, 3-4, 3-8 2026-12-20: acts only with rc4_end_picture_enabled, which the episode does not
    # reach (above). Off and on: tests/test_rc4_end_picture_long.py.
    "rc4_end_picture_long_enabled",
    # Owner review of clip 3-4 2026-12-20: acts only with rc4_end_picture_enabled, which the episode does not reach (above).
    # Off and on: tests/test_rc4_end_picture_closer.py.
    "rc4_end_picture_closer_enabled",
    # Owner decision 2026-12-20: acts only on a finished clip that cuts or whose room changes, which no driven clip does.
    # Off and on: tests/test_rc4_auto_remake.py.
    "rc4_auto_remake_enabled",
    # Owner review of clip 1-2 2026-12-20: the driven episode's shots name no backlight. Off and on:
    # tests/test_rc4_backlight_words.py.
    "rc4_backlight_words_enabled",
    # Seedance research 2026-12-20: read only by the clip worker. Off and on: tests/test_rc4_clip_story.py.
    "rc4_compact_prompt_enabled",
    # Seedance research P3 2026-12-20: read only where a planned place's shot is planned, which the matrix does not drive.
    # Off and on: tests/test_rc4_door_in_picture.py.
    "rc4_door_in_picture_enabled",
    # #1186: read only by the finished-video routes and the page's config; no AI call. Off and on: tests/test_finished_video.py.
    "rc3_video_storyboard_enabled",
})
