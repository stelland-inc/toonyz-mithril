"""What Direction is told when one scene is divided into shots again (``rc4_scene_split_enabled``, off; ``app.core.rc4_scene_split``).

The system text of the Direction's own request is sent again as it was stored, so the shots are written by the same rules as every other
shot, with this block last and only the scene concerned in the script. Nothing here is sent by any other call. Pure: no I/O."""

from __future__ import annotations

import copy
from typing import Any

from app.prompts.rc4_direction_positions import FIELD as POSITIONS

VERSION = "split-v1"

NOW, CORRECTIONS, BEFORE, AFTER = "current_shots", "corrections", "shot_before", "shot_after"
SHOTS, TELLABLE, TOLD_IN = "shots", "can_be_told", "told_in"
NUMBER, SHOT, WHEN = "correction", "shot_id", "when"

RC4_SCENE_SPLIT_TEXT = f"""DIVIDING ONE SCENE INTO SHOTS AGAIN
This request is for one scene of an episode that is directed already. script has only this scene; {NOW} is how it is divided and directed now. A person looked at it and decided what is right: {CORRECTIONS}. It cannot be told in the shots as they are divided now. Write all the shots of this scene again so that every correction is plainly told.
- What a correction says is decided. It outranks {NOW} and what the script's lines say about where somebody is. must_be is what has to be true at the moments in at, which name the shots of {NOW}. words are the person's own words: do what they mean, no more.
- "At the start" and "at the end" of a shot of {NOW} are places in the story, however you cut: where the first of the new shots that take that shot's place begins, and where the last of them ends. What must_be says has to be so right there, in the words and in {POSITIONS}.
- Divide the scene otherwise only where a correction needs it: another cut, one shot more or less, a line of the script in another shot. A shot no correction touches keeps its script lines and its words, word for word. Do not improve, shorten or add.
- Every beat of the scene is in exactly one shot, in the script's order. What is said aloud stays word for word and is said by the same person.
- The rules above for the whole episode (how many shots it has, how it opens and closes, which moments must land) are met already. Here they mean: no more shots than the corrections need.
- The scene begins where {BEFORE} leaves off and ends so that {AFTER} can follow. Those two are not yours to change; null means there is none.
- Name a person, a room or a door as {NOW} names it.
- shot_id: "NEW_01", "NEW_02" and so on, in order. asset_ids: an empty list; it is filled in afterwards.
- {TELLABLE}: "yes", or "no" when the scene cannot tell a correction without another event, another line or another order of the script. Then write the shots as they are now.
- {TOLD_IN}: for every correction, by its number, each moment where it is told now: the new shot, and "start" for its first picture or "end" for its last. When a correction was about more than one moment, name them all."""


class StoredTemplate:
    """The stored system text with the block, for ``call_stage``: it is already in the project's language, so no sibling of it is ever
    looked for (``rc3_calls.stage_template``)."""

    id = "rc4_scene_split"
    version = VERSION

    def __init__(self, system: str):
        self._text = f"{system}\n\n{RC4_SCENE_SPLIT_TEXT}"

    def render(self) -> str:
        return self._text


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}


_TEXT = {"type": "string"}


def shot_schema(stored: dict[str, Any]) -> dict[str, Any] | None:
    """A shot as the Direction's own request asked for it, or None when that request did not ask for the positions."""
    try:
        shot = stored["$defs"]["payload"]["properties"]["shots"]["items"]
        return copy.deepcopy(shot) if POSITIONS in shot["properties"] else None
    except (KeyError, TypeError):
        return None


def schema(shot: dict[str, Any]) -> dict[str, Any]:
    return _obj({TELLABLE: _TEXT, SHOTS: {"type": "array", "items": shot},
                 TOLD_IN: {"type": "array", "items": _obj({NUMBER: {"type": "integer"}, SHOT: _TEXT, WHEN: {"type": "string", "enum": ["start", "end"]}})}})
