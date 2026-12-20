"""Where a camera that moves closer ends (owner review of clip 3-4, 2026-12-20; ``rc4_end_picture_closer_enabled``).

The last picture of a clip is an edit of its first and keeps its framing. Where the approved camera moves closer, one small
call finds what it moves to, and the picture is cut closer around that (``app/core/rc4_end_picture.py``, ``cut``). Pure: no I/O.
"""

from __future__ import annotations

import copy
from typing import Any

from app.prompts.base import PromptTemplate

AIM_RULES = """You find what a film camera moves to. You judge nothing.

INPUT
- The picture is attached after the message: the last moment of one film shot, still framed as the shot began.
- `camera`: the approved words for how the camera moves in this shot. It moves closer to something.

ANSWER
- `what`: what the camera moves closer to, as the words say it (a face, a person, a thing), in a few plain words.
- `found`: whether the picture shows it.
- `box`: where it is in the picture, as [ymin, xmin, ymax, xmax], whole numbers from 0 to 1000 across the picture. A face from the forehead to the chin; a person as far as they show; a thing as a whole. [0, 0, 1000, 1000] when `found` is false."""

_INT = {"type": "integer", "minimum": 0, "maximum": 1000}
AIM_SCHEMA: dict[str, Any] = {
    "type": "object", "additionalProperties": False, "required": ["what", "found", "box"],
    "properties": {"what": {"type": "string"}, "found": {"type": "boolean"},
                   "box": {"type": "array", "minItems": 4, "maxItems": 4, "items": _INT}}}


def schema() -> dict[str, Any]:
    return copy.deepcopy(AIM_SCHEMA)


def _aim() -> str:
    return AIM_RULES


ACTIVE_RC4_END_PICTURE_AIM_PROMPT = PromptTemplate(
    id="rc4_end_picture_aim", version="v1", model="gemini-3.5-flash-lite", _render=_aim, _hash_extra=(AIM_RULES,))
