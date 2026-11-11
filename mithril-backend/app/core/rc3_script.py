"""RC3 story understanding + adaptation script: pure logic (#980).

No provider, Firestore, S3 or credit calls. The RC3 package under
``app/prompts/rc3`` is used as delivered; nothing here edits its schemas.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from app.prompts.rc3 import contracts

PARAGRAPH_ID_WIDTH = 4
# Placeholder rendered for a dialogue beat whose speaker the model left empty.
UNKNOWN_SPEAKER = "?"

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


def glossary_item_ids(glossary: Any) -> list[str]:
    """Glossary ``ITEM`` variant IDs in glossary order, de-duplicated (#999 R4)."""
    ids: list[str] = []
    for entry in glossary_entries(glossary):
        if entry["type"].upper() == "ITEM" and entry["id"] not in ids:
            ids.append(entry["id"])
    return ids


def item_refs_by_paragraph(
    paragraphs: list[dict[str, str]], glossary: Any
) -> dict[str, list[str]]:
    """Glossary ``ITEM`` variant IDs each paragraph tags, in first-occurrence order (#999 D1/D2).

    IdConverter writes bare IDs inline, usually followed straight by a Korean particle
    (``I_SWORD를``), so word boundaries don't work. An ID counts only where it is not touching
    ``[A-Za-z0-9_]`` on either side. Longer IDs are tried first, so ``I_SWORD_BROKEN`` is never
    also read as ``I_SWORD``. Paragraphs that tag no item are left out.
    """
    ids = sorted(glossary_item_ids(glossary), key=lambda i: (-len(i), i))
    if not ids:
        return {}
    pattern = re.compile(
        r"(?<![A-Za-z0-9_])(" + "|".join(re.escape(i) for i in ids) + r")(?![A-Za-z0-9_])"
    )
    refs: dict[str, list[str]] = {}
    for paragraph in paragraphs:
        found: list[str] = []
        for match in pattern.finditer(paragraph.get("text") or ""):
            if match.group(1) not in found:
                found.append(match.group(1))
        if found:
            refs[paragraph["id"]] = found
    return refs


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


def renderable_script(script: dict[str, Any]) -> dict[str, Any]:
    """The script, or a copy that the package's ``render_story`` can render.

    ``render_story`` indexes ``actor_refs[0]`` on every dialogue beat and raises IndexError
    when the model leaves the speaker empty. ``check_script`` already reports that as
    DIALOGUE_SPEAKER_COUNT, so a visible placeholder stands in for the speaker. Use this for
    rendering only: digests must stay on the untouched script.
    """
    if not any(
        b.get("kind") == "dialogue" and not b.get("actor_refs")
        for sc in script.get("scenes") or []
        for b in sc.get("beats") or []
    ):
        return script
    fixed = copy.deepcopy(script)
    for sc in fixed.get("scenes") or []:
        for b in sc.get("beats") or []:
            if b.get("kind") == "dialogue" and not b.get("actor_refs"):
                b["actor_refs"] = [UNKNOWN_SPEAKER]
    return fixed


def render_views(script: dict[str, Any], story_pack: dict[str, Any]) -> dict[str, str]:
    """Synopsis + screenplay from the same beats, stamped with the script digest (R7)."""
    names = entity_names(story_pack)
    renderable = renderable_script(script)
    return {
        "story": contracts.render_story(renderable, names),
        "screenplay": contracts.render_screenplay(renderable, names),
        "scriptDigest": contracts.digest(script),
    }


# --------------------------------------------------------------------------- PD edits (#995)


class Rc3ScriptEditError(Exception):
    """A PD edit the core refuses. ``code`` is the stable machine-readable reason."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _find_beat(script: dict[str, Any], beat_id: str) -> dict[str, Any]:
    for scene in script.get("scenes") or []:
        for beat in scene.get("beats") or []:
            if beat.get("beat_id") == beat_id:
                return beat
    raise Rc3ScriptEditError("beat_not_found", beat_id)


def _speaker_of(beat: dict[str, Any]) -> str | None:
    refs = beat.get("actor_refs") or []
    return refs[0] if len(refs) == 1 else None


def apply_beat_edit(
    script: dict[str, Any],
    beat_id: str,
    text: str | None,
    speaker: str | None,
    entity_ids: list[str],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Change one beat's ``text`` and/or dialogue speaker on a copy of ``script`` (D2, D9).

    Returns ``(new_script, records)``; one record per field that really changed
    (``kind/beatId/field/before/after``). Nothing else in the script is touched.
    Raises ``Rc3ScriptEditError``: ``beat_not_found``, ``empty_text``,
    ``speaker_not_editable``, ``speaker_unknown``, ``nothing_to_change``.
    """
    new_script = copy.deepcopy(script)
    beat = _find_beat(new_script, beat_id)
    records: list[dict[str, Any]] = []

    if text is not None:
        if not text.strip():
            raise Rc3ScriptEditError("empty_text")
        if text != beat.get("text"):
            records.append(
                {"kind": "edit", "beatId": beat_id, "field": "text",
                 "before": beat.get("text"), "after": text}
            )
            beat["text"] = text

    if speaker is not None:
        if beat.get("kind") != "dialogue":
            raise Rc3ScriptEditError("speaker_not_editable", beat_id)
        if speaker not in entity_ids:
            raise Rc3ScriptEditError("speaker_unknown", speaker)
        if _speaker_of(beat) != speaker:
            records.append(
                {"kind": "edit", "beatId": beat_id, "field": "speaker",
                 "before": _speaker_of(beat), "after": speaker}
            )
            beat["actor_refs"] = [speaker]

    if not records:
        raise Rc3ScriptEditError("nothing_to_change")
    return new_script, records


def _require_model(model_script: dict[str, Any] | None) -> dict[str, Any]:
    if not model_script:
        raise Rc3ScriptEditError("no_model_script")
    return model_script


def reset_beat(
    script: dict[str, Any], model_script: dict[str, Any] | None, beat_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Restore one beat's ``text`` and ``actor_refs`` from the model's script."""
    model = _require_model(model_script)
    new_script = copy.deepcopy(script)
    beat = _find_beat(new_script, beat_id)
    original = _find_beat(model, beat_id)
    if beat.get("text") == original.get("text") and beat.get("actor_refs") == original.get("actor_refs"):
        raise Rc3ScriptEditError("nothing_to_change")
    beat["text"] = original.get("text")
    beat["actor_refs"] = copy.deepcopy(original.get("actor_refs"))
    return new_script, [
        {"kind": "reset_beat", "beatId": beat_id, "field": None, "before": None, "after": None}
    ]


def reset_all(
    script: dict[str, Any], model_script: dict[str, Any] | None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Replace the whole script with the model's."""
    model = _require_model(model_script)
    if script == model:
        raise Rc3ScriptEditError("nothing_to_change")
    return copy.deepcopy(model), [
        {"kind": "reset_all", "beatId": None, "field": None, "before": None, "after": None}
    ]


def direction_is_current(run: dict[str, Any], direction: dict[str, Any]) -> bool:
    """D5: a direction is current while its pinned digest equals the run's script digest.

    Fails open when either digest is missing (a legacy direction or a run without views):
    only a real mismatch is stale.
    """
    run_digest = (run.get("views") or {}).get("scriptDigest")
    pinned = direction.get("scriptDigest")
    if not run_digest or not pinned:
        return True
    return pinned == run_digest
