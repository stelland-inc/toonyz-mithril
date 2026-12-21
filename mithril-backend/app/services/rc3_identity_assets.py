"""Identity crops and identity references (audit P1.3, RC-03).

One structured vision call per character sheet image, booked on the credits ledger like every RC3
call. Code cuts the boxes onto grey and uploads the crops, and the result is cached in
``projects/{p}/rc3IdentityCrops`` by the image it was cut from. A failed call gives no crops, and the
frame sends the sheet as before, marked ``legacyReference``.
"""

from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

from app.core import rc3_identity as identity
from app.core import rc3_visual_qa, rc4_record_names
from app.core import rc4_picture_pins as pins_core
from app.core.rc3_direction import CHARACTER_PREFIX

logger = logging.getLogger(__name__)

CROP_ATTEMPTS = 2


def ledger_job(job_id: str, user_id: str, project_id: str, kind: str = "rc3_identity_crop") -> Any:
    """What ``book_rc3_cost`` needs when a PD action, not a worker job, pays for the call. ``kind`` is the
    ledger's job type (#1057 stage 7 follow-up: place reads were booked as identity crops)."""
    return SimpleNamespace(id=job_id, user_id=user_id, project_id=project_id, type=SimpleNamespace(value=kind),
                           has_document=False)


async def crop_reply(job: Any, s3_prefix: str, name: str, file_name: str, image: bytes, api_key: str,
                     stage: str = "rc3_identity_crop") -> dict[str, Any] | None:
    """The identity crop call on one picture (the boxes of ``name``'s face, body and torso), or None when every attempt
    failed. Booked on the ledger through ``job`` and recorded under ``s3_prefix``/``file_name``. Shared by the sheet crops
    (``crops_for``) and CC-10's drift metric, which asks the same prompt about a drawn keyframe (``stage`` names it)."""
    from app.config import get_settings
    from app.core.model_routing import route_for_call
    from app.prompts.rc3_identity_crop import ACTIVE_RC3_IDENTITY_CROP_PROMPT
    from app.providers.llm import get_llm_provider
    from app.workers.handlers.rc3_calls import CallRecorder, call_stage

    settings = get_settings()
    # 12-17: task visual_qa_character (Terra on OpenAI; today's rc3_visual_qa_model on Gemini).
    route = route_for_call("visual_qa_character", "gemini", settings.rc3_visual_qa_model)

    async def keep(_: dict[str, Any]) -> None:
        return None

    recorder = CallRecorder(s3_prefix, keep, job=job)
    # Sandbox QA 2026-11-15: one of five replies had a malformed box and the retry was clean, so a
    # failed reply is asked once more (each call is a cheap Flash call, booked).
    for attempt in range(1, CROP_ATTEMPTS + 1):
        try:
            return await call_stage(
                recorder,
                provider=get_llm_provider(route.provider),
                provider_id=route.provider,
                model=route.model,
                task=route.task,
                api_key=api_key,
                template=ACTIVE_RC3_IDENTITY_CROP_PROMPT,
                stage=stage,
                schema_name="identity_crop",
                file_name=file_name,
                payload={"name": name},
                schema=identity.reply_schema(),
                validator=identity.reply_errors,
                media=[(image, rc3_visual_qa.image_mime(image))],
            )
        except Exception as exc:
            logger.warning(f"[RC3-IDENTITY] crop call {attempt} for {name} failed: {exc}")
    return None


async def crops_for(
    runs: Any, job: Any, project_id: str, name: str, image_ref: str, image: bytes | None = None,
    *, cut_now: bool = True, force: bool = False, cut_id: str | None = None,
) -> dict[str, Any] | None:
    """The crops of one sheet image: cached, or cut now (one paid call) when ``cut_now``, or None.

    CC-2 (``cut_id``, rc4_approved_crops_enabled; the caller passes ``image``, the pinned bytes, and ``force``): the
    crops go to new files under ``cut_id``, so a later cut never overwrites crops the owner approved, and the document
    records the SHA-256 of the sheet bytes they were cut from (``sheetSha256``)."""
    from app.config import get_settings
    from app.prompts.rc3_identity_crop import ACTIVE_RC3_IDENTITY_CROP_PROMPT
    from app.services.s3 import download_image, upload_image

    key = identity.crop_key(image_ref)
    if not force:
        try:
            cached = await runs.get_identity_crop(project_id, key)
        except Exception:
            logger.warning(f"[RC3-IDENTITY] could not read the crop cache of {project_id}", exc_info=True)
            cached = None
        if cached or not cut_now:
            return cached
    settings = get_settings()
    api_key = settings.gemini_api_key or ""
    if not api_key:
        return None
    try:
        if image is None:
            image = await download_image(image_ref)
        width, height = identity.image_size(image)
    except Exception as exc:
        logger.warning(f"[RC3-IDENTITY] could not read the sheet of {name}: {exc}")
        return None

    reply = await crop_reply(job, f"rc3/{project_id}/identity-crops", name, f"{key}.json", image, api_key)
    if reply is None:
        return None
    record = identity.checked(reply, width, height)
    crops: dict[str, str] = {}
    cut_shas: dict[str, str] = {}
    try:
        for kind, box in record["boxes"].items():
            piece = identity.cut(image, box)
            if cut_id:
                import hashlib

                cut_shas[kind] = hashlib.sha256(piece).hexdigest()  # CC-2 review L-2: the bytes the owner will see
            crops[kind] = await upload_image(
                piece,
                (f"mithril/rc3/{project_id}/identity/{key}/{cut_id}/{kind}.png" if cut_id
                 else f"mithril/rc3/{project_id}/identity/{key}/{kind}.png"),
                "image/png",
            )
    except Exception as exc:
        logger.warning(f"[RC3-IDENTITY] could not store the crops of {name}: {exc}")
        return None
    doc = {
        "key": key,
        "imageRef": image_ref,
        "name": name,
        "status": identity.AUTO,
        "crops": crops,
        **record,
        "promptVersion": ACTIVE_RC3_IDENTITY_CROP_PROMPT.version,
        "model": settings.rc3_visual_qa_model,
    }
    if cut_id:
        import hashlib

        doc.update(cutId=cut_id, sheetSha256=hashlib.sha256(image).hexdigest(), cropSha256=cut_shas)
        # The cut is kept in the pin (``rc4_picture_pins.cut_of``); the shared cache, and any approval on it, is left as
        # it was: an approved document is never overwritten.
        return doc
    try:
        await runs.set_identity_crop(project_id, key, doc)
    except Exception:
        logger.warning(f"[RC3-IDENTITY] could not cache the crops of {name}", exc_info=True)
    return doc


# CD-109: a face-hidden character with no usable crops, left out of the references (``hidden_needs_crops``).
HIDDEN_NO_CROPS = "face_hidden_no_crops"
# CC-2: an approved state sheet (the fact gate checked it was drawn from the pinned picture) is sent whole, never cut.
STATE_SHEET_WHOLE = "approved_state_sheet"
# CC-2 phase review M-2: the owner chose to send the pinned picture whole for this look (no crops).
OWNER_WHOLE = "owner_chose_whole_picture"


async def identity_references(
    runs: Any,
    job: Any,
    project_id: str,
    references: list[dict[str, Any]],
    *,
    names: dict[str, str],
    face_hidden: set[str],
    outfit_changed: set[str],
    clip: bool = False,
    cut_now: bool = True,
    limit: int | None = None,
    hidden_needs_crops: bool = False,
    pins: dict[str, Any] | None = None,
    state_sheets: set[str] | frozenset[str] = frozenset(),
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """The references with each character sheet replaced by its crops, and what was chosen per entity.

    ``names``: entity id → the name the text uses. ``outfit_changed``: characters whose outfit a source
    changed; a sheet a W4 state sheet replaced (``stateKey`` on the reference) already shows it.
    Items, backgrounds and anything that is not a character sheet pass through unchanged.
    ``limit`` (clips): the most references the provider takes; face crops are dropped to fit it.
    ``hidden_needs_crops`` (CD-109, ``rc3_step45_consistency_enabled``; spot-check note 1): a face-hidden character with
    no usable crops is sent no image instead of its whole sheet (the sheet shows the face); its hair and outfit reach the
    prompt as text. Off: the whole sheet, as before.
    ``pins`` (CC-2, rc4_approved_crops_enabled: CC-1's ``{asset ID: pin}``): a person's pinned picture is replaced by
    the crops the owner approved for it and nothing else; no crop is cut here. A pinned picture with no approved crops,
    or a sheet that is neither the pinned picture nor an approved state sheet, is sent no image and marked ``held`` (the
    caller holds the shot). An approved state sheet (``state_sheets``: the pictures the fact gate approved as owner-approved
    state sheets, review H-1/M-1: never a field on the reference) is sent whole, never cut, and a hidden face with no
    approved crops is sent no image.
    """
    entries: list[tuple[dict[str, Any], str | None, str, dict[str, Any] | None, dict[str, Any] | None]] = []
    for reference in references:
        asset_id = str(reference.get("assetId") or "")
        entity = asset_id.removeprefix(CHARACTER_PREFIX) if asset_id.startswith(CHARACTER_PREFIX) else None
        if reference.get("role", "sheet") != "sheet" or not entity or not reference.get("imageRef"):
            entries.append((reference, None, "", None, None))
            continue
        name = names.get(entity) or reference.get("name") or entity
        if pins is not None:
            pin = pins.get(asset_id)
            pinned = isinstance(pin, dict) and pin.get("imageRef") == reference["imageRef"]
            if not pinned and reference["imageRef"] in state_sheets:
                entries.append((reference, entity, name, None, {"use": None, "reason": STATE_SHEET_WHOLE}))
                continue
            doc = pins_core.approved_crops(pin) if pinned else None
            if doc is None and pinned and pins_core.whole_approved(pin):
                entries.append((reference, entity, name, None,
                                {"use": None, "reason": OWNER_WHOLE, "drawnAs": pins_core.WHOLE}))
                continue
            if doc is None:
                entries.append((reference, entity, name, None,
                                {"use": None, "reason": pins_core.crops_refusal(pin, reference["imageRef"]),
                                 "held": True}))
                continue
        else:
            doc = await crops_for(runs, job, project_id, name, reference["imageRef"], cut_now=cut_now)
        pick = identity.choose(
            doc,
            face_hidden=entity in face_hidden,
            outfit_without_image=entity in outfit_changed and not reference.get("stateKey"),
            clip=clip,
        )
        entries.append((reference, entity, name, doc, pick))
    if limit is not None:
        characters = [e for e in entries if e[1]]

        def counted(entry: tuple) -> list[str] | None:
            # CC-2 review L-4: a held person, or a hidden face sent no image, takes no place in the limit.
            pick = entry[4]
            if pins is not None and (pick.get("held") or (pick["use"] is None and entry[1] in face_hidden)):
                return []
            return pick["use"]

        counts = [counted(e) for e in characters]
        fitted = identity.fit_limit(counts, len(entries) - len(characters), limit)
        for entry, count, use in zip(characters, counts, fitted, strict=True):
            if count is entry[4]["use"] and use is not None and use != entry[4]["use"]:
                entry[4].update(use=use, reason="clip_limit")
    out: list[dict[str, Any]] = []
    chosen: dict[str, dict[str, Any]] = {}
    for reference, entity, name, doc, pick in entries:
        if not entity or pick is None:
            out.append(reference)
            continue
        if pick.get("held"):
            chosen[entity] = {"crops": None, "reason": pick["reason"], "held": True}
            continue
        if (chosen.get(entity) or {}).get("held"):
            continue  # CC-2: a person held once stays held, whatever its other pictures
        if pick["use"] is None and (hidden_needs_crops or pins is not None) and entity in face_hidden:
            chosen[entity] = {"crops": [], "reason": HIDDEN_NO_CROPS}
            continue
        if pick["use"] is None:
            out.append(reference)
            chosen[entity] = {"crops": None, "reason": pick["reason"], "legacyReference": True,
                              **({"drawnAs": pick["drawnAs"]} if pick.get("drawnAs") else {})}
            continue
        # CC-11 (rc4_record_names_enabled): the crops' labels say the age of one person seen at two ages; the crop call
        # itself is given the name as before (review L-3).
        out.extend(identity.replace(reference, doc or {}, pick["use"], rc4_record_names.aged(entity, name) or name))
        chosen[entity] = {"crops": pick["use"], "reason": pick["reason"], "cropKey": (doc or {}).get("key")}
    return out, chosen


def pinned_drawn(chosen: dict[str, dict[str, Any]] | None) -> dict[str, str]:
    """CC-2 phase review M-1: what each person's pinned picture was sent as (``CHAR:<id>`` -> the approved cut's ID, or
    ``WHOLE`` when the owner chose the whole picture), from ``identity_references(pins=...)``'s choices, for the
    keyframe's record (``rc4_fact_gate.with_crops``)."""
    out: dict[str, str] = {}
    for entity, c in sorted((chosen or {}).items()):
        if not isinstance(c, dict):
            continue
        drawn = c.get("drawnAs") or c.get("cropKey")  # a held person has neither
        if isinstance(drawn, str) and drawn:
            out[f"{CHARACTER_PREFIX}{entity}"] = drawn
    return out


async def style_anchor(runs: Any, project_id: str) -> tuple[bytes | None, dict[str, Any] | None]:
    """VIS-06: the project's first style anchor image and the profile text, or (None, None). Fail-open."""
    from app.services.s3 import download_image

    try:
        profile = await runs.get_style_profile(project_id)
    except Exception:
        logger.warning(f"[RC3-IDENTITY] could not read the style profile of {project_id}", exc_info=True)
        return None, None
    if not profile:
        return None, None
    record = {
        "version": profile.get("version"),
        "styleKeyword": str(profile.get("styleKeyword") or "").strip(),
        "styleRules": str(profile.get("styleRules") or "").strip(),
    }
    anchors = [a for a in profile.get("anchors") or [] if isinstance(a, str) and a]
    if not anchors:
        return None, record
    try:
        return await download_image(anchors[0]), {**record, "anchor": anchors[0]}
    except Exception:
        logger.warning(f"[RC3-IDENTITY] could not fetch the style anchor of {project_id}", exc_info=True)
        return None, record
