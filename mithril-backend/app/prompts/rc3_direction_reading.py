"""Step 4 direction reading: Mithril's reading block for prompt 03 and the reply schema that carries it.

STEP4_DIRECTION_TARGET_ARCHITECTURE.md §1/§4. Behind ``rc3_direction_reading_enabled`` (default off). The package files
(``00_common.txt``, ``03_direction.txt``, ``direction.schema.json``) stay byte-identical: this block is appended after
the language, one-framing and shot-budget blocks, and the schema sent to the model is the package schema extended here.

The extension asks for, in this order:
- ``reading`` before ``status``/``payload``: the director's reading of the whole episode (story, then one entry per
  script scene: role, purpose, what the viewer knows and learns, reveals, feeling, character shifts, tension, key
  moments, visual approach) and non-blocking notes for the script step. Version 2: each key moment carries its shot
  plan (``shots``: one framing, one camera, what it shows, per planned shot), so a moment that needs two framings is
  planned as two shots instead of a treatment the shot list copies into one clip (Option A finding F1);
- in every shot, ``framing`` (one size, one angle) and ``camera_reason`` right after ``primary_beat_ids``, and
  ``reactions`` (listeners and onlookers) right after ``acting``.

``app/core/rc3_direction_reading.py`` takes the reading and the shot notes off the reply before the package check, so
``check_direction`` and every later stage see exactly the package shot. Written in Korean to match the package.

Pure: no I/O.
"""

from __future__ import annotations

import copy
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

# 2: key moments carry a shot plan (`shots`), one framing per planned shot (F1, STEP4_POST_OPTION_A_FIX_REPORT.md).
READING_VERSION = 2

STORY_ROLES = (
    "opening",
    "setup",
    "inciting_incident",
    "development",
    "escalation",
    "turning_point",
    "climax",
    "falling_action",
    "resolution",
    "transition",
)
FRAMING_SIZES = (
    "extreme_wide",
    "wide",
    "full",
    "medium",
    "medium_close",
    "close_up",
    "extreme_close_up",
)
FRAMING_ANGLES = (
    "eye_level",
    "high",
    "low",
    "overhead",
    "over_the_shoulder",
    "pov",
    "dutch",
)
TENSION_MIN, TENSION_MAX = 1, 5

_HEADER = "## 연출 해석: 샷보다 먼저"

_LINES = (
    "- 응답의 `reading`을 맨 먼저 쓴다. 승인된 대본 전체를 끝까지 읽고, 연출가로서 이 화를 어떻게 이해했는지 적은 "
    "뒤, 그 해석에 맞춰 샷을 설계한다. 한 beat씩 따로 떼어 카메라를 고르지 않는다.",
    "- 해석의 근거는 script, StoryPack, story_view, brief뿐이다. 사건·관계·정보·결과를 새로 만들지 않고 대본을 "
    "고치지 않는다. 대본에 서사 문제가 보이면 `reading.script_notes`에 각색 단계(02)에 대한 제안으로 남긴다(ref는 "
    "beat_id 또는 scene_id). 이 제안은 연출을 막지 않는다.",
    "- `reading.story.premise`: 이 화가 무엇에 관한 이야기인지 1~2문장. `reading.story.emotional_arc`: 시청자의 "
    "감정이 화 전체에서 어떻게 움직이는지.",
    "- `reading.scenes`: 대본의 모든 장면을 대본 순서대로 하나씩 쓴다.",
    "  - `story_role`: 이야기 흐름에서 이 장면의 자리. opening(도입), setup(상황·인물 소개), inciting_incident(사건의 "
    "발단), development(갈등의 전개), escalation(고조), turning_point(전환점), climax(절정), falling_action(절정 "
    "이후), resolution(마무리), transition(다음 상황으로 넘어가는 연결) 중 이야기에 맞는 값을 고른다. 모든 단계가 "
    "있어야 하는 것은 아니며 같은 값이 여러 장면에 올 수 있다.",
    "  - `dramatic_purpose`: 이 장면이 시청자에게 왜 필요한지. 대본 장면의 purpose에서 출발한다.",
    "  - `audience.knows`: 장면이 시작될 때 시청자가 이미 아는 것. `audience.learns`: 이 장면에서 새로 알게 되는 "
    "것. StoryPack 사건의 knowledge_state를 따르고, 대본보다 먼저 드러내지 않는다.",
    "  - `reveals`: 이 장면에서 처음 드러나는 사건의 event_id. 이 장면 beat의 event_refs에 처음 나오는 사건만 쓴다.",
    "  - `feeling.start`, `feeling.end`: 장면의 시작과 끝에서 시청자가 느끼는 감정. 감정이 어디서 어디로 옮겨 "
    "가는지 보이게 쓴다.",
    "  - `character_shifts`: 이 장면에서 감정이 달라지는 인물마다 시작과 끝의 감정. actor_ref는 이 장면 beat의 "
    "actor_refs에 있는 인물만 쓴다.",
    "  - `tension.start`, `tension.end`: 1(평온)~5(극도의 긴장). 모든 장면을 높게 두지 않는다. 앞뒤 장면과의 대비, "
    "숨 돌릴 순간, 고조와 해소를 설계한다.",
    "  - `key_moments`: 강조할 순간의 beat_id(이 장면의 beat만), 왜 중요한지(why), 시청자가 받아야 할 감정과 "
    "강조(treatment), 그 순간을 담을 샷 계획(shots). 나머지 순간은 담담하게 둔다.",
    "    - `treatment`에는 감정, 강조, 리듬만 쓴다. '이어서 ~를 클로즈업한다', '~의 반응 샷을 붙인다'처럼 화면이 "
    "바뀌는 순서는 쓰지 않는다. 화면 순서는 `shots`에 쓴다.",
    "    - `shots`의 항목 하나는 응답의 샷 하나가 된다. 항목마다 프레이밍 하나(`framing`), 카메라(`camera`: 고정, "
    "또는 끊기지 않는 움직임 하나), 그 프레이밍 하나로 화면에 보이는 것(`shows`)을 쓴다.",
    "    - 말하는 인물과 듣는 인물의 반응을 함께 강조하려면 먼저 한 프레이밍에 둘 다 담는 방법(오버 더 숄더, 투샷, "
    "앞 인물 너머로 뒤 인물)을 고른다. 서로 다른 두 화면이 꼭 필요하면(예: 말하는 인물의 클로즈업, 그다음 듣는 "
    "인물의 반응 클로즈업) `shots`에 항목 두 개를 쓰고, 응답에서도 샷 두 개로 나눈다.",
    "    - 나눈 반응 샷에서 반응하는 인물이 그 beat의 actor_refs에 있으면 그 beat를 primary로 두고 `acting`에 "
    "쓴다. 없으면 primary_beat_ids=[]인 보조 샷으로 두고 반응을 composition과 `reactions`에 쓴다. 반응을 빼지 "
    "않는다.",
    "    - 카메라가 끊기지 않고 이어서 움직이면(푸시 인, 줌, 틸트, 팬, 따라가기) 샷 크기가 바뀌어도 샷 하나다. "
    "화면이 바뀌면(컷, '이어서 ~를 보여준다', 번갈아, 교차, 다른 인물의 다른 화면) 샷 둘이다.",
    "    - 나눈 샷도 위의 샷 수 범위에 들어간다. 강조하지 않는 순간을 한 샷에 묶어 범위를 지킨다.",
    "  - `visual_approach`: 이 장면에서 카메라 거리·움직임·리듬·침묵을 어떻게 쓰는지와 그 이유.",
    "- 각 샷에는 다른 필드보다 먼저 `framing`과 `camera_reason`을 쓴다.",
    "  - `framing`: 그 샷 전체에 쓰는 하나의 프레이밍(size, angle). composition과 camera_movement는 이 프레이밍과 "
    "맞아야 한다. 샷 크기는 카메라가 끊기지 않고 이어서 움직일 때(예: 천천히 밀고 들어가기)만 바뀔 수 있고, 그 "
    "움직임을 camera_movement에 쓴다. '다음 컷', '이어서 ~를 보여준다', '번갈아 비춘다', 몽타주처럼 화면이 바뀌는 "
    "연출이 필요하면 샷을 나눈다.",
    "  - `camera_reason`: 장면의 의도와 이 순간의 극적 무게에서 왜 이 거리·앵글·움직임을 골랐는지 1~2문장.",
    "- 카메라 언어는 고정 규칙이 아니라 의도에서 고른다. 예를 들어 와이드는 공간과 고립, 미디엄은 인물 사이의 "
    "상호작용, 클로즈업은 감정, 익스트림 클로즈업은 결정적인 디테일, 로우 앵글은 힘과 위압, 하이 앵글은 취약함, "
    "오버 더 숄더는 대화 관계, 트래킹은 움직임을 따라감, 고정 카메라는 안정 또는 긴장, 느린 푸시 인은 감정과 극적 "
    "강조에 쓸 수 있다.",
    "- 리듬은 이야기가 정한다. 긴장이 오를 때는 샷을 짧게 잇고, 중요한 공개 앞에서는 늦추고, 반응은 충분히 잡는다. "
    "샷 수는 목표가 아니라 결과이며 위의 샷 수 범위 안에서 정한다.",
    "- 대사에만 기대지 않는다. 표정, 몸짓, 위치, 시선, 인물 사이의 거리, 환경, 소품, 구도, 움직임, 침묵으로 "
    "전달한다. 단, 원작에 없는 사실을 화면으로 추가하지 않는다.",
    "- `acting`에는 그 beat의 actor_refs에 있는 인물만 쓴다. 말하지 않고 듣거나 지켜보는 인물의 반응은 그 샷의 "
    "`reactions`에 쓴다(actor_ref는 이 장면에 나오는 인물만). 중요한 반응을 빼지 않는다.",
    "- 화면 글자는 brief.text_policy를 따른다. overlays가 비어 있으면 자막, 화면 문구, 제목 카드, 말풍선, 효과음 "
    "글자를 쓰지 않는다. 따옴표로 된 해설이나 설명 문장은 글자로 띄우지 않고 그림, 행동, 소리로 보여준다. 화면 속 "
    "물건의 글자(간판, 편지, 휴대폰 화면)는 대본에 적힌 글자이거나 scene_text에 허용된 것만 쓴다.",
    "- 연속성을 지킨다. 긴장된 흐름이 이유 없이 가벼워지지 않게, 인물의 감정이 앞 샷에서 이어지게, 공개 시점이 "
    "대본과 같게, 인물의 위치와 상태가 이어지게 한다.",
    "- `reading`의 모든 서술, `camera_reason`, `reactions[].instruction`은 한국어로 쓴다. `story_role`, "
    "`framing.size`, `framing.angle`은 주어진 영어 값 중 하나를 그대로 쓴다.",
)

RC3_DIRECTION_READING_RULES: str = _HEADER + "\n" + "\n".join(_LINES)

_TEXT: dict[str, Any] = {"type": "string", "minLength": 1}
_TEXT_LIST: dict[str, Any] = {"type": "array", "items": {"type": "string", "minLength": 1}}


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": properties,
        "required": list(properties),
    }


_TENSION_VALUE: dict[str, Any] = {"type": "integer", "minimum": TENSION_MIN, "maximum": TENSION_MAX}

FRAMING_SCHEMA: dict[str, Any] = _obj(
    {
        "size": {"type": "string", "enum": list(FRAMING_SIZES)},
        "angle": {"type": "string", "enum": list(FRAMING_ANGLES)},
    }
)

# One planned shot of a key moment: one framing, one camera (fixed or one continuous move), what that framing shows.
KEY_MOMENT_SHOT_SCHEMA: dict[str, Any] = _obj({"framing": FRAMING_SCHEMA, "camera": _TEXT, "shows": _TEXT})

SCENE_SCHEMA: dict[str, Any] = _obj(
    {
        "scene_id": _TEXT,
        "story_role": {"type": "string", "enum": list(STORY_ROLES)},
        "dramatic_purpose": _TEXT,
        "audience": _obj({"knows": _TEXT, "learns": _TEXT}),
        "reveals": _TEXT_LIST,
        "feeling": _obj({"start": _TEXT, "end": _TEXT}),
        "character_shifts": {
            "type": "array",
            "items": _obj({"actor_ref": _TEXT, "start": _TEXT, "end": _TEXT}),
        },
        "tension": _obj({"start": _TENSION_VALUE, "end": _TENSION_VALUE}),
        "key_moments": {
            "type": "array",
            "items": _obj(
                {
                    "beat_id": _TEXT,
                    "why": _TEXT,
                    "treatment": _TEXT,
                    "shots": {"type": "array", "items": KEY_MOMENT_SHOT_SCHEMA, "minItems": 1},
                }
            ),
        },
        "visual_approach": _TEXT,
    }
)

READING_SCHEMA: dict[str, Any] = _obj(
    {
        "story": _obj({"premise": _TEXT, "emotional_arc": _TEXT}),
        "scenes": {"type": "array", "items": SCENE_SCHEMA, "minItems": 1},
        "script_notes": {
            "type": "array",
            "items": _obj({"ref": _TEXT, "note": _TEXT}),
        },
    }
)

REACTIONS_SCHEMA: dict[str, Any] = {
    "type": "array",
    "items": _obj({"actor_ref": _TEXT, "instruction": _TEXT}),
}

# The per-shot fields the extension adds, and the package field each one follows in the shot (generation order).
SHOT_NOTE_FIELDS = ("framing", "camera_reason", "reactions")
_AFTER = {"primary_beat_ids": ("framing", "camera_reason"), "acting": ("reactions",)}
_NOTE_SCHEMAS = {"framing": FRAMING_SCHEMA, "camera_reason": _TEXT, "reactions": REACTIONS_SCHEMA}

SHOT_NOTE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"shot_id": _TEXT, **_NOTE_SCHEMAS},
    "required": ["shot_id", *SHOT_NOTE_FIELDS],
    "additionalProperties": False,
}


def extend_direction_schema(package_schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of the package direction reply schema with the reading first and the shot notes in each shot.

    Works on the full package schema (Anthropic) and on the Gemini copy (conditional blocks stripped): both keep the
    shot under ``$defs.payload.properties.shots.items``. ``reading`` is required and never null, so the model always
    writes it; a missing or broken reading is handled after the call, never by failing it.
    """
    schema = copy.deepcopy(package_schema)
    schema["properties"] = {"reading": copy.deepcopy(READING_SCHEMA), **schema["properties"]}
    schema["required"] = ["reading", *[r for r in schema.get("required", []) if r != "reading"]]
    shot = schema["$defs"]["payload"]["properties"]["shots"]["items"]
    properties: dict[str, Any] = {}
    for name, value in shot["properties"].items():
        properties[name] = value
        for added in _AFTER.get(name, ()):
            properties[added] = copy.deepcopy(_NOTE_SCHEMAS[added])
    shot["properties"] = properties
    required = list(shot.get("required", []))
    shot["required"] = [name for name in properties if name in required or name in SHOT_NOTE_FIELDS]
    return schema


@lru_cache(maxsize=1)
def _reading_validator() -> Draft202012Validator:
    return Draft202012Validator(READING_SCHEMA)


@lru_cache(maxsize=1)
def _shot_note_validator() -> Draft202012Validator:
    return Draft202012Validator(SHOT_NOTE_SCHEMA)


def reading_schema_errors(reading: Any) -> list[str]:
    """``READING:<json path>`` for every way ``reading`` breaks its schema (sorted, unique)."""
    return sorted({"READING:" + str(e.json_path) for e in _reading_validator().iter_errors(reading)})


def shot_note_schema_errors(note: Any) -> list[str]:
    """``SHOT_NOTE:<json path>`` for every way a shot's notes break their schema (sorted, unique)."""
    return sorted({"SHOT_NOTE:" + str(e.json_path) for e in _shot_note_validator().iter_errors(note)})
