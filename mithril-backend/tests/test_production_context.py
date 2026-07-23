"""Tests for the production context assembler (epic #634 slice-2 #640)."""

from app.core.production_context import (
    build_production_context,
    derive_pacing,
    effective_environment,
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
