"""RLM PoC P2-12: the 01 and 02 block for the source analyzer's facts (``source_analyzer.for_script``).

Added to the template the handler chose only when there are facts; the payload then carries ``source_facts``. Without
them the template and the payload are exactly the switch-off ones. The English sibling comes from ``rc3_english``. Pure.
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate

RC3_SOURCE_FACTS_RULES = "\n".join((
    "## 이전 화 사실(source_facts) 규칙",
    "- source_facts는 이번 화까지의 원작에서 인용이 확인된 사실이다. episode는 근거가 있는 화 번호다. 인물의 정체·관계·"
    "세계의 규칙·복선을 이번 화 원문과 어긋나지 않게 이해하는 데 사용한다.",
    "- 이번 화 원문과 어긋나면 원문을 따른다. source_facts끼리 서로 어긋나면 어느 쪽도 확정된 사실로 쓰지 않는다.",
    "- source_facts는 배경 지식이다. 이번 화 원문에 없는 사건을 장면으로 만들거나, 원문이 아직 밝히지 않은 것을 "
    "드러내지 않는다. source_refs에는 이번 화 원문의 문단 ID만 쓴다.",
))
VERSION = "facts-v1"


def with_source_facts(template: PromptTemplate) -> PromptTemplate:
    """``template``'s text with the facts block appended; its own ID, version and hash."""

    def render() -> str:
        return template.render() + "\n\n" + RC3_SOURCE_FACTS_RULES

    return PromptTemplate(
        id=f"{template.id}_facts",
        version=f"{template.version}.{VERSION}",
        model=template.model,
        _render=render,
        _hash_extra=(template.content_hash, RC3_SOURCE_FACTS_RULES),
    )
