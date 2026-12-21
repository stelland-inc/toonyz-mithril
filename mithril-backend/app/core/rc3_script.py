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
_LINE_BREAK = re.compile(r"\n+")

# How the source text is cut into paragraphs. Recorded on the run (``source.paragraphSplit``) so
# anything that re-splits a stored source (the script edit route) uses the same rule as the run.
PARAGRAPH_SPLIT_BLANK = "blank"  # the original rule: a paragraph is a block between blank lines
PARAGRAPH_SPLIT_LINE = "line"  # every non-empty line is a paragraph

# Draft 2020-12 keywords Gemini's response_json_schema rejects or ignores. The
# status → payload/issues rules they carry are re-checked by validate().
# ``$schema`` is a draft marker, not a constraint; dropped so the provider never sees it.
_GEMINI_STRIPPED_KEYS = ("allOf", "$schema")


def split_paragraphs(text: str, mode: str = PARAGRAPH_SPLIT_BLANK) -> list[dict[str, str]]:
    """Split source text into ``[{id, text}]`` with ids ``P0001``…

    ``blank`` cuts on blank lines. ``line`` cuts on every line break: web-novel text puts a single
    newline between paragraphs and blank lines only around scene breaks, so under ``blank`` a
    whole episode becomes two or three blocks of ~3,000 characters, every beat cites the same
    block, and items attach to every shot of it (test run 2026-11-13).
    """
    normalized = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    pattern = _LINE_BREAK if mode == PARAGRAPH_SPLIT_LINE else _BLANK_LINE
    chunks = [chunk.strip() for chunk in pattern.split(normalized)]
    return [
        {"id": f"P{index:0{PARAGRAPH_ID_WIDTH}d}", "text": chunk}
        for index, chunk in enumerate((c for c in chunks if c), start=1)
    ]


def paragraph_split_mode(run: dict[str, Any] | None) -> str:
    """The rule a stored run was split with; runs made before it was recorded used ``blank``."""
    recorded = ((run or {}).get("source") or {}).get("paragraphSplit")
    return PARAGRAPH_SPLIT_LINE if recorded == PARAGRAPH_SPLIT_LINE else PARAGRAPH_SPLIT_BLANK


def _glossary_variants(glossary: Any) -> list[tuple[dict, dict]]:
    """``(entity, variant)`` for every usable variant, in glossary order (variants need an id)."""
    pairs: list[tuple[dict, dict]] = []
    for entity in glossary or []:
        if not isinstance(entity, dict):
            continue
        for variant in entity.get("variants") or []:
            if not isinstance(variant, dict) or not variant.get("id"):
                continue
            pairs.append((entity, variant))
    return pairs


def _glossary_row(entity: dict, variant: dict) -> dict[str, str]:
    return {
        "id": str(variant["id"]),
        "type": str(entity.get("type") or ""),
        "name": str(entity.get("name") or ""),
        "description": str(variant.get("description") or ""),
    }


def glossary_entries(glossary: Any) -> list[dict[str, str]]:
    """Flatten the IdConverter glossary into ``[{id, type, name, description}]``.

    One entry per variant (the variant id is the ID the prompts must reuse).
    Accepts the stored shape (list of entities with ``variants``) and tolerates
    missing fields, since pre-#968 glossaries lack some of them.
    """
    return [_glossary_row(entity, variant) for entity, variant in _glossary_variants(glossary)]


_KNOWN_GENDERS = ("female", "male")


def source_glossary_rows(glossary: Any) -> list[dict[str, str]]:
    """Prompt 01's glossary rows (audit F6b, owner-approved Option A): ``glossary_entries`` plus ``gender`` on a
    CHARACTER row when A1 found it (the variant's, else the entity's), only ``female`` or ``male``. Unknown or missing
    genders, and other types, give today's row. Only R1's source bundle uses this; every other reader keeps
    ``glossary_entries``."""
    rows: list[dict[str, str]] = []
    for entity, variant in _glossary_variants(glossary):
        row = _glossary_row(entity, variant)
        if str(entity.get("type") or "").upper() == "CHARACTER":
            gender = next((g for g in (variant.get("gender"), entity.get("gender")) if g in _KNOWN_GENDERS), None)
            if gender:
                row["gender"] = gender
        rows.append(row)
    return rows


def glossary_item_ids(glossary: Any) -> list[str]:
    """Glossary ``ITEM`` variant IDs in glossary order, de-duplicated (#999 R4)."""
    ids: list[str] = []
    for entry in glossary_entries(glossary):
        if entry["type"].upper() == "ITEM" and entry["id"] not in ids:
            ids.append(entry["id"])
    return ids


def item_refs_by_paragraph(
    paragraphs: list[dict[str, str]], glossary: Any, *, include_names: bool = False
) -> dict[str, list[str]]:
    """Glossary ``ITEM`` variant IDs each paragraph tags, in first-occurrence order (#999 D1/D2).

    IdConverter writes bare IDs inline, usually followed straight by a Korean particle
    (``I_SWORD를``), so word boundaries don't work. An ID counts only where it is not touching
    ``[A-Za-z0-9_]`` on either side. Longer IDs are tried first, so ``I_SWORD_BROKEN`` is never
    also read as ``I_SWORD``. Paragraphs that tag no item are left out.

    ``include_names`` (audit RC3-01, ``rc3_span_tagging_enabled``): an item named by its glossary name is counted too
    (single-variant items, outside quotation marks), because span tagging writes fewer IDs into the text.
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
        if include_names:
            from app.core.span_tagging import name_mentions

            for vid in name_mentions(paragraph.get("text") or "", glossary):
                if vid not in found:
                    found.append(vid)
        if found:
            refs[paragraph["id"]] = found
    return refs


def build_source_bundle(
    paragraphs: list[dict[str, str]], glossary: Any
) -> dict[str, Any]:
    """Prompt 01 ``source_bundle``. Audit F6b: its glossary rows carry a character's known gender."""
    return {"paragraphs": paragraphs, "glossary": source_glossary_rows(glossary)}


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


# 12-17: providers whose structured-output API refuses the root conditional blocks (``allOf``). OpenAI answers 400
# "schema must have type 'object' and not have 'oneOf'/'anyOf'/'allOf'/'enum'/'const'/'not' at the top level".
_STRIPPED_PROVIDERS = frozenset({"gemini", "openai"})


def request_schema(stage: str, provider_id: str | None) -> dict[str, Any]:
    """The schema sent to ``provider_id`` for ``stage``: without the root conditional blocks for Gemini and OpenAI,
    exactly as delivered for the others (the Anthropic tool schema). The reply is still checked against the full
    schema (``validate``), conditions included, whatever was sent."""
    if str(provider_id or "").lower() in _STRIPPED_PROVIDERS:
        return gemini_schema(stage)
    return full_schema(stage)


def validate(stage: str, reply: Any) -> list[str]:
    """Full-schema errors (``SCHEMA:<json path>``) for a stage reply."""
    return contracts.schema_errors(stage, reply)


def voiceover_allowed(brief: Any = None, voiceover_enabled: bool | None = None) -> bool:
    """Audio V6: voice-over (narration) is optional per run: the feature must be on and this run's
    brief must ask for it (``allow_voiceover``).

    ``voiceover_enabled`` is the feature switch passed in (#1078 S4); ``None`` reads the settings, as before."""
    asked = isinstance(brief, dict) and bool(brief.get("allow_voiceover"))
    if voiceover_enabled is None:
        from app.config import get_settings

        voiceover_enabled = get_settings().rc3_voiceover_enabled
    return bool(voiceover_enabled) and asked


def run_check_script(
    script: dict[str, Any],
    paragraphs: list[dict[str, str]],
    story_pack: dict[str, Any],
    brief: Any = None,
    voiceover_enabled: bool | None = None,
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
        allow_voiceover=voiceover_allowed(brief, voiceover_enabled),
    )


def locate_check_errors(
    script: Any,
    *,
    source_ids: Any = None,
    entity_ids: Any = None,
    location_ids: Any = None,
    event_ids: Any = None,
    allow_voiceover: bool = False,
) -> dict[str, list[str]]:
    """Where each scene- or beat-level ``check_script`` error sits: ``{code: [scene/beat ids]}``.

    ``check_script`` returns bare codes and lives in the delivered package, so this mirrors its
    per-scene and per-beat rules (``contracts.py`` scene/beat loop) to name the offender. It never
    decides pass/fail: ``checkErrors`` stays the package's verdict. An id list left ``None`` skips
    the rule that needs it (a refusal on an old run has no paragraph ids at hand). Codes with no
    single location (``DUPLICATE_SCENE``, ``DUPLICATE_BEAT``, ``INVALID_ESTIMATE``,
    ``REQUIRED_EVENT_MISSING``, ``UNKNOWN_CHANGE_SOURCE``, ``SCHEMA:*``) are not listed.
    Tolerates a malformed script: anything that is not a scene or beat dict is skipped.
    """
    refs: dict[str, list[str]] = {}

    def add(code: str, ref: Any) -> None:
        ids = refs.setdefault(code, [])
        ref = str(ref or "?")
        if ref not in ids:
            ids.append(ref)

    scenes = script.get("scenes") if isinstance(script, dict) else None
    for sc in scenes if isinstance(scenes, list) else []:
        if not isinstance(sc, dict):
            continue
        if location_ids is not None and sc.get("location_ref") not in set(location_ids):
            add("UNKNOWN_LOCATION", sc.get("scene_id"))
        beats = sc.get("beats")
        for b in beats if isinstance(beats, list) else []:
            if not isinstance(b, dict):
                continue
            beat_id = b.get("beat_id")
            actors = b.get("actor_refs") if isinstance(b.get("actor_refs"), list) else []
            if source_ids is not None and not set(b.get("source_refs") or []) <= set(source_ids):
                add("UNKNOWN_SOURCE", beat_id)
            if entity_ids is not None and not set(actors) <= set(entity_ids):
                add("UNKNOWN_ACTOR", beat_id)
            if len(actors) != len(set(actors)):
                add("DUPLICATE_ACTOR", beat_id)
            if event_ids is not None and not set(b.get("event_refs") or []) <= set(event_ids):
                add("UNKNOWN_EVENT", beat_id)
            if b.get("kind") == "dialogue":
                if len(actors) != 1:
                    add("DIALOGUE_SPEAKER_COUNT", beat_id)
                if b.get("delivery") == "visual":
                    add("DIALOGUE_DELIVERY", beat_id)
                if b.get("delivery") == "voiceover" and not allow_voiceover:
                    add("VOICEOVER_DISABLED", beat_id)
            elif b.get("delivery") != "visual":
                add("VISUAL_DELIVERY", beat_id)
    return refs


def run_check_error_refs(
    script: Any,
    story_pack: Any,
    paragraphs: list[dict[str, str]] | None = None,
    brief: Any = None,
    voiceover_enabled: bool | None = None,
) -> dict[str, list[str]]:
    """``locate_check_errors`` with the same ids and voiceover setting as ``run_check_script``.

    Without ``paragraphs`` (a refusal on an old run) the source rule is skipped.
    """
    pack = story_pack if isinstance(story_pack, dict) else {}
    contract = build_editorial_contract(paragraphs or [], pack)
    return locate_check_errors(
        script,
        source_ids=contract["source_ids"] if paragraphs is not None else None,
        entity_ids=contract["entity_ids"],
        location_ids=contract["location_ids"],
        event_ids=contract["event_ids"],
        allow_voiceover=voiceover_allowed(brief, voiceover_enabled),
    )


def describe_check_errors(codes: list[str], refs: dict[str, list[str]] | None) -> str:
    """``DIALOGUE_SPEAKER_COUNT (S04_B06), SCHEMA:x`` — each code with where it sits, if known."""
    refs = refs or {}
    return ", ".join(
        f"{code} ({', '.join(refs[code])})" if refs.get(code) else code for code in codes
    )


def check_error_message(run: dict[str, Any]) -> str:
    """The stored ``checkErrors`` of a run, each named with its beats.

    Uses the stored ``checkErrorRefs``; a run saved before that field existed has its refs
    worked out from its stored script and story pack (no source paragraphs, so no source rule).
    """
    refs = run.get("checkErrorRefs")
    if not isinstance(refs, dict):
        try:
            refs = run_check_error_refs(run.get("script"), run.get("storyPack"), brief=run.get("brief"))
        except Exception:  # never let a message break the refusal it explains
            refs = {}
    return describe_check_errors(list(run.get("checkErrors") or []), refs)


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


_QUOTE_OPENERS = ("“", '"', "「")


def _has_no_speaker(beat: dict[str, Any]) -> bool:
    refs = beat.get("actor_refs")
    if not isinstance(refs, list):
        return True
    return not any(isinstance(r, str) and r.strip() for r in refs)


def repair_unnamed_speakers(
    script: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Turn dialogue beats with no speaker into quoted ``action`` beats.

    A speaker who is not in the run's entity list leaves ``actor_refs`` empty, which
    ``check_script`` rejects (DIALOGUE_SPEAKER_COUNT) and blocks direction. Only a dialogue beat
    with no non-blank actor is touched: unknown or several actors keep their check error.
    Returns a deep copy and ``[{beatId, kind, delivery, text}]`` holding the original values, in
    script order. Run on the model reply, before ``run_check_script``.
    """
    fixed = copy.deepcopy(script)
    repairs: list[dict[str, str]] = []
    scenes = fixed.get("scenes") if isinstance(fixed, dict) else None
    for sc in scenes if isinstance(scenes, list) else []:
        beats = sc.get("beats") if isinstance(sc, dict) else None
        for b in beats if isinstance(beats, list) else []:
            if not isinstance(b, dict) or b.get("kind") != "dialogue" or not _has_no_speaker(b):
                continue
            text = b.get("text")
            text = text if isinstance(text, str) else ""
            repairs.append(
                {
                    "beatId": str(b.get("beat_id") or ""),
                    "kind": "dialogue",
                    "delivery": str(b.get("delivery") or ""),
                    "text": text,
                }
            )
            b["kind"] = "action"
            b["delivery"] = "visual"
            b["actor_refs"] = []
            if not text.lstrip().startswith(_QUOTE_OPENERS):
                b["text"] = f"“{text}”"
    return fixed, repairs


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
    """D5, #1027 S2: whether the direction still fits the run's script.

    A direction with ``shotBeats`` is always current: a #995 beat edit never adds, removes or
    moves a beat, so it cannot invalidate the direction, and each shot's own note is
    ``rc3_direction.beats_changed``. A direction without it (made before #1027) keeps the digest
    rule: current while its pinned digest equals the run's script digest.

    The digest rule fails open when either digest is missing (a legacy direction or a run
    without views): only a real mismatch is stale.
    """
    if isinstance(direction.get("shotBeats"), dict):
        return True
    run_digest = (run.get("views") or {}).get("scriptDigest")
    pinned = direction.get("scriptDigest")
    if not run_digest or not pinned:
        return True
    return pinned == run_digest
