"""E-02 (roadmap SC-1, decision D9, the 03 part): the 03 system block for the cited source paragraphs.

``RC3_DIRECTION_SOURCE_RULES`` is Mithril's own block (Korean, like the other 03 blocks), appended last to whichever
03 template the other gates chose, only when the request carries ``source_paragraphs``
(``app/core/rc3_direction_source.py``). The package files stay byte-identical. It tells the model what the new input
is, that the script stays the reference, and that a cut paragraph's missing end is never guessed.

``with_source`` wraps a 03 template: same text plus the block, its own ID and version, a hash that covers both.
Pure: no I/O.
"""

from __future__ import annotations

from app.prompts.base import PromptTemplate

_HEADER = "## 원작 근거 문단"

_LINES = (
    "- source_paragraphs는 대본의 장면과 비트가 source_refs로 인용한 원작 문단이다. 원작에 나오는 순서대로 한 번씩 "
    "들어 있고, id는 문단 번호, scene_ids는 그 문단을 인용한 장면, text는 원문이다.",
    "- 연출의 기준은 승인된 script다. 대사, 사건, 인과, 공개 순서는 script를 따르고, 원문에만 있는 사건이나 대사를 "
    "새로 넣지 않는다.",
    "- 대본이 줄여 쓴 몸짓, 시선, 거리, 자세, 공간, 빛, 소리, 분위기는 그 장면이 인용한 원문 문단에서 읽어 "
    "entry_state, exit_state, acting, composition, audio_intent에 반영한다. 원문과 대본이 다르면 대본을 따른다.",
    "- truncated가 true인 문단은 앞부분만 보낸 것이다. 잘린 뒷부분을 추측해 채우지 않는다.",
    "- source_paragraphs에 원문이 없는 장면은 script만으로 연출한다.",
)

RC3_DIRECTION_SOURCE_RULES: str = _HEADER + "\n" + "\n".join(_LINES)
SOURCE_VERSION = "source-v1"


def with_source(template: PromptTemplate) -> PromptTemplate:
    """``template``'s text with the source block appended last; its own ID, version and hash."""

    def render() -> str:
        return template.render() + "\n\n" + RC3_DIRECTION_SOURCE_RULES

    return PromptTemplate(
        id=f"{template.id}_source",
        version=f"{template.version}.{SOURCE_VERSION}",
        model=template.model,
        _render=render,
        _hash_extra=(template.content_hash, RC3_DIRECTION_SOURCE_RULES),
    )
