"""Fact authority, Slice 6: the reads behind fact synchronisation (``app.core.rc4_fact_sync``), behind
``rc4_fact_sync_enabled`` with ``rc4_fact_gate_enabled`` (``enabled``). Every read is a store read or a pure walk;
nothing is paid for, nothing is written here.

- ``episode_report``: the page's answer for one Direction, its storyboard and (optionally) one video plan.
- ``cut_refusal``: the cut worker's check of the takes it would use, before any file is read.
- ``accept_refusal``: the final-video acceptance's check of one cut.
- ``resync_check``: what a 05 frame's words give when checked again against the approved records now (the update).

The readers are the ones the steps themselves use, read once per call: the Step 3 package and the approved places
(``rc4_fact_gate`` service), the Step 6 gate of every shot (``step6_shots``: each shot's versions now and its keyframe's
own freshness), the render contract compiled now (``rc4_render_contract.compile_now``, with the contract on), CC-3's
verdict (with its switch on), the Voice Bible, and the clips and cuts of the plan.

**Never raises.** A read that fails makes what it would show ``unknown`` (with a note), never current; the report is
still answered.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.config import get_settings
from app.core import rc4_fact_sync as sync

logger = logging.getLogger(__name__)

# The newest cuts read per plan (a plan has a handful; a cut's takes cost one job read).
MOST_CUTS = 20

# Review R-5: the acceptance's answer when the cut's takes cannot be checked.
CHECK_FAILED = ("What this cut's clips were made from could not be checked just now; try again, or make the cut again "
                "before it becomes the final video")


def enabled(settings: Any = None) -> bool:
    """The switch, and the gate it acts with."""
    s = settings if settings is not None else get_settings()
    return bool(getattr(s, "rc4_fact_sync_enabled", False)) and bool(getattr(s, "rc4_fact_gate_enabled", False))


async def _earlier_entries(project_id: str, run_id: str, direction_id: str) -> dict[str, Any] | None:
    """The entries of the package the Direction stored when it was made (E-03), for the finer reasons; None when it
    stored none or it cannot be read."""
    from app.services import rc3_direction_step3

    try:
        stored = await rc3_direction_step3.get_package(project_id, run_id, direction_id)
        if not isinstance(stored, dict) or stored.get("status") != "STORED" or not isinstance(
                stored.get("packageJson"), str):
            return None
        earlier = json.loads(stored["packageJson"])
        entries = earlier.get("entries") if isinstance(earlier, dict) else None
        return entries if isinstance(entries, dict) else None
    except Exception:  # noqa: BLE001 - only the finer reasons are lost
        logger.warning(f"[RC4-FACT-SYNC] the stored package of direction {direction_id} could not be read",
                       exc_info=True)
        return None


async def _voices(runs: Any, project_id: str) -> dict[str, dict[str, Any]] | None:
    """The Voice Bible profiles now, by doc ID; None when they cannot be read (a take that spoke one is unchecked)."""
    try:
        return {p["docId"]: p for p in await runs.list_voice_profiles(project_id) or [] if isinstance(p, dict)
                and p.get("docId")}
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-FACT-SYNC] the Voice Bible of {project_id} could not be read", exc_info=True)
        return None


async def _context(runs: Any, ids: tuple[str, str, str, str], direction_doc: dict[str, Any],
                   storyboard_doc: dict[str, Any], *, plan_id: str | None, settings: Any) -> dict[str, Any]:
    """Everything the items are judged from, read once."""
    from app.core import rc3_storyboard
    from app.core import rc4_fact_gate as gate_mod
    from app.services import rc4_fact_gate as gate_service
    from app.services import rc4_render_contract as contract_service
    from app.services import rc4_step3_staleness
    from app.services.firestore import live_asset_sources

    project_id, run_id, direction_id, storyboard_id = ids
    notes: list[str] = []
    frames = [f for f in await runs.list_frames(*ids) or [] if isinstance(f, dict)]
    sources = await live_asset_sources(runs, project_id, direction_doc)
    # Review R-4: a read that fails is not an empty answer. Without the records, the places or the state sheets, what
    # the facts are now is not known, so nothing made from them is judged (``now`` None: ``unchecked``).
    reads_failed = False
    built, refused = await gate_service.package(runs, project_id, run_id)
    if built is None:
        notes.append(f"step3_package:{refused}")
        reads_failed = True
    try:
        rooms = await gate_service.approved_places(project_id, strict=True)
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-FACT-SYNC] the place records of {project_id} could not be read", exc_info=True)
        notes.append("places:not_read")
        rooms, reads_failed = {}, True
    try:
        state_sheets = list(await runs.list_state_sheets(project_id) or [])
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-FACT-SYNC] the state sheets of {project_id} could not be read", exc_info=True)
        notes.append("state_sheets:not_read")
        state_sheets, reads_failed = [], True
    gate = gate_service.step6_shots(
        direction_doc, storyboard_doc, frames, built=built, refused=refused, sources=sources,
        keyframe_fixes=settings.rc3_keyframe_fixes_enabled, state_sheets=state_sheets, rooms=rooms)
    shots = list((gate.get("shots") or {}).keys())
    unreadable = set(shots) if reads_failed else {
        s for s, r in (gate.get("shots") or {}).items()
        if any(f.get("code") == gate_mod.SOURCE_UNAVAILABLE for f in (r or {}).get("findings") or [])}
    by_shot = {f.get("shotId"): f for f in frames}
    contract_on = bool(settings.rc4_render_contract_enabled)
    contract_now: dict[str, dict[str, Any] | None] = {}
    if contract_on:
        for shot_id in shots:
            frame = by_shot.get(shot_id)
            if not frame or not frame.get("imageKey"):
                continue
            if shot_id in unreadable:
                # Re-review N-1: compiled from failed reads (no heights, no places) it would name invented changes.
                contract_now[shot_id] = None
                continue
            try:
                compiled = contract_service.compile_now(
                    direction_doc, storyboard_doc, frame, shot_id, built=built, rooms=rooms,
                    keyframe_fixes=settings.rc3_keyframe_fixes_enabled)
                contract_now[shot_id] = {k: compiled[k] for k in ("facts", "factsDigest", "sources")}
            except Exception:  # noqa: BLE001 - not compiled: what depends on it is unknown
                logger.warning(f"[RC4-FACT-SYNC] {shot_id}: the contract could not be compiled", exc_info=True)
                contract_now[shot_id] = None
    record = await rc4_step3_staleness.direction_status(runs, project_id, run_id, direction_id, direction_doc,
                                                        fresh=True)
    if record is None:
        notes.append("direction:not_checked")
    try:
        changed = set(rc3_storyboard.direction_changed_shots(direction_doc, storyboard_doc))
    except Exception:  # noqa: BLE001 - the #1027 marks are a help; the record versions stand without them
        logger.warning("[RC4-FACT-SYNC] the Direction marks could not be read", exc_info=True)
        changed = set()
    return {"gate": gate, "shots": shots, "unreadable": unreadable, "frames": by_shot, "contract_on": contract_on, "contract_now": contract_now,
            "direction_record": record, "changed": changed, "notes": notes,
            "record_args": {"entries": (built or {}).get("entries"),
                            "stored": await _earlier_entries(project_id, run_id, direction_id)},
            "voices": await _voices(runs, project_id) if plan_id else None, "built": built, "rooms": rooms}


def _items(ctx: dict[str, Any], storyboard_doc: dict[str, Any]) -> dict[str, Any]:
    """The Direction, 05 frame and keyframe items of a context."""
    gate = ctx["gate"]
    record_args = ctx["record_args"]
    direction = sync.direction_item(ctx["direction_record"], **record_args)
    earlier = ((storyboard_doc.get("factGate") or {}).get("shots") or {})
    frames: list[dict[str, Any]] = []
    keyframes: dict[str, dict[str, Any]] = {}
    for shot_id in ctx["shots"]:
        result = (gate.get("shots") or {}).get(shot_id) or {}
        now = _now(ctx, shot_id)
        frame05 = sync.frame_item(shot_id, earlier=earlier.get(shot_id), now=now,
                                  direction_changed=shot_id in ctx["changed"], direction=direction,
                                  contract_on=ctx["contract_on"], **record_args)
        frames.append(frame05)
        doc = ctx["frames"].get(shot_id)
        if doc and doc.get("imageKey"):
            stale = any(f.get("code") == sync._GATE_KEYFRAME_STALE for f in result.get("findings") or [])
            keyframes[shot_id] = sync.keyframe_item(
                shot_id, doc, now=now, gate_stale=stale, contract_now=ctx["contract_now"].get(shot_id),
                contract_on=ctx["contract_on"], frame05=frame05, **record_args)
    return {"direction": direction, "frames": frames, "keyframes": keyframes}


def _now(ctx: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
    """The shot's facts now (the gate's ``versions``); None when they could not be read (review R-4)."""
    if shot_id in ctx["unreadable"]:
        return None
    return (((ctx["gate"].get("shots") or {}).get(shot_id) or {}).get("versions") or {})


def _take_args(ctx: dict[str, Any], keyframes: dict[str, dict[str, Any]], shot_id: str) -> dict[str, Any]:
    return {"frame": ctx["frames"].get(shot_id), "now": _now(ctx, shot_id),
            "contract_now": ctx["contract_now"].get(shot_id), "contract_on": ctx["contract_on"],
            "keyframe": keyframes.get(shot_id), "voices_now": ctx["voices"], **ctx["record_args"]}


def _newest_cuts(cuts: list[dict[str, Any]], final_url: str | None) -> list[dict[str, Any]]:
    """Review R-8: the cuts newest first (by ``createdAt``; one without it last), the project's final video first of
    all, so the read limit never leaves it out."""
    def when(cut: dict[str, Any]) -> float:
        stamp = cut.get("createdAt")
        try:
            return float(stamp.timestamp()) if hasattr(stamp, "timestamp") else float("-inf")
        except Exception:  # noqa: BLE001
            return float("-inf")

    ordered = sorted(cuts, key=when, reverse=True)
    return sorted(ordered, key=lambda c: not (final_url and c.get("videoUrl") == final_url))


async def _cut_takes(cut_id: str) -> list[dict[str, Any]] | None:
    """The takes a cut used (its job's ``rc3_cut_clips``); None when the job cannot be read."""
    from app.services.firestore import get_job_queue_service

    try:
        job = await get_job_queue_service().get_job(cut_id)
        takes = getattr(job, "rc3_cut_clips", None) if job is not None else None
        return [t for t in takes if isinstance(t, dict)] if isinstance(takes, list) else None
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-FACT-SYNC] the takes of cut {cut_id} could not be read", exc_info=True)
        return None


async def episode_report(runs: Any, ids: tuple[str, str, str, str], direction_doc: dict[str, Any],
                         storyboard_doc: dict[str, Any], *, plan_id: str | None = None) -> dict[str, Any]:
    """The page's report (``rc4_fact_sync.report``). Never raises: a failure answers ``unknown`` with a note."""
    settings = get_settings()
    try:
        ctx = await _context(runs, ids, direction_doc, storyboard_doc, plan_id=plan_id, settings=settings)
        made = _items(ctx, storyboard_doc)
        clips: list[dict[str, Any]] = []
        cuts: list[dict[str, Any]] = []
        notes = list(ctx["notes"])
        if plan_id:
            if ctx["voices"] is None:
                notes.append("voices:not_read")
            clip_docs = {c.get("shotId"): c for c in await runs.list_clips(*ids, plan_id) or [] if isinstance(c, dict)}
            for shot_id, clip in clip_docs.items():
                if clip.get("videoKey"):
                    clips.append(sync.clip_item(shot_id, clip, **_take_args(ctx, made["keyframes"], shot_id)))
            final_url = (await runs.get_project(ids[0]) or {}).get("finalVideoUrl")
            done = _newest_cuts([c for c in await runs.list_cuts(*ids, plan_id) or []
                                 if isinstance(c, dict) and c.get("status") == "completed"], final_url)
            if len(done) > MOST_CUTS:
                notes.append(f"cuts:{len(done) - MOST_CUTS}_older_not_read")
            for cut in done[:MOST_CUTS]:
                requested = await _cut_takes(cut["cutId"])
                takes = None if requested is None else [
                    sync.take_status(r, clip_docs.get(r.get("shot_id")),
                                     **_take_args(ctx, made["keyframes"], r.get("shot_id")))
                    for r in requested]
                cuts.append(sync.cut_item(cut["cutId"], cut, takes, final_url=final_url))
        return sync.report(direction=made["direction"], frames=made["frames"],
                           keyframes=list(made["keyframes"].values()), clips=clips, cuts=cuts, notes=notes)
    except Exception:  # noqa: BLE001 - the page is told nothing is known, never that everything is current
        logger.warning("[RC4-FACT-SYNC] the report could not be built", exc_info=True)
        failed = sync.item("direction", "direction", [sync.cause(sync.UNCHECKED, "report")], [])
        return sync.report(direction=failed, frames=[], keyframes=[], clips=[], cuts=[], notes=["report:failed"])


async def cut_refusal(runs: Any, ids: tuple[str, str, str, str], plan_id: str, requested: list[dict[str, Any]],
                      clips_by_shot: dict[str, dict[str, Any]]) -> str | None:
    """S6-2: the cut's refusal when a take it would use is stale or unchecked (``rc4_fact_sync.cut_refusal``), else None.
    A read that fails leaves every take unknown, so the cut is refused (it costs nothing to make again)."""
    settings = get_settings()
    try:
        direction_doc = await runs.get_direction(*ids[:3]) or {}
        storyboard_doc = await runs.get_storyboard(*ids) or {}
        ctx = await _context(runs, ids, direction_doc, storyboard_doc, plan_id=plan_id, settings=settings)
        keyframes = _items(ctx, storyboard_doc)["keyframes"]
        takes = [sync.take_status(r, clips_by_shot.get(r.get("shot_id")), **_take_args(ctx, keyframes, r.get("shot_id")))
                 for r in requested]
    except Exception:  # noqa: BLE001 - not known to be current: refused
        logger.warning("[RC4-FACT-SYNC] the cut's takes could not be checked", exc_info=True)
        takes = [{"shotId": r.get("shot_id"), "status": sync.UNKNOWN} for r in requested]
    return sync.cut_refusal(takes)


async def accept_refusal(runs: Any, ids: tuple[str, str, str, str], plan_id: str, cut_id: str,
                         cut: dict[str, Any]) -> str | None:
    """S6-2: a cut whose takes are stale, or show nothing of what they were made from, cannot be accepted as the final
    video; None when it may be. Review R-5: a check that cannot run refuses too (unknown is never current; the cut is
    free to make again, and the acceptance can be tried again)."""
    settings = get_settings()
    try:
        direction_doc = await runs.get_direction(*ids[:3]) or {}
        storyboard_doc = await runs.get_storyboard(*ids) or {}
        ctx = await _context(runs, ids, direction_doc, storyboard_doc, plan_id=plan_id, settings=settings)
        keyframes = _items(ctx, storyboard_doc)["keyframes"]
        clips = {c.get("shotId"): c for c in await runs.list_clips(*ids, plan_id) or [] if isinstance(c, dict)}
        requested = await _cut_takes(cut_id)
        if requested is None:
            return CHECK_FAILED
        takes = [sync.take_status(r, clips.get(r.get("shot_id")), **_take_args(ctx, keyframes, r.get("shot_id")))
                 for r in requested]
        return sync.accept_refusal(sync.cut_item(cut_id, cut, takes, final_url=None))
    except Exception:  # noqa: BLE001
        logger.warning(f"[RC4-FACT-SYNC] cut {cut_id} could not be checked for acceptance", exc_info=True)
        return CHECK_FAILED


class ResyncUnavailableError(Exception):
    """The reads the 05 update needs failed: nothing is written."""


async def resync_check(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any],
                       storyboard_doc: dict[str, Any], shot_id: str, frame05: dict[str, Any], *,
                       direction_id: str) -> dict[str, Any]:
    """The 05 update of one shot: the gate's check of the shot's words (``frame05``, after Slice 4's recompile when
    the contract is on) against the approved records now. ``{holds, stamp}``: ``holds`` the text checks that still
    hold, and (review R-1, R-2) one ``FACT_SYNC_REWRITE_NEEDED:<kind>`` per change since the frame's stamp that no text
    check covers, or a changed Direction shot without the contract (the words need the model again); ``stamp`` the
    shot's new ``factGate`` entry (``rc4_fact_sync.restamped``).
    Raises ``ResyncUnavailableError`` when the records cannot be read (a check on a failed read is no check)."""
    from app.core import rc4_fact_gate as gate
    from app.services import rc4_fact_gate as gate_service
    from app.services.firestore import live_asset_sources

    settings = get_settings()
    try:
        built, refused = await gate_service.package(runs, project_id, run_id)
        rooms = await gate_service.approved_places(project_id, strict=True)
        sources = await live_asset_sources(runs, project_id, direction_doc)
    except Exception as exc:  # noqa: BLE001
        raise ResyncUnavailableError(str(exc)) from exc
    if built is None:
        raise ResyncUnavailableError(f"the approved Step 3 records could not be read ({refused})")
    from app.core import rc3_door_hands_off as hands_off
    from app.core import rc3_step5_request_fixes as fixes

    with fixes.applied(fixes.enabled(settings), hands_off=hands_off.enabled(settings)):
        fixes.prime(direction_doc)
        result = gate_service.shot(direction_doc, shot_id, built=built, refused=refused, sources=sources,
                                   frame=frame05, keyframe_fixes=settings.rc3_keyframe_fixes_enabled, rooms=rooms)
    unreadable = next((f for f in result.get("findings") or [] if f.get("code") == gate.SOURCE_UNAVAILABLE), None)
    if unreadable is not None:
        raise ResyncUnavailableError(unreadable.get("message") or "the shot's facts could not be read")
    earlier = ((storyboard_doc.get("factGate") or {}).get("shots") or {}).get(shot_id)
    now = result.get("versions") or {}
    versions = (earlier or {}).get("versions") if isinstance(earlier, dict) else None
    if isinstance(versions, dict):
        changes = sync.record_causes(versions.get("records"), now.get("records"), entries=built.get("entries"),
                                     stored=await _earlier_entries(project_id, run_id, direction_id))
    else:
        # Nothing shows what the words were written from: no change can be shown to be covered.
        changes = [sync.cause(sync.CHARACTER, shot_id)]
    from app.core import rc3_storyboard

    try:
        moved = shot_id in set(rc3_storyboard.direction_changed_shots(direction_doc, storyboard_doc))
    except Exception:  # noqa: BLE001 - not known: treated as changed
        moved = True
    if moved:
        changes.append(sync.cause(sync.INSTRUCTIONS, shot_id))
    blockers = sync.resync_blockers(changes, contract_on=bool(settings.rc4_render_contract_enabled))
    holds = [*sync.text_holds(result), *(f"{sync.RESYNC_UNCHECKED_CHANGE}:{kind}" for kind in blockers)]
    return {"holds": holds, "stamp": sync.restamped(earlier, now)}
