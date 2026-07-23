"""Deterministic shotType/cameraMovement assignment for StoryboardGenerator
(issue #655/SAS-3, spec docs/story-adaptation-narrative-direction-split-spec.md §2, §4).

Post the StoryAdaptation A/B split, `shotType`/`cameraMovement` have no producer:
Pass A dropped them (SAS-1) and Pass B never owned them (SAS-2, spec §3 — deferred to
Storyboard). This module gives them a real deterministic owner at storyboard time, driven by
Pass B's directorial intent (`directionArchetype`) plus clip position/duration — never by
re-parsing free-text fields (`cinematicApproach`/`atmosphere`) in isolation, since that would
silently reintroduce the NLP-guessing dependency the split explicitly moved away from.

Pure functions only — no I/O, no LLM calls. Mirrors the style of clip_duration.py.
"""

VALID_SHOT_TYPES: tuple[str, ...] = (
    "extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide",
    "wide", "extreme_wide", "over_shoulder", "pov",
)
VALID_CAMERA_MOVEMENTS: tuple[str, ...] = (
    "static", "pan", "tilt", "zoom_in", "zoom_out", "dolly", "tracking", "handheld",
)

# directionArchetype -> baseline (shotType, cameraMovement). One deterministic pair per
# archetype capturing its dominant visual grammar.
_ARCHETYPE_BASE: dict[str, tuple[str, str]] = {
    "pursuit": ("wide", "tracking"),
    "duel": ("medium_close_up", "handheld"),
    "impact": ("close_up", "zoom_in"),
    "journey": ("wide", "pan"),
    "atmosphere": ("extreme_wide", "static"),
    "reveal": ("close_up", "dolly"),
    "confrontation": ("medium", "static"),
    "interrogation": ("close_up", "static"),
    "negotiation": ("medium", "static"),
}
_DEFAULT_BASE: tuple[str, str] = ("medium", "static")

# scenePurpose -> fallback archetype, used only when Pass B didn't produce directionArchetype
# (e.g. the fail-open direction pass errored). Mirrors story_reasoning._SCENE_PURPOSE_TO_GOAL's
# role as a fallback for directionGoal.
_SCENE_PURPOSE_TO_ARCHETYPE: dict[str, str] = {
    "betrayal": "reveal",
    "danger": "pursuit",
    "reveal": "reveal",
    "regression": "atmosphere",
    "confession": "interrogation",
    "awakening": "atmosphere",
    "battle": "impact",
    "romance_tension": "duel",
    "grief": "atmosphere",
    "revenge": "confrontation",
    "cliffhanger": "reveal",
}

_HOOK_FRAMING_SHOTS = frozenset({"extreme_close_up", "close_up"})
_CORE_HOOK_TYPES = frozenset({"opening_hook", "reveal", "climax", "cliffhanger"})


def _resolve_archetype(scene: dict) -> str:
    archetype = scene.get("directionArchetype")
    if archetype in _ARCHETYPE_BASE:
        return archetype
    return _SCENE_PURPOSE_TO_ARCHETYPE.get(scene.get("scenePurpose") or "", "confrontation")


def select_shot_and_camera(clip: dict, scene: dict, clip_index: int, clip_count: int) -> tuple[str, str]:
    """Return (shotType, cameraMovement) for one clip. Always returns a valid, non-empty pair.

    Deterministic: the scene's `directionArchetype` (Pass B) sets the baseline visual grammar;
    clip position then applies the Visual Hook / Double Contrast principles (formerly prompted
    directly to the StoryAdaptation model, now enforced here instead — see SAS-1's removal of
    the "Double Contrast" prompt line); `estimatedDurationSeconds` caps movement complexity for
    single-beat 5s clips. Never re-derives from atmosphere/cinematicApproach free text.
    """
    shot_type, camera_movement = _ARCHETYPE_BASE.get(_resolve_archetype(scene), _DEFAULT_BASE)

    hook_type = scene.get("hookType")
    is_first = clip_index == 0
    is_last = clip_count > 1 and clip_index == clip_count - 1

    # Visual Hook: a core-hook scene's opening clip frames tight to land its first-second impact.
    if is_first and hook_type in _CORE_HOOK_TYPES and shot_type not in _HOOK_FRAMING_SHOTS:
        shot_type = "close_up"

    # Double Contrast: a cliffhanger/climax scene closes by pulling back to a wide reveal,
    # contrasting against a tight opening.
    if is_last and hook_type in ("cliffhanger", "climax"):
        shot_type = "wide"

    try:
        duration = float(clip.get("estimatedDurationSeconds"))
    except (TypeError, ValueError):
        duration = 5.0
    if duration <= 5 and camera_movement not in ("static", "pan"):
        # A single-beat 5s clip has no room for a multi-stage camera move.
        camera_movement = "static"

    return shot_type, camera_movement
