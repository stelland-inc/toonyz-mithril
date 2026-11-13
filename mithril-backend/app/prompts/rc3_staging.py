"""RC3 staging pass (batch 3, intent rc3-shots-have-no-scene-state; spec S1).

A Mithril-owned prompt, not part of the RC3 package: one structured call per scene after
direction (03) writes the scene's geography, look, entry state and, per shot, the camera, who is in
frame and the events that change state. Code applies the events (``app/core/rc3_scene_graph.py``),
so states are computed, not written. English, because the STAGING block it feeds is English.

Pure: no I/O beyond reading the schema file next to this module.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from app.prompts.base import PromptTemplate
from app.prompts.story_adaptation import MODEL_NAME

SCHEMA_PATH = Path(__file__).resolve().parent / "rc3_staging.schema.json"

RC3_STAGING_TEXT = """You are the continuity supervisor of an animated episode. For ONE scene you get the approved script beats, the director's shots in order, the character, item and background sheets, the scene's source paragraphs, and the state the previous scene ended in (previous_state, or null).

Write the scene's staging as data. It is the single record of where everyone is, what they wear and hold, and which doors are open, shot by shot. Later steps draw every frame and clip from it.

1. geography: the zones the scene uses (for example the room, the corridor outside its door, the street), each with a short visual description in English, and the openings between zones (doors, windows, gates) with the two zones each connects. A character on the other side of a door is in a different zone.
2. look: time of day and light, consistent with the source.
3. entry: every character and prop of the scene when it starts: the character's name as the prompts write it in English (for example "Narin", never an id), present or not, zone, posture, facing (a character, opening or zone id, or a direction), what they hold, their outfit and visible condition. Start from previous_state for anyone who was in the previous scene. Outfits are concrete English (garments and colours), never "casual clothes". What someone wears follows the story: asleep at home means sleepwear unless the source says otherwise.
4. shots: every director shot, in the same order, with the same shot_id:
   - camera: size, angle, one move, and what it faces (toward);
   - in_frame: every character visible in the frame, including listeners and people seen from behind or in part, with screen side and depth. Keep two people's screen sides between consecutive shots unless the camera moves around them;
   - events: only what changes during this shot, using the listed verbs. Never restart an action an earlier shot finished: a door opened in one shot is already open in the next. Someone who exits or disappears is gone until an enter or appear event brings them back. Change an outfit only with change_outfit and the source paragraph id in source_refs, when the source says or clearly implies it (for example a time skip from bed to leaving for class); never show dressing that the source does not describe.

Use only the entity ids of the script and sheets, the prop ids you define in entry.props, and the zone and opening ids you define. Write no acting or emotion; another step writes the performance.

If the input has "violations", it also has "previous_reply": return the corrected staging, fixing every listed violation and keeping everything else.

Set status "review" with an issue when the shots cannot be staged consistently (for example a shot needs someone who is not in the scene)."""


def _render() -> str:
    return RC3_STAGING_TEXT


ACTIVE_RC3_STAGING_PROMPT = PromptTemplate(
    id="rc3_staging",
    version="v1",
    model=MODEL_NAME,
    _render=_render,
    _hash_extra=(RC3_STAGING_TEXT, SCHEMA_PATH.read_text(encoding="utf-8")),
)


@lru_cache(maxsize=1)
def staging_schema() -> dict[str, Any]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))


def staging_schema_errors(reply: Any) -> list[str]:
    """``SCHEMA:<json path>`` errors, the same shape as the package's validator."""
    return [
        "SCHEMA:" + str(e.json_path)
        for e in Draft202012Validator(staging_schema()).iter_errors(reply)
    ]
