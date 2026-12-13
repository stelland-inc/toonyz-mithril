"""CC-6 (character consistency audit 2026-12-11, G-04; ``rc4_video_plan_look_enabled``): the video plan (06) describes
each character by its approved Step 3 look, not by the Korean sheet description.

**Why.** 06 writes each clip's instruction from the Direction's ``assets``. A character's ``description`` there is the
sheet document's text (the Step 1 glossary line, Korean), so 06 never saw the look the owner approved, while the keyframe
and the clip were given the record's LOOK line (C-06). The 9 Dec audit's S3-G3: two look texts for one character, and 06
only ever read the older one.

**The words** (``plan_looks``). C-12's look of a script ID (``rc4_sheet_from_record.look_of``): shared traits, then the
age state a by-ID outfit, transformation or condition modifies, then the ID's own state, in the card line's words
(``body``), costume included, the face left out where C-12 hides it. The same words the character's sheet is drawn from,
and the base of its keyframe and clip LOOK lines.

**A scene that changes the look** (review M-1). 06 sees every planned scene at once. Where, in any scene of the plan, the
character's C-06 look (the line its keyframe and clip are given there: by-paragraph outfit, transformation or condition
states, a moment-scoped face rule) differs from that base, a full base look would tell 06 one costume (or a face) while
that scene's clip is told another. Such a character is sent its identity only: no costume, and no face words when its
face is hidden in any planned scene (``sceneVaries``); the clip's own LOOK line says the rest, scene by scene.

**What changes** (``with_record_looks``). A copy of the assets in which each ``character`` asset whose ``entity_ref`` (its
script ID) has a look gets it as its ``description``; an alias asset of the same sheet (``assetSources[...].docId``,
review L-2) gets the same words. Every other asset and field is as it was; asset IDs and order never change, so 06's
``reference_ids`` and the plan's references are the same. A character with no usable approved look keeps its sheet
description and is listed with why (``kept``).

Pure: no I/O, no clock, no settings. The reads (the package, the face-hidden constraints) are
``app.services.rc4_video_plan_look``.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc4_approved_look as looks
from app.core import rc4_sheet_from_record as sheet

SCHEMA = "rc4.video_plan_look.v1"
CHARACTER = "character"
# Why a character with an approved look kept its description: its look differs by scene and, without costume, says nothing.
NO_IDENTITY_WORDS = "no_identity_words"


def _identity_text(package: dict[str, Any], script_id: str, face_hidden: bool) -> str | None:
    """C-12's look of ``script_id`` without costume (and without face words when ``face_hidden``), or None."""
    item = (package.get("lookup") or {}).get(script_id) or {}
    entry = (package.get("entries") or {}).get(item.get("recordKey")) or {}
    state = item.get("stateKey")
    own = (entry.get("states") or {}).get(state)
    if not isinstance(own, dict):
        return None
    base = own.get("modifies")
    layers = ["shared", *([f"states.{base}"] if base is not None else []), f"states.{state}"]
    parts, _why = looks.parts_of(looks.compose(entry, layers))
    if parts is None:
        return None
    said = looks.body({"parts": parts, "faceHidden": face_hidden}, costume=False)
    # Phase B mutation follow-up PHASEB-PL-1: "a gender alone" (GEN-R-M2) is judged on what is said, the parts without
    # costume and held things; a gender with only a costume says nothing more here, and keeps today's sheet description.
    uncostumed = {k: v for k, v in parts.items() if k not in (*looks.COSTUME, looks.HELD)}
    if not said or looks.gender_only(uncostumed, face_hidden):
        return None
    return f"{said}."


def plan_looks(package: dict[str, Any], hidden: Any, scene_ids: list[str]) -> dict[str, Any]:
    """The answer ``with_record_looks`` reads, for the plan's scenes: ``rc4_sheet_from_record.answer`` whose looks also
    say ``sceneVaries``; a character whose look differs in any planned scene is given its identity only (the module)."""
    hidden = set(hidden or ())
    found, fallback = sheet.looks_of(package, hidden)
    for script_id, entry in found.items():
        base_text = entry["text"]
        varies, face_hidden = False, bool((entry.get("source") or {}).get("faceHiddenBy"))
        for scene_id in scene_ids:
            look, _source = looks.look_of(package, script_id, scene_id, script_id in hidden)
            if look is None:
                continue
            face_hidden = face_hidden or bool(look.get("faceHidden"))
            if f"{looks.body(look, costume=True)}." != base_text:
                varies = True
        entry["sceneVaries"] = varies
        if varies:
            entry["text"] = _identity_text(package, script_id, face_hidden) or ""
    return sheet.answer(found=found, fallback=fallback)


def with_record_looks(assets: list[dict[str, Any]], answer: dict[str, Any],
                      sources: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """``(assets for 06, record)``: ``answer`` as ``plan_looks`` (or ``rc4_sheet_from_record.answer``) gives it; a refused
    answer changes nothing. ``sources``: the Direction's ``assetSources``, to give an alias asset of one sheet the same
    words. ``record``: ``{schema, refused, language, sent: [{assetId, id, recordKey, stateKey, version, sceneVaries}],
    kept: [{assetId, id, reason}]}``, what the plan stores."""
    refused = answer.get("refused")
    found = (answer.get("looks") or {}) if refused is None else {}
    why = {f.get("id"): f.get("reason") for f in answer.get("fallback") or [] if isinstance(f, dict)}

    def usable(script_id: Any) -> dict[str, Any] | None:
        look = found.get(script_id) if isinstance(script_id, str) else None
        text = look.get("text") if isinstance(look, dict) else None
        return look if isinstance(text, str) and text.strip() else None

    def doc_of(asset_id: Any) -> Any:
        return ((sources or {}).get(asset_id) or {}).get("docId")

    by_doc = {}
    for asset in assets:
        if isinstance(asset, dict) and asset.get("kind") == CHARACTER and usable(asset.get("entity_ref")):
            doc = doc_of(asset.get("asset_id"))
            if doc:
                by_doc.setdefault(doc, asset.get("entity_ref"))
    out: list[dict[str, Any]] = []
    sent: list[dict[str, Any]] = []
    kept: list[dict[str, Any]] = []
    for asset in assets:
        if not isinstance(asset, dict) or asset.get("kind") != CHARACTER:
            out.append(asset)
            continue
        script_id = asset.get("entity_ref")
        speaks_for = script_id if usable(script_id) else by_doc.get(doc_of(asset.get("asset_id")))
        look = usable(speaks_for)
        if look is None:
            out.append(asset)
            reason = ("refused" if refused is not None else NO_IDENTITY_WORDS if script_id in found
                      else why.get(script_id, sheet.NO_RECORD))
            kept.append({"assetId": asset.get("asset_id"), "id": script_id, "reason": reason})
            continue
        source = look.get("source") or {}
        changed = copy.deepcopy(asset)
        changed["description"] = look["text"]
        out.append(changed)
        sent.append({"assetId": asset.get("asset_id"), "id": script_id, "recordKey": source.get("recordKey"),
                     "stateKey": source.get("stateKey"), "version": source.get("version"),
                     "sceneVaries": bool(look.get("sceneVaries")),
                     **({"aliasOf": speaks_for} if speaks_for != script_id else {})})
    return out, {"schema": SCHEMA, "refused": refused, "language": answer.get("language"), "sent": sent, "kept": kept}
