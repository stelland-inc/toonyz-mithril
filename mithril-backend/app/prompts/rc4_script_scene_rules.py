"""Three rules for the script step that the PD's 2026-12-21 edit of 01, 02 and 07 no longer says (owner, 2026-12-28).

Places and times that differ are kept apart, spoken words are dialogue beats, and the script goes on to its last required
result. They are Mithril's own block, not lines of the PD's ``.txt`` files, so the next edit of those files cannot drop
them. General wording on purpose: the lost sentences spoke of one story (intent/1072).

Added to the template the handler chose, only with ``rc4_script_scene_rules_enabled``; without it nothing here is used.
The English sibling is made by ``rc3_calls.stage_template``. Pure.
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate
from app.prompts.rc3_language import ADAPTATION, SEMANTIC_REVIEW, STORY

VERSION = "scene-v1"

SCENE_RULES: dict[str, str] = {
    STORY: "\n".join((
        "## 장소와 시간 구분 규칙",
        "- 장소나 시간대, 현실 층위(현재·회상·꿈 등)가 바뀌면 그 사실을 해당 events의 cause·result와 locations의 facts에 "
        "원작 근거와 함께 적는다. 바뀐다는 이유만으로 새 사건을 만들지 않는다.",
        "- 실제로 다른 장소는 하나의 location_id로 합치지 않는다. 글로서리 장소의 안쪽이나 일부는 장소 ID 규칙을 따른다.",
        "- 글로서리에 시기별 ID가 따로 있으면 그 ID를 그대로 쓰고, 없으면 같은 장소의 과거와 현재는 같은 ID를 쓴다.",
    )),
    ADAPTATION: "\n".join((
        "## 장면과 발화 구분 규칙",
        "- 장소, 시간대 또는 현실 층위(현재·회상·꿈 등)가 실제로 바뀌면 scene을 나누고, 서로 다른 장소나 시간대의 일을 한 "
        "beat에 묶지 않는다. 이어지는 행동 사이의 짧은 시간 흐름이나, 화면이 한 장소에 머무는 통화 때문에 scene을 나누지는 "
        "않는다.",
        "- narrative_plan이 있으면 compressed는 into가 말하는 한 순간의 장소와 시간으로 쓴다. into가 여러 장소를 보여주면 "
        "장소별로 scene을 나눈다.",
        "- 인물이 소리 내어 하는 말은 dialogue beat로 쓰고, action이나 reaction의 text 안에 넣지 않는다. 원작에서 소리 내어 "
        "읽은 글도 dialogue다. 소리 내어 말하지 않은 화면의 글자, 제목·속담·글귀의 단순 인용, 속마음은 spoken으로 바꾸지 "
        "않는다.",
        "- 이번 영상이 다루는 마지막 필수 행동과 결과까지 beats에 쓴 뒤 끝낸다. brief.purpose가 trailer이면 결말은 보여주지 "
        "않는다.",
    )),
    SEMANTIC_REVIEW: "\n".join((
        "## 장면과 발화 구분 검수 규칙",
        "- 다음도 확인해 findings에 기록한다. (가) 서로 다른 장소나 시간대, 현실 층위의 일이 한 scene, beat 또는 "
        "location_ref에 묶였는지, (나) 인물이 소리 내어 한 말이 action이나 reaction의 text 안에 들어 있는지, (다) 이번 "
        "영상이 다루는 마지막 필수 결과가 실제 beats에 있는지.",
        "- 다음은 (가)의 문제가 아니다: 같은 장소의 과거와 현재가 같은 location_ref를 쓰는 것, 한 장소의 안쪽이나 일부(방, "
        "층, 입구 등)가 그 장소의 location_ref를 쓰는 것, 이어지는 행동 사이의 짧은 시간 흐름, 화면이 한 장소에 머무는 통화. "
        "다만 StoryPack.locations에 그 방이나 시기의 ID가 따로 있는데 쓰지 않았다면 (가)의 문제다.",
        "- 다음은 (나)의 문제가 아니다: 속마음, 화면의 글자, 아무도 소리 내어 말하지 않은 단순 인용, actor_refs가 비어 있고 "
        "따옴표로 묶인 action(화자를 정할 수 없는 말).",
        "- brief.purpose가 trailer이면 결말을 보여주지 않은 것은 (다)의 문제가 아니다.",
    )),
}


def with_scene_rules(template: PromptTemplate, stage: str) -> PromptTemplate:
    """``template``'s text with ``stage``'s rules appended; its own ID, version and hash."""
    rules = SCENE_RULES[stage]

    def render() -> str:
        return template.render() + "\n\n" + rules

    return PromptTemplate(
        id=f"{template.id}_scene",
        version=f"{template.version}.{VERSION}",
        model=template.model,
        _render=render,
        _hash_extra=(template.content_hash, rules),
    )
