"""Scene tags v1.0 — PD's spec (`scene_tags_v1.0.json`) loaded as data.

Single source for the `hook_type` (scene_tag) and `scene_purpose` enums and the Korean
definitions rendered into the Story Adaptation prompt. Edit the JSON, not the callers.
"""

import json
from pathlib import Path

_SPEC_PATH = Path(__file__).with_name("scene_tags_v1.0.json")
_SPEC: dict = json.loads(_SPEC_PATH.read_text(encoding="utf-8"))

SCENE_TAGS: tuple[dict, ...] = tuple(_SPEC["scene_tag"])
SCENE_PURPOSES: tuple[dict, ...] = tuple(_SPEC["scene_purpose"])

HOOK_TYPE_VALUES: list[str] = [e["tag"] for e in SCENE_TAGS]
SCENE_PURPOSE_VALUES: list[str] = [e["tag"] for e in SCENE_PURPOSES]


# File A's `direction_type` column: 액션형 / 감정형 lean to a rule set, 공통 leans to none.
_LEAN_BY_COLUMN: dict[str, str] = {"액션형": "action", "감정형": "emotional"}


def _lean_map(entries: tuple[dict, ...]) -> dict[str, str]:
    return {e["tag"]: _LEAN_BY_COLUMN[e["direction_type"]] for e in entries if e.get("direction_type") in _LEAN_BY_COLUMN}


SCENE_PURPOSE_LEAN: dict[str, str] = _lean_map(SCENE_PURPOSES)
HOOK_TYPE_LEAN: dict[str, str] = _lean_map(SCENE_TAGS)


def _render(entries: tuple[dict, ...]) -> str:
    return ", ".join(f"{e['tag']}({e['name_ko']}: {e['definition']})" for e in entries)


def render_hook_type_glosses() -> str:
    return _render(SCENE_TAGS)


def render_scene_purpose_glosses() -> str:
    return _render(SCENE_PURPOSES)
