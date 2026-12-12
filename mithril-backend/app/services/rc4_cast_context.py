"""CC-4 (``rc4_cast_context_enabled``): the reads of the cast context (``app/core/rc4_cast_context.py``).

``job_scope`` opens the job's one-package memo (``app/workers/tasks.py`` wraps the storyboard, keyframe, 06 and clip
handlers in it); ``for_references`` builds the context of the people a request sends, through ``package_for`` (so within
a job, the same package every other reader of the job got). A context that cannot be built is recorded with why, and
nothing is held for it; ``for_references`` raises only for a profile the core does not offer (the caller's error, review
L-5). The handlers call it before the paid call (review M-4), never between a paid render and its "done" write.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any

from app.config import get_settings
from app.core import rc4_approved_look as looks
from app.core import rc4_cast_context as core
from app.services import rc4_render_pins

logger = logging.getLogger(__name__)

READ_FAILED = "read_failed"


def enabled() -> bool:
    return bool(get_settings().rc4_cast_context_enabled)


def job_scope() -> Any:
    """The job's one-package memo with the switch on; otherwise nothing (every build as before)."""
    return core.one_package() if enabled() else contextlib.nullcontext()


def sent_of(references: Any) -> dict[str, list[dict[str, Any]]]:
    """ID -> the references a request sends for that person (its ``CHAR:`` sheets and crops)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in references or []:
        asset = str(r.get("assetId") or "") if isinstance(r, dict) else ""
        if asset.startswith("CHAR:") and asset[len("CHAR:"):]:
            out.setdefault(asset[len("CHAR:"):], []).append(r)
    return out


def ids_of(references: Any) -> list[str]:
    """The script IDs of the people a request sends (its ``CHAR:`` references, sheets and crops alike)."""
    out = {str(r.get("assetId"))[len("CHAR:"):] for r in references or []
           if isinstance(r, dict) and str(r.get("assetId") or "").startswith("CHAR:")}
    return sorted(i for i in out if i)


async def for_references(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any] | None, shot_id: str,
                         references: Any, profile: str, *, face_hidden: Any = (),
                         pins: dict[str, Any] | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """The ``castContext`` record of the people ``references`` sends in ``shot_id``, for ``profile``: the core's
    ``record``, or ``{schema, profile, refused}`` when no package could be read or the projection failed; ``extra`` is
    added to it (a clip's ``mode``, review M-1)."""
    try:
        built, why = await rc4_render_pins.package_for(runs, project_id, run_id)
        if built is None:
            return {"schema": core.SCHEMA, "profile": profile, "refused": why, **(extra or {})}
        context = core.project(built, ids_of(references), looks.scene_of(direction_doc, shot_id), profile,
                               face_hidden=face_hidden, pins=pins, sent=sent_of(references))
        return {**core.record(context), "left": [x.get("id") for x in context["left"]], **(extra or {})}
    except core.UnknownProfileError:
        raise
    except Exception:  # noqa: BLE001 - a record of what was sent; never a reason to stop a draw
        logger.warning(f"[RC4-CAST] the cast context of {shot_id} could not be built", exc_info=True)
        return {"schema": core.SCHEMA, "profile": profile, "refused": READ_FAILED, **(extra or {})}



async def for_sent(runs: Any, project_id: str, run_id: str, profile: str, ids: Any, sent: Any,
                   scenes: dict[str, list[str]] | None = None) -> dict[str, Any]:
    """CC-4 slice 2: ``core.of_sent`` through the job's package (the versions of what a consumer was sent), or
    ``{schema, profile, refused}``. Raises only for a profile the core does not offer, before anything is read."""
    if profile not in core.PROFILES:
        raise core.UnknownProfileError(profile)
    try:
        built, why = await rc4_render_pins.package_for(runs, project_id, run_id)
        if built is None:
            return {"schema": core.SCHEMA, "profile": profile, "refused": why}
        return core.of_sent(built, profile, ids, sent, scenes)
    except core.UnknownProfileError:
        raise
    except Exception:  # noqa: BLE001 - a record of what was given; never a reason to stop a plan
        logger.warning(f"[RC4-CAST] the cast context of run {run_id} could not be built", exc_info=True)
        return {"schema": core.SCHEMA, "profile": profile, "refused": READ_FAILED}


async def for_voices(runs: Any, project_id: str, run_id: str, lines: Any) -> dict[str, Any] | None:
    """CC-4 slice 3: the cast context of a clip's native voices, read before any voice is made: the speakers the native
    path considers (the first ``MAX_REFERENCES`` in line order, review H-1), the approved Step 3 voice facts (CC-7's,
    the job's ``rc4_record_voice.use``: gender, life stage) of those that have them, those records' versions, and a
    digest of exactly those facts. A considered speaker with no approved record is in ``left`` (review L-2). None when
    no line has a speaker (review M-1). Never raises (review M-2): a fault is ``refused``. Which of them were voiced is
    added by the caller once the voices are made (``voiced``)."""
    from app.core import rc3_native_audio, rc4_record_voice

    try:
        groups = rc3_native_audio.speaker_groups([ln for ln in lines or () if isinstance(ln, dict)])
        considered = [s for s in list(groups)[: rc3_native_audio.MAX_REFERENCES] if isinstance(s, str) and s]
        if not considered:
            return None
        used = {s: {k: facts.get(k) for k in ("gender", "ageCategory")}
                for s in considered if isinstance(facts := rc4_record_voice.of(s), dict)}
    except Exception:  # noqa: BLE001 - a record of what was given; never a reason to stop a clip
        logger.warning(f"[RC4-CAST] the voice context of run {run_id} could not be built", exc_info=True)
        return {"schema": core.SCHEMA, "profile": "voice", "refused": READ_FAILED}
    return await for_sent(runs, project_id, run_id, "voice", considered, used)
