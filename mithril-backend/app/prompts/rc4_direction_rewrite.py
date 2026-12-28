"""What Direction is told when the words of a few shots are written again as a person decided (``rc4_direction_rewrite_enabled``, off;
``app.core.rc4_direction_rewrite``).

A request of its own: only the scene concerned, only the shots a decision is about. How the positions beside the words are written is told
by the same block Direction itself is sent (``rc4_direction_positions``), word for word. Nothing here is sent by any other call. Pure: no
I/O."""

from __future__ import annotations

from typing import Any

from app.prompts.rc4_direction_positions import FIELD as POSITIONS
from app.prompts.rc4_direction_positions import (
    POSITIONS_SCHEMA,
    POSITIONS_SCHEMA_WITH_CAMERA,
    rules,
)

VERSION = "rewrite-v1"

SHOTS, CORRECTIONS, REWRITE, TELLABLE = "shots", "corrections", "shots_to_rewrite", "can_be_told"
#: the words of a shot that may be written again, in the order the reply has them; everything else of a shot is locked
TEXTS = ("entry_state", "composition", "focus", "camera_movement", "audio_intent", "exit_state")
ACTING = "acting"

RC4_DIRECTION_REWRITE_TEXT = f"""CORRECTING THE WORDS OF A FEW SHOTS
You are the director of this scene. {SHOTS} has the shots to correct as they are directed now, with the ones right before and after them, and the same positions as data beside the words. A person looked at them and decided what is right: {CORRECTIONS}. Write the shots in {REWRITE} again so that every correction is plainly told, and change nothing else.
- What a correction says is decided. It outranks what the shot says now and what the script's lines say. must_be is what has to be true at the moments in at. words are the person's own words: do what they mean, no more.
- Tell a correction in the sentence that speaks of it: entry_state for the start of a shot, exit_state for its end, composition for who is in the first picture, on which side and how near. Where another sentence of the same shot (acting, composition, focus, camera_movement, audio_intent, the other end of the shot) says or needs the opposite, correct that sentence too, so that the shot does not contradict itself. When somebody is otherwise at the end than at the start, the acting has what brings it about. Say it in plain words even where the sentence may have meant it already: a correction is there because it did not say so.
- Every other sentence stays word for word. Do not improve, shorten or add. Keep the language, the style and the names each sentence is written with now.
- Nobody else moves, changes how they hold themselves, comes or goes, and no other door changes.
- What is said aloud stays word for word, in its quotation marks, and is said by the same person.
- {ACTING} has the same entries for the same people in the same order; only an instruction may change. For somebody who is not in the picture any more, the instruction says what they do or say out of it.
- The other shots are not yours to change. They are there so that your shots fit between them.
- Name a room or a door as names lists it, or as {SHOTS} calls it now. Do not think of another name for the same place.
- {TELLABLE}: "yes", or "no" when a correction cannot be told inside this shot, because it needs a cut, another shot, or a line of the script moved to another shot. Then copy the shot as it is now.
- Write {POSITIONS} last, for the words as they are after your corrections. What a correction does not touch has the same value there as now."""


def text(camera: bool = False) -> str:
    """``camera``: the Direction was asked where its camera stands (``rc4_direction_positions.with_camera``), so these shots are too."""
    return RC4_DIRECTION_REWRITE_TEXT + "\n\n" + rules(camera)


def _obj(properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": properties, "required": list(properties)}


_TEXT = {"type": "string"}


def schema(camera: bool = False) -> dict[str, Any]:
    return _obj({SHOTS: {"type": "array", "items": _obj({
        "shot_id": _TEXT, TELLABLE: _TEXT, "entry_state": _TEXT, "composition": _TEXT, "focus": _TEXT, "camera_movement": _TEXT,
        ACTING: {"type": "array", "items": _obj({"actor_ref": _TEXT, "instruction": _TEXT})},
        "audio_intent": _TEXT, "exit_state": _TEXT, POSITIONS: POSITIONS_SCHEMA_WITH_CAMERA if camera else POSITIONS_SCHEMA})}})


SCHEMA: dict[str, Any] = schema()


class Template:
    """For ``call_stage``: one text for every language, so no sibling of it is ever looked for (``rc3_calls.stage_template``)."""

    id = "rc4_direction_rewrite"
    version = VERSION

    def __init__(self, camera: bool = False):
        self._camera = camera

    def render(self) -> str:
        return text(self._camera)
