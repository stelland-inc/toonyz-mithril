"""ShotSpec: pure projection of a completed clip + its stage-05 intent into a single
object stating what the clip was *supposed* to be (#867, WP1 of the AWS GPU eval lane).

The intent is split across two documents and one derivation, and all three are needed:

  * `ClipDocument` (storyboard output) — `clipUid`/`sceneUid`, `length`, `backgroundId`,
    and the `directionAnalysis` sub-doc.
  * `AdaptedClip` + `AdaptedScene` (stage 05) — `charactersFeatured`, and the declared
    inputs to the shot grammar.
  * `shot_camera.select_shot_and_camera` — the *actual* shotType/cameraMovement. These
    are NOT fields on `ClipDocument`; `storyboard_generation.py:500` derives them and
    spends them straight into the prompt text without persisting them. Re-deriving here
    with the same pure function is what makes the pair recoverable, and it reproduces
    exactly what reached the model rather than a declared value that may never have won.

Design rules (do not relax without re-reading the issue):

1. Every field must be independently checkable against a rendered clip. `style_mood` is
   the one deliberate exception — it is taste, not an assertion, and is carried only as
   context for the judge prompt, never scored against.
2. This module owns the shot struct. An evaluator must not define its own — that turns
   the comparison into evaluator-vs-evaluator instead of output-vs-intent.
3. **Unknown is `None`, never a plausible default.** A clip we cannot resolve a shot type
   for must not claim `"medium"`, and one with an unparseable `length` must not claim
   `0` — an evaluator cannot tell a defaulted field from an asserted one, and every such
   field becomes a guaranteed false positive the moment the gate has teeth (#870).

There is deliberately no `shots[]` field. `_clamp_shots` runs inside
`build_direction_analysis_result`, but the clamped arrays are spent on the four video
prompts and never written to the `directionAnalysis` doc, so multi-shot structure is not
recoverable from a stored clip. Re-add this only alongside a writer that persists it.

Pure functions only — no I/O, no genai. Mirrors the style of `clip_duration.py` /
`shot_camera.py`.
"""
from __future__ import annotations

import re

from pydantic import BaseModel

from app.core.shot_camera import select_shot_and_camera

_VARIANTS = ("a", "b", "c", "d")


class ShotSpec(BaseModel):
    """What one clip was supposed to be, for evaluator-vs-intent comparison.

    A `None` on any field means "no intent recorded" — the evaluator must skip that
    field, not score the clip against a filled-in guess. See design rule 3.
    """

    clip_uid: str | None = None
    scene_uid: str | None = None
    variant: str = "a"
    duration_seconds: int | None = None
    shot_type: str | None = None
    camera_movement: str | None = None
    archetype: str | None = None
    style_mood: str | None = None
    action: str | None = None
    static_description: str | None = None
    lighting_notes: str | None = None
    negative_constraints: str | None = None
    characters: list[str] = []
    background_id: str | None = None


def _parse_length_seconds(length: object) -> int | None:
    """Parse a clip's `length` ('8초', written by `storyboard_generation.py:1219`) to
    integer seconds. Returns None — not 0 — for anything unparseable: a duration we
    never assigned is unknown, and 0 would read to the technical QC gate as a violation.
    """
    match = re.match(r"\s*(\d+)", str(length or ""))
    return int(match.group(1)) if match else None


def _text(value: object) -> str | None:
    """Firestore stores these as `""` when the model emitted nothing. Empty is absent."""
    return value.strip() or None if isinstance(value, str) else None


def _resolve_action(direction: dict, variant: str) -> str | None:
    """`narrativeAction` (#633) is the sanitized present-tense motion and is variant-
    independent; the per-variant `dynamicDescription{A-D}` is the fallback for clips
    generated before #633 or without a resolved `clipNarrative`."""
    return _text(direction.get("narrativeAction")) or _text(
        direction.get(f"dynamicDescription{variant.upper()}")
    )


def _characters(adapted_clip: dict) -> list[str]:
    """`AdaptedClip.charactersFeatured` (`types.ts:263`) — a clean array of character
    names, which is what WP4's continuity check needs to know who should be on screen.

    Deliberately not `ClipDocument.characterInfo`: the backend storyboard schema
    (`storyboard_generation.py:118-155`) never emits it, and where the legacy frontend
    path does, it is free text of the shape `"AREL=Protagonist's son, 19-year-old"` whose
    internal commas make it unsplittable into names.
    """
    featured = adapted_clip.get("charactersFeatured")
    if not isinstance(featured, list):
        return []
    return [name.strip() for name in featured if isinstance(name, str) and name.strip()]


def build_shot_spec(
    clip: dict,
    *,
    adapted_clip: dict | None = None,
    scene: dict | None = None,
    clip_index: int = 0,
    clip_count: int = 1,
    variant: str = "a",
    honor_plan: bool = False,
) -> ShotSpec:
    """Project one completed clip and its stage-05 intent into a ShotSpec.

    `clip` is the storyboard `ClipDocument`; `adapted_clip` / `scene` are the `AdaptedClip`
    and `AdaptedScene` it came from, joined by `clipUid` / `sceneUid` (#806/#807) rather
    than by position. `clip_index` / `clip_count` are the clip's position within its
    scene, which `select_shot_and_camera` needs for the Visual Hook and Double Contrast
    rules.

    Every input beyond `clip` is optional and its absence narrows the spec instead of
    faking it:

      * no `adapted_clip`/`scene` -> `shot_type`, `camera_movement` and `characters` are
        unset. The shot grammar is a function of the scene's archetype and the clip's
        position; without them there is nothing to re-derive from.
      * `honor_plan` must match the flag the storyboard ran under (STORY_ADAPTATION_SHOT_PLAN_ENABLED,
        #969), so the re-derived shot is the one that reached the model.
      * no `directionAnalysis` on the clip (the job never ran, or failed open) -> the
        direction-sourced fields are unset. Duration, shot grammar and background still
        resolve.
    """
    if variant not in _VARIANTS:
        raise ValueError(f"variant must be one of {_VARIANTS}, got {variant!r}")

    direction = clip.get("directionAnalysis")
    direction = direction if isinstance(direction, dict) else {}

    shot_type: str | None = None
    camera_movement: str | None = None
    if adapted_clip is not None and scene is not None:
        shot_type, camera_movement = select_shot_and_camera(
            adapted_clip, scene, clip_index, clip_count, honor_plan=honor_plan
        )

    return ShotSpec(
        clip_uid=_text(clip.get("clipUid")),
        scene_uid=_text(clip.get("sceneUid")),
        variant=variant,
        duration_seconds=_parse_length_seconds(clip.get("length")),
        shot_type=shot_type,
        camera_movement=camera_movement,
        archetype=_text(direction.get("sceneArchetype")),
        style_mood=_text(direction.get("styleMood")),
        action=_resolve_action(direction, variant),
        static_description=_text(direction.get("staticDescription")),
        lighting_notes=_text(direction.get("lightingNotes")),
        negative_constraints=_text(direction.get("negativeConstraints")),
        characters=_characters(adapted_clip or {}),
        background_id=_text(clip.get("backgroundId")),
    )


def find_adapted_clip(
    scenes: list[dict],
    clip_uid: str | None,
    scene_index: int | None,
    clip_index: int | None,
) -> tuple[dict | None, dict | None, int, int, str]:
    """Locate (adapted_clip, scene, clip_index, clip_count, join_kind) for one render.

    Prefers `clipUid` — the whole point of #807/#867's positional-drift-safe stamp. Falls
    back to positional indices, which is correct only if the adaptation has not been
    re-run since the render; the returned `join_kind` says which happened, so a later
    disagreement can be attributed rather than argued about.

    Lives here rather than in a script because two callers need the identical resolution
    order: `scripts/build_shotspec_eval_set.py`, which builds #875's labelled set, and the
    WP5 chaining site in `video_generation.py`, which builds the production payload. If
    those two joined differently, the probe's model ranking would not transfer to
    production — the exact drift this module's pure-projection style exists to prevent.
    """
    if clip_uid:
        for scene in scenes:
            clips = scene.get("clips")
            if not isinstance(clips, list):
                continue
            for i, clip in enumerate(clips):
                if isinstance(clip, dict) and clip.get("clipUid") == clip_uid:
                    return clip, scene, i, len(clips), "uid"

    if scene_index is not None and clip_index is not None and scene_index < len(scenes):
        scene = scenes[scene_index]
        clips = scene.get("clips")
        if isinstance(clips, list) and clip_index < len(clips):
            return clips[clip_index], scene, clip_index, len(clips), "positional"

    return None, None, 0, 1, "unresolved"
