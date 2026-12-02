"""Step 4 editor pass: the director's second look at a 03 draft (STEP4_FINAL_QUALITY_REPORT.md).

For a direction marked ``directionEditor`` (every new one). A second call reads the 03 draft with the same script, the
facts code measured about it (``rc3_direction_editor.code_facts``) and the craft rules (``rc3_direction_craft``), lists
what it changes (``review``) and returns the whole direction again. The package files stay byte-identical; the reply is the package
direction reply with ``review`` in front.

Why a second call and not a longer first prompt: in the blind comparisons of 2026-11-25 the craft rules added to the
first prompt changed little, and the same rules given with a draft improved it in all 18 pairs (LLM evaluators). The examples use other
stories on purpose, so they cannot hand the model an answer. Written in Korean to match the package. Pure: no I/O.
"""

from __future__ import annotations

import copy
from typing import Any

EDITOR_VERSION = 1

# What is wrong with a shot, in the editor's words. ``code_found`` answers a fact measured by code.
PROBLEMS = (
    "two_pictures",
    "unseen_acting",
    "camera_conflict",
    "crowded_moment",
    "missing_reaction",
    "named_emotion",
    "weak_first_frame",
    "no_change",
    "on_screen_text",
    "invented",
    "continuity",
    "flat_opening",
    "flat_ending",
    "code_found",
)

RC3_DIRECTION_EDITOR_RULES = """## 초안을 고쳐 완성한다
입력의 draft_direction은 같은 대본으로 만든 연출 초안이다. 편집자의 눈으로 처음부터 끝까지 본 뒤, 고친 연출 전체를 출력한다.
- 응답의 `review`를 맨 먼저 쓴다. 문제가 있는 샷만 shot_id(고친 연출의 샷), problem, fix(어떻게 고치는지 한 문장, 영어 ID 없이)를 쓴다.
- problem: two_pictures(한 클립에 화면 둘), unseen_acting(그 카메라에서 보이지 않는 연기), camera_conflict(composition·camera_movement·focus가 서로 다른 카메라를 말함), crowded_moment(꽂혀야 할 순간이 다른 사건과 섞임), missing_reaction(중요한 말이나 사건에 반응이 없음), named_emotion(감정 이름이나 상투적인 과장 연기), weak_first_frame(entry_state로 첫 화면을 그릴 수 없음), no_change(샷에서 달라지는 것이 없음), on_screen_text, invented(대본에 없는 것), continuity, flat_opening, flat_ending.
- 샷마다 묻는다. 이 글만 보고 첫 프레임을 그릴 수 있는가? 첫 프레임에서 마지막 프레임까지 카메라를 멈추지 않고 찍을 수 있는가? 적힌 연기가 그 카메라에서 보이는가? 이 샷이 없으면 시청자가 무엇을 잃는가?
- 좋은 샷은 그대로 둔다. 샷을 나누거나 묶을 수 있지만, 모든 beat는 원래 순서대로 한 번씩 primary_beat_ids에 둔다.
- 입력의 code_found는 코드가 잰 사실이다. 모두 고치고 review에 problem=code_found로 쓴다. 샷 수는 위의 범위를 지킨다.
- 고친 뒤 모든 샷의 글을 끝까지 쓴다. 중간에 끊긴 문장을 남기지 않는다."""

REVIEW_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "shot_id": {"type": "string", "minLength": 1},
            "problem": {"type": "string", "enum": list(PROBLEMS)},
            "fix": {"type": "string", "minLength": 1},
        },
        "required": ["shot_id", "problem", "fix"],
    },
}


def extend_editor_schema(package_schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of the package direction reply schema with ``review`` first (so the editor decides before it writes)."""
    schema = copy.deepcopy(package_schema)
    schema["properties"] = {"review": copy.deepcopy(REVIEW_SCHEMA), **schema["properties"]}
    schema["required"] = ["review", *[r for r in schema.get("required", []) if r != "review"]]
    return schema
