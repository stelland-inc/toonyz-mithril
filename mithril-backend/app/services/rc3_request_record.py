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

import logging
from typing import Any

from app.core import rc3_request_record as core

logger = logging.getLogger(__name__)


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
        await _collection(db, record["projectId"]).document(record_id).create({**record, "createdAt": SERVER_TIMESTAMP})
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
    """The reference entries of one Seedance submit, in the order sent: the start image, then each reference URL with
    the role and asset of the clip reference (or text card) it came from."""
    by_url: dict[str, dict[str, Any]] = {}
    for r in references or []:
        if isinstance(r, dict) and r.get("imageRef"):
            by_url.setdefault(r["imageRef"], {"role": clip_role(r), "asset_id": r.get("assetId"),
                                              "crop": r.get("crop")})
    for c in card_refs or []:
        if isinstance(c, dict) and c.get("imageRef"):
            by_url.setdefault(c["imageRef"], {"role": "text_card", "asset_id": None, "crop": None})
    out = []
    if getattr(submit, "image_url", None):
        out.append(core.reference(submit.image_url, role="start"))
    for url in getattr(submit, "reference_image_urls", None) or []:
        known = by_url.get(url) or {"role": "unknown", "asset_id": None, "crop": None}
        out.append(core.reference(url, role=known["role"], asset_id=known["asset_id"], crop=known["crop"]))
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
        return await self._inner.submit_job(request, api_key)
