"""I2V action-script + per-clip causal narrative prompts and schema (issue #646).

Pure string/schema builders + defensive apply logic — no I/O, no genai/credits
coupling. Mirrors app.prompts.story_adaptation's Pass A (action_script +
clip_narrative), adapted for image-to-video clip fields (story/dialogue/sfx,
no clipIndex/transitionOut). Used by
app.workers.handlers.i2v_storyboard_generation (wiring is child #647).
"""

import re

from app.prompts.base import PromptTemplate

I2V_ACTION_SCRIPT_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "scenes": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "scene_index": {"type": "INTEGER"},
                    "action_script": {"type": "STRING"},
                    "clips": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "clip_index": {"type": "INTEGER"},
                                "clip_narrative": {"type": "STRING"},
                            },
                            "required": ["clip_index", "clip_narrative"],
                        },
                    },
                },
                "required": ["scene_index", "action_script", "clips"],
            },
        },
    },
    "required": ["scenes"],
}


def _extract_primary_actor(text: str) -> str:
    """Mirrors i2v_storyboard_generation._extract_primary_actor.

    Duplicated (not imported) to avoid a prompts<->handler circular import
    once #647 wires this module into the handler.
    """
    if not text:
        return "인물"
    match = re.search(r'\b([A-Z][A-Z0-9_]{1,})\b', text)
    if match:
        return match.group(1)
    return "인물"


def _build_i2v_action_script_prompt(scenes: list[dict]) -> str:
    blocks = []
    for scene_index, scene in enumerate(scenes):
        clips = scene.get("clips", [])
        if not clips:
            continue
        clip_lines = []
        for i, c in enumerate(clips):
            subject = _extract_primary_actor(str(c.get("story", "")) + " " + str(c.get("dialogue", "")))
            clip_lines.append(
                f"  [clip {i}] subject: {subject}"
                f" | story: {c.get('story', '')}"
                f" | dialogue: {c.get('dialogue') or ''}"
                f" | sfx: {c.get('sfx') or ''}"
            )
        blocks.append(f"씬 {scene_index}:\n" + "\n".join(clip_lines))
    scenes_block = "\n\n".join(blocks)
    return f"""각 씬의 순서대로 정렬된 클립들을 엮어, 그 씬을 관통하는 연속적인 액션 라인 산문 대본
(action_script)을 작성하세요. 다음 규칙을 반드시 지키세요:

- 현재 시제(present tense)와 짧은 문장을 사용하세요.
- 캐릭터의 이름(NAME)을 문장의 주어로 사용하세요.
- 클립 순서를 존중하고, "Suddenly / Then / As" 같은 연결어로 클립들을 매끄럽게 이으세요.
- 대사(dialogue)는 그 감정 톤과 함께 자연스럽게 산문에 녹여 넣으세요.
- 카메라 용어(ECU, push-in, pan 등)는 절대 사용하지 마세요 — 오직 액션 / 표정 / 대사만 서술하세요.
- 클립에 없는 사건을 새로 지어내지 마세요.
- action_script는 클립의 story/dialogue 텍스트와 반드시 같은 언어로 작성하세요 — 번역하지 마세요.

추가로, 각 씬의 clips 배열에 있는 클립마다 clip_narrative(클립별 인과적 서술)를 작성하세요:
- clip_narrative는 "직전 클립에서 방금 무슨 일이 일어났는지 → 이 클립에서 무엇을 하는지"로 이어지는
  인과적 연결과, 그 과정에서 발생하는 감정적 변화(emotional shift)를 함께 담은 1~2문장이어야 합니다.
- action_script와 동일한 규칙을 따르세요: 현재 시제, 캐릭터 이름(NAME)을 주어로 사용, 카메라 용어
  절대 금지(액션 / 표정 / 대사만 서술), 클립에 없는 사건을 새로 지어내지 마세요.
- 씬의 첫 클립은 직전 클립이 없으므로, 씬 진입 시점의 상황 → 이 클립이 하는 일로 서술하세요.
- clip_narrative는 클립의 story/dialogue 텍스트와 반드시 같은 언어로 작성하세요 — 번역하지 마세요.
- 씬의 모든 클립(clip_index)에 대해 빠짐없이 clip_narrative를 작성하세요.

씬 목록:
{scenes_block}

각 씬(scene_index)마다 하나의 {{scene_index, action_script, clips: [{{clip_index, clip_narrative}}, ...]}}를
JSON으로 출력하세요."""


def _apply_i2v_action_script(scenes: list[dict], items: list[dict]) -> None:
    """Defensive apply — matches clips by position (enumerate index), not
    clipIndex, since I2V clips lack a stable clipIndex. Never raises; skips
    on index/type mismatch.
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

        action_script = item.get("action_script")
        if isinstance(action_script, str) and action_script.strip():
            scenes[scene_index]["actionScript"] = action_script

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
            clip_narrative = rc.get("clip_narrative")
            if isinstance(clip_narrative, str) and clip_narrative.strip():
                clips[clip_index]["clipNarrative"] = clip_narrative


# PromptTemplate wrapper — version-tracking only (#714). The handler keeps calling
# _build_i2v_action_script_prompt directly for rendering; this exists so its `meta={...}`
# dict can read `.version` instead of hardcoding a literal string. Version matches today's
# inline literal exactly — no version is changing. model is chosen at runtime via
# settings.story_adaptation_reasoning_llm_model, so it is left blank here.
ACTIVE_I2V_ACTION_SCRIPT_PROMPT = PromptTemplate(
    id="i2v_action_script", version="v1", model="", _render=_build_i2v_action_script_prompt,
)
