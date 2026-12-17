"""Which plan beats each 02 scene shows, as 02 itself tags them (switch on only).

With a narrative plan, 02 is sent the package's adaptation schema plus one optional scene field, ``narrative_beat_ids``
(the plan beat ids the scene shows). The package schema files are untouched and a switch-off run is sent the package
schema exactly as before. The reply is checked against the package schema with the tags set aside (and the tags' own
shape checked), and the tags are taken off the script before anything else reads it, so the stored script has the
package's shape.

The post-check prefers these tags and falls back to matching by source paragraphs for a beat no scene is tagged with
(``post_check.beat_scenes``). Pure: no I/O.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_script

TAG_FIELD = "narrative_beat_ids"
SCRIPT_SCHEMA = "adaptation"


def _scene_items(schema: dict[str, Any]) -> dict[str, Any]:
    return schema["$defs"]["payload"]["properties"]["scenes"]["items"]


def tagged_schema(provider_id: str) -> dict[str, Any]:
    """The 02 schema for ``provider_id`` (the Gemini form for Gemini) with the optional scene tag field."""
    base = rc3_script.gemini_schema(SCRIPT_SCHEMA) if provider_id == "gemini" else rc3_script.full_schema(SCRIPT_SCHEMA)
    schema = copy.deepcopy(base)
    _scene_items(schema)["properties"][TAG_FIELD] = {
        "type": "array",
        "items": {"type": "string", "minLength": 1},
        "description": "The narrative_plan beat ids (B001, ...) this scene shows.",
    }
    return schema


def _scenes(reply: Any) -> list[Any]:
    payload = reply.get("payload") if isinstance(reply, dict) else None
    scenes = payload.get("scenes") if isinstance(payload, dict) else None
    return scenes if isinstance(scenes, list) else []


def validate_tagged(reply: Any) -> list[str]:
    """The package schema's errors for ``reply`` with the tags set aside, plus a malformed tag's own error."""
    errors: list[str] = []
    for i, scene in enumerate(_scenes(reply)):
        if not isinstance(scene, dict) or TAG_FIELD not in scene:
            continue
        tags = scene[TAG_FIELD]
        if not isinstance(tags, list) or not all(isinstance(t, str) and t for t in tags):
            errors.append(f"SCHEMA:$.payload.scenes[{i}].{TAG_FIELD}")
    stripped = copy.deepcopy(reply)
    for scene in _scenes(stripped):
        if isinstance(scene, dict):
            scene.pop(TAG_FIELD, None)
    return rc3_script.validate(SCRIPT_SCHEMA, stripped) + errors


def pop_tags(script: Any) -> dict[str, list[str]]:
    """Take the tags off ``script``'s scenes (in place): ``{scene id: [plan beat ids]}`` for the scenes that had any."""
    tags: dict[str, list[str]] = {}
    scenes = script.get("scenes") if isinstance(script, dict) else None
    for scene in scenes if isinstance(scenes, list) else []:
        if not isinstance(scene, dict):
            continue
        found = scene.pop(TAG_FIELD, None)
        if isinstance(found, list):
            ids = list(dict.fromkeys(t for t in found if isinstance(t, str) and t))
            if ids:
                tags[str(scene.get("scene_id") or "")] = ids
    return tags
