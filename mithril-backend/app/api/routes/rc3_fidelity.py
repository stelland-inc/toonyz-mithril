"""The fidelity contract of a project part (audit P1.1, intent rc3-every-run-drops-different-moments).

GET returns the stored contract and what the PD can pick from a run: the source's quoted lines and
01's events as moments. PUT stores a new version. The script check enforces it on the next run and
on every edit.

Audit F2: PUT stamps the contract with the story of the run it was made on, and GET says whether the
stored contract applies to that run (``skipped``: why not), by the same rule the script run uses.
"""

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import AuthenticatedUser
from app.api.rc3_access import require_project_access
from app.core import rc3_fidelity, rc3_script
from app.services.firestore import get_id_converter_service, get_rc3_run_service
from app.services.s3 import download_text_object

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/rc3-fidelity", tags=["rc3-fidelity"])


class Rc3FidelityContractRequest(BaseModel):
    project_id: str
    part_index: int = 0
    # A run of this part: its source paragraphs validate the source refs.
    run_id: str | None = None
    locked_lines: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    required_moments: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    dialogue_policy: str = "light_edit"
    editor_name: str = Field(default="", max_length=200)


_REFUSED = {
    rc3_fidelity.EMPTY_TEXT: "it has no text",
    rc3_fidelity.TEXT_TOO_LONG: f"its text is over {rc3_fidelity.MAX_POINT_CHARS} characters",
    rc3_fidelity.NO_KNOWN_PARAGRAPH: "it has no paragraph of this part",
    rc3_fidelity.TOO_MANY_PARAGRAPHS: f"it has over {rc3_fidelity.MAX_POINT_PARAGRAPHS} paragraphs",
}


def _refusal_message(refused: list[dict[str, Any]], moments: list[dict[str, Any]]) -> str:
    """Names each refused point by its place and first words: the page is passed this message, not the list."""
    parts = []
    for point in refused:
        words = str(moments[point["index"]].get("description") or "").strip()[:30]
        parts.append(f"Point {point['index'] + 1}{f' (“{words}”)' if words else ''}: {_REFUSED[point['reason']]}")
    return "Not saved. " + "; ".join(parts)


async def _source(run: dict[str, Any]) -> tuple[str | None, list[dict[str, str]]]:
    """The run's stored text (None when it has none) and its paragraphs, split by the run's own rule."""
    key = (run.get("source") or {}).get("s3Key")
    if not key:
        return None, []
    text = await download_text_object(key)
    return text, rc3_script.split_paragraphs(text, rc3_script.paragraph_split_mode(run))


async def _names(project_id: str, run: dict[str, Any]) -> dict[str, str]:
    """ID to name: the glossary's (places and items too), then the run's own characters."""
    glossary = ((await get_id_converter_service().get_data(project_id)) or {}).get("glossary") or []
    return {**{e["id"]: e["name"] for e in rc3_script.glossary_entries(glossary)},
            **rc3_script.entity_names(run.get("storyPack") or {})}


@router.get("")
async def get_rc3_fidelity(project_id: str, user: AuthenticatedUser, part_index: int = 0, run_id: str | None = None) -> dict:
    # SR-3 (Phase 0, P0-5): the answer holds the run's source paragraphs; the project's owner or an admin only.
    await require_project_access(project_id, user)
    service = get_rc3_run_service()
    contract = await service.get_fidelity_contract(project_id, part_index)
    candidates: dict[str, Any] = {"lines": [], "moments": [], "paragraphs": []}
    verbatim: dict[str, Any] = {}
    restorable: list[dict[str, Any]] = []
    made_up: list[dict[str, str]] = []
    skipped: str | None = None
    if run_id:
        run = await service.get_run(project_id, run_id)
        if run is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                                detail={"code": "run_not_found", "message": "The run is gone"})
        text, paragraphs = await _source(run)
        candidates = rc3_fidelity.candidates(paragraphs, run.get("storyPack"))
        # Audit F2: the run's rule. A contract made for another story is shown as such and offers no repairs.
        usable, skip = rc3_fidelity.select_contract(
            contract, rc3_fidelity.run_story(run, text) if text is not None else None
        )
        skipped = (skip or {}).get("skipped")
        if run.get("script"):
            verbatim = rc3_fidelity.verbatim_record(run["script"], paragraphs)
            # Follow-up to audit P1.1: what "put the locked line back" would change, beat by beat; the
            # page applies each one through the script edit route, with its checks and edit record.
            _, restorable = rc3_fidelity.restore_locked_lines(
                run["script"], paragraphs, usable, rc3_script.entity_names(run.get("storyPack"))
            )
            # #1147 D13: advice only, and only for a run whose contract applies and has must-have points.
            if rc3_fidelity.has_must_have_points(usable):
                names = await _names(project_id, run) if rc3_fidelity.writes_ids(text) else {}
                made_up = rc3_fidelity.made_up_lines(run["script"], paragraphs, names)
    return {"contract": contract, "skipped": skipped, "candidates": candidates, "verbatim": verbatim,
            "restorable": restorable, "madeUpLines": made_up}


@router.put("")
async def put_rc3_fidelity(request: Rc3FidelityContractRequest, user: AuthenticatedUser) -> dict:
    # SR-3 (Phase 0, P0-5, owner's choice): always the project's owner or an admin, whatever the workflow setting.
    await require_project_access(request.project_id, user)
    service = get_rc3_run_service()
    ids: set[str] | None = None
    story: dict[str, Any] | None = None
    if request.run_id:
        run = await service.get_run(request.project_id, request.run_id) or {}
        text, paragraphs = await _source(run)
        ids = {p["id"] for p in paragraphs} or None
        story = rc3_fidelity.run_story(run, text) if text is not None else None
    raw = {"lockedLines": request.locked_lines, "requiredMoments": request.required_moments,
           "dialoguePolicy": request.dialogue_policy}
    # #1147 D6: a point that would be changed or dropped is refused, and the stored contract stays as it was.
    refused = rc3_fidelity.invalid_points(raw, ids)
    if refused:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "invalid_must_have_points", "points": refused,
                    "message": _refusal_message(refused, request.required_moments)})
    contract = rc3_fidelity.clean_contract(raw, ids)
    # Audit F2: the story it was made from, so a later story does not inherit it. The content digest is unchanged.
    contract = {**contract, **rc3_fidelity.stamp(story)}
    stored = await service.set_fidelity_contract(
        request.project_id, request.part_index, contract, {"id": user.uid, "name": request.editor_name}
    )
    logger.info(f"[RC3-FIDELITY] {request.project_id} part {request.part_index} v{stored['version']} by {user.uid}")
    return {"contract": stored}
