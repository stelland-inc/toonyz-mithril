"""CC-10 (G-20): the shadow identity drift metric's calls. ``score_frame`` never raises.

For each person ``rc4_identity_drift.people`` picks: one identity crop call on the drawn keyframe
(``rc3_identity_assets.crop_reply``, the sheet crops' prompt; booked on the credits ledger under the keyframe job, and
recorded with the stage name ``rc4_identity_drift_crop``), the
face box cut in memory (``rc3_identity.cut``, never uploaded), one embedding of that face and the embedding of the face
crop the person was sent, cached once per crop picture (``projects/{p}/rc4IdentityEmbeddings``). Every failure is a
person ``unscored`` with its reason; nothing here can fail, hold or redraw the keyframe. Only called with
``rc4_identity_drift.enabled``; off, the frame handler imports nothing from here.

The embedding calls are not booked on the credits ledger: ``credits.py`` has no price for gemini-embedding-2 (the audit's
Area 6). Each record counts them (``embedCalls``) so the run card can measure the price before anything is turned on.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime
from typing import Any

from app.core import rc3_identity as identity
from app.core import rc4_identity_drift as drift
from app.services import rc3_identity_assets
from app.services.character_embeddings import EMBEDDING_MODEL, embed_character_image

logger = logging.getLogger(__name__)

CROP_STAGE = "rc4_identity_drift_crop"


async def _download(url: str) -> bytes:
    from app.services.s3 import download_image

    return await download_image(url)


# The seams the tests replace (no real crop, embedding or download call is made in any test).
crop_reply = rc3_identity_assets.crop_reply
embed = embed_character_image
download = _download


async def _reference_vector(runs: Any, project_id: str, face_ref: str, api_key: str,
                            counts: dict[str, int]) -> tuple[list[float] | None, str | None]:
    """The embedding of the face crop ``face_ref``: from the cache, or embedded now and cached. ``(vector, None)`` or
    ``(None, reason)``."""
    key = drift.embedding_key(face_ref, EMBEDDING_MODEL)
    try:
        cached = await runs.get_identity_embedding(project_id, key)
    except Exception:  # noqa: BLE001 - a cache that cannot be read is a miss
        logger.warning(f"[RC4-DRIFT] could not read the embedding cache of {project_id}", exc_info=True)
        cached = None
    vector = (cached or {}).get("vector")
    if isinstance(vector, list) and vector and (cached or {}).get("faceRef") == face_ref:
        counts["cacheHits"] += 1
        return [float(v) for v in vector], None
    try:
        image = await download(face_ref)
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-DRIFT] could not read the face crop {face_ref[:80]}", exc_info=True)
        return None, drift.REFERENCE_UNREADABLE
    counts["embedCalls"] += 1
    vector = await embed(image, api_key)
    if not vector:
        return None, drift.REFERENCE_EMBED_FAILED
    try:
        await runs.set_identity_embedding(project_id, key, {
            "faceRef": face_ref, "model": EMBEDDING_MODEL, "vector": list(vector), "dims": len(vector),
            "sha256": hashlib.sha256(image).hexdigest()})
    except Exception:  # noqa: BLE001 - not cached: the next frame embeds it again
        logger.warning(f"[RC4-DRIFT] could not cache the embedding of {face_ref[:80]}", exc_info=True)
    return list(vector), None


async def _score_person(runs: Any, job: Any, project_id: str, person: dict[str, Any], *, image_key: str,
                        image: bytes, width: int, height: int, api_key: str,
                        counts: dict[str, int]) -> dict[str, Any]:
    if person.get("reason"):
        return drift.unscored(person, person["reason"])
    counts["cropCalls"] += 1
    reply = await crop_reply(
        job, f"rc3/{project_id}/identity-drift/{hashlib.sha1(image_key.encode()).hexdigest()[:16]}",
        person["name"], f"{person['entityId']}.json", image, api_key, stage=CROP_STAGE)
    if not isinstance(reply, dict):
        return drift.unscored(person, drift.CROP_FAILED)
    box = reply.get(identity.FACE)
    if identity.box_errors(identity.FACE, box, width, height):
        return drift.unscored(person, drift.NO_FACE_FOUND)
    face = identity.cut(image, box)
    counts["embedCalls"] += 1
    drawn = await embed(face, api_key)
    if not drawn:
        return drift.unscored(person, drift.EMBED_FAILED)
    reference, why = await _reference_vector(runs, project_id, person["faceRef"], api_key, counts)
    if reference is None:
        return drift.unscored(person, why or drift.ERROR)
    return drift.scored(person, drift.score(drawn, reference), box)


async def score_frame(runs: Any, job: Any, project_id: str, *, image_key: str, image_bytes: bytes,
                      references: list[dict[str, Any]], chosen: dict[str, dict[str, Any]] | None,
                      face_hidden: set[str] | frozenset[str], names: dict[str, str] | None) -> dict[str, Any]:
    """The ``identityScore`` record of one drawn keyframe. Never raises."""
    from app.config import get_settings
    from app.prompts.rc3_identity_crop import ACTIVE_RC3_IDENTITY_CROP_PROMPT

    settings = get_settings()
    counts = {"cropCalls": 0, "embedCalls": 0, "cacheHits": 0}
    rows: list[dict[str, Any]] = []
    try:
        candidates = drift.people(references, chosen, face_hidden, names)
        api_key = settings.gemini_api_key or ""
        width, height = identity.image_size(image_bytes) if any(not p.get("reason") for p in candidates) else (0, 0)
        for person in candidates:
            if not person.get("reason") and not api_key:
                rows.append(drift.unscored(person, drift.NO_API_KEY))
                continue
            try:
                rows.append(await _score_person(runs, job, project_id, person, image_key=image_key, image=image_bytes,
                                                width=width, height=height, api_key=api_key, counts=counts))
            except Exception:  # noqa: BLE001 - one person's fault is that person's record
                logger.warning(f"[RC4-DRIFT] could not score {person.get('entityId')} on {image_key}", exc_info=True)
                rows.append(drift.unscored(person, drift.ERROR))
    except Exception:  # noqa: BLE001 - the record says so; the keyframe is untouched
        logger.warning(f"[RC4-DRIFT] could not score {image_key}", exc_info=True)
        done = {r["entityId"] for r in rows}
        rows.extend(drift.unscored({"entityId": e, "assetId": f"CHAR:{e}", "name": (names or {}).get(e) or e},
                                   drift.ERROR) for e in sorted((chosen or {}).keys()) if e not in done)
    return drift.record(
        image_key, rows, model=EMBEDDING_MODEL, crop_model=settings.rc3_visual_qa_model,
        crop_prompt=ACTIVE_RC3_IDENTITY_CROP_PROMPT.version, crop_calls=counts["cropCalls"],
        embed_calls=counts["embedCalls"], cache_hits=counts["cacheHits"],
        scored_at=datetime.now(UTC).isoformat())
