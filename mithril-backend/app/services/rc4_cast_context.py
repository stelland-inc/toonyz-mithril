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
    """The job's one-package memo with the switch on, or with any Phase B reader of the package on (Phase B review M-3:
    CC-6, CC-7 and CC-11 read it in the same job, and must read one build), or with CC-3 on (Phase B review M-4: the
    worker's staleness check and the job's readers see the same build); otherwise nothing (every build as before)."""
    s = get_settings()
    phase_b = (s.rc4_cast_context_enabled or s.rc4_video_plan_look_enabled or s.rc4_record_voices_enabled
               or s.rc4_record_names_enabled or s.rc4_step3_staleness_enabled)
    return core.one_package() if phase_b else contextlib.nullcontext()


def sent_of(references: Any) -> dict[str, list[dict[str, Any]]]:
    """ID -> the references a request sends for that person (its ``CHAR:`` sheets and crops)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for r in references or []:
        asset = str(r.get("assetId") or "") if isinstance(r, dict) else ""
        if asset.startswith("CHAR:") and asset[len("CHAR:"):]:
            out.setdefault(asset[len("CHAR:"):], []).append(r)
    return out


def labels_sent(references: Any, labels: Any) -> dict[str, str]:
    """Phase B review M-1: a keyframe's label for each person, as sent: the label of the person's first picture in the
    request (``labels`` is the request's label list, its first entries those of ``references``), a sheet before a crop.
    A person with no label sent has none."""
    out: dict[str, str] = {}
    pairs = [(r, label) for r, label in zip(references or (), labels or (), strict=False)
             if isinstance(r, dict) and isinstance(label, str)]
    for r, label in sorted(pairs, key=lambda p: bool(p[0].get("crop"))):  # stable: sheets first, then crops
        asset_id = r.get("assetId")
        if isinstance(asset_id, str) and asset_id.startswith("CHAR:"):
            out.setdefault(asset_id[len("CHAR:"):], label)
    return out


def roster_names(roster: Any) -> dict[str, str]:
    """Phase B review M-1: a clip's name for each person, as its roster sent it (CC-11's age word in it when CC-11 added
    one). Empty without a roster (first-frame mode sends no person's picture)."""
    out: dict[str, str] = {}
    for item in roster or ():
        if not isinstance(item, dict):
            continue
        asset_id = item.get("assetId")
        if item.get("kind") == "character" and isinstance(asset_id, str) and isinstance(item.get("name"), str):
            out.setdefault(asset_id.split(":", 1)[-1], item["name"])
    return out


def ids_of(references: Any) -> list[str]:
    """The script IDs of the people a request sends (its ``CHAR:`` references, sheets and crops alike)."""
    out = {str(r.get("assetId"))[len("CHAR:"):] for r in references or []
           if isinstance(r, dict) and str(r.get("assetId") or "").startswith("CHAR:")}
    return sorted(i for i in out if i)


async def for_references(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any] | None, shot_id: str,
                         references: Any, profile: str, *, face_hidden: Any = (),
                         pins: dict[str, Any] | None = None, extra: dict[str, Any] | None = None,
                         looked: Any = None, heights: Any = None,
                         labels: dict[str, str] | None = None) -> dict[str, Any]:
    """The ``castContext`` record of the people ``references`` sends in ``shot_id``, for ``profile``: the core's
    ``record``, or ``{schema, profile, refused}`` when no package could be read or the projection failed; ``extra`` is
    added to it (a clip's ``mode``, review M-1)."""
    try:
        built, why = await rc4_render_pins.package_for(runs, project_id, run_id)
        if built is None:
            return {"schema": core.SCHEMA, "profile": profile, "refused": why, **(extra or {})}
        context = core.project(built, ids_of(references), looks.scene_of(direction_doc, shot_id), profile,
                               face_hidden=face_hidden, pins=pins, sent=sent_of(references),
                               labels=labels, looked=looked, heights=heights,
                               ages=get_settings().rc4_age_variants_enabled is True)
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
    added by the caller once the voices are made (``voiced``).

    Phase B review L-5: ``stages`` says, per speaker with facts, the record's life stage (``ageCategory``) and the stage
    whose Voice Bible profile speaks (``voiceStage``, ``rc3_voices.voice_stage``: None is the character's one profile).
    They differ when the glossary has no voice stage of the record's age; the digest covers both. A glossary that cannot
    be read gives ``stages: {}`` and ``stagesRefused`` (the digest then has no ``voiceStage``)."""
    from app.core import rc3_native_audio, rc4_record_voice

    try:
        groups = rc3_native_audio.speaker_groups([ln for ln in lines or () if isinstance(ln, dict)])
        considered = [s for s in list(groups)[: rc3_native_audio.MAX_REFERENCES] if isinstance(s, str) and s]
        if not considered:
            return None
        known = {s: facts for s in considered if isinstance(facts := rc4_record_voice.of(s), dict)}
        used = {s: {"gender": facts.get("gender"), "ageCategory": facts.get("ageCategory")} for s, facts in known.items()}
    except Exception:  # noqa: BLE001 - a record of what was given; never a reason to stop a clip
        logger.warning(f"[RC4-CAST] the voice context of run {run_id} could not be built", exc_info=True)
        return {"schema": core.SCHEMA, "profile": "voice", "refused": READ_FAILED}
    stages_refused: str | None = None
    if used:
        # Phase B review L-5: the stage whose profile speaks. Fix-pass review, finding 4: a glossary that cannot be read
        # leaves the stages unknown (``stagesRefused``); the rest of the context is still recorded.
        try:
            from app.workers.handlers import rc3_voices

            stages = await rc3_voices.speaker_stages(project_id, list(used))
            for s in used:
                used[s]["voiceStage"] = stages.get(s)
        except Exception:  # noqa: BLE001 - a record of what was given; never a reason to stop a clip
            logger.warning(f"[RC4-CAST] the voice stages of run {run_id} could not be read", exc_info=True)
            stages_refused = READ_FAILED
    out = await for_sent(runs, project_id, run_id, "voice", considered, used)
    if "refused" in out:
        return out
    if stages_refused is not None:
        return {**out, "stages": {}, "stagesRefused": stages_refused}
    return {**out, "stages": {s: {"ageCategory": u["ageCategory"], "voiceStage": u["voiceStage"]}
                              for s, u in sorted(used.items())}}
