"""Storyboard clip-level (V2) prompt blocks: CLIP SPECIFICATIONS + translation mode.

Moved out of `workers/handlers/storyboard_generation.py` (#938) so their text counts
toward the `storyboard_free_form` prompt hash. The handler builds these strings and
passes them into `_render_free_form` as finished values, so the render function's
source never changed when they did — an edit here could ship unversioned with CI
green. `ACTIVE_STORYBOARD_FREE_FORM_PROMPT._hash_extra` now includes their source.
"""

import logging
import textwrap

from app.core.direction_grammar import get_pattern
from app.core.production_context import (
    build_production_context,
    effective_environment,
    effective_sound_cue,
    effective_transition_out,
)
from app.core.production_grammar import resolve
from app.core.shot_camera import select_shot_and_camera

logger = logging.getLogger(__name__)


DIRECTION_PATTERN_TAGGING_INSTRUCTION = """\
**[DIRECTION GRAMMAR — BEAT TAGGING (Layer 1)]**
Some scenes below carry a direction pattern: a named beat vocabulary describing how that
scene discloses its information. For every clip in such a scene, set `patternBeat` to the
beat name whose narrative function best matches that clip's content, and `patternBeatIndex`
to that beat's 0-based ordinal in the scene's list.

This is labelling only. The clips are already written, ordered, and fixed — do not reorder,
merge, split, or rewrite a clip to fit a beat. Beats may be skipped, and several clips may
share one beat. A clip that matches no beat leaves both fields empty.
"""


def build_direction_pattern_block(pattern_id: str | None) -> str:
    """Build the per-scene beat vocabulary for a Layer-1 direction pattern.

    Labelling only. The beat sequence is *not* a lever on clip order at this stage: by the
    time the storyboard runs, stage 05 has already fixed each scene's clips and their order,
    and this prompt's translation mode forbids reordering, merging or splitting them. All
    this block can do is let the model tag each fixed clip with its nearest beat, so
    `patternBeat` reaches DirectionAnalysis, which does act on it.

    The shared explanation lives once per prompt in `DIRECTION_PATTERN_TAGGING_INSTRUCTION`;
    this returns only the scene-specific vocabulary. Rendered once per scene by
    `build_clip_spec_block`, which indents it into the scene body.

    Returns an empty string when no pattern is set or the id is unknown, so the
    prompt is byte-identical to the legacy path in that case.
    """
    if not pattern_id:
        return ""
    pattern = get_pattern(pattern_id)
    if not pattern:
        return ""
    sequence_lines = "\n".join(
        f"  {i}. {beat}" for i, beat in enumerate(pattern["sequence"])
    )
    return f"""
Direction pattern: {pattern['id']} "{pattern['patternName']}"
Intent: {pattern['mithrilUsage']}
Beats (tag `patternBeat` / `patternBeatIndex` per clip; labelling only, do not reorder):
{sequence_lines}
"""


def build_clip_spec_block(
    adapted_scenes: list[dict],
    global_ctx: dict | None = None,
    series_guide: dict | None = None,
    honor_shot_plan: bool = False,
) -> str:
    """
    Build a CLIP SPECIFICATIONS block for V2 (clip-level) adapted scenes.

    `honor_shot_plan` (#969, STORY_ADAPTATION_SHOT_PLAN_ENABLED): the `Shot:` hint follows Pass B's
    planned shot and camera move (see shot_camera.select_shot_and_camera).

    Each AdaptedClip dict uses camelCase keys (serialized from the CamelCompatModel):
      action, dialogue, emotionalBeat, charactersFeatured, characterEmotions,
      focusCharacter, shotType, cameraMovement, transitionOut, colorPalette,
      lightingMood, lightingStyle, atmosphere, estimatedDurationSeconds,
      backgroundContext, soundDesignHint, location, timeOfDay, weather
    """
    lines = [
        "CLIP SPECIFICATIONS (follow exactly — do not invent content):",
        "",
    ]

    # Beat-tagging contract, emitted once per prompt rather than once per scene — the
    # shared paragraph is ~400 chars and a long episode carries 30 patterned scenes.
    # Guarded so a run with no resolvable pattern renders byte-identically to before.
    if any(
        scene.get("clips") and get_pattern(scene.get("directionPatternId"))
        for scene in adapted_scenes
    ):
        lines.append(DIRECTION_PATTERN_TAGGING_INSTRUCTION)
        lines.append("")

    for scene_idx, scene in enumerate(adapted_scenes, 1):
        scene_title = scene.get("sceneTitle") or ""
        lines.append(f"Scene {scene_idx}: {scene_title}")

        clips = scene.get("clips") or []

        # Production context view (epic #634 slice-2, #640) — composed on read from the
        # canonical global tier + scene + clip fields, never stored. Surfaces `pacing`
        # (scene.rhythm if authored, else derive_pacing() fallback — #686/#690) into the
        # prompt as proof the assembler threads doc+scene+clip. All other view fields
        # already emit as their own canonical lines above/below, so only this one is
        # surfaced here.
        if clips:
            _scene_ctx = build_production_context(
                clips[0], scene, global_ctx, series_guide, honor_plan=honor_shot_plan
            )
            lines.append(f"  Pacing: {_scene_ctx['sceneFlow']['pacing']}")

        # Indented to the scene body's level (same as `Pacing:` above) so the block reads
        # as scoped to this scene — flush-left it parses as a new top-level prompt section
        # and the model applies it prompt-wide, which is exactly what #811's per-scene
        # rephrasing was for. Guarded on `clips` for the same reason `Pacing:` is: beat
        # guidance for a clip-less scene has nothing to attach to.
        if clips:
            pattern_block = build_direction_pattern_block(scene.get("directionPatternId"))
            if pattern_block:
                lines.append(textwrap.indent(pattern_block, "  "))

        for clip_idx, clip in enumerate(clips, 1):
            lines.append(f"  Clip {clip_idx}:")

            # Observability (#634/#640): the production-context view collapses the scattered
            # native fields (global tier + scene flow + per-clip action/env/visual) into one
            # per-clip snapshot. Debug-level — off in normal runs, on when diagnosing clip drift.
            logger.debug(
                "[STORYBOARD] production_context scene=%s clip=%s: %s",
                scene_idx, clip_idx,
                build_production_context(clip, scene, global_ctx, series_guide, honor_plan=honor_shot_plan),
            )

            action = clip.get("action") or ""
            lines.append(f"    Action: {action}")

            # SAS-3 (#655): shotType/cameraMovement have no producer post-split (Pass A
            # dropped them, Pass B never owned them) — StoryboardGenerator decides them here,
            # deterministically, from the scene's directionArchetype (Pass B) + clip position/
            # duration, falling back to a #687-declared clip.shotType / #690-declared
            # scene.movement when present (see shot_camera.py).
            shot_type, camera_movement = select_shot_and_camera(
                clip, scene, clip_idx - 1, len(clips), honor_plan=honor_shot_plan
            )
            lines.append(f"    Shot: {shot_type} / {camera_movement}")

            focus_character = clip.get("focusCharacter") or ""
            lines.append(f"    Focus: {focus_character}")

            characters_featured = clip.get("charactersFeatured") or []
            lines.append(f"    Characters: {', '.join(characters_featured) if characters_featured else '—'}")

            character_emotions: dict = clip.get("characterEmotions") or {}
            if character_emotions:
                emotions_str = ", ".join(f"{name}: {emotion}" for name, emotion in character_emotions.items())
            else:
                emotions_str = "—"
            lines.append(f"    Emotions: {emotions_str}")

            dialogue = clip.get("dialogue") or "none"
            lines.append(f"    Dialogue: {dialogue}")
            if clip.get("dialogue") and clip.get("speaker"):
                lines.append(f"    Speaker: {clip['speaker']}")

            emotional_beat = clip.get("emotionalBeat") or ""
            lines.append(f"    Emotional beat: {emotional_beat}")

            color_palette = clip.get("colorPalette") or []
            lines.append(f"    Color palette: {', '.join(color_palette) if color_palette else '—'}")

            lighting_mood = clip.get("lightingMood") or ""
            lines.append(f"    Lighting: {lighting_mood}")

            lighting_style_fragment = resolve("lighting_style", clip.get("lightingStyle"))
            if lighting_style_fragment:
                lines.append(f"    Lighting style (hard constraint): {lighting_style_fragment}")

            atmosphere = clip.get("atmosphere") or ""
            lines.append(f"    Atmosphere: {atmosphere}")

            duration = clip.get("estimatedDurationSeconds")
            lines.append(f"    Duration: {duration if duration is not None else '—'}s")

            transition_out = effective_transition_out(clip, scene) or "—"
            lines.append(f"    Transition out: {transition_out}")

            background_context = clip.get("backgroundContext") or "—"
            lines.append(f"    BG context: {background_context}")

            # Effective env = clip override ?? scene environment (issue #643) — inheriting
            # keeps every clip in a scene structurally continuous unless it explicitly overrides.
            _eff_env = effective_environment(clip, scene)
            environment_fragments = [
                resolve("location", _eff_env["location"]),
                resolve("time_of_day", _eff_env["timeOfDay"]),
                resolve("weather", _eff_env["weather"]),
            ]
            environment_fragment = " ".join(f for f in environment_fragments if f)
            if environment_fragment:
                lines.append(f"    Environment (hard constraint): {environment_fragment}")

            sound_design_hint = effective_sound_cue(clip, scene) or "—"
            lines.append(f"    Sound hint: {sound_design_hint}")

        lines.append("")

    return "\n".join(lines)


def build_translation_mode_instructions() -> str:
    """Return the prompt instruction block for V2 clip-spec translation mode."""
    return """\
**[TRANSLATION MODE — translate each clip spec into prompts, do not invent content]**

For every clip in the CLIP SPECIFICATIONS block above, produce the following output fields:
- `imagePrompt`: Use `shotType` as the framing prefix (e.g. "Close-up of..."). Incorporate character emotions as expression descriptions. Append `colorPalette` and `lightingMood` as a style suffix; if a "Lighting style (hard constraint)" line is present, incorporate it verbatim as a stronger lighting directive than the free-text Lighting line. If an "Environment (hard constraint)" line is present, incorporate it (time of day, weather, location) so the frame's lighting and setting match the clip's environment.
- `imagePromptEnd`: End-frame variant of `imagePrompt` showing the clip's resolved emotional state. Inherit the same "Environment (hard constraint)" setting as `imagePrompt`.
- `videoPrompt`: Use `cameraMovement` (e.g. "Camera slowly dollies in..."). Append `atmosphere` as environmental context. If an "Environment (hard constraint)" line is present, also append/incorporate it as environmental context. Use `transitionOut` to inform the ending beat. Append `colorPalette` and `lightingMood` as a style suffix; if a "Lighting style (hard constraint)" line is present, incorporate it verbatim as a stronger lighting directive than the free-text Lighting line. Modulate the camera tempo + motion energy to the scene's "Pacing" value (see Rules) — WITHOUT changing `length`.
- `soraVideoPrompt`: Sora-optimized version of `videoPrompt` (cinematic language, physically plausible motion).
- `veoVideoPrompt`: Veo-optimized version of `videoPrompt` (similar structure to soraVideoPrompt).
- `backgroundPrompt`: Seed from `backgroundContext`; the AI may expand with style, but the physical space described in `backgroundContext` must be preserved verbatim as the starting point. If an "Environment (hard constraint)" line is present, incorporate it as a stronger environmental directive than `backgroundContext` alone — it must not be contradicted, but `backgroundContext` still supplies the concrete place description.
- `dialogue`: Copy verbatim from clip spec `dialogue` (use empty string if spec says "none").
- `speaker`: Copy from clip spec `Speaker` (use empty string if spec says "none" or has no Speaker).
- `sfx` / `bgm`: Derive from `soundDesignHint`.
- `length`: Use `estimatedDurationSeconds` verbatim (already snapped to the Seedance 5/8/10s grid; format as Korean e.g. "8초"). Do not substitute any other value.

Rules:
- Do NOT invent actions, characters, or emotions not present in the clip spec.
- `characterEmotions` affects both `imagePrompt` (expression description) and `videoPrompt` (performance direction).
- `atmosphere` is appended to `videoPrompt` as environmental context; the "Environment (hard constraint)" line (when present) is also incorporated into `imagePrompt`/`imagePromptEnd`, appended to `videoPrompt`, and folded into `backgroundPrompt`.
- Scene "Pacing" shapes the video tempo of every clip in that scene — it is a rhythm/energy directive, NEVER a duration change (`length` stays exactly as given):
  - `slow_burn`: lingering holds, slow sustained camera moves, minimal cutting energy, patient framing.
  - `steady`: balanced, even camera motion; neither rushed nor languid.
  - `fast_paced`: kinetic camera, quick punches of motion, urgent push-ins/whip movement, high cutting energy.
  - `climax_explosive`: peak intensity — hard push-ins and fast tracking, no camera shake, hardest motion contrast; the visual climax of the sequence.
- Every clip in the spec must produce exactly one output clip. Do not merge or split clips.
"""
