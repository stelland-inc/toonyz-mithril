"""RC3 storyboard (05): pure logic (#982).

No provider, Firestore, S3 or credit calls. Builds prompt 05's payload, checks its frames
against the approved direction (the package has no storyboard check), and turns a frame into
an image request. The package under ``app/prompts/rc3`` is used as delivered.
"""

from __future__ import annotations

import copy
from typing import Any

from app.core import rc3_scene_text
from app.core.rc3_direction import _text, shot_text
from app.prompts.rc3 import contracts
from app.providers.image.gemini import GEMINI_IMAGE_CONSTRAINTS

IMAGE_MODEL_ID = "gemini-3-pro-image-preview"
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
    run: dict[str, Any], direction_doc: dict[str, Any], profile: dict[str, Any]
) -> dict[str, Any]:
    """Prompt 05 user payload: exactly the five inputs (R4)."""
    return {
        "script": run["script"],
        "direction": direction_doc["direction"],
        "assets": direction_doc["assets"],
        "brief": run.get("brief") or {},
        "provider_profile": profile,
    }


def resolve_image_settings(
    image_gen: dict[str, Any] | None, project: dict[str, Any] | None, brief: dict[str, Any] | None
) -> dict[str, str]:
    """Style and aspect as A's image stage has them, each with where it came from (D7)."""
    image_gen = image_gen or {}
    project = project or {}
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
        references.append(
            {
                "assetId": asset_id,
                "name": _text(source.get("name")) or asset_id,
                "role": _ROLE_BY_SHEET_TYPE.get(source.get("sheetType"), "sheet"),
                "imageRef": image,
            }
        )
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


def storyboard_digest(storyboard: dict[str, Any]) -> str:
    return contracts.digest(storyboard)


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


def history_entry(previous: dict[str, Any]) -> dict[str, Any]:
    """The history entry for the image currently on ``previous`` (S3)."""
    return {
        "imageKey": previous.get("imageKey"),
        "imageUrl": previous.get("imageUrl"),
        "drawnAt": previous.get("drawnAt"),
        "prompt": image_prompt_snapshot(previous),
        "costUsd": previous.get("costUsd"),
    }


def restore_frame(frame: dict[str, Any], image_key: str, current_prompt: str) -> dict[str, Any]:
    """The field set that swaps history entry ``image_key`` with the current image (S5).

    ``current_prompt`` is ``frame_prompt`` of the storyboard frame now. Raises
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
        remaining.append(history_entry(frame))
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
    }
