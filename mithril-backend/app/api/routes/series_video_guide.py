"""Series Video Guide regeneration endpoint (#702, spec Part A.5/A.6).

A small synchronous route, in the style of the existing sync generation
routes (`id-converter/analyze-glossary`, `generate_prop_sheet/detect`) — one
call, returns the new guide, bumps `version`. Not a job type: no Firestore
progress subscription is needed for a single Gemini call.

Regeneration never silently overwrites (A.5): it is only ever triggered by an
explicit call to this route. Staleness propagation to previously-generated
episodes on regeneration is #566 (artifact provenance/staleness) territory —
not built here; this route only bumps `version` and returns the new guide.

Spend gate A4 (P4g-O-2): the paid regeneration checks the account's balance (``enforce_spend``, the #1053 spend check;
nothing while ``credit_limit_enabled`` is off, admins always pass) right after the project and series checks, before
anything is read, the provider called or the spend booked.
"""

import logging

from fastapi import APIRouter, HTTPException

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access, require_series_access
from app.api.rc3_spend import enforce_spend
from app.models.job import (
    SeriesVideoGuide,
    SeriesVideoGuideRegenerateRequest,
    SeriesVideoGuideRegenerateResponse,
    SeriesVideoGuideResponse,
    SeriesVideoGuideUpdateRequest,
)
from app.services.firestore import get_id_converter_service, get_series_video_guide_service
from app.services.s3 import download_json_object

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/series-video-guide", tags=["series-video-guide"])

# The regeneration's ledger label (the handler books its call under it) and its spend-check estimate (A4).
GUIDE_JOB_TYPE = "series_video_guide"


async def _load_glossary(project_id: str) -> list[dict]:
    id_converter_data = await get_id_converter_service().get_data(project_id)
    return (id_converter_data or {}).get("glossary", [])


async def _load_parts(project_id: str) -> list:
    """Best-effort load of the project's latest StorySplitter output, for
    resampling episode slices on regeneration. Empty list (not an error) if
    no split has run yet — the guide is still generatable from the glossary
    alone, just with weaker register/rhythm signal (A.2)."""
    from app.services.firestore import get_story_splits_service

    story_splits = await get_story_splits_service().get_story_splits(project_id)
    if not story_splits:
        return []
    if story_splits.get("parts"):
        return story_splits["parts"]
    result_key = story_splits.get("resultKey")
    if not result_key:
        return []
    try:
        raw_parts = await download_json_object(result_key)
    except Exception:
        logger.warning(
            f"[SERIES-VIDEO-GUIDE] Failed to load split parts from S3 for project {project_id}",
            exc_info=True,
        )
        return []
    return raw_parts if isinstance(raw_parts, list) else []


def _to_model(series_id: str, guide: dict) -> SeriesVideoGuide:
    """Firestore dict -> response model, dropping keys the schema does not own
    (`updatedAt`, and `seriesId`/`version` which are passed explicitly)."""
    payload = {
        k: v for k, v in guide.items()
        if k not in ("seriesId", "version", "updatedAt")
    }
    return SeriesVideoGuide(
        seriesId=series_id, version=guide.get("version") or 1, **payload
    )


@router.get("/{series_id}", response_model=SeriesVideoGuideResponse)
async def get_series_video_guide(
    series_id: str,
    user: AuthenticatedUser,
) -> SeriesVideoGuideResponse:
    """The frozen guide for `series_id`, for the Video Script view (§3.5).

    Returns 200 with `guide=null` when none exists rather than 404: no guide is
    the DEFAULT state while the gate is OFF, and §3.5 wants the section simply
    omitted, which a null body expresses without making the client treat a
    normal state as an error.
    """
    await require_series_access(series_id, user)  # Phase 0 P0-4g (SR-24)
    guide = await get_series_video_guide_service().get(series_id)
    if not guide:
        return SeriesVideoGuideResponse(guide=None)
    return SeriesVideoGuideResponse(guide=_to_model(series_id, guide))


@router.patch("/update", response_model=SeriesVideoGuideRegenerateResponse)
async def update_series_video_guide(
    request: SeriesVideoGuideUpdateRequest,
    user: AuthenticatedUser,
) -> SeriesVideoGuideRegenerateResponse:
    """Apply a manual edit from the Video Script view (A.4 "visible and editable").

    **Bumps `version`, exactly like a regeneration.** A.4 says edits after
    Episode 1 "follow A.5", and A.5's contract is bump-and-flag — a hand edit
    changes what every later episode inherits just as much as a regeneration
    does, so it cannot be the one mutation that silently leaves prior episodes
    looking current. Staleness propagation itself stays #566's job.

    Omitted fields keep their current value, so the view can PATCH only what
    the user actually touched.
    """
    await require_series_access(request.series_id, user)  # Phase 0 P0-4g (SR-24)
    guide_service = get_series_video_guide_service()
    existing = await guide_service.get(request.series_id)
    if not existing:
        raise HTTPException(
            status_code=404,
            detail=f"No series video guide exists for series {request.series_id}",
        )

    previous_version = existing.get("version")
    next_version = (previous_version or 0) + 1

    edits = request.model_dump(exclude_none=True, exclude={"series_id"})
    merged = {
        k: v for k, v in existing.items()
        if k not in ("seriesId", "version", "updatedAt")
    }
    merged.update(edits)

    await guide_service.save(request.series_id, merged, version=next_version)
    logger.info(
        f"[SERIES-VIDEO-GUIDE] Manually edited series {request.series_id} "
        f"(fields={sorted(edits)}): version {previous_version} -> {next_version}"
    )

    return SeriesVideoGuideRegenerateResponse(
        guide=SeriesVideoGuide(
            seriesId=request.series_id, version=next_version, **merged
        ),
        previous_version=previous_version,
    )


@router.post("/regenerate", response_model=SeriesVideoGuideRegenerateResponse)
async def regenerate_series_video_guide(
    request: SeriesVideoGuideRegenerateRequest,
    user: AuthenticatedUser,
) -> SeriesVideoGuideRegenerateResponse:
    """Explicitly regenerate the frozen Series Video Guide for `series_id`.

    Bumps `version`; never called automatically (the StorySplitter chain call
    only generates when no guide exists yet — see
    `app.workers.handlers.story_splitter_generation`).
    """
    from app.workers.handlers.series_video_guide import generate_series_video_guide

    # Phase 0 P0-4g (SR-24): the guide is the series' and the story read into it is the project's, so only their
    # owner (or an admin) may regenerate it: checked before anything is read, and before the provider call.
    await require_project_access(request.project_id, user)
    await require_series_access(request.series_id, user)
    # Spend gate A4 (P4g-O-2): refused (402) when the balance cannot cover one regeneration (booked under this label by
    # the handler), before any read and the provider call.
    await enforce_spend(user.uid, GUIDE_JOB_TYPE)
    guide_service = get_series_video_guide_service()
    existing = await guide_service.get(request.series_id)
    previous_version = existing.get("version") if existing else None
    next_version = (previous_version or 0) + 1

    glossary = await _load_glossary(request.project_id)
    parts = await _load_parts(request.project_id)

    try:
        guide = await generate_series_video_guide(
            user_id=user.uid,
            project_id=request.project_id,
            series_id=request.series_id,
            parts=parts,
            glossary=glossary,
            genre_hint=request.genre_hint,
            api_key=request.api_key,
        )
    except Exception as exc:
        logger.error(
            f"[SERIES-VIDEO-GUIDE] Regeneration failed for series {request.series_id}: {exc}",
            exc_info=True,
        )
        raise HTTPException(status_code=502, detail=f"Series video guide regeneration failed: {exc}")

    await guide_service.save(request.series_id, guide, version=next_version)
    logger.info(
        f"[SERIES-VIDEO-GUIDE] Regenerated series {request.series_id}: "
        f"version {previous_version} -> {next_version}"
    )

    return SeriesVideoGuideRegenerateResponse(
        guide=SeriesVideoGuide(seriesId=request.series_id, version=next_version, **guide),
        previous_version=previous_version,
    )
