"""RC3 place-ID rule for prompt 01 (#1016): one ID per place across runs.

The RC3 package prompt 01 only says "reuse existing IDs", so the same place got a different
`locations[].location_id` each run (`L_HOSPITAL_ER` for the glossary's `L_HOSPITAL_PRESENT`).
This block is Mithril's own rule, appended to the story system text after the #1010 language
block (the package files stay byte-identical, see `SHA256SUMS.txt`). It is written in Korean to
match the package. It applies to the story stage only: prompt 02 takes its location IDs from the
story pack, so 01's choice bounds the script.

Kept apart from `rc3_language.py` so the two rules can be removed independently, each when an
RC3 release ships its own (then the template is bumped again).

Pure: no I/O.
"""

from __future__ import annotations

# Prefix the rule asks for on a place the glossary lacks; the #1016 probe and #1013's check read it.
NEW_PLACE_PREFIX = "L_NEW_"

_HEADER = "## 장소 ID 규칙"

_LINES = (
    "- `source_bundle.glossary`에서 `type`이 `LOCATION`인 항목은 이미 정해진 장소다. 그 장소가 나오면 "
    "그 항목의 `id`를 `locations[].location_id`로 그대로 쓴다. 비슷한 새 ID를 만들지 않는다.",
    "- 원문에 `L_`로 시작하는 ID가 적혀 있으면 그 문단의 장소를 가리킨다. 다만 대부분의 문단에는 이 표시가 "
    "없으므로 글로서리 목록을 기준으로 판단한다.",
    "- 글로서리 장소의 안쪽이나 일부(방, 병실, 응급실, 입구, 층 등)에서 일어나는 장면은 그 글로서리 장소의 "
    "ID를 쓴다. 세부 위치는 새 ID가 아니라 `locations[].facts`에 적는다.",
    "- 글로서리 장소 하나는 `locations[]`에 한 번만 넣는다. 세부 위치가 여러 곳이면 그 항목의 `facts`에 "
    "함께 적는다.",
    "- 원문에 나오지만 글로서리에 없는 장소(글로서리 장소 옆의 다른 장소 포함, 예: 건물 앞 골목)는 "
    f"`{NEW_PLACE_PREFIX}`로 시작하는 ID를 쓴다(예: `{NEW_PLACE_PREFIX}ALLEY_NEAR_HOME`). "
    f"`{NEW_PLACE_PREFIX}` 뒤는 영어 대문자·숫자·밑줄로 쓴다. 원문에 이름이 나오거나 장면의 배경으로 "
    "분명히 드러난 장소만 넣는다. 장소가 나오지 않는 장면은 `locations[]`에 넣지 않으며, "
    "'알 수 없는 장소' 같은 임시 장소를 만들지 않는다. 원문 근거(`source_refs`)가 없는 장소는 만들지 않는다.",
)

RC3_PLACE_ID_RULES: str = _HEADER + "\n" + "\n".join(_LINES)
