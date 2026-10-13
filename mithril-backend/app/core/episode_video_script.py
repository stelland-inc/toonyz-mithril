"""Episode Video Script (EVS) — spec docs/video-script-architecture-spec.md Part B, issue #704.

Projection over the adaptation document, not a new LLM stage (B.1): stage 05 already
runs once per episode (D0: keyed on `part_index`, not `episodeNumber`), so this module
only assembles §5's director-facing document from fields that already exist on
AdaptedScene/AdaptedClip plus the Pass A `episodeGoal`/`emotionCurve`. It never mutates
its inputs and never calls a model.
"""

from app.core.clip_splitting import scene_id as _scene_id


def _normalize_action_script(value) -> list[str]:
    """§5.2 wants string[]; tolerate legacy docs where actionScript is a bare string
    (pre-#704) or absent entirely."""
    if isinstance(value, list):
        return [v.strip() for v in value if isinstance(v, str) and v.strip()]
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    return []


def _project_dialogue(clips: list[dict]) -> list[dict]:
    """Scene-level dialogue array, projected from clip-level `dialogue` strings —
    the clip field itself stays untouched so `_build_action_script_prompt` and the
    storyboard prompt keep working (spec B.2).

    `character` falls back focusCharacter -> charactersFeatured[0], the same chain
    `_build_action_script_prompt` uses. Known imperfection: dialogue spoken by someone
    other than the focus character attributes wrongly — this is not authoritative.

    `timing` is a cumulative offset (seconds) from scene start, summing preceding
    clips' estimatedDurationSeconds. Deliberately not the spec's prose form
    ("4초 침묵 이후") — it's deterministic and derives without a model call.
    """
    lines: list[dict] = []
    elapsed = 0.0
    for clip in clips:
        dialogue = clip.get("dialogue")
        if isinstance(dialogue, str) and dialogue.strip():
            featured = clip.get("charactersFeatured") or []
            character = clip.get("focusCharacter") or (featured[0] if featured else "")
            lines.append({
                "character": character,
                "line": dialogue.strip(),
                "timing": round(elapsed, 1),
            })
        elapsed += float(clip.get("estimatedDurationSeconds") or 0)
    return lines


def _project_scene(scene: dict, scene_index: int) -> dict:
    return {
        "sceneId": _scene_id(scene_index),
        "sceneTitle": scene.get("sceneTitle"),
        # §5.2 purpose — Pass A's scenePurpose enum tag (betrayal/danger/discovery/...),
        # promoted under the document's name. Optional in the Pass A prompt, so it is
        # routinely absent; no fallback, an unset purpose stays unset.
        "purpose": scene.get("scenePurpose"),
        "directingIntent": scene.get("directingIntent"),
        "emotion": scene.get("emotion"),
        "rhythm": scene.get("rhythm"),
        "movement": scene.get("movement"),
        "shotTransition": scene.get("shotTransition"),
        "soundCue": scene.get("soundCue"),
        "directionArchetype": scene.get("directionArchetype"),
        # §5.2 cameraStrategy — alias of cinematicApproach. Exposed under the document's
        # name here; the underlying field is not renamed (churn, no output change).
        "cameraStrategy": scene.get("cinematicApproach"),
        "actionScript": _normalize_action_script(scene.get("actionScript")),
        "dialogue": _project_dialogue(scene.get("clips") or []),
    }


def build_episode_video_script(
    scenes: list[dict],
    *,
    part_index: int | None,
    episode_number: int | None = None,
    episode_goal: str | None = None,
    emotion_curve: str | None = None,
) -> dict:
    """Assemble the EVS (§5.1/§5.2) from an already-generated adaptation document."""
    episode_id = f"episode_{episode_number}" if episode_number is not None else f"part_{part_index}"
    return {
        "episodeId": episode_id,
        "episodeGoal": episode_goal,
        "emotionCurve": emotion_curve,
        "scenes": [_project_scene(scene, i) for i, scene in enumerate(scenes)],
    }
