"""I2V Pass-2 narrative-native videoPrompt regen — schema + prompt builder (issue #648).

Pure string/schema builders + defensive apply logic — no I/O, no genai/credits
coupling. Text-only rewrite of each clip's Seedance `videoPrompt` grounded in
`clipNarrative` (#646/#647) instead of a generic still description. Camera
composition (if any) still has final say: the handler re-applies
`_apply_camera_composition_to_result` AFTER this pass as a guard rail. Used
by app.workers.handlers.i2v_storyboard_generation.
"""

from app.prompts.base import PromptTemplate

I2V_VIDEO_PROMPT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_index": {"type": "INTEGER"},
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "video_prompt": {"type": "STRING"},
                            },
                            "required": ["clip_index", "video_prompt"],
                        },
                    },
                },
                "required": ["scene_index", "clips"],
            },
        },
    },
    "required": ["scenes"],
}


def _camera_hint_from_composition(composition: dict | None) -> str:
    _NONE = "none — infer one primary camera instruction from the beat"
    if not isinstance(composition, dict):
        return _NONE
    parts = [
        str(composition.get(k)).strip()
        for k in ("shotSize", "angle", "impliedMovement")
        if str(composition.get(k) or "").strip()
    ]
    return ", ".join(parts) if parts else _NONE


def _build_i2v_video_prompt_prompt(scenes: list[dict]) -> str:
    blocks = []
    for scene_index, scene in enumerate(scenes):
        clips = scene.get("clips", [])
        if not clips:
            continue
        clip_lines = []
        for i, c in enumerate(clips):
            clip_lines.append(
                f"  [clip {i}] story: {c.get('story', '')}"
                f" | dialogue: {c.get('dialogue') or ''}"
                f" | sfx: {c.get('sfx') or ''}"
                f" | clip_narrative: {c.get('clipNarrative') or ''}"
                f" | background_id: {c.get('backgroundId') or ''}"
                f" | camera_hint: {_camera_hint_from_composition(c.get('cameraComposition'))}"
            )
        blocks.append(f"Scene {scene_index}:\n" + "\n".join(clip_lines))
    scenes_block = "\n\n".join(blocks)
    return f"""Rewrite the Seedance image-to-video prompt (video_prompt) for every clip below, using
clip_narrative as the primary source of causal motion — what just happened, and what this clip
does about it — instead of a generic still description. Follow these rules exactly:

- 6-step structure: preserve/reference intent, specific subject or role (pronoun/role, not a
  character name), one concrete motion grounded in clip_narrative, visible environment or
  preserved setting with one lighting detail, exactly one primary camera instruction, a specific
  style anchor, and constraints.
- Start from preservation ("preserve composition, colors, identity, lighting" or equivalent) —
  this is image-to-video, not text-to-video, so do not re-describe every visible detail.
- Camera: use exactly one primary instruction. If camera_hint is not "none", follow its intent;
  otherwise infer one instruction from the beat ("Camera fixed, locked-off" for dialogue/still
  beats, "camera slow push-in" for emotional close beats, "camera tracking shot" only for
  walking/action beats).
- Dialogue clips may include restrained speaking motion when a face is described as visible
  ("she speaks softly, head angle stays still") — do not invent speech otherwise.
- Constraints: avoid jitter, avoid temporal flicker, avoid bent limbs for character clips, avoid
  identity drift for recurring characters, avoid random Japanese elements.
- Use pronouns or role descriptions instead of character names.
- 40-80 English words total.
- Do not invent events absent from story/dialogue/sfx/clip_narrative.

Clips:
{scenes_block}

For every scene (scene_index) and every clip (clip_index) above, output
{{scene_index, clips: [{{clip_index, video_prompt}}, ...]}} as JSON."""


def _apply_i2v_video_prompts(scenes: list[dict], items: list[dict]) -> None:
    """Defensive apply — overwrites clip['videoPrompt'] only where a valid, non-empty
    video_prompt is returned. Matches by enumerate position (I2V clips have no clipIndex).
    Never raises; skips on index/type mismatch. Caller must still run
    _ensure_seedance_i2v_prompt + camera-composition override AFTER this as final guard rails.
    """
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            scene_index = int(item.get("scene_index"))
        except (TypeError, ValueError):
            continue
        if not (0 <= scene_index < len(scenes)):
            continue

        clips = scenes[scene_index].get("clips", [])
        for rc in item.get("clips", []) or []:
            if not isinstance(rc, dict):
                continue
            try:
                clip_index = int(rc.get("clip_index"))
            except (TypeError, ValueError):
                continue
            if not (0 <= clip_index < len(clips)):
                continue
            video_prompt = rc.get("video_prompt")
            if isinstance(video_prompt, str) and video_prompt.strip():
                clips[clip_index]["videoPrompt"] = video_prompt.strip()


# PromptTemplate wrapper — version-tracking only (#714). The handler keeps calling
# _build_i2v_video_prompt_prompt directly for rendering; this exists so its `meta={...}`
# dict can read `.version` instead of hardcoding a literal string. Version matches today's
# inline literal exactly — no version is changing. model is chosen at runtime via
# settings.story_adaptation_reasoning_llm_model, so it is left blank here.
ACTIVE_I2V_VIDEO_PROMPT_PROMPT = PromptTemplate(
    id="i2v_video_prompt", version="v1", model="", _render=_build_i2v_video_prompt_prompt,
)
