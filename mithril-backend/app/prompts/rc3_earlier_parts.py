"""RC3 earlier-parts rule for prompts 01 and 02 (#1143): how to read the ``earlier_parts`` block.

Mithril's own rule, appended after the language, place-ID, purpose and canon blocks, and only when the request carries
``earlier_parts`` (``app/core/rc3_earlier_parts.py`` builds it). Written in Korean to match the package.

Pure: no I/O.
"""

from __future__ import annotations

EARLIER_PARTS_RULE = (
    "## 앞 파트 참고 규칙\n"
    "- `earlier_parts`는 이 파트보다 앞선 내용이며 문맥 참고용이다. 각색할 원문은 이 파트의 문단뿐이다.\n"
    "- 앞 파트의 사건과 대사를 이 파트의 사건이나 장면으로 다시 쓰지 않는다.\n"
    "- 이 파트의 원문과 다르면 이 파트의 원문을 따른다.\n"
    '- 지시어("그것", "그 소리")와 생략된 장소·상황은 `earlier_parts`로 이해한다.\n'
    "- 이 파트가 장소를 말하지 않고 앞 장면이 이어지면 이어지는 장소의 ID를 쓰고, `source_refs`에는 그 장면이 시작되는 "
    "이 파트의 문단을 적는다.\n"
    "- `source_refs`에는 이 파트의 문단 ID만 쓴다.\n"
    "- 원작이 지금까지 감춘 정체·성별·관계는 용어집에 적혀 있어도 대본에서 밝히지 않는다."
)
