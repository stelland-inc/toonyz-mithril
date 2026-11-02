"""RC3 story understanding + adaptation script: pure logic (#980).

No provider, Firestore, S3 or credit calls. The RC3 package under
``app/prompts/rc3`` is used as delivered; nothing here edits its schemas.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.prompts.rc3 import contracts

PARAGRAPH_ID_WIDTH = 4

_BLANK_LINE = re.compile(r"\n[ \t]*\n+")

# Draft 2020-12 keywords Gemini's response_json_schema rejects or ignores. The
# status → payload/issues rules they carry are re-checked by validate().
# ``$schema`` is a draft marker, not a constraint; dropped so the provider never sees it.
_GEMINI_STRIPPED_KEYS = ("allOf", "$schema")


def split_paragraphs(text: str) -> list[dict[str, str]]:
    """Split source text on blank lines into ``[{id, text}]`` with ids ``P0001``…"""
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    chunks = [chunk.strip() for chunk in _BLANK_LINE.split(normalized)]
    return [
        {"id": f"P{index:0{PARAGRAPH_ID_WIDTH}d}", "text": chunk}
        for index, chunk in enumerate((c for c in chunks if c), start=1)
    ]


def glossary_entries(glossary: Any) -> list[dict[str, str]]:
    """Flatten the IdConverter glossary into ``[{id, type, name, description}]``.

    One entry per variant (the variant id is the ID the prompts must reuse).
    Accepts the stored shape (list of entities with ``variants``) and tolerates
    missing fields, since pre-#968 glossaries lack some of them.
    """
    entries: list[dict[str, str]] = []
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict) or not variant.get("id"):
                continue
            entries.append(
                {
                    "id": str(variant["id"]),
                    "type": str(entity.get("type") or ""),
                    "name": str(entity.get("name") or ""),
                    "description": str(variant.get("description") or ""),
                }
            )
    return entries


def build_source_bundle(
    paragraphs: list[dict[str, str]], glossary: Any
) -> dict[str, Any]:
    """Prompt 01 ``source_bundle``."""
    return {"paragraphs": paragraphs, "glossary": glossary_entries(glossary)}


def build_editorial_contract(
    paragraphs: list[dict[str, str]], story_pack: dict[str, Any]
) -> dict[str, Any]:
    """Prompt 02 ``editorial_contract``: ID lists only, no locks or policies (D4)."""
    return {
        "source_ids": [p["id"] for p in paragraphs],
        "entity_ids": [e["entity_id"] for e in story_pack.get("entities", [])],
        "location_ids": [x["location_id"] for x in story_pack.get("locations", [])],
        "event_ids": [e["event_id"] for e in story_pack.get("events", [])],
        "required_events": [],
        "locked_dialogue": [],
        "allowed_disclosures": [],
        "reorder_policy": None,
        "design_policy": None,
    }


def full_schema(stage: str) -> dict[str, Any]:
    """The stage schema exactly as delivered (sent unchanged as the Anthropic tool schema)."""
    return json.loads(
        (contracts.ROOT / "schemas" / f"{stage}.schema.json").read_text(encoding="utf-8")
    )


def gemini_schema(stage: str) -> dict[str, Any]:
    """The stage schema as a loaded copy with the conditional blocks and ``$schema`` removed."""
    schema = full_schema(stage)
    for key in _GEMINI_STRIPPED_KEYS:
        schema.pop(key, None)
    return schema


def validate(stage: str, reply: Any) -> list[str]:
    """Full-schema errors (``SCHEMA:<json path>``) for a stage reply."""
    return contracts.schema_errors(stage, reply)


def run_check_script(
    script: dict[str, Any],
    paragraphs: list[dict[str, str]],
    story_pack: dict[str, Any],
) -> list[str]:
    """``check_script`` against paragraph ids and story pack ids (R6)."""
    contract = build_editorial_contract(paragraphs, story_pack)
    return contracts.check_script(
        script,
        contract["source_ids"],
        contract["entity_ids"],
        contract["location_ids"],
        contract["event_ids"],
        required_events=(),
        locks=(),
        allow_voiceover=False,
    )


def entity_names(story_pack: dict[str, Any]) -> dict[str, str]:
    return {e["entity_id"]: e["display_name"] for e in story_pack.get("entities", [])}


def render_views(script: dict[str, Any], story_pack: dict[str, Any]) -> dict[str, str]:
    """Synopsis + screenplay from the same beats, stamped with the script digest (R7)."""
    names = entity_names(story_pack)
    return {
        "story": contracts.render_story(script, names),
        "screenplay": contracts.render_screenplay(script, names),
        "scriptDigest": contracts.digest(script),
    }
