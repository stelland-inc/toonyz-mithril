"""Layer-1 direction grammar patterns (composition constraints).

Mirrors `src/components/Mithril/config/directionGrammar.ts`. Adds `useWhen` triggers
for classifier prompt injection (§4.2 of direction-grammar-two-layer-spec.md).
"""

GOAL_FAMILY_DESCRIPTIONS: dict[str, str] = {
    "shock": (
        "Reveals effect/result before cause, then reframes earlier information at the end. "
        "Best for: betrayal, twist, reversal, hidden cause, shocking reveal, object meaning reversal."
    ),
    "tension": (
        "Delays or suppresses key information; threat felt through space, sound, objects, "
        "partial bodies, or absence. Best for: unseen threat, pursuit, horror, unknown identity, "
        "offscreen harm, faceless power, suspense, withheld decision."
    ),
    "emotion": (
        "Replaces suspense with emotional density; stillness, faces, silence, restraint, and "
        "small actions carry meaning. Best for: grief, resolve, separation, suppressed tears, "
        "quiet growth, endurance, non-verbal comfort, emotional interiority."
    ),
}

DIRECTION_PATTERNS: dict[str, dict] = {
    "S-01": {
        "id": "S-01",
        "goal": "shock",
        "patternName": "reaction_before_cause",
        "useWhen": ["reaction_without_context", "hidden_cause", "surprise_reveal", "face_or_body_reaction_as_hook"],
        "sequence": [
            "reaction_without_context",
            "context_introduced",
            "cause_revealed",
            "confirmation_mirrors_opening",
        ],
        "mithrilUsage": "Open on a reaction or consequence, then reveal the cause later so the opening is reinterpreted.",
    },
    "S-02": {
        "id": "S-02",
        "goal": "shock",
        "patternName": "third_party_reaction_gateway",
        "useWhen": ["bystander_reaction", "crowd_reaction", "protagonist_discovers_late", "public_reveal"],
        "sequence": [
            "bystander_reacts_without_cause",
            "cause_partially_visible",
            "identity_disclosed",
            "protagonist_recognizes",
        ],
        "mithrilUsage": "Let a third party's reaction become the gateway into the reveal before protagonist recognition.",
    },
    "S-03": {
        "id": "S-03",
        "goal": "shock",
        "patternName": "shared_sensation_reverse_confirm",
        "useWhen": ["physical_sensation", "tremor", "pain", "cold_air", "sound_or_smell_clue", "protagonist_confirms_last"],
        "sequence": [
            "physical_sensation_shared",
            "situation_withheld",
            "parallel_clue_discovered",
            "protagonist_confirms_last",
        ],
        "mithrilUsage": "Use body-level sensation before context, then let the protagonist confirm what the audience has started to infer.",
    },
    "S-04": {
        "id": "S-04",
        "goal": "shock",
        "patternName": "result_first_bookend",
        "useWhen": ["consequence_first", "destroyed_result", "betrayal_aftermath", "opening_repeated_with_new_meaning"],
        "sequence": [
            "consequence_shown_first",
            "cause_context_revealed",
            "key_information_confirmed",
            "opening_repeated_with_new_meaning",
        ],
        "mithrilUsage": "Show the result first, reconstruct cause, then repeat or echo the opening with changed meaning.",
    },
    "S-05": {
        "id": "S-05",
        "goal": "shock",
        "patternName": "reaction_evidence_face_reversal",
        "useWhen": ["face_reaction", "evidence_reveal", "emotional_pivot", "same_face_new_meaning"],
        "sequence": [
            "emotional_reaction_without_cause",
            "evidence_disclosed",
            "situation_explained",
            "same_face_opposite_emotion",
        ],
        "mithrilUsage": "Use one facial reaction as a pivot whose emotional meaning flips after evidence appears.",
    },
    "S-06": {
        "id": "S-06",
        "goal": "shock",
        "patternName": "emotion_first_cause_assembled",
        "useWhen": ["emotional_peak_opening", "joy_or_grief_without_reason", "cause_assembled_later", "cathartic_reveal"],
        "sequence": [
            "emotional_peak_without_reason",
            "context_space_introduced",
            "core_problem_disclosed",
            "transformation_triggered",
            "transformation_occurs",
            "opening_emotion_completed",
        ],
        "mithrilUsage": "Open with unexplained emotional peak, then assemble cause until the opening emotion becomes complete.",
    },
    "S-07": {
        "id": "S-07",
        "goal": "shock",
        "patternName": "object_meaning_reversal_bookend",
        "useWhen": ["symbolic_object", "ring_letter_weapon_photo", "object_hook", "object_reframed"],
        "sequence": [
            "object_presented_without_context",
            "situation_reverse_disclosed",
            "key_character_revealed",
            "compressed_backstory_flash",
            "contrast_reaction_shown",
            "same_object_new_meaning",
        ],
        "mithrilUsage": "Use an object as the opening hook and return to it after backstory so its meaning upgrades.",
    },
    "S-08": {
        "id": "S-08",
        "goal": "shock",
        "patternName": "consequence_cause_lesson_loop",
        "useWhen": ["injury_or_failure_result_first", "lesson", "mistake_reconstruction", "cause_effect_loop"],
        "sequence": [
            "consequence_shown",
            "cause_begins",
            "danger_escalates",
            "incident_occurs",
            "immediate_reaction",
            "lesson_embodied_in_same_body",
        ],
        "mithrilUsage": "Show consequence, reconstruct cause in sequence, then close with embodied lesson.",
    },
    "S-09": {
        "id": "S-09",
        "goal": "shock",
        "patternName": "intensity_first_scale_expansion",
        "useWhen": ["identity_concealed", "proxy_action", "reveal_through_object_not_face", "identity_reversal"],
        "sequence": [
            "emotional_intensity_without_cause",
            "approach_to_cause",
            "cause_disclosed",
            "verbal_confirmation_of_weight",
            "physical_collapse",
            "scale_expands_to_space",
        ],
        "mithrilUsage": "Start with raw personal emotion and expand it into environmental or social scale.",
    },
    "S-10": {
        "id": "S-10",
        "goal": "shock",
        "patternName": "contact_reframed_by_declaration",
        "useWhen": ["parallel_timeline", "two_worlds_collide", "past_present_contrast", "time_cut_reveal"],
        "sequence": [
            "unpleasant_contact_without_context",
            "escape_attempt_shown",
            "contact_reinitiated",
            "unexpected_declaration",
            "antagonist_response",
            "contact_resisted_with_full_context",
        ],
        "mithrilUsage": "Begin with uncomfortable contact, then use a declaration to reframe resistance as assertion.",
    },
    "T-01": {
        "id": "T-01",
        "goal": "tension",
        "patternName": "threat_implied_never_shown",
        "useWhen": ["unseen_threat", "door_corridor_shadow", "monster_not_shown", "danger_presence"],
        "sequence": [
            "space_implies_threat",
            "entry_point_approached_not_crossed",
            "presence_partially_perceived",
            "threat_communicated_without_face",
            "tension_transferred_unresolved",
        ],
        "mithrilUsage": "Let space imply danger; avoid full threat reveal and carry tension forward.",
    },
    "T-02": {
        "id": "T-02",
        "goal": "tension",
        "patternName": "unfamiliar_body_gradual_awareness",
        "useWhen": ["countdown", "deadline", "ticking_clock", "time_pressure"],
        "sequence": [
            "unfamiliar_space_perceived",
            "body_feels_wrong",
            "reflection_reveals_nothing",
            "external_voice_names_identity",
            "text_confirms_partially_then_ends",
        ],
        "mithrilUsage": "Assemble identity from fragments; leave partial confirmation to sustain curiosity.",
    },
    "T-03": {
        "id": "T-03",
        "goal": "tension",
        "patternName": "sensory_deprivation_sound_only",
        "useWhen": ["audience_knows_more", "dramatic_irony", "hidden_observer", "protagonist_unaware"],
        "sequence": [
            "visual_channel_blocked",
            "threat_communicated_by_sound",
            "vision_partially_restored",
            "indirect_evidence_only",
            "partial_reveal_then_blackout",
        ],
        "mithrilUsage": "Block vision and make sound the primary carrier of threat.",
    },
    "T-04": {
        "id": "T-04",
        "goal": "tension",
        "patternName": "decision_withheld_transferred_to_sound",
        "useWhen": ["pursuit", "chase", "escape", "movement_under_threat"],
        "sequence": [
            "empty_space_before_character",
            "body_part_signals_conflict",
            "stakes_implied_not_stated",
            "abstract_image_compresses_stakes",
            "decision_conveyed_by_sound_only",
        ],
        "mithrilUsage": "Do not show the decision directly; let body signals, symbolic image, and sound convey it.",
    },
    "T-05": {
        "id": "T-05",
        "goal": "tension",
        "patternName": "victim_face_withheld",
        "useWhen": ["unknown_identity", "masked_figure", "faceless_power", "withheld_name"],
        "sequence": [
            "threat_space_established",
            "infiltration_partial_view",
            "nervous_body_signal",
            "authority_figure_reacts_partially",
            "evidence_of_harm_only",
        ],
        "mithrilUsage": "Suppress victim face and show harm through evidence, partial views, and reactions.",
    },
    "T-06": {
        "id": "T-06",
        "goal": "tension",
        "patternName": "absence_to_presence_withheld",
        "useWhen": ["trap", "enclosed_space", "no_exit", "constraint"],
        "sequence": [
            "absence_established",
            "search_without_result",
            "process_hidden",
            "presence_confirmed_minimally",
        ],
        "mithrilUsage": "Establish absence, hide the process of return, confirm presence minimally.",
    },
    "T-07": {
        "id": "T-07",
        "goal": "tension",
        "patternName": "power_through_withholding",
        "useWhen": ["deception_detected", "false_safety", "protagonist_fooled", "audience_suspects"],
        "sequence": [
            "setting_without_identity",
            "key_information_obscured",
            "action_without_face",
            "dominance_by_voice_only",
            "relationship_spatialized",
            "key_object_withheld_at_end",
        ],
        "mithrilUsage": "Suppress identity and let voice, space, and withheld objects imply power.",
    },
    "T-08": {
        "id": "T-08",
        "goal": "tension",
        "patternName": "calm_broken_by_unseen_event",
        "useWhen": ["withheld_decision", "suspended_choice", "silence_before_answer", "power_asymmetry"],
        "sequence": [
            "calm_established",
            "danger_exists_without_character",
            "danger_escalates",
            "critical_moment_cut_before_impact",
            "aftermath_partially_shown",
        ],
        "mithrilUsage": "Break calm with unseen danger and cut before impact; show only partial aftermath.",
    },
    "T-09": {
        "id": "T-09",
        "goal": "tension",
        "patternName": "grief_withheld_implied_by_objects",
        "useWhen": ["infiltration", "secret_access", "forbidden_space", "discovery_risk"],
        "sequence": [
            "approach_without_identity",
            "destination_partially_glimpsed",
            "purpose_implied_by_objects",
            "key_information_by_voice_only",
            "emotion_offscreen",
            "shadow_only_at_end",
        ],
        "mithrilUsage": "Imply grief through objects, voice, shadow, and destination rather than showing crying.",
    },
    "T-10": {
        "id": "T-10",
        "goal": "tension",
        "patternName": "pursuit_face_suppressed",
        "useWhen": ["partial_body", "severed_presence", "fragment_as_threat", "incomplete_reveal"],
        "sequence": [
            "threat_space_without_identity",
            "pursuit_signaled_by_movement",
            "contact_without_face",
            "threat_partially_revealed",
            "persistence_of_contact",
            "resistance_as_final_act",
        ],
        "mithrilUsage": "Keep the pursuer's face suppressed; use movement, contact, partial reveal, and final resistance.",
    },
    "E-01": {
        "id": "E-01",
        "goal": "emotion",
        "patternName": "interior_first_temperature_ending",
        "useWhen": ["grief", "loss", "silent_mourning", "absence_felt"],
        "sequence": [
            "character_interior_established",
            "contrast_figure_introduced",
            "emotional_core_revealed",
            "distance_encodes_temperature",
            "stillness_as_weight",
        ],
        "mithrilUsage": "Make emotional interiority and spatial distance carry the scene.",
    },
    "E-02": {
        "id": "E-02",
        "goal": "emotion",
        "patternName": "contrast_temperature_suppressed_grief",
        "useWhen": ["resolve", "quiet_decision", "turning_point", "inner_strength"],
        "sequence": [
            "confusion_expressed_physically",
            "other_character_emotes_openly",
            "protagonist_remains_cold",
            "coldness_begins_to_crack",
            "grief_held_not_released",
        ],
        "mithrilUsage": "Use contrast between open emotion and restrained grief to deepen the scene.",
    },
    "E-03": {
        "id": "E-03",
        "goal": "emotion",
        "patternName": "numbness_crack_split_unshed",
        "useWhen": ["separation", "farewell", "distance_growing", "last_moment"],
        "sequence": [
            "emotional_void_established",
            "perception_slowly_returns",
            "recognition_begins",
            "understanding_resisted",
            "parallel_truth_presented",
            "grief_held_in",
        ],
        "mithrilUsage": "Let the audience accompany the character's slow recognition from numbness to held grief.",
    },
    "E-04": {
        "id": "E-04",
        "goal": "emotion",
        "patternName": "warmth_severed_grief_held",
        "useWhen": ["suppressed_tears", "held_back_emotion", "controlled_face", "emotion_leaks"],
        "sequence": [
            "connection_established_by_touch",
            "vulnerability_of_other_shown",
            "decision_absorbed_in_silence",
            "connection_physically_broken",
            "grief_suppressed_not_released",
            "separation_spatialized",
        ],
        "mithrilUsage": "Show warmth first, then physical separation; keep grief suppressed and spatialized.",
    },
    "E-05": {
        "id": "E-05",
        "goal": "emotion",
        "patternName": "same_face_different_resolve",
        "useWhen": ["non_verbal_comfort", "touch_without_words", "presence_as_support", "silent_solidarity"],
        "sequence": [
            "hesitation_established",
            "warmth_contrasts_cold",
            "pressure_applied_directly",
            "resolve_replaces_hesitation",
            "expert_recognition_shown",
            "emotional_gap_spatialized",
        ],
        "mithrilUsage": "Use the same face before/after pressure to make resolve visible without exposition.",
    },
    "E-06": {
        "id": "E-06",
        "goal": "emotion",
        "patternName": "single_face_multi_stage_journey",
        "useWhen": ["quiet_growth", "gradual_change", "small_action_carries_meaning", "subtle_transformation"],
        "sequence": [
            "departure_emotion_established",
            "recognition_begins",
            "recognition_shock",
            "internal_decision",
            "transformed_state",
            "grief_or_wonder_as_destination",
        ],
        "mithrilUsage": "Let one face carry the full emotional journey instead of explaining it.",
    },
    "E-07": {
        "id": "E-07",
        "goal": "emotion",
        "patternName": "expressionless_equals_emotion",
        "useWhen": ["emotional_interiority", "internal_monologue_dominant", "external_action_minimal", "thought_as_scene"],
        "sequence": [
            "cold_observation_established",
            "threat_perceived",
            "restraint_shown",
            "contrast_with_unguarded_other",
            "action_replaces_speech",
            "return_to_observation",
        ],
        "mithrilUsage": "Make restraint meaningful; let action and gaze shift reveal emotion.",
    },
    "E-08": {
        "id": "E-08",
        "goal": "emotion",
        "patternName": "focus_pain_self_soothe_return",
        "useWhen": ["endurance", "bearing_weight", "no_release", "prolonged_suffering"],
        "sequence": [
            "will_and_focus_established",
            "disturbance_registered",
            "pain_peaks",
            "self_regulation",
            "focus_resumes",
            "same_position_weary",
        ],
        "mithrilUsage": "Show pain, self-soothing, and return to focus as an embodied emotional journey.",
    },
    "E-09": {
        "id": "E-09",
        "goal": "emotion",
        "patternName": "tension_collapses_non_touch_consoles",
        "useWhen": ["memory_intrusion", "flashback_emotional", "past_bleeds_into_present", "involuntary_recall"],
        "sequence": [
            "long_held_tension_on_face",
            "recognition_reflected_in_eyes",
            "companion_shows_restraint",
            "collapse_mirrors_opening",
            "consolation_withheld_not_given",
            "grief_and_companion_in_space",
        ],
        "mithrilUsage": "Use non-touch and witnessed grief as deeper comfort than physical consolation.",
    },
    "E-10": {
        "id": "E-10",
        "goal": "emotion",
        "patternName": "unbroken_resolve",
        "useWhen": ["stillness_as_meaning", "environment_carries_emotion", "absence_of_sound", "empty_space_as_feeling"],
        "sequence": [
            "resolve_established",
            "threat_perceived",
            "pressure_applied",
            "resolve_maintained_under_pressure",
            "opponent_cracks",
            "resolve_unchanged_at_end",
        ],
        "mithrilUsage": "Keep the protagonist's resolve constant while pressure changes the opponent.",
    },
}


def get_pattern(pattern_id: str | None) -> dict | None:
    """Return the direction pattern dict for a pattern id, or None if unknown."""
    if not pattern_id:
        return None
    return DIRECTION_PATTERNS.get(pattern_id)


def get_patterns_by_goal(goal: str) -> list[dict]:
    """Return all patterns for a given goal family."""
    return [p for p in DIRECTION_PATTERNS.values() if p["goal"] == goal]


def build_classifier_context() -> str:
    """Build a compact classifier reference block for Gemini prompt injection.

    Emits goal family descriptions + all 30 pattern ids with their useWhen triggers and
    beat sequence, ready to be appended to the story adaptation prompt (§4.2 spec).

    #815: the beat `sequence` is included so stage 05 — the stage that actually owns
    clip order (`adaptationAction` reorder) — can compose clips to walk through the
    chosen pattern's beats, not just tag the scene with a pattern id it never applies.
    Sequence adherence is advisory, not literal: per the #811 contract, patterns carry
    4-6 beats while scenes carry 2-8 clips, so a beat may span zero or several clips.
    """
    lines = [
        "\n영상 문법 분류기 참조 (direction grammar classifier):",
        "각 씬에 대해 아래 3개 goal 중 하나와 해당 goal의 30개 패턴 중 하나를 선택하세요.",
        "패턴을 선택했다면, 그 패턴의 beat sequence(비트 순서)를 참고해 해당 씬의 클립 순서를",
        "구성하세요 — 비트 하나가 클립 0개, 1개, 또는 여러 개에 대응할 수 있으며 클립 수를",
        "비트 수에 억지로 맞출 필요는 없습니다. 단, 비트가 나타내는 순서 자체는 지키세요.",
        "",
        "── GOAL FAMILIES ──",
    ]
    for goal, desc in GOAL_FAMILY_DESCRIPTIONS.items():
        lines.append(f"• {goal.upper()}: {desc}")
    lines.append("")
    lines.append("── PATTERNS (id → use_when triggers → beat sequence) ──")
    for p in DIRECTION_PATTERNS.values():
        triggers = ", ".join(p.get("useWhen", []))
        beats = " → ".join(p.get("sequence", []))
        lines.append(f"• {p['id']} [{p['goal']}]: {triggers}")
        lines.append(f"  sequence: {beats}")
    lines.append("")
    lines.append("출력 필드 (scene 객체에 추가):")
    lines.append("• directionGoal: 'shock' | 'tension' | 'emotion'")
    lines.append("• directionPatternId: 패턴 ID (예: 'S-04')")
    lines.append("• directionPatternConfidence: 0.0~1.0 (확신도, 선택 사항)")
    lines.append("• directionMatchedTriggers: 매칭된 use_when 트리거 목록 (디버깅용, 선택 사항)")
    return "\n".join(lines)
