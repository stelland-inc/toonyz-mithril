"""Clip callbacks (#926, epic #925).

A bookend beat ("the opening repeated with new meaning") used to leak into the
clip `action` as an editing note ("draws the dagger from the opening hook").
The model now states that intent in a structured per-clip `callback` instead,
and `action` stays on-screen content only.

Coordinates, in order of life:

1. Model output: `scene_index` / `clip_index` are the output-order index of the
   target scene and the target's index within that scene's `clips` array, as the
   model emitted it. `parse_callback` carries them as `scenePosition` /
   `clipPosition`, deliberately not `clipIndex`: a clip's own `clipIndex` is
   renumbered globally 1..N (`renumber_clip_indices`), so the two would disagree.
2. `_to_camel_case_result` may expand one model clip into several
   (`_build_clips_for_shot_count`), so `remap_callbacks` rewrites the
   positions to the *expanded* `adaptedScenes`, pointing at the first expanded
   clip of the target. Only the first expanded clip of the source carries the
   callback.
3. `resolve_clip_callbacks` runs after `backfill_scene_and_clip_uids`, replaces
   the positions with `targetClipUid` / `targetSceneUid` and persists only
   `{kind, change?, targetClipUid, targetSceneUid}`. Positions are never stored:
   they go stale the moment a user deletes or reorders a clip, the uids do not.

Every function here is fail-soft: a bad callback is dropped, never raised — this
runs on the completion path and must not be the thing that fails a job.
"""

import logging
from typing import Any

logger = logging.getLogger(__name__)

CALLBACK_KINDS = ("repeat", "echo", "mirror")


def parse_callback(raw: object) -> dict | None:
    """Model `callback` object -> camelCase dict, or None when absent/unusable."""
    if not isinstance(raw, dict):
        return None
    try:
        scene_index = int(raw["scene_index"])
        clip_index = int(raw["clip_index"])
    except (KeyError, TypeError, ValueError):
        return None
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in CALLBACK_KINDS:
        return None
    change = str(raw.get("change") or "").strip() or None
    return {"scenePosition": scene_index, "clipPosition": clip_index, "kind": kind, "change": change}


def remap_callbacks(
    scenes: list[dict],
    first_expanded: dict[tuple[int, int], int],
    pending: list[tuple[int, int, dict]],
) -> None:
    """Attach each pending callback to its (first expanded) source clip.

    `first_expanded` maps (scene position, model clip position) -> position of that
    model clip's first expanded clip in `scenes[scene]["clips"]`. `pending` holds
    (scene position, expanded clip position of the source, parsed callback).
    A callback whose target the model never emitted is dropped.
    """
    dropped = 0
    for scene_pos, clip_pos, cb in pending:
        target = first_expanded.get((cb["scenePosition"], cb["clipPosition"]))
        if target is None:
            dropped += 1
            continue
        scenes[scene_pos]["clips"][clip_pos]["callback"] = {**cb, "clipPosition": target}
    if dropped:
        logger.warning("[STORY-ADAPTATION] dropped %d callback(s) pointing at a nonexistent clip", dropped)


def resolve_clip_callbacks(scenes: Any) -> Any:
    """Replace positions with `targetClipUid` / `targetSceneUid`; drop callbacks that do not resolve.

    Requires uids (call after `backfill_scene_and_clip_uids`). Dropped: target out
    of range, target not strictly earlier in output order (forward or self), or
    target without a uid. Logs once per call.
    """
    if not isinstance(scenes, list):
        return scenes

    dropped = 0
    for scene_pos, scene in enumerate(scenes):
        if not isinstance(scene, dict) or not isinstance(scene.get("clips"), list):
            continue
        for clip_pos, clip in enumerate(scene["clips"]):
            if not isinstance(clip, dict) or "callback" not in clip:
                continue
            cb = clip["callback"]
            target_clip = _target_clip(scenes, cb, (scene_pos, clip_pos))
            if target_clip is None:
                del clip["callback"]
                dropped += 1
                continue
            target_scene = scenes[cb["scenePosition"]]
            clip["callback"] = {
                "kind": cb.get("kind"),
                **({"change": cb["change"]} if cb.get("change") else {}),
                "targetClipUid": target_clip["clipUid"],
                "targetSceneUid": target_scene["sceneUid"],
            }

    if dropped:
        logger.warning("[STORY-ADAPTATION] dropped %d unresolvable callback(s)", dropped)
    return scenes


def _target_clip(scenes: list, cb: object, source: tuple[int, int]) -> dict | None:
    if not isinstance(cb, dict):
        return None
    s, c = cb.get("scenePosition"), cb.get("clipPosition")
    if not isinstance(s, int) or not isinstance(c, int) or s < 0 or c < 0:
        return None
    if (s, c) >= source:  # forward or self
        return None
    if s >= len(scenes) or not isinstance(scenes[s], dict):
        return None
    clips = scenes[s].get("clips")
    if not isinstance(clips, list) or c >= len(clips):
        return None
    clip = clips[c]
    if not isinstance(clip, dict) or not clip.get("clipUid") or not scenes[s].get("sceneUid"):
        return None
    return clip
