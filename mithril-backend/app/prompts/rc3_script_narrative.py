"""Stream B (2026-12-17): the 02 adaptation script's block for the narrative plan.

``RC3_SCRIPT_NARRATIVE_RULES`` is Mithril's own block (Korean, like the other 02 blocks), appended last to the 02
template the handler chose, only when ``rc4_narrative_plan_enabled`` is on and a checked plan exists; the payload then
carries ``narrative_plan`` (``app/services/rc4_narrative/prompt_view.py``). Without a plan the template and the payload
are exactly the switch-off ones. The package files stay byte-identical.

The block also asks 02 to tag each scene with the plan beats it shows (``narrative_beat_ids``, the one field the
switch-on 02 schema adds: ``app/services/rc4_narrative/scene_tags.py``). The block tells 02 to follow the plan's on-screen beats, their order and the seconds per part; to keep the climax and
the resolution as real beats; to carry a dropped beat's function; to keep each character's knowledge in step with the
plan; and that the source and StoryPack stay the facts. ``with_narrative_plan`` wraps a 02 template: same text plus the
block, its own ID and version, a hash covering both. The English sibling comes from ``rc3_english`` as for every 02
template (the block sits after the language block, which the sibling swaps). Pure: no I/O.
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate
from app.prompts.rc3_templates import adaptation_script_template

_HEADER = "## 이야기 계획(narrative_plan) 규칙"

_LINES = (
    "- narrative_plan은 이 이야기 전체를 먼저 읽고 정한 계획이다. 사실의 기준은 원문(source)과 StoryPack이고, "
    "narrative_plan은 무엇을 어떤 순서로 얼마 동안 보여줄지의 기준이다. 둘이 어긋나면 원문을 따르고 "
    "status=review와 issues에 어긋난 곳을 기록한다.",
    "- narrative_plan.on_screen의 비트를 그 순서대로 실제 scenes.beats에 담는다. 비트 하나가 action·dialogue·reaction "
    "여러 개가 될 수 있다. compressed에 묶인 비트들은 into가 말하는 한 순간으로 합쳐 보여준다. on_screen에 없는 사건을 "
    "새로 장면으로 만들지 않는다.",
    "- 각 on_screen 비트의 source_refs와 event_refs를 그 비트를 담은 script beats의 source_refs·event_refs에 사용한다"
    "(제공된 ID만). 각 scene의 narrative_beat_ids에는 그 장면이 보여주는 on_screen 비트의 beat_id(B001 등)를 모두 "
    "적는다. compressed로 합친 비트는 묶인 비트를 모두 적는다. 계획의 비트 ID는 narrative_beat_ids 밖에는 쓰지 않는다.",
    "- 장면의 estimated_duration_sec는 narrative_plan.parts의 초 배분을 따른다. 한 구간(part)의 비트를 담은 장면들의 "
    "합이 그 구간의 seconds에 가깝게, 모든 장면의 합이 brief.target_duration_sec에 맞게 정한다.",
    "- 클라이맥스(narrative_plan.climax)와 결말(narrative_plan.resolution_beat_ids의 비트)은 반드시 실제 beats로 존재해야 한다. "
    "클라이맥스는 계획의 reason이 말하는 성격대로 보여준다. 조용한 결정·고백·희생이 클라이맥스라면 더 큰 사건으로 바꾸지 "
    "않는다. 시간이 모자라도 결말을 잘라내지 않고 앞의 부차적 비트를 먼저 줄인다.",
    "- dropped의 비트는 장면으로 만들지 않는다. 그 비트의 기능(원인·정보·감정)은 function_carried_by가 가리키는 비트가 "
    "관객이 알 수 있게 전달해야 한다. 짧은 대사나 보이는 행동처럼 원작 근거가 있는 표현으로 담는다.",
    "- 인물이 아는 것은 on_screen 비트의 knowledge_changes를 따른다. 인물은 어떤 사실을 알게 되는 비트보다 앞에서 그 "
    "사실을 아는 것처럼 말하거나 행동하지 않는다.",
    "- tradeoffs는 계획이 이 길이를 위해 이미 받아들인 손실이다. 그 손실만을 이유로 status=review로 하지 않는다.",
    "- editorial_contract의 locked_dialogue와 must_keep_source_refs는 narrative_plan보다 우선한다. 계획이 그 대사나 "
    "순간을 줄이거나 뺐더라도 대본에는 그대로 남긴다. 그렇게 했다는 이유만으로 status=review로 하지 않고, issues에도 "
    "적지 않는다.",
)

RC3_SCRIPT_NARRATIVE_RULES: str = _HEADER + "\n" + "\n".join(_LINES)
# v3: a must-have moment kept against the plan is no issue. The old line asked for one without a status, and a "ready" reply with
# an issue is refused by the schema (review 2026-12-28).
NARRATIVE_VERSION = "narrative-v3"


def with_narrative_plan(template: PromptTemplate) -> PromptTemplate:
    """``template``'s text with the narrative plan block appended last; its own ID, version and hash."""

    def render() -> str:
        return template.render() + "\n\n" + RC3_SCRIPT_NARRATIVE_RULES

    return PromptTemplate(
        id=f"{template.id}_narrative",
        version=f"{template.version}.{NARRATIVE_VERSION}",
        model=template.model,
        _render=render,
        _hash_extra=(template.content_hash, RC3_SCRIPT_NARRATIVE_RULES),
    )


# Every 02 template ``adaptation_script_template`` can pick (with and without the series canon and the must-have rule),
# each with the block. The block comes after ``MUST_HAVE_RULE`` and its last line gives the must-have points priority over
# the plan. A sandbox candidate template (#1077) has no variant: such a run makes no plan (``narrative_script_template``).
NARRATIVE_SCRIPT_TEMPLATES: dict[str, PromptTemplate] = {
    template.id: with_narrative_plan(template)
    for template in (adaptation_script_template(canon, must_have) for must_have in (False, True) for canon in (False, True))
}


def narrative_script_template(template: PromptTemplate) -> PromptTemplate | None:
    """The plan variant of the 02 template the handler chose, or None when it has none (a candidate)."""
    return NARRATIVE_SCRIPT_TEMPLATES.get(template.id)
