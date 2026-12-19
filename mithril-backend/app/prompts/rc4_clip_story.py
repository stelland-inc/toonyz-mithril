"""Step 6 story audit (2026-12-19): what 06 is told when the clip carries the approved Direction's words itself.

With ``rc4_story_in_clips_enabled`` the clip request is the approved words (``app.core.rc4_clip_story``) with 06's text
beside them in English. 06 then has one job left: to say the same in English, whole and in order. Its block is appended
last to whichever 06 template the other gates chose, as ``rc4_shot_intent`` does for 05: its own ID, version and hash,
made on use, with its English sibling (#1122).
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate

STORY_VERSION = "clip-story-v1"

RC4_CLIP_STORY_RULES = "\n".join((
    "## 승인된 연출을 빠짐없이 영어로 옮기기",
    "- 영상 요청에는 승인된 연출의 글(entry_state, acting, exit_state, camera_movement, audio_intent)이 원문 그대로 먼저 들어가고, "
    "provider_prompt는 그 옆에서 같은 내용을 영어로 읽어 주는 글이다. 새로 지은 이야기가 아니라 충실한 번역이어야 한다.",
    "- 순서는 entry_state, acting(주어진 순서), exit_state, camera_movement, audio_intent다. 모든 동작과 결과를 하나도 빼지 않는다. "
    "예: 문이 닫혀 오고 있다고 쓰여 있으면 닫혀 오고 있다고 쓴다. 이미 멈춘 문으로 바꾸지 않는다.",
    "- 연출에 없는 동작, 인물, 물건, 감정, 카메라 움직임을 더하지 않는다. 샷 도중에 들어오는 인물이나 꺼내는 물건을 처음부터 있는 것으로 "
    "쓰지 않는다.",
    "- 인물은 영어 이름으로, 누가 무엇을 하는지 문장마다 분명하게 쓴다. 대사는 옮기지 않는다(따로 들어간다). audio_intent의 음악은 쓰지 않는다.",
    "- 입력에 shot_intent가 있으면, key가 true인 샷은 반드시 꽂혀야 하는 순간이다. 그 동작과 결과가 또렷이 읽히도록 쓰되 effect의 말은 옮기지 않는다.",
    "- 이 규칙이 앞의 길이·문체 규칙과 부딪히면 이 규칙이 앞선다.",
))

_CACHE: dict[str, PromptTemplate] = {}


def video_request(base: PromptTemplate) -> PromptTemplate:
    """The 06 template with the story block, last; its English sibling is registered with it."""

    def render() -> str:
        return base.render() + "\n\n" + RC4_CLIP_STORY_RULES

    if base.id not in _CACHE:
        from app.prompts.rc3_english import english, stage_of_block  # noqa: PLC0415
        from app.prompts.registry import (
            ENGLISH_TEMPLATES,  # noqa: PLC0415 - the registry reads every template module
        )

        made = PromptTemplate(
            id=f"{base.id}_story", version=f"{base.version}.{STORY_VERSION}", model=base.model, _render=render,
            _hash_extra=(base.content_hash, RC4_CLIP_STORY_RULES))
        if stage_of_block(made.render()) is not None:
            ENGLISH_TEMPLATES.setdefault(made.id, english(made))
        _CACHE[base.id] = made
    return _CACHE[base.id]
