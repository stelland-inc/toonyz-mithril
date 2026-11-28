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


SWITCHES: tuple[S, ...] = (
    S("rc3_span_tagging_enabled", "existing"),
    S("rc3_source_checks_enabled", "existing"),
    S("rc3_enabled", "existing"),
    S("rc3_provider_readiness_enabled", "existing"),
    S("rc3_export_contract_enabled", "existing"),
    S("rc3_workflow_contract_enabled", "existing"),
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
    S("rc3_one_framing_enabled", "existing"),
    S("rc3_neighbour_context_enabled", "existing"),
    S("rc3_shot_budget_enabled", "existing"),
    S("rc3_direction_reading_enabled", "existing"),
    S("rc3_direction_editor_enabled", "existing"),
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
    S("rc3_music_enabled", "existing"),
    S("rc3_dialogue_lipsync_enabled", "existing"),
    S("rc3_native_audio_enabled", "existing"),
    S("rc3_per_shot_currency_enabled", "existing"),
    S("rc3_dialogue_1030_enabled", "existing"),
    S("rc3_scene_text_enabled", "existing"),
)
