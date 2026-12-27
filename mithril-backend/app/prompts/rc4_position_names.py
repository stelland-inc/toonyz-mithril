"""What staging is told and asked about the names in Direction's positions (``rc4_position_names_enabled``, off;
``app.core.rc4_position_names``).

Only for a scene whose payload carries ``direction_names``: the block comes last, and the reply's scene gets one short list after
everything else, so that the zones and openings it names are made first. Plain strings, no enum (Gemini's limit): code settles
them. Off, or without names: neither template nor schema is touched, byte for byte. Pure: no I/O."""

from __future__ import annotations

import copy
from typing import Any

from app.core.rc4_position_names import ANSWER, DOORS, FIELD, ROOMS
from app.prompts.base import PromptTemplate

VERSION = "names-v1"

RC4_POSITION_NAMES_TEXT = f"""THE DIRECTION'S NAMES
{FIELD} lists the short names the direction used in this scene for its {ROOMS} and its {DOORS}. They are names only. They do not say who is where, they are no list of what the scene must have, and no zone, opening, position or event is ever made or changed because of them.
- {ANSWER}, written last, after the whole scene: one entry for each of these names. name is the name exactly as given. kind is "room" or "door".
- ids of a room: the zone_id of every zone of yours that is in that room or area, by what the scene's text means by the name, in any language. A part of a room is in the room: the spot by the window, the corner, the zone on the room's own side of its door. The other side of the door is not. When the name is itself such a part, only the zones that are that part.
- ids of a door: the one opening_id the name means, whatever each of the two calls it.
- ids is an empty list when the scene has no zone or opening for the name, or when the name could mean two different places or doors here. Never give the nearest one instead."""


def staging(base: PromptTemplate) -> PromptTemplate:
    """A staging template (any of its variants) with the block, last."""
    key = (base.id, base.version)
    if key not in _CACHE:
        _CACHE[key] = PromptTemplate(id=f"{base.id}_names", version=f"{base.version}.{VERSION}", model=base.model,
                                     _render=lambda: base.render() + "\n\n" + RC4_POSITION_NAMES_TEXT,
                                     _hash_extra=(base.content_hash, RC4_POSITION_NAMES_TEXT))
    return _CACHE[key]


_CACHE: dict[tuple[str, str], PromptTemplate] = {}


def with_names(schema: dict[str, Any]) -> dict[str, Any]:
    """A copy of a staging reply schema with ``named_places`` last in its scene."""
    schema = copy.deepcopy(schema)
    scene, text = schema["properties"]["scene"], {"type": "string"}
    entry = {"name": text, "kind": text, "ids": {"type": "array", "items": text}}
    scene["properties"][ANSWER] = {"type": "array", "items": {"type": "object", "additionalProperties": False,
                                                              "properties": copy.deepcopy(entry), "required": list(entry)}}
    scene["required"] = [*scene["required"], ANSWER]
    return schema
