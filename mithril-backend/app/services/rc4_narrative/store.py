"""Where a Step 2 run keeps its narrative plan (CONTRACTS §3), and the loaders later stages call.

The plan is one document beside its run: ``projects/{p}/rc3Runs/{run}/narrative/plan``. A plan for a long story with
many beats runs to tens of kilobytes, and the run doc already holds the script, the StoryPack and the views under the
1 MiB limit, so the full plan stays out of it. The run doc carries only the page's summary (``narrativePlan``,
``prompt_view.summary``) and the script check (``narrativeCheck``), written by the script job with its other fields.

Old runs, runs made with the switch off and runs whose analysis fell back have no plan document: every loader answers
None for them, and a caller keeps today's behaviour. A loader never raises: an unreadable or malformed document is
logged and read as no plan.

Round 2 (2026-12-17): a loader returns only the plan the run's script was written from: the run doc's
``narrativePlan`` is ready or repaired, ``sentToScript`` is true and its ``planDigest`` matches the document. A stale
document (a fallback or a candidate run after an earlier attempt that stored one) is deleted when the job sees it and
ignored if the delete fails.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import ValidationError

from app.services.rc4_narrative.prompt_view import plan_digest
from app.services.rc4_narrative.schema import NarrativePlan

logger = logging.getLogger(__name__)

COLLECTION = "narrative"
PLAN_DOC = "plan"
USED_STATUSES = ("ready", "repaired")


def _runs() -> Any:
    from app.services.firestore import get_rc3_run_service

    return get_rc3_run_service()


def _plan_ref(project_id: str, script_run_id: str) -> Any:
    return _runs().run_ref(project_id, script_run_id).collection(COLLECTION).document(PLAN_DOC)


async def save_narrative_plan(
    project_id: str,
    script_run_id: str,
    plan: NarrativePlan,
    *,
    model: dict[str, Any],
    status: str,
    problems: list[str] | None = None,
) -> str:
    """Write ``plan`` for the run; returns its digest. Raises on a write failure (the caller falls back).

    ``model`` is ``{"provider", "model"}`` of the call that wrote it; ``status`` is ``ready`` or ``repaired``;
    ``problems`` are the first answer's problems when it was repaired.
    """
    from google.cloud.firestore_v1 import SERVER_TIMESTAMP

    digest = plan_digest(plan)
    await _plan_ref(project_id, script_run_id).set(
        {
            "version": plan.version,
            "plan": plan.model_dump(mode="json"),
            "planDigest": digest,
            "status": status,
            "repairedProblems": list(problems or []),
            "model": dict(model),
            "createdAt": SERVER_TIMESTAMP,
        }
    )
    return digest


async def discard_narrative_plan(project_id: str, script_run_id: str) -> None:
    """Delete the run's plan document, if any (a fallback, a candidate run, a retry that fell back). Never raises: the
    loaders ignore a plan the run doc does not vouch for anyway."""
    try:
        await _plan_ref(project_id, script_run_id).delete()
    except Exception:
        logger.warning(f"[RC4-NARRATIVE] could not delete the plan of {project_id}/{script_run_id}", exc_info=True)


async def _read_run(project_id: str, script_run_id: str) -> dict[str, Any] | None:
    try:
        run = await _runs().get_run(project_id, script_run_id)
    except Exception:
        logger.warning(f"[RC4-NARRATIVE] could not read run {project_id}/{script_run_id}", exc_info=True)
        return None
    return run if isinstance(run, dict) else None


def _vouched_digest(run: dict[str, Any] | None) -> str | None:
    """The digest of the plan the run's script was written from: ``narrativePlan`` ready or repaired, sent to the
    script, with its digest. None otherwise (switch off, skipped, fallback, a candidate run, a record never written)."""
    record = (run or {}).get("narrativePlan")
    if not isinstance(record, dict):
        return None
    if record.get("status") not in USED_STATUSES or record.get("sentToScript") is not True:
        return None
    digest = record.get("planDigest")
    return digest if isinstance(digest, str) and digest else None


async def load_narrative_plan(project_id: str, script_run_id: str) -> NarrativePlan | None:
    """The plan the run's script was written from, or None.

    Only a plan the run doc vouches for (``_vouched_digest``) whose stored document has that digest, both as recorded
    and as recomputed: an old run, the switch off, a skipped or fallen-back analysis, a candidate run, or a stale
    document left by an earlier attempt all read as no plan.
    """
    digest = _vouched_digest(await _read_run(project_id, script_run_id))
    if digest is None:
        return None
    try:
        snapshot = await _plan_ref(project_id, script_run_id).get()
    except Exception:
        logger.warning(f"[RC4-NARRATIVE] could not read the plan of {project_id}/{script_run_id}", exc_info=True)
        return None
    data = snapshot.to_dict() if getattr(snapshot, "exists", False) else None
    if not isinstance(data, dict) or not isinstance(data.get("plan"), dict) or data.get("planDigest") != digest:
        return None
    try:
        plan = NarrativePlan.model_validate(data["plan"])
    except ValidationError:
        logger.warning(f"[RC4-NARRATIVE] the stored plan of {project_id}/{script_run_id} is malformed", exc_info=True)
        return None
    return plan if plan_digest(plan) == digest else None


async def load_beat_scenes(project_id: str, script_run_id: str) -> dict[str, list[str]] | None:
    """``{plan beat id: [script scene ids]}`` from the run's script check, or None when the run has no plan its script
    used (as ``load_narrative_plan``) or no check made against that plan.

    The check was made against the script as the job wrote it (``narrativeCheck.scriptDigest``); a caller that needs it
    to match an edited script compares that digest with the run's ``views.scriptDigest``.
    """
    run = await _read_run(project_id, script_run_id)
    digest = _vouched_digest(run)
    check = (run or {}).get("narrativeCheck") or {}
    if digest is None or not isinstance(check, dict) or check.get("planDigest") != digest:
        return None
    mapping = check.get("beatScenes")
    if not isinstance(mapping, dict):
        return None
    return {str(k): [str(s) for s in v] for k, v in mapping.items() if isinstance(v, list)}
