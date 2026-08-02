"""Tests for the production context assembler (epic #634 slice-2 #640)."""

from app.core.production_context import (
    build_production_context,
    derive_pacing,
    effective_camera_movement,
    effective_environment,
    effective_rhythm,
    effective_sound_cue,
    effective_transition_out,
)


def _clip(**over) -> dict:
    base = {
        "shotType": "close_up",
        "cameraMovement": "static",
        "movementSpeed": "run_fast",
        "lightingStyle": "dramatic_backlight",
        "location": "outdoor",
        "timeOfDay": "night",
        "weather": "rain",
        "estimatedDurationSeconds": 5,
    }
    base.update(over)
    return base


def _scene(**over) -> dict:
    base = {
        "sceneTier": "standard",
        "directionStyleMood": "handheld urgency, anamorphic lens flares",
        "scenePurpose": "danger",
        "directionArchetype": "pursuit",
        "directionGoal": "tension",
        "clips": [_clip()],
    }
    base.update(over)
    return base


def test_view_reads_every_canonical_field_from_its_one_source() -> None:
    ctx = build_production_context(
        _clip(),
        _scene(),
        {"genre": "thriller", "techLevel": "modern", "visualTheme": "neon_dark"},
    )
    assert ctx["global"] == {"genre": "thriller", "techLevel": "modern", "visualTheme": "neon_dark"}
    assert ctx["sceneFlow"]["toneMood"] == "handheld urgency, anamorphic lens flares"
    assert ctx["sceneFlow"]["scenePurpose"] == "danger"
    assert ctx["sceneFlow"]["timeAndSpace"] == {"location": "outdoor", "timeOfDay": "night", "weather": "rain"}
    assert ctx["subjectAction"] == {"actionStyle": "pursuit", "movementSpeed": "run_fast", "emotionalIntensity": "tension"}
    assert ctx["visualHints"]["cameraFocus"] == {"shotType": "close_up", "cameraMovement": "static"}
    assert ctx["visualHints"]["lightingStyle"] == "dramatic_backlight"


def test_missing_global_ctx_degrades_to_none_never_invents() -> None:
    ctx = build_production_context(_clip(), _scene(), None)
    assert ctx["global"] == {"genre": None, "techLevel": None, "visualTheme": None}


def test_missing_clip_fields_degrade_to_none() -> None:
    ctx = build_production_context({}, _scene(clips=[{}]), {})
    assert ctx["visualHints"]["lightingStyle"] is None
    assert ctx["sceneFlow"]["timeAndSpace"] == {"location": None, "timeOfDay": None, "weather": None}


def test_derive_pacing_core_short_is_climax_explosive() -> None:
    assert derive_pacing(_scene(sceneTier="core", clips=[_clip(estimatedDurationSeconds=5)])) == "climax_explosive"


def test_derive_pacing_filler_is_slow_burn() -> None:
    assert derive_pacing(_scene(sceneTier="filler")) == "slow_burn"


def test_derive_pacing_short_average_is_fast_paced() -> None:
    assert derive_pacing(_scene(sceneTier="standard", clips=[_clip(estimatedDurationSeconds=5), _clip(estimatedDurationSeconds=6)])) == "fast_paced"


def test_derive_pacing_long_average_is_steady() -> None:
    assert derive_pacing(_scene(sceneTier="standard", clips=[_clip(estimatedDurationSeconds=8), _clip(estimatedDurationSeconds=10)])) == "steady"


def test_derive_pacing_no_durations_is_steady() -> None:
    assert derive_pacing(_scene(sceneTier="standard", clips=[{}])) == "steady"


# --- effective_environment (#643): scene env + clip override ---

def test_clip_with_no_env_inherits_scene_verbatim() -> None:
    scene = {"environment": {"location": "indoor", "timeOfDay": "night", "weather": "rain"}}
    eff = effective_environment({}, scene)
    assert eff == {"location": "indoor", "timeOfDay": "night", "weather": "rain"}


def test_clip_overrides_only_the_axis_it_sets() -> None:
    scene = {"environment": {"location": "indoor", "timeOfDay": "night", "weather": "rain"}}
    clip = {"location": "outdoor"}  # steps outside; time+weather still inherited
    eff = effective_environment(clip, scene)
    assert eff == {"location": "outdoor", "timeOfDay": "night", "weather": "rain"}


def test_two_clips_same_scene_no_override_are_identical() -> None:
    scene = {"environment": {"location": "outdoor", "timeOfDay": "day", "weather": "clear"}}
    assert effective_environment({}, scene) == effective_environment({}, scene)


def test_legacy_clip_only_no_scene_env_falls_back_to_clip() -> None:
    # #641 doc: clip carries values, scene has no `environment`.
    scene = {}
    clip = {"location": "vehicle", "timeOfDay": "dusk", "weather": "fog"}
    eff = effective_environment(clip, scene)
    assert eff == {"location": "vehicle", "timeOfDay": "dusk", "weather": "fog"}


def test_no_env_anywhere_is_all_none() -> None:
    assert effective_environment({}, {}) == {"location": None, "timeOfDay": None, "weather": None}


def test_build_context_timeandspace_uses_effective_env() -> None:
    scene = _scene(environment={"location": "indoor", "timeOfDay": "night", "weather": "rain"})
    ctx = build_production_context({}, scene, {})
    assert ctx["sceneFlow"]["timeAndSpace"] == {"location": "indoor", "timeOfDay": "night", "weather": "rain"}


# --- EVS scene-tier promotion (#686/#690): movement/shotTransition/soundCue/rhythm ---

def test_clip_omitting_transition_inherits_scene_shot_transition() -> None:
    scene = {"shotTransition": "smash_cut"}
    assert effective_transition_out({}, scene) == "smash_cut"


def test_clip_own_transition_overrides_scene() -> None:
    scene = {"shotTransition": "smash_cut"}
    clip = {"transitionOut": "fade"}
    assert effective_transition_out(clip, scene) == "fade"


def test_legacy_doc_neither_transition_present_is_none() -> None:
    assert effective_transition_out({}, {}) is None


def test_clip_omitting_camera_movement_inherits_scene_movement() -> None:
    scene = {"movement": "tracking"}
    assert effective_camera_movement({}, scene) == "tracking"


def test_clip_own_camera_movement_overrides_scene() -> None:
    scene = {"movement": "tracking"}
    clip = {"cameraMovement": "static"}
    assert effective_camera_movement(clip, scene) == "static"


def test_clip_omitting_sound_hint_inherits_scene_sound_cue() -> None:
    scene = {"soundCue": "distant thunder rumble"}
    assert effective_sound_cue({}, scene) == "distant thunder rumble"


def test_clip_own_sound_hint_overrides_scene() -> None:
    scene = {"soundCue": "distant thunder rumble"}
    clip = {"soundDesignHint": "glass shattering"}
    assert effective_sound_cue(clip, scene) == "glass shattering"


def test_authored_rhythm_wins_over_derived() -> None:
    scene = _scene(rhythm="slow_burn", sceneTier="core", clips=[_clip(estimatedDurationSeconds=5)])
    # Would derive to climax_explosive (core + short avg) if not for the authored override.
    assert effective_rhythm(scene) == "slow_burn"


def test_rhythm_falls_back_to_derive_pacing_when_absent() -> None:
    scene = _scene(sceneTier="filler")
    assert effective_rhythm(scene) == derive_pacing(scene) == "slow_burn"


def test_build_context_pacing_uses_effective_rhythm() -> None:
    scene = _scene(rhythm="fast_paced")
    ctx = build_production_context(_clip(), scene, {})
    assert ctx["sceneFlow"]["pacing"] == "fast_paced"


def test_build_context_camera_movement_uses_effective_resolver() -> None:
    scene = _scene(movement="dolly", clips=[{}])
    ctx = build_production_context({}, scene, {})
    assert ctx["visualHints"]["cameraFocus"]["cameraMovement"] == "dolly"


# ---------------------------------------------------------------------------
# Series tier (#703 Part 1) — the guide merged in through the one resolver
# ---------------------------------------------------------------------------


def test_series_tier_defaults_to_empty_when_no_guide():
    # Same never-invent rule as `global`: absent guide -> empty, never a value.
    ctx = build_production_context({}, {})
    assert ctx["series"] == {
        "directingPhilosophy": None,
        "worldTone": None,
        "recurringVisualMotifs": [],
        "characterDirectingNotes": {},
        "prohibitions": [],
    }


def test_series_tier_exposes_the_frozen_guide():
    guide = {
        "directingPhilosophy": "Long restrained holds.",
        "worldTone": "Cold and gilded.",
        "recurringVisualMotifs": ["crowns tied to loss"],
        "characterDirectingNotes": {"LEON_PRESENT": "off-center"},
        "prohibitions": ["no unmotivated slow motion"],
    }
    ctx = build_production_context({}, {}, None, guide)
    assert ctx["series"]["directingPhilosophy"] == "Long restrained holds."
    assert ctx["series"]["prohibitions"] == ["no unmotivated slow motion"]
    assert ctx["series"]["characterDirectingNotes"] == {"LEON_PRESENT": "off-center"}


def test_tone_mood_prefers_the_authored_scene_field_over_the_series_tone():
    # §6 absorption is INHERITANCE, not retirement: Pass B still authors
    # directionStyleMood and it must keep winning where it exists.
    guide = {"worldTone": "Cold and gilded."}
    scene = {"directionStyleMood": "claustrophobic, close"}
    assert build_production_context({}, scene, None, guide)["sceneFlow"]["toneMood"] == (
        "claustrophobic, close"
    )


def test_tone_mood_inherits_series_world_tone_when_scene_authored_none():
    guide = {"worldTone": "Cold and gilded."}
    assert build_production_context({}, {}, None, guide)["sceneFlow"]["toneMood"] == (
        "Cold and gilded."
    )
