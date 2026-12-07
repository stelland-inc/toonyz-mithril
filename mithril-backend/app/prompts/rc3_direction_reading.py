"""Step 4 direction reading, version 3: a short reading before the shots (STEP4_FINAL_QUALITY_REPORT.md).

For a direction marked ``directionReading`` (every new one). The package files (``00_common.txt``, ``03_direction.txt``,
``direction.schema.json``) stay byte-identical: the craft rules and this block are appended after the language,
one-framing and shot-budget blocks, and the schema sent to the model is the package schema extended here.

The extension asks for:
- ``reading`` before ``status``/``payload``: the question the viewer carries through the episode, the last image, the
  two to four moments that must land (with what is withheld just before and the one take that holds each), and what
  changes in each scene;
- in every shot, ``take`` right after ``primary_beat_ids``: the one camera move, its reason, and whose faces it sees.

Versions 1 and 2 (a long scene-by-scene reading) cost about twice as much on gemini-3.8-flash and scored 24.0 of 40 in
the blind comparison of 2026-11-25, against 22.6 with no reading and 28.5 for this kind (the report has the limits).
``app/core/rc3_direction_reading.py`` takes the reading and the takes off the reply before the package check, so
``check_direction`` and every later stage see exactly the package shot. Pure: no I/O.
"""

from __future__ import annotations

import copy
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

READING_VERSION = 3

TAKE_PATHS = (
    "static",
    "push_in",
    "pull_out",
    "pan",
    "tilt",
    "track",
    "follow_handheld",
    "arc",
    "crane",
    "pov_move",
    "rack_focus",
)
TENSION_MIN, TENSION_MAX = 1, 5

RC3_TAKE_RULES = """- 샷마다 다른 글보다 먼저 `take`를 쓴다: 카메라가 끊기지 않고 움직이는 길 하나(path), 그 이유(reason), 이 샷에서 얼굴이 보이는 인물의 actor_ref(faces_seen). 대본에서 kind가 reaction인 beat의 인물은 그 beat가 있는 샷의 faces_seen에 있어야 한다. 꿈·기억·상상 속 자기의 어린 시절이나 과거 모습을 바깥에서 지켜보는 사람은 예외다: 그 샷의 beat가 그 사람의 행동(action)이거나 소리 내어 하는 말이 아니면 faces_seen에 넣지 않는다. faces_seen에 없는 인물의 연기는 몸(어깨, 손, 걸음)이나 목소리로만 쓴다. path는 주어진 영어 값 중 하나를 그대로 쓴다."""

RC3_DIRECTION_READING_RULES = (
    """## 연출 해석: 샷보다 먼저, 짧게
- 응답의 `reading`을 맨 먼저 쓴다. 대본 전체를 끝까지 읽고 쓴다. 새 사건이나 정보를 만들지 않고 대본을 고치지 않는다.
- `reading.viewer_question`: 시청자가 끝까지 품게 될 질문 하나. `reading.last_image`: 마지막 화면과 그 화면이 남기는 질문.
- `reading.must_land`: 반드시 꽂혀야 하는 순간 2~4개. beat_id, 시청자가 느낄 것(effect), 그 직전에 무엇을 빼는지(withhold), 한 클립 안에서 어떻게 보이는지(one_take: 카메라 자리 하나와 그 안에서 일어나는 일).
- `reading.scenes`: 모든 장면을 순서대로. 무엇이 무엇으로 바뀌는지(turn), 앞 장면과의 대비(contrast), 긴장 1~5(tension).
"""
    + RC3_TAKE_RULES
)

_TEXT: dict[str, Any] = {"type": "string", "minLength": 1}


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}


READING_SCHEMA: dict[str, Any] = _obj(
    {
        "viewer_question": _TEXT,
        "last_image": _TEXT,
        "must_land": {
            "type": "array",
            "minItems": 1,
            "items": _obj({"beat_id": _TEXT, "effect": _TEXT, "withhold": _TEXT, "one_take": _TEXT}),
        },
        "scenes": {
            "type": "array",
            "minItems": 1,
            "items": _obj(
                {
                    "scene_id": _TEXT,
                    "turn": _TEXT,
                    "contrast": _TEXT,
                    "tension": {"type": "integer", "minimum": TENSION_MIN, "maximum": TENSION_MAX},
                }
            ),
        },
    }
)
TAKE_SCHEMA: dict[str, Any] = _obj(
    {
        "path": {"type": "string", "enum": list(TAKE_PATHS)},
        "reason": _TEXT,
        "faces_seen": {"type": "array", "items": {"type": "string", "minLength": 1}},
    }
)

# The per-shot field the extension adds, right after the package field it follows (generation order).
SHOT_NOTE_FIELDS = ("take",)
_AFTER = "primary_beat_ids"
SHOT_NOTE_SCHEMA: dict[str, Any] = _obj({"shot_id": _TEXT, "take": TAKE_SCHEMA})


def add_takes(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of a direction reply schema with ``take`` in every shot. Works on the full package schema (Anthropic) and
    on the Gemini copy: both keep the shot under ``$defs.payload.properties.shots.items``."""
    schema = copy.deepcopy(schema)
    shot = schema["$defs"]["payload"]["properties"]["shots"]["items"]
    properties: dict[str, Any] = {}
    for name, value in shot["properties"].items():
        properties[name] = value
        if name == _AFTER:
            properties["take"] = copy.deepcopy(TAKE_SCHEMA)
    shot["properties"] = properties
    required = list(shot.get("required", []))
    shot["required"] = [name for name in properties if name in required or name in SHOT_NOTE_FIELDS]
    return schema


def extend_direction_schema(package_schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of the package direction reply schema with the reading first and ``take`` in each shot. ``reading`` is
    required and never null, so the model always writes it; a missing or broken one is handled after the call."""
    schema = add_takes(package_schema)
    schema["properties"] = {"reading": copy.deepcopy(READING_SCHEMA), **schema["properties"]}
    schema["required"] = ["reading", *[r for r in schema.get("required", []) if r != "reading"]]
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
    """``SHOT_NOTE:<json path>`` for every way a shot's take breaks its schema (sorted, unique)."""
    return sorted({"SHOT_NOTE:" + str(e.json_path) for e in _shot_note_validator().iter_errors(note)})
