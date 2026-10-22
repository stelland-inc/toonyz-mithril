"""Production context assembler (Global Production Context, epic #634, slice-2 #640).

Composes the nested production-context *view* from already-canonical fields on read.
PURE: no I/O, no genai, no credits, no writes. This is a lens over the source fields
(StoryAdaptationDocument global tier + AdaptedScene + AdaptedClip), NOT a stored copy —
so there is exactly one source of truth per field and nothing can go stale. See
docs/global-production-context-spec.md.

Provenance per field (mirror of the TS `ProductionContext` in
src/components/Mithril/services/production/productionContext.ts — keep in lockstep):
  series.*            <- frozen Series Video Guide (#702/#703), per-series, above global
  global.*            <- global tier dict (genre / techLevel / visualTheme), frozen pass-0
  sceneFlow.pacing    <- scene.rhythm if authored, else DERIVED via derive_pacing() (#686/#690)
  sceneFlow.toneMood  <- REUSE scene.directionStyleMood, else series worldTone (#703 §6)
  sceneFlow.scenePurpose        <- scene.scenePurpose (canonical enum)
  sceneFlow.timeAndSpace.*      <- clip.location / timeOfDay / weather, else scene.environment (#643)
  subjectAction.actionStyle     <- REUSE scene.directionArchetype (canonical)
  subjectAction.movementSpeed   <- clip.movementSpeed (canonical, slice 1)
  subjectAction.emotionalIntensity <- REUSE scene.directionGoal (canonical)
  visualHints.cameraFocus.shotType     <- clip.shotType (canonical)
  visualHints.cameraFocus.cameraMovement <- clip.cameraMovement, else scene.movement (#686/#690)
  visualHints.lightingStyle     <- clip.lightingStyle (canonical, slice 1)

Turning this view into prompt text is a SEPARATE step: finite-visual fields go through
app.core.production_grammar.resolve(); fuzzy fields (toneMood, pacing) inject raw.
"""


def derive_pacing(scene: dict) -> str:
    """The one genuinely-computed field — no canonical `pacing` exists, so derive it from
    sceneTier + average clip duration.

    Heuristic (coarse on purpose; pacing is a fuzzy dim consumed as a hint, not a hard gate):
      core scene with short clips (avg <= 5s)  -> climax_explosive
      filler scene                             -> slow_burn
      short average (<= 6s)                    -> fast_paced
      otherwise                                -> steady
    """
    clips = scene.get("clips") or []
    tier = scene.get("sceneTier")
    durations = [
        c.get("estimatedDurationSeconds")
        for c in clips
        if isinstance(c.get("estimatedDurationSeconds"), (int, float))
    ]
    avg = sum(durations) / len(durations) if durations else None

    if tier == "core" and avg is not None and avg <= 5:
        return "climax_explosive"
    if tier == "filler":
        return "slow_burn"
    if avg is not None and avg <= 6:
        return "fast_paced"
    return "steady"


def effective_environment(clip: dict, scene: dict) -> dict:
    """Resolve the clip's EFFECTIVE environment (issue #643): each axis is the clip's own
    value (an override) if present, else inherited from the scene's `environment`.

    This is what gives intra-scene continuity structurally — a clip that omits an axis
    cannot silently disagree with its scene; it inherits. Legacy #641 docs (clip-level
    values, no scene.environment) degrade to the clip's own values = prior behavior.
    """
    scene_env = scene.get("environment") or {}
    return {
        "location": clip.get("location") or scene_env.get("location"),
        "timeOfDay": clip.get("timeOfDay") or scene_env.get("timeOfDay"),
        "weather": clip.get("weather") or scene_env.get("weather"),
    }


def effective_camera_movement(clip: dict, scene: dict, honor_plan: bool = False) -> str | None:
    """Resolve EFFECTIVE camera movement (#686/#690, EVS scene-tier promotion): clip's own
    `cameraMovement` if present, else the scene's `movement`. Same #643 inherit pattern as
    `effective_environment`.

    `honor_plan` (#969): the Pass A placeholder `static` on a clip Pass B did not plan is not a
    declared move, so the scene's `movement` applies. Same rule as `select_shot_and_camera`."""
    own = clip.get("cameraMovement")
    if honor_plan and own == "static" and clip.get("shotPlanSource") != "pass_b":
        own = None
    return own or scene.get("movement")


def effective_transition_out(clip: dict, scene: dict) -> str | None:
    """Resolve EFFECTIVE transition-out (#686/#690): clip's own `transitionOut` if present,
    else the scene's `shotTransition`."""
    return clip.get("transitionOut") or scene.get("shotTransition")


def effective_sound_cue(clip: dict, scene: dict) -> str | None:
    """Resolve EFFECTIVE sound cue (#686/#690): clip's own `soundDesignHint` if present,
    else the scene's `soundCue`."""
    return clip.get("soundDesignHint") or scene.get("soundCue")


def effective_rhythm(scene: dict) -> str:
    """Resolve EFFECTIVE rhythm (#686/#690): the scene's authored `rhythm` wins; falls back
    to the derived `derive_pacing()` heuristic when absent (spec: "promote to authored,
    derived becomes fallback")."""
    return scene.get("rhythm") or derive_pacing(scene)


def build_production_context(
    clip: dict,
    scene: dict,
    global_ctx: dict | None = None,
    series_guide: dict | None = None,
    honor_plan: bool = False,
) -> dict:
    """Compose the production-context view for ONE clip. Pure; reads canonical fields only.

    `honor_plan` (#969, STORY_ADAPTATION_SHOT_PLAN_ENABLED) is passed to
    `effective_camera_movement`, so `cameraFocus.cameraMovement` agrees with the `Shot:` hint.

    `global_ctx` is the frozen global tier {genre, techLevel, visualTheme} (a narrow slice
    of the StoryAdaptationDocument, not the whole doc). Missing keys degrade to None — the
    view never invents values.

    `series_guide` is the frozen Series Video Guide (#702), merged here so every downstream
    stage reads it through this one resolver rather than each fetching it (#703 Part 1).
    It sits ABOVE `global`: the global tier is per-adaptation, the series tier is per-series
    and every episode inherits it. Absent guide -> all-None `series` block, same
    never-invent rule as `global`.

    §6 absorption (#703): `sceneFlow.toneMood` still comes from `scene.directionStyleMood`
    and falls back to the series `worldTone` only when the scene did not author one. Pass B
    keeps authoring the scene field — inheritance, NOT retirement, because retiring Pass B
    would mean rebuilding those fields elsewhere for identical output.
    """
    g = global_ctx or {}
    sg = series_guide or {}
    return {
        "series": {
            "directingPhilosophy": sg.get("directingPhilosophy") or None,
            "worldTone": sg.get("worldTone") or None,
            "recurringVisualMotifs": sg.get("recurringVisualMotifs") or [],
            "characterDirectingNotes": sg.get("characterDirectingNotes") or {},
            "prohibitions": sg.get("prohibitions") or [],
        },
        "global": {
            "genre": g.get("genre"),
            "techLevel": g.get("techLevel"),
            "visualTheme": g.get("visualTheme"),
        },
        "sceneFlow": {
            "pacing": effective_rhythm(scene),
            "toneMood": scene.get("directionStyleMood") or sg.get("worldTone") or None,
            "scenePurpose": scene.get("scenePurpose"),
            "timeAndSpace": effective_environment(clip, scene),
        },
        "subjectAction": {
            "actionStyle": scene.get("directionArchetype"),
            "movementSpeed": clip.get("movementSpeed"),
            "emotionalIntensity": scene.get("directionGoal"),
        },
        "visualHints": {
            "cameraFocus": {
                "shotType": clip.get("shotType"),
                "cameraMovement": effective_camera_movement(clip, scene, honor_plan=honor_plan),
            },
            "lightingStyle": clip.get("lightingStyle"),
        },
    }
