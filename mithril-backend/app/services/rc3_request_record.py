"""The request-record store (Stream C, C-04; ``app/core/rc3_request_record.py`` builds the records).

``projects/{projectId}/rc3RequestRecords/{recordId}``: a new collection, written only by the worker through the Admin
SDK, created once and never updated (an existing ID is the same request, so it is left as it is). Writing is
fail-open: a record that cannot be built or stored is logged and reported to the caller, and the model request goes on
exactly as without the switch. The collection's Firestore rules (deny every client SDK read and write) belong to the
rules owner (master plan §3: Stream A, then F2); until they are written no route reads it.

Also here: ``RecordingVideoProvider``, which records every Seedance submit a clip job makes (the first render, a
re-render without audio, the native render without voice references) just before it is sent.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from app.core import rc3_request_record as core
from app.core.reference_binding import ordered_references

logger = logging.getLogger(__name__)

# Review L-2: the record is written before the paid call, so a stalled Firestore write must not hold the request (or,
# for a clip, its Seedance slot) for long. Past this, the record is reported as not written and the request goes on.
STORE_TIMEOUT_S = 5.0


def _collection(db: Any, project_id: str) -> Any:
    return db.collection("projects").document(project_id).collection(core.COLLECTION)


async def store(record: dict[str, Any], db: Any | None = None) -> dict[str, Any]:
    """Create the record; ``{"id", "written": True}``, ``{"id", "written": False, "existing": True}`` when the same
    request was already recorded, or ``{"id", "written": False, "error"}`` (fail-open, logged)."""
    from google.api_core import exceptions as gexc
    from google.cloud.firestore_v1 import SERVER_TIMESTAMP

    record_id = record.get("id")
    try:
        if db is None:
            from app.services.firestore import get_db

            db = get_db()
        await asyncio.wait_for(
            _collection(db, record["projectId"]).document(record_id).create({**record, "createdAt": SERVER_TIMESTAMP}),
            timeout=STORE_TIMEOUT_S,
        )
        return {"id": record_id, "written": True}
    except gexc.AlreadyExists:
        return {"id": record_id, "written": False, "existing": True}
    except Exception as exc:
        logger.warning(f"[RC3-REQUEST-RECORD] could not store {record_id}", exc_info=True)
        return {"id": record_id, "written": False, "error": type(exc).__name__}


async def record(db: Any | None = None, **fields: Any) -> dict[str, Any]:
    """Build (``core.build``) and store one record; fail-open: a record that cannot be built is reported, not raised."""
    try:
        built = core.build(**fields)
    except core.RequestRecordError as exc:
        logger.warning(f"[RC3-REQUEST-RECORD] not recorded: {exc}")
        return {"id": None, "written": False, "error": "invalid"}
    return await store(built, db)


def clip_role(reference: dict[str, Any]) -> str:
    """A clip reference's role: its own, else by its asset (clip references carry no role of their own)."""
    if reference.get("role"):
        return str(reference["role"])
    asset_id = str(reference.get("assetId") or "")
    if asset_id.startswith("BG:"):
        return "background"
    if asset_id.startswith("FX:"):
        return "effect"
    return "sheet"


def clip_references(submit: Any, references: list[dict[str, Any]],
                    card_refs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The image and audio entries of one Seedance submit, exactly as ``SeedanceProvider.submit_job`` puts them in the
    payload (review L-3): in first-frame mode the first and last frame only; otherwise ``ordered_references`` (start,
    end, then each reference URL once, at most 9), each URL with the role and asset of the clip reference (or text card)
    it came from; then the reference audio when ``send_reference_audio`` is set."""
    by_url: dict[str, dict[str, Any]] = {}
    for r in references or []:
        if isinstance(r, dict) and r.get("imageRef"):
            by_url.setdefault(r["imageRef"], {"role": clip_role(r), "asset_id": r.get("assetId"),
                                              "crop": r.get("crop"), "sheet": r.get("sheetImageRef")})
    for c in card_refs or []:
        if isinstance(c, dict) and c.get("imageRef"):
            by_url.setdefault(c["imageRef"], {"role": "text_card", "asset_id": None, "crop": None, "sheet": None})
    start, end = getattr(submit, "image_url", None), getattr(submit, "image_end_url", None)
    if getattr(submit, "bind_frames", False):
        ordered = [(u, r) for u, r in ((start, "start"), (end, "end")) if u]
    else:
        ordered = [(o.url, o.role) for o in ordered_references(start, end, getattr(submit, "reference_image_urls", None))]
    out = []
    for url, kind in ordered:
        if kind in ("start", "end"):
            out.append(core.reference(url, role=kind))
            continue
        known = by_url.get(url) or {"role": "unknown", "asset_id": None, "crop": None, "sheet": None}
        out.append(core.reference(url, role=known["role"], asset_id=known["asset_id"], crop=known["crop"],
                                  sheet=known["sheet"]))
    if getattr(submit, "send_reference_audio", False):
        audio = getattr(submit, "reference_audio_urls", None) or (
            [submit.reference_audio_url] if getattr(submit, "reference_audio_url", None) else [])
        out.extend(core.reference(u, role="audio") for u in audio)
    return out


def keyframe_references(image_request: Any, references: list[dict[str, Any]],
                        asset_ids: list[Any]) -> list[dict[str, Any]]:
    """The reference entries of one keyframe request, in the order Gemini receives them (review M-6: the call-site
    mapping lives here, in the critical module): the style anchors, then each reference image with its role, asset,
    crop and label, versioned by the bytes sent, with ``pictureKey`` from the reference's address (or the sheet a crop
    was cut from). ``references`` and ``asset_ids`` run parallel to the first images; later images (text cards,
    neighbours, the previous shot) have a role and label but no asset."""
    out = [core.reference(img, role="style_anchor") for img in image_request.anchor_images or []]
    roles, labels = list(image_request.reference_roles or []), list(image_request.reference_labels or [])
    for i, img in enumerate(image_request.reference_images or []):
        ref = references[i] if i < len(references) and isinstance(references[i], dict) else {}
        out.append(core.reference(
            img, role=roles[i] if i < len(roles) and roles[i] else "unknown",
            asset_id=asset_ids[i] if i < len(asset_ids) else None,
            crop=ref.get("crop"), label=labels[i] if i < len(labels) else None,
            address=ref.get("imageRef"), sheet=ref.get("sheetImageRef")))
    return out


class RecordingVideoProvider:
    """Wraps the clip's Seedance provider: every ``submit_job`` is recorded just before it is sent. Everything else is
    the wrapped provider's own. ``context()`` returns the current references and text cards and the record fields."""

    def __init__(self, inner: Any, context: Any, *, model: str, db: Any | None = None) -> None:
        self._inner = inner
        self._context = context
        self._model = model
        self._db = db
        self.records: list[dict[str, Any]] = []

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    async def submit_job(self, request: Any, api_key: str) -> Any:
        try:
            ctx = self._context()
            try:
                refs = clip_references(request, ctx["references"], ctx["card_refs"])
            except core.RequestRecordError:
                refs = None
            if refs is None:
                # A reference the record cannot version (an empty address): reported apart from an invalid record.
                self.records.append({"id": None, "written": False, "error": "invalid_reference"})
            else:
                self.records.append(await record(
                    self._db, kind=core.CLIP, job_id=ctx["job_id"],
                    model=getattr(request, "model_override", None) or self._model, instruction=request.prompt,
                    references=refs, ids=ctx["ids"], switch_state=ctx["switches"]))
        except Exception as exc:
            # Review L-2: recording never stops the submit, whatever fails.
            logger.warning("[RC3-REQUEST-RECORD] clip submit not recorded", exc_info=True)
            self.records.append({"id": None, "written": False, "error": type(exc).__name__})
        return await self._inner.submit_job(request, api_key)
