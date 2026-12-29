"""RC3 storyboard (05): pure logic (#982).

No provider, Firestore, S3 or credit calls. Builds prompt 05's payload, checks its frames
against the approved direction (the package has no storyboard check), and turns a frame into
an image request. The package under ``app/prompts/rc3`` is used as delivered.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from app.core import rc3_scene_text
from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.core.rc3_direction import _text, shot_text
from app.prompts.rc3 import contracts
from app.providers.image.gemini import GEMINI_IMAGE_CONSTRAINTS

IMAGE_MODEL_ID = GEMINI_IMAGE_PRO_MODEL  # image-model audit IM-1
DEFAULT_ASPECT = "16:9"
EVIDENCE_REF = "providers/image/gemini.py GEMINI_IMAGE_CONSTRAINTS"

FRAME_COVERAGE_OR_ORDER = "FRAME_COVERAGE_OR_ORDER"
FRAME_ASSET_NOT_IN_SHOT = "FRAME_ASSET_NOT_IN_SHOT"  # code kept; means "not in the direction's assets" (#1004)
REFERENCE_LIMIT = "REFERENCE_LIMIT"

_ROLE_BY_SHEET_TYPE = {"prop": "sheet", "background": "background"}


def _aspect(value: Any) -> str | None:
    text = _text(value)
    return text if text in GEMINI_IMAGE_CONSTRAINTS.aspect_ratios else None


def image_provider_profile(aspect_ratio: str) -> dict[str, Any]:
    """The image model's profile sent to 05 (D2); the brief's video profile stays unchanged."""
    return {
        "verified": True,
        "model_id": IMAGE_MODEL_ID,
        "aspect_ratio": aspect_ratio,
        "reference_limit": GEMINI_IMAGE_CONSTRAINTS.max_reference_images,
        "evidence_ref": EVIDENCE_REF,
    }


def storyboard_payload(
    run: dict[str, Any], direction_doc: dict[str, Any], profile: dict[str, Any],
    room_sets: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Prompt 05 user payload: exactly the five inputs (R4). W-1 (2026-11-19): with ``room_sets`` (each place's fixed
    elements, ``rc3_room_rules.room_sets``) a sixth input, which the room block of the 05 system text reads."""
    payload = {
        "script": run["script"],
        "direction": direction_doc["direction"],
        "assets": direction_doc["assets"],
        "brief": run.get("brief") or {},
        "provider_profile": profile,
    }
    if room_sets:
        payload["room_sets"] = room_sets
    return payload


def resolve_image_settings(
    image_gen: dict[str, Any] | None,
    project: dict[str, Any] | None,
    brief: dict[str, Any] | None,
    project_style: str | None = None,
    *,
    art_style: str | None = None,
) -> dict[str, str]:
    """Style and aspect as A's image stage has them, each with where it came from (D7).

    ``art_style``, the project's RC3 drawing style from the Sheets step (#1156), wins when set, so frames match the
    sheets; then ``project_style``, the project's style as the page sends it (G7).
    """
    image_gen = image_gen or {}
    project = project or {}
    style = _text(art_style) or _text(project_style)
    style_source = "project"
    if not style:
        style = _text(image_gen.get("stylePrompt"))
        style_source = "imageGen"
    if not style:
        style = _text((brief or {}).get("style"))
        style_source = "brief"

    aspect = _aspect(image_gen.get("aspectRatio"))
    aspect_source = "imageGen"
    if not aspect:
        aspect = _aspect(project.get("aspectRatio"))
        aspect_source = "project"
    if not aspect:
        aspect = DEFAULT_ASPECT
        aspect_source = "default"

    return {
        "stylePrompt": style,
        "stylePromptSource": style_source,
        "aspectRatio": aspect,
        "aspectSource": aspect_source,
    }


def check_frames(
    storyboard: dict[str, Any], direction: dict[str, Any], limit: int, assets: list[dict[str, Any]]
) -> list[str]:
    """Error codes for 05's frames against the approved direction (D6), first seen first.

    A frame may name any sheet the direction holds in ``assets`` (#1004): shot lists link acting
    characters only, while 05 draws everyone the composition puts in frame. An id outside
    ``assets`` is invented. A direction with no assets flags every id (fails closed).
    """
    frames = storyboard.get("frames") or []
    shots = direction.get("shots") or []
    allowed = {a.get("asset_id") for a in assets or []}
    errors: list[str] = []

    def add(code: str) -> None:
        if code not in errors:
            errors.append(code)

    if [f.get("shot_id") for f in frames] != [s.get("shot_id") for s in shots]:
        add(FRAME_COVERAGE_OR_ORDER)

    by_shot = {s.get("shot_id"): s for s in shots}
    for frame in frames:
        shot = by_shot.get(frame.get("shot_id"))
        ids = frame.get("asset_ids") or []
        if shot is not None and any(i not in allowed for i in ids):
            add(FRAME_ASSET_NOT_IN_SHOT)
        if len(ids) > limit:
            add(REFERENCE_LIMIT)
    return errors


def full_check(
    storyboard: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any] | None, limit: int,
    exceptions: dict[str, dict[str, Any]] | None = None, binding_on: bool = False,
) -> tuple[list[str], list[dict[str, Any]]]:
    """``(checkErrors, checkDetails)`` for 05's frames: ``check_frames``, then (R0.3) each frame's background binding.
    The binding's details are always returned (decision D8); its error codes join only with ``binding_on``."""
    from app.core import rc3_background_binding

    assets = direction_doc.get("assets") or []
    errors = check_frames(storyboard, direction_doc.get("direction") or {}, limit, assets)
    binding_errors, details = rc3_background_binding.frames_check(
        storyboard.get("frames"), direction_doc.get("direction"), script, assets, exceptions
    )
    if binding_on:
        errors = [*errors, *(e for e in binding_errors if e not in errors)]
    return errors, details


def frame_prompt(frame: dict[str, Any]) -> str:
    """The image prompt for a frame: start state, a blank line, the visual instruction (D3)."""
    return f"{frame['start_state']}\n\n{frame['visual_instruction']}"


def frame_request(
    frame: dict[str, Any],
    asset_sources: dict[str, dict[str, Any]],
    cards: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Image prompt and references for one frame (D7, R12).

    The prompt is the start state, a blank line, then the visual instruction, nothing else.
    References follow the frame's ``asset_ids`` order; an asset with no source image is
    skipped (it is listed by ``missing_for_shot``).

    #1037 D7: ``cards`` (``[{itemId, text, imageRef}]``, gate on, shot shows text) are returned as
    ``sceneTextRefs``, never inside ``references`` (frame currency compares ``references``), with
    ``sentPrompt``: the prompt plus one fixed sentence per card. ``prompt`` stays the stored text.
    A frame that would pass the image model's reference limit keeps its sheets and gets
    ``sceneTextNoRoom: True`` instead of cards. Without ``cards`` the result is unchanged.
    """
    references = []
    for asset_id in frame.get("asset_ids") or []:
        source = asset_sources.get(asset_id) or {}
        image = _text(source.get("imageRef"))
        if not image:
            continue
        reference = {
            "assetId": asset_id,
            "name": _text(source.get("name")) or asset_id,
            "role": _ROLE_BY_SHEET_TYPE.get(source.get("sheetType"), "sheet"),
            "imageRef": image,
        }
        if source.get("view"):
            # Intent rc3-one-background-for-every-zone: which view of the background was sent.
            reference["view"] = source["view"]
        references.append(reference)
    result: dict[str, Any] = {
        "prompt": f"{frame['start_state']}\n\n{frame['visual_instruction']}",
        "references": references,
    }
    if cards:
        if len(references) + len(cards) > GEMINI_IMAGE_CONSTRAINTS.max_reference_images:
            result["sceneTextRefs"] = []
            result["sceneTextNoRoom"] = True
        else:
            names = [
                rc3_scene_text.item_name(references, card["itemId"]) for card in cards
            ]
            result["sceneTextRefs"] = [
                {
                    "itemId": card["itemId"],
                    "text": card["text"],
                    "imageRef": card["imageRef"],
                    "name": rc3_scene_text.card_label(name, card["text"]),
                }
                for card, name in zip(cards, names)
            ]
            result["sceneTextNoRoom"] = False
            sentences = "\n".join(
                rc3_scene_text.frame_sentence(name, card["text"]) for card, name in zip(cards, names)
            )
            result["sentPrompt"] = f"{result['prompt']}\n\n{sentences}"
    return result


def missing_for_shot(
    shot: dict[str, Any], script: dict[str, Any], assets: list[dict[str, Any]]
) -> list[str]:
    """Entity IDs in the shot's beats with no sheet: actors, then the scene's place (D8)."""
    have = {a.get("entity_ref") for a in assets}
    beats = {b["beat_id"]: b for b in contracts.beats(script)}
    missing: list[str] = []
    for beat_id in shot.get("primary_beat_ids") or []:
        for ref in (beats.get(beat_id) or {}).get("actor_refs", []):
            if ref not in have and ref not in missing:
                missing.append(ref)
    place = next(
        (s.get("location_ref") for s in script.get("scenes", []) if s.get("scene_id") == shot.get("scene_id")),
        None,
    )
    if place and place not in have and place not in missing:
        missing.append(place)
    return missing


def shot_directions(direction: dict[str, Any]) -> dict[str, str]:
    """The ``shotDirections`` a new storyboard pins: every shot's direction text (#1027 S4)."""
    return {
        shot["shot_id"]: shot_text(direction, shot["shot_id"])
        for shot in direction.get("shots") or []
        if shot.get("shot_id")
    }


def direction_changed_shots(direction_doc: dict[str, Any], storyboard_doc: dict[str, Any]) -> list[str]:
    """Shot IDs whose direction text differs from the storyboard's pin, in shot order (#1027 S5).

    Empty for a storyboard without ``shotDirections`` (made before #1027).
    """
    pinned = storyboard_doc.get("shotDirections")
    if not isinstance(pinned, dict):
        return []
    current = shot_directions(direction_doc.get("direction") or {})
    return [sid for sid, text in current.items() if pinned.get(sid) != text]


def refresh_shot_directions(
    direction_doc: dict[str, Any], storyboard_doc: dict[str, Any], shot_ids: list[str]
) -> dict[str, str] | None:
    """The ``shotDirections`` entries an edit, reset or keep writes for ``shot_ids`` (#1027 S5).

    ``None`` for a storyboard without ``shotDirections``: it gets no pin from an edit.
    """
    if not isinstance(storyboard_doc.get("shotDirections"), dict):
        return None
    current = shot_directions(direction_doc.get("direction") or {})
    return {sid: current[sid] for sid in shot_ids if sid in current}


def storyboard_digest(storyboard: dict[str, Any], movement: dict[str, Any] | None = None) -> str:
    """``movement``: a person's edits of what happens during the shots (``rc4_frame_words.MOVEMENT``); none, as before."""
    return contracts.digest({**storyboard, "frameMovement": movement} if movement else storyboard)


# --------------------------------------------------------------------------- PD edits (#997)

FRAME_TEXT_FIELDS = ("start_state", "visual_instruction")


class Rc3StoryboardEditError(Exception):
    """A PD edit the core refuses. ``code`` is the stable machine-readable reason."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def _find_frame(storyboard: dict[str, Any], shot_id: str) -> dict[str, Any]:
    for frame in storyboard.get("frames") or []:
        if frame.get("shot_id") == shot_id:
            return frame
    raise Rc3StoryboardEditError("shot_not_found", shot_id)


def apply_frame_edit(
    storyboard: dict[str, Any], shot_id: str, fields: dict[str, Any]
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Change one frame's text on a copy of ``storyboard`` (D2).

    ``fields`` holds ``start_state`` and/or ``visual_instruction``; any other key is
    ``unknown_field``. Returns ``(new_storyboard, records)``, one record per changed field.
    Raises ``Rc3StoryboardEditError``: ``unknown_field``, ``shot_not_found``, ``empty_text``,
    ``nothing_to_change``.
    """
    unknown = sorted(set(fields) - set(FRAME_TEXT_FIELDS))
    if unknown:
        raise Rc3StoryboardEditError("unknown_field", ", ".join(unknown))

    new_storyboard = copy.deepcopy(storyboard)
    frame = _find_frame(new_storyboard, shot_id)
    records: list[dict[str, Any]] = []
    for name in FRAME_TEXT_FIELDS:
        if name not in fields:
            continue
        value = fields[name]
        if not isinstance(value, str) or not value.strip():
            raise Rc3StoryboardEditError("empty_text", name)
        if value != frame.get(name):
            records.append(
                {"kind": "edit", "shotId": shot_id, "field": name,
                 "before": frame.get(name), "after": value}
            )
            frame[name] = value
    if not records:
        raise Rc3StoryboardEditError("nothing_to_change")
    return new_storyboard, records


def _require_model(model_storyboard: dict[str, Any] | None) -> dict[str, Any]:
    if not model_storyboard:
        raise Rc3StoryboardEditError("no_model_storyboard")
    return model_storyboard


def reset_frame(
    storyboard: dict[str, Any], model_storyboard: dict[str, Any] | None, shot_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Restore one frame's text from the model copy."""
    model = _require_model(model_storyboard)
    new_storyboard = copy.deepcopy(storyboard)
    frame = _find_frame(new_storyboard, shot_id)
    original = _find_frame(model, shot_id)
    if all(frame.get(n) == original.get(n) for n in FRAME_TEXT_FIELDS):
        raise Rc3StoryboardEditError("nothing_to_change")
    for name in FRAME_TEXT_FIELDS:
        if name in original:
            frame[name] = original[name]
    return new_storyboard, [
        {"kind": "reset_shot", "shotId": shot_id, "field": None, "before": None, "after": None}
    ]


def reset_storyboard(
    storyboard: dict[str, Any], model_storyboard: dict[str, Any] | None
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Replace the whole storyboard with the model copy."""
    model = _require_model(model_storyboard)
    if storyboard == model:
        raise Rc3StoryboardEditError("nothing_to_change")
    return copy.deepcopy(model), [
        {"kind": "reset_all", "shotId": None, "field": None, "before": None, "after": None}
    ]


def keep_frame(
    storyboard_doc: dict[str, Any], direction_doc: dict[str, Any], shot_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The PD keeps one frame as it is after a direction shot edit (#1027 S5).

    The storyboard is returned unchanged (a copy) with one ``keep`` record; the caller refreshes
    ``shotDirections`` for the shot. Raises ``shot_not_found``, and ``nothing_to_change`` when the
    frame shows no note (including a storyboard made before #1027).
    """
    storyboard = copy.deepcopy(storyboard_doc.get("storyboard") or {})
    _find_frame(storyboard, shot_id)
    if shot_id not in direction_changed_shots(direction_doc, storyboard_doc):
        raise Rc3StoryboardEditError("nothing_to_change")
    return storyboard, [
        {"kind": "keep", "shotId": shot_id, "field": None, "before": None, "after": None}
    ]


# --------------------------------------------------------------------------- frame history (#1019)


class Rc3FrameRestoreError(Exception):
    """A restore the core refuses. ``code`` is the stable machine-readable reason."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


def image_prompt_snapshot(previous: dict[str, Any]) -> str | None:
    """The text the frame's current image was drawn from (S2).

    ``imagePrompt`` when set. Otherwise ``prompt`` only while the frame is ``done`` with an
    image: ``prompt`` is the text being drawn once a draw starts, so in any other status it
    does not belong to ``imageKey``. No image gives ``None``.
    """
    stored = previous.get("imagePrompt")
    if stored is not None:
        return stored
    if previous.get("imageKey") and previous.get("status") == "done":
        return previous.get("prompt")
    return None


def history_entry(previous: dict[str, Any], cast: bool = False) -> dict[str, Any]:
    """The history entry for the image currently on ``previous`` (S3).

    The draw's own evidence (the model that drew it, the full text sent, its vision checks) travels
    with it when the frame has it, so a restore never leaves another draw's evidence on the frame
    (intent rc3-qa-evidence-can-mislead). CC-8 (``cast``, rc4_cast_integrity_enabled): so do the references it was
    drawn from, its identity crops and its cast context (``CAST_EVIDENCE``).
    """
    entry = {
        "imageKey": previous.get("imageKey"),
        "imageUrl": previous.get("imageUrl"),
        "drawnAt": previous.get("drawnAt"),
        "prompt": image_prompt_snapshot(previous),
        "costUsd": previous.get("costUsd"),
    }
    for field in (*DRAW_EVIDENCE, *(CAST_EVIDENCE if cast else ())):
        if previous.get(field) is not None:
            entry[field] = previous[field]
    if previous.get(LEFT_FOR_LATER) is not None:
        entry[LEFT_FOR_LATER] = previous[LEFT_FOR_LATER]
    if previous.get(STAGING_SHOT) is not None:
        entry[STAGING_SHOT] = previous[STAGING_SHOT]
    if previous.get(APPROVED_PICTURE) is not None:
        entry[APPROVED_PICTURE] = previous[APPROVED_PICTURE]
    return entry


# Step 6 story audit (``rc4_clip_story.DRAWN_WITHOUT``): who and what a picture was asked to leave for later. It names its
# picture, so it travels with it whatever the switches.
LEFT_FOR_LATER = "notYetInPicture"
# Stage 2F (``rc4_staging_versions.STAMP``): the Staging a picture was drawn from. It names its picture too, so likewise.
STAGING_SHOT = "stagingShot"
# Stage 5 (``rc4_approved_picture``): whether a picture was drawn as approved in Step 4. It names its picture too, so likewise.
APPROVED_PICTURE = "approvedPicture"
# Fields that describe one draw of a frame, not the frame.
DRAW_EVIDENCE = ("imageModel", "sentPrompt", "visualQa", "envTrace", "runConfig")  # R0: what each draw used
# CC-8 (character consistency audit G-09; rc4_cast_integrity_enabled): the people a draw was drawn from (its references,
# its identity crops, CC-4's cast context) travel with the picture, so a restore never leaves the outgoing draw's.
# Review M-2: everything the "drawing" write sets about the people beside the references (the identity crops' flag,
# the style profile, #1027's input references) travels with them.
CAST_EVIDENCE = ("references", "identityRefs", "legacyReference", "styleProfile", "inputReferences", "castContext")
# Review H-1: the picture these fields were drawn with, written with the picture ("done") and on a restore. A draw that
# fails after its "drawing" write leaves its own references beside the older picture; the marker says they are not it.
CAST_IMAGE_KEY = "castImageKey"


def own_cast(frame: dict[str, Any] | None) -> dict[str, Any]:
    """CC-8 (review H-1): the people fields of the frame's current picture, or None each when they are not known to be
    that picture's (no marker, or the marker of another picture: a failed draw's references)."""
    frame = frame or {}
    mine = bool(frame.get("imageKey")) and frame.get(CAST_IMAGE_KEY) == frame.get("imageKey")
    return {f: (frame.get(f) if mine else None) for f in CAST_EVIDENCE}


def cast_evidence_of(frame: dict[str, Any] | None) -> dict[str, Any]:
    """CC-8: the frame's current picture and the people it was drawn from (``own_cast``), read before a new draw writes
    its own references over them (the keyframe writes ``references`` and ``identityRefs`` when it starts drawing)."""
    frame = frame or {}
    return {"imageKey": frame.get("imageKey"), **own_cast(frame)}


def with_cast_evidence(previous: dict[str, Any], earlier: dict[str, Any] | None) -> dict[str, Any]:
    """CC-8: ``previous`` (the frame as read when the new picture is written) with the people its picture was drawn
    from, as ``cast_evidence_of`` read them before the new draw began; none when that read was of another picture."""
    kept = earlier if isinstance(earlier, dict) and earlier.get("imageKey") == previous.get("imageKey") else {}
    return {**previous, **{f: kept.get(f) for f in CAST_EVIDENCE}}


def restore_frame(
    frame: dict[str, Any], image_key: str, current_prompt: str, evidence: bool = False, cast: bool = False
) -> dict[str, Any]:
    """The field set that swaps history entry ``image_key`` with the current image (S5).

    ``current_prompt`` is ``frame_prompt`` of the storyboard frame now. With ``evidence``
    (``RC3_EVIDENCE_FIXES_ENABLED``) the restored draw's own model, prompt and vision checks come
    back with it, or none, never the outgoing draw's. CC-8 (``cast``): so do its references, identity crops and cast
    context (``CAST_EVIDENCE``), or none for a draw stored before CC-8 (never the outgoing draw's). Raises
    ``Rc3FrameRestoreError``: ``entry_not_found``, ``entry_older_text`` (S4: the entry's
    ``prompt`` is missing or differs).
    """
    history = list(frame.get("history") or [])
    entry = next((e for e in history if e.get("imageKey") == image_key), None)
    if entry is None:
        raise Rc3FrameRestoreError("entry_not_found", image_key)
    if entry.get("prompt") != current_prompt:
        raise Rc3FrameRestoreError("entry_older_text", image_key)
    remaining = [e for e in history if e is not entry]
    if frame.get("imageKey"):
        # CC-8 (review H-1): the outgoing picture keeps only the people known to be its own.
        remaining.append(history_entry({**frame, **own_cast(frame)} if cast else frame, cast=cast))
    return {
        "status": "done",
        "error": None,
        "imageKey": entry["imageKey"],
        "imageUrl": entry.get("imageUrl"),
        "drawnAt": entry.get("drawnAt"),
        "costUsd": entry.get("costUsd"),
        "prompt": entry["prompt"],
        "imagePrompt": entry["prompt"],
        "history": remaining,
        **({field: entry.get(field) for field in DRAW_EVIDENCE} if evidence else {}),
        **({field: entry.get(field) for field in CAST_EVIDENCE} if cast else {}),
        **({CAST_IMAGE_KEY: entry["imageKey"]} if cast else {}),
        # #1200: the page names the model, so it is the restored picture's own whatever the switches.
        **({"imageModel": entry.get("imageModel")} if "imageModel" in entry or frame.get("imageModel") else {}),
        **({LEFT_FOR_LATER: entry.get(LEFT_FOR_LATER)} if LEFT_FOR_LATER in entry or frame.get(LEFT_FOR_LATER) else {}),
        **({STAGING_SHOT: entry.get(STAGING_SHOT)} if STAGING_SHOT in entry or frame.get(STAGING_SHOT) else {}),
        **({APPROVED_PICTURE: entry.get(APPROVED_PICTURE)} if APPROVED_PICTURE in entry or frame.get(APPROVED_PICTURE) else {}),
    }


# --- Batch 3: keyframes in order within a scene (spec S4) -----------------------------------


def scene_neighbours(direction: dict[str, Any] | None, shot_id: Any) -> tuple[str | None, str | None]:
    """``(previous, next)`` shot ids of ``shot_id`` within its scene, in direction order."""
    shots = (direction or {}).get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None:
        return None, None
    scene = shots[index].get("scene_id")
    before = shots[index - 1] if index > 0 and shots[index - 1].get("scene_id") == scene else None
    after = (
        shots[index + 1]
        if index + 1 < len(shots) and shots[index + 1].get("scene_id") == scene
        else None
    )
    return (before or {}).get("shot_id"), (after or {}).get("shot_id")


def continuing_shot(direction: dict[str, Any] | None, shot_id: Any) -> str | None:
    """Intent rc3-keyframes-drift-from-their-sheets: for the first shot of a scene, the last shot of
    the scene before it when both are set in the same place (they share a background sheet), else
    None. QA Q2's S03 goes on at Narin's door seconds after S02, yet SH010 was drawn with no shot to
    follow and redrew both characters and the room."""
    shots = (direction or {}).get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if not index:
        return None
    shot, before = shots[index], shots[index - 1]
    if before.get("scene_id") == shot.get("scene_id"):
        return None
    backgrounds = lambda s: {a for a in s.get("asset_ids") or [] if str(a).startswith("BG:")}  # noqa: E731
    return before.get("shot_id") if backgrounds(shot) & backgrounds(before) else None


# A story id in prose (C_NARIN_PRESENT, ITEM:I_NARIN_PHONE, L_NARIN_STUDIO_APARTMENT).
_STORY_ID = r"(?:CHAR:|ITEM:|BG:)?[A-Z]{1,4}_[A-Z0-9_]*[A-Z0-9]"


def strip_ids(text: str, names: dict[str, str]) -> str:
    """The storyboard text as the image model reads it (intent rc3-keyframes-drift-from-their-sheets):
    "Narin (C_NARIN_PRESENT)" becomes "Narin", "a man (C_BAEK_EUNHO_PRESENT)" becomes "a man (Baek
    Eunho)", "(C_NARIN_CHILD, partially visible)" keeps "(partially visible)", and a place or item id
    goes. Ids add nothing the references do not already name, and an id can be drawn as lettering."""

    def bracketed(match: re.Match[str]) -> str:
        ident, _, rest = match.group(1).partition(",")
        name = names.get(ident.strip().split(":", 1)[-1])
        before = text[: match.start()].rstrip()
        keep = [name] if name and not before.endswith(name) else []
        keep += [p.strip() for p in rest.split(",") if p.strip()]
        return f" ({', '.join(keep)})" if keep else ""

    out = re.sub(r"\s*\((" + _STORY_ID + r"(?:\s*,[^)]*)?)\)", bracketed, text)
    out = re.sub(r"\b" + _STORY_ID + r"\b", lambda m: names.get(m.group(0).split(":", 1)[-1], ""), out)
    return re.sub(r"[ \t]{2,}", " ", out).replace(" .", ".").replace(" ,", ",")


def scene_starts(direction: dict[str, Any] | None, shot_ids: list[str]) -> list[str]:
    """The shots of ``shot_ids`` that open a scene (no previous shot in the same scene)."""
    return [sid for sid in shot_ids if scene_neighbours(direction, sid)[0] is None]


# --------------------------------------------------------------------------- R0.3 background binding repair

USE_SCENE_BACKGROUND, MARK_NO_BACKGROUND = "use_scene_background", "mark_no_background"
BINDING_REASON_MIN = 10


def apply_binding_action(
    storyboard: dict[str, Any], direction_doc: dict[str, Any], script: dict[str, Any] | None, shot_id: str,
    action: str, exceptions: dict[str, dict[str, Any]] | None, reason: str | None, by: dict[str, Any], at: str,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """R0.3 (owner decisions D3, D4): ``(new storyboard, new exceptions, edit records)`` for one frame.

    ``use_scene_background``: the frame's backgrounds become its scene's own (refused when the scene's place has no
    background sheet); any "no background" mark of the shot is cleared. ``mark_no_background``: the shot has no
    background on purpose; every background is dropped from the frame and the mark records the reason (at least
    ``BINDING_REASON_MIN`` characters), who and when. Nothing else of the frame changes."""
    from app.core import rc3_background_binding as bb

    frame = _find_frame(storyboard, shot_id)
    assets = direction_doc.get("assets") or []
    ids = set(bb.backgrounds_by_place(assets).values())
    shot = next((s for s in (direction_doc.get("direction") or {}).get("shots") or [] if s.get("shot_id") == shot_id),
                None)
    if shot is None:
        raise Rc3StoryboardEditError("shot_not_found", f"Shot {shot_id} is not in the direction")
    _place, expected = bb.expected_background(shot, script, assets)
    out_exceptions = dict(exceptions or {})
    before = list(frame.get("asset_ids") or [])
    if action == USE_SCENE_BACKGROUND:
        if not expected:
            raise Rc3StoryboardEditError("no_scene_background", "The scene's place has no background sheet")
        after = bb.use_scene_background(frame, expected, ids)["asset_ids"]
        out_exceptions.pop(shot_id, None)
    elif action == MARK_NO_BACKGROUND:
        if not reason or len(reason.strip()) < BINDING_REASON_MIN:
            raise Rc3StoryboardEditError("reason_required", "Say why this shot has no background")
        after = [a for a in before if a not in ids]
        out_exceptions[shot_id] = {"kind": "no_background", "reason": reason.strip(), "by": by, "at": at}
    else:
        raise Rc3StoryboardEditError("unknown_action", action)
    if after == before and out_exceptions == (exceptions or {}):
        raise Rc3StoryboardEditError("nothing_to_change")
    new_storyboard = copy.deepcopy(storyboard)
    for f in new_storyboard.get("frames") or []:
        if f.get("shot_id") == shot_id:
            f["asset_ids"] = after
    records = [{"kind": "binding", "shotId": shot_id, "field": "asset_ids", "action": action,
                "before": before, "after": after}]
    return new_storyboard, out_exceptions, records
