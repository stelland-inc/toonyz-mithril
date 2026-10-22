"""Deterministic shotType/cameraMovement assignment for StoryboardGenerator
(issue #655/SAS-3, spec docs/story-adaptation-narrative-direction-split-spec.md §2, §4).

Post the StoryAdaptation A/B split, `shotType`/`cameraMovement` have no producer:
Pass A dropped them (SAS-1) and Pass B never owned them (SAS-2, spec §3 — deferred to
Storyboard). This module gives them a real deterministic owner at storyboard time, driven by
Pass B's directorial intent (`directionArchetype`) plus clip position/duration — never by
re-parsing free-text fields (`cinematicApproach`/`atmosphere`) in isolation, since that would
silently reintroduce the NLP-guessing dependency the split explicitly moved away from.

Pure functions only — no I/O, no LLM calls. Mirrors the style of clip_duration.py.

Declared overrides (#687/#690 follow-up, shared gap found during epic #686 validation):
`select_shot_and_camera` never read `clip.shotType` / `scene.movement`, so a #687 split's
declared shot size and a #690 scene's declared camera movement were silently discarded —
both clips of a subject-change split fell back to the same archetype baseline. Both inputs
are declared enums (not free text), so honoring them does not reintroduce the NLP-guessing
dependency the archetype table exists to avoid. The archetype table remains the default for
clips/scenes that declare nothing.
"""

VALID_SHOT_TYPES: tuple[str, ...] = (
    "extreme_close_up", "close_up", "medium_close_up", "medium", "medium_wide",
    "wide", "extreme_wide", "over_shoulder", "pov",
)
VALID_CAMERA_MOVEMENTS: tuple[str, ...] = (
    "static", "pan", "tilt", "zoom_in", "zoom_out", "dolly", "tracking", "handheld",
)

# What Pass B may plan (#969): no `handheld` - v1.1 bans camera shake on every direction type.
PLANNABLE_CAMERA_MOVEMENTS: tuple[str, ...] = tuple(m for m in VALID_CAMERA_MOVEMENTS if m != "handheld")

# A single-beat clip this short has no room for a multi-stage camera move: any other move is
# flattened to `static`. The Pass B shot-plan prompt states the same cap (#969).
SHORT_CLIP_MAX_SECONDS = 5.0
SHORT_CLIP_CAMERA_MOVEMENTS: tuple[str, ...] = ("static", "pan")

# directionArchetype -> baseline (shotType, cameraMovement). One deterministic pair per
# archetype capturing its dominant visual grammar.
_ARCHETYPE_BASE: dict[str, tuple[str, str]] = {
    "pursuit": ("wide", "tracking"),
    "duel": ("medium_close_up", "static"),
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
    "discovery": "reveal",
    "comedic_payoff": "confrontation",
    "emotional_turn": "interrogation",
}

_HOOK_FRAMING_SHOTS = frozenset({"extreme_close_up", "close_up"})
_CORE_HOOK_TYPES = frozenset({"opening_hook", "reveal", "climax", "cliffhanger"})


def _resolve_archetype(scene: dict) -> str:
    archetype = scene.get("directionArchetype")
    if archetype in _ARCHETYPE_BASE:
        return archetype
    return _SCENE_PURPOSE_TO_ARCHETYPE.get(scene.get("scenePurpose") or "", "confrontation")


def _normalize_shot_type(raw: object) -> str | None:
    """Map a declared shot size (free-form, e.g. "Extreme Close-up") to the VALID_SHOT_TYPES
    enum. Returns None on no match so the caller can fall back to the archetype table rather
    than emit an unrecognized value.
    """
    if not raw:
        return None
    normalized = "_".join(str(raw).strip().lower().replace("-", " ").split())
    return normalized if normalized in VALID_SHOT_TYPES else None


PLACEHOLDER_CAMERA_MOVEMENT = "static"
SHOT_PLAN_SOURCE_PASS_B = "pass_b"


def is_planned(clip: dict) -> bool:
    """True when Pass B wrote this clip's shot plan (#969), so `shotType`/`cameraMovement` are
    declared values rather than the Pass A placeholder."""
    return clip.get("shotPlanSource") == SHOT_PLAN_SOURCE_PASS_B


def select_shot_and_camera(
    clip: dict, scene: dict, clip_index: int, clip_count: int, honor_plan: bool = False,
) -> tuple[str, str]:
    """Return (shotType, cameraMovement) for one clip. Always returns a valid, non-empty pair.

    Deterministic: the scene's `directionArchetype` (Pass B) sets the baseline visual grammar;
    a #687 split's declared `shotType` and a #690 scene's declared `movement` (clip-level
    `cameraMovement` wins if also set) override that baseline when present; clip position then
    applies the Visual Hook / Double Contrast principles (formerly prompted directly to the
    StoryAdaptation model, now enforced here instead — see SAS-1's removal of the "Double
    Contrast" prompt line); `estimatedDurationSeconds` caps movement complexity for single-beat
    5s clips. Never re-derives from atmosphere/cinematicApproach free text.

    `honor_plan` (#969, STORY_ADAPTATION_SHOT_PLAN_ENABLED): a clip carrying Pass B's shot plan
    declares its `shotType` and `cameraMovement`, and the plan already accounts for position, so
    the Visual Hook and Double Contrast overrides are skipped. On any other clip the Pass A
    placeholder `static` no longer counts as a declared move, so `scene.movement` and the
    archetype apply again. Off, the behavior is unchanged.
    """
    archetype_shot_type, archetype_camera_movement = _ARCHETYPE_BASE.get(_resolve_archetype(scene), _DEFAULT_BASE)

    planned = honor_plan and is_planned(clip)
    declared_shot_type = (
        _normalize_shot_type(clip.get("shotType")) if clip.get("clipSplit") or planned else None
    )
    shot_type = declared_shot_type or archetype_shot_type

    clip_camera_movement = clip.get("cameraMovement")
    if honor_plan and not planned and clip_camera_movement == PLACEHOLDER_CAMERA_MOVEMENT:
        clip_camera_movement = None
    declared_camera_movement = clip_camera_movement or scene.get("movement")
    camera_movement = (
        declared_camera_movement
        if declared_camera_movement in VALID_CAMERA_MOVEMENTS
        else archetype_camera_movement
    )

    hook_type = scene.get("hookType")
    is_first = clip_index == 0
    is_last = clip_count > 1 and clip_index == clip_count - 1

    # Visual Hook: a core-hook scene's opening clip frames tight to land its first-second impact.
    if not planned and is_first and hook_type in _CORE_HOOK_TYPES and shot_type not in _HOOK_FRAMING_SHOTS:
        shot_type = "close_up"

    # Double Contrast: a cliffhanger/climax scene closes by pulling back to a wide reveal,
    # contrasting against a tight opening.
    if not planned and is_last and hook_type in ("cliffhanger", "climax"):
        shot_type = "wide"

    try:
        duration = float(clip.get("estimatedDurationSeconds"))
    except (TypeError, ValueError):
        duration = 5.0
    if duration <= SHORT_CLIP_MAX_SECONDS and camera_movement not in SHORT_CLIP_CAMERA_MOVEMENTS:
        # A single-beat 5s clip has no room for a multi-stage camera move.
        camera_movement = "static"

    return shot_type, camera_movement
