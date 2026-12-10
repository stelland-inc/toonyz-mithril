"""Slice 1 (fact status and the pre-generation gate, ``app.core.rc4_fact_gate``): the reads behind it, behind
``rc4_fact_gate_enabled`` (the handlers call it only with the switch on).

Every read here is a store read or a pure walk; nothing is paid for. The Step 3 package comes through C-07's one way to
it (``rc4_render_pins.package_for``: the Step 3 access gate first), once per job. The shot spec and the hand-off facts
are the stamped graph's own readers; one that cannot be read leaves the shot unreadable, which holds it (fail closed:
what cannot be shown approved is not drawn).
"""

from __future__ import annotations

import logging
from typing import Any

from app.core import rc3_handoff_carry, rc3_shot_spec, rc3_step3_approvers
from app.core import rc4_fact_gate as gate
from app.services import rc4_render_pins

logger = logging.getLogger(__name__)


async def package(runs: Any, project_id: str, run_id: str) -> tuple[dict[str, Any] | None, Any]:
    """``(the Step 3 package, why there is none)``. Never raises."""
    try:
        return await rc4_render_pins.package_for(runs, project_id, run_id)
    except Exception:  # noqa: BLE001 - no package: every shot is held as unreadable
        logger.warning(f"[RC4-FACT-GATE] the Step 3 package of run {run_id} could not be read", exc_info=True)
        return None, "READ_FAILED"


async def approved_places(project_id: str) -> dict[str, dict[str, Any]]:
    """Slice 2 (D4): the project's approved Step 3 place records (room records whose approved version holds a place
    pack), each as K-4 reads it: ``{room key: read}``. With the room records switch off, or a read that fails: none
    (so every place holds; nothing is assumed)."""
    try:
        from app.services.firestore import get_db
        from app.services.rc3_bible_room_store import RoomRecordStore

        store = RoomRecordStore(get_db())
        if not store.enabled:
            return {}
        root = f"projects/{project_id}"
        out: dict[str, dict[str, Any]] = {}
        for key in await store.record_keys(root):
            read = await store.approved_room(root, key)
            if read.get("state") == "approved" and read.get("pack"):
                out[key] = read
        return out
    except Exception:  # noqa: BLE001 - unreadable: no approved place
        logger.warning(f"[RC4-FACT-GATE] the place records of {project_id} could not be read", exc_info=True)
        return {}


def shot(direction_doc: dict[str, Any], shot_id: str, *, built: dict[str, Any] | None, refused: Any,
         sources: dict[str, Any] | None, frame: dict[str, Any] | None, keyframe_fixes: bool,
         earlier: dict[str, Any] | None = None, rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The gate's record for one shot (``rc4_fact_gate.check_shot``), from the stamped graph's readers."""
    try:
        spec = rc3_shot_spec.build(direction_doc, shot_id, set())
        facts = rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes, partners=True)
    except Exception:  # noqa: BLE001 - an unreadable scene: held as unreadable
        logger.warning(f"[RC4-FACT-GATE] the staged scene of {shot_id} could not be read", exc_info=True)
        spec, facts = None, None
    try:
        door = gate.door_conflicts(direction_doc, shot_id, frame, keyframe_fixes) if spec and facts is not None else []
    except Exception:  # noqa: BLE001 - the door check is CD-109's; a failure is recorded, never a pass
        logger.warning(f"[RC4-FACT-GATE] the door check of {shot_id} failed", exc_info=True)
        spec, facts, door = None, None, []
    return gate.check_shot(direction_doc, shot_id, spec=spec, facts=facts, package=built, package_refused=refused,
                           sources=sources, approvers=rc3_step3_approvers.configured(), frame=frame, door=door,
                           earlier=earlier, rooms=rooms)


def storyboard_shots(direction_doc: dict[str, Any], *, built: dict[str, Any] | None, refused: Any,
                     sources: dict[str, Any] | None, frames: list[dict[str, Any]] | None,
                     keyframe_fixes: bool, rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """The storyboard's ``factGate`` record: every shot of the Direction, against 05's frame when ``frames`` is given
    (after 05), else against the Direction alone (before 05). Never raises: a failure is a hold of every shot."""
    by_frame = {f.get("shot_id"): f for f in frames or [] if isinstance(f, dict)}
    # Review L9: the facts read as the keyframe reads them (inside S2-A's context, as ``process_rc3_frame`` sets it).
    from app.config import get_settings
    from app.core import rc3_step5_request_fixes as fixes

    try:
        with fixes.applied(fixes.enabled(get_settings())):
            fixes.prime(direction_doc)
            return _storyboard_shots(direction_doc, by_frame, built=built, refused=refused, sources=sources,
                                     keyframe_fixes=keyframe_fixes, rooms=rooms)
    except Exception:  # noqa: BLE001 - review L9: a failed gate holds every shot; it never discards 05's paid reply
        logger.warning("[RC4-FACT-GATE] the storyboard gate failed; every shot is held", exc_info=True)
        ids = [s.get("shot_id") for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []
               if isinstance(s, dict) and s.get("shot_id")] or ["*"]
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                               "The fact check could not run on this storyboard, so nothing in it is shown approved.")
        return gate.episode({shot_id: {"status": gate.HELD, "findings": [failed], "versions": {}} for shot_id in ids})


def _storyboard_shots(direction_doc: dict[str, Any], by_frame: dict[Any, dict[str, Any]], *, built: Any, refused: Any,
                      sources: dict[str, Any] | None, keyframe_fixes: bool,
                      rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    ids = [s.get("shot_id") for s in (direction_doc.get("direction") or {}).get("shots") or []
           if isinstance(s, dict) and s.get("shot_id")]
    return gate.episode({shot_id: shot(direction_doc, shot_id, built=built, refused=refused, sources=sources,
                                       frame=by_frame.get(shot_id), keyframe_fixes=keyframe_fixes, rooms=rooms)
                         for shot_id in ids})


# --- pictures that may be sent (the gaps closed after Slice 1) --------------------------------------------------------


def candidates(asset_ids: list[str], sources: dict[str, Any] | None, live: dict[str, Any] | None,
               extra: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """``{assetId, imageRef, kind}`` for each asset's picture as the free swaps left it: a state sheet (``state``: a
    W4 swap, marked by its ``stateKey`` and a picture other than the sheet's), a place's picture (``view``), else a
    sheet; then ``extra`` (plates, effects)."""
    out = []
    for asset_id in dict.fromkeys(asset_ids):
        source = (sources or {}).get(asset_id) or {}
        ref = source.get("imageRef")
        base = ((live or {}).get(asset_id) or {}).get("imageRef")
        kind = ("state" if source.get("stateKey") and ref != base
                else "view" if str(asset_id).startswith("BG:") else "sheet")
        out.append({"assetId": asset_id, "imageRef": ref, "kind": kind,
                    **({"stateKey": source.get("stateKey")} if kind == "state" else {})})
    return out + list(extra or [])


def snapshot(picture_candidates: list[dict[str, Any]], approved: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Slice 2 (D6): the approved pictures of the shot, by asset (``{imageRef, stateKey?, source}``), as frozen before
    anything is paid; a clip of the shot uses exactly these."""
    out: dict[str, dict[str, Any]] = {}
    for c in picture_candidates:
        ref = c.get("imageRef")
        if c.get("kind") in ("sheet", "state", "view") and ref in approved and c.get("assetId"):
            out[c["assetId"]] = {"imageRef": ref, "source": approved[ref],
                                 **({"stateKey": c["stateKey"]} if c.get("stateKey") else {})}
    return dict(sorted(out.items()))


def from_snapshot(sources: dict[str, Any] | None, frozen_pictures: Any) -> dict[str, Any]:
    """A clip's sources with each asset its keyframe's snapshot holds set to that very picture (and state key); the
    rest as they are (the clip's gate checks every candidate). No snapshot: the sources unchanged (the keyframe check
    then holds the clip as unchecked)."""
    import copy

    out = copy.deepcopy(sources or {})
    if not isinstance(frozen_pictures, dict):
        return out
    for asset_id, pic in frozen_pictures.items():
        if not isinstance(pic, dict) or not pic.get("imageRef"):
            continue
        base = {k: v for k, v in (out.get(asset_id) or {}).items() if k != "stateKey"}
        out[asset_id] = {**base, "imageRef": pic["imageRef"], **({"stateKey": pic["stateKey"]}
                                                                  if pic.get("stateKey") else {})}
    return out


def frozen(sources: dict[str, Any] | None) -> dict[str, Any]:
    """A deep copy of the sources the draw goes on with, so no later step can change what was checked."""
    import copy

    return copy.deepcopy(sources or {})


def effect_candidates(uses: Any, profiles: Any) -> list[dict[str, Any]]:
    """An ability's effect pictures the shot would send (W7), each an ``effect`` candidate."""
    from app.core import story_abilities

    return [{"assetId": e.get("assetId"), "imageRef": e.get("imageRef"), "kind": "effect"}
            for e in story_abilities.effect_references(uses, profiles)]


def pictures(direction_doc: dict[str, Any], result: dict[str, Any], picture_candidates: list[dict[str, Any]], *,
             built: dict[str, Any] | None, sources: dict[str, Any] | None,
             state_sheets: list[dict[str, Any]] | None = None,
             rooms: dict[str, dict[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """``(result with the picture holds, approved pictures)``: the shot's record (``shot``'s) with every candidate
    picture checked (``approved_pictures``), every character or object it may send checked against Step 3
    (``extra_findings``), its ``approvals`` completed and its versions covering the state sheets it sends."""
    approvers = rc3_step3_approvers.configured()
    known = set(result.get("approvals") or {})
    extra, extra_approvals = gate.extra_findings(built, sources, picture_candidates, known, result["shotId"])
    found, approved = gate.approved_pictures(direction_doc, picture_candidates, result["shotId"],
                                             state_sheets=state_sheets, approvers=approvers, rooms=rooms)
    states = {c["assetId"]: {"imageRef": c["imageRef"], "stateKey": c.get("stateKey")} for c in picture_candidates
              if c.get("kind") == "state" and approved.get(c.get("imageRef")) == gate.STATE_SHEET}
    approvals = {**(result.get("approvals") or {}), **extra_approvals}
    for asset_id in states:
        approvals[asset_id] = {**approvals.get(asset_id, {}), "picture": gate.STATE_SHEET}
    out = gate.with_findings(result, [*extra, *found])
    return {**out, "versions": gate.with_states(out["versions"], states), "approvals": dict(sorted(approvals.items()))}, approved


async def state_sheets_for(runs: Any, project_id: str, picture_candidates: list[dict[str, Any]],
                           *, always: bool = False) -> list[dict[str, Any]]:
    """The project's state sheet records, read when a state sheet may be sent (or ``always``: a keyframe or clip a
    check reads may have been drawn from one). A failed read gives none (so no state sheet is approved)."""
    if not always and not any(c.get("kind") == "state" for c in picture_candidates):
        return []
    try:
        return list(await runs.list_state_sheets(project_id) or [])
    except Exception:  # noqa: BLE001 - unreadable: nothing approved
        logger.warning(f"[RC4-FACT-GATE] the state sheets of {project_id} could not be read", exc_info=True)
        return []


def base_of(direction_doc: dict[str, Any], shot_id: str, *, built: dict[str, Any] | None, refused: Any,
            sources: dict[str, Any] | None, storyboard_doc: dict[str, Any] | None, keyframe_fixes: bool,
            rooms: dict[str, dict[str, Any]] | None = None) -> str | None:
    """The ``base`` fingerprint of ``shot_id``'s facts as they are now (review M2: a continuity picture's freshness)."""
    board = next((f for f in ((storyboard_doc or {}).get("storyboard") or {}).get("frames") or []
                  if isinstance(f, dict) and f.get("shot_id") == shot_id), None)
    try:
        return shot(direction_doc, shot_id, built=built, refused=refused, sources=sources, frame=board,
                    keyframe_fixes=keyframe_fixes, rooms=rooms)["versions"].get("base")
    except Exception:  # noqa: BLE001 - not known: the continuity picture is left out
        logger.warning(f"[RC4-FACT-GATE] the facts of {shot_id} could not be read", exc_info=True)
        return None


def step6_shots(direction_doc: dict[str, Any], storyboard_doc: dict[str, Any], frames: list[dict[str, Any]] | None, *,
                built: dict[str, Any] | None, refused: Any, sources: dict[str, Any] | None,
                keyframe_fixes: bool, state_sheets: list[dict[str, Any]] | None = None,
                rooms: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """Step 6 (06, the clip plan): every shot of the storyboard as its keyframe's gate checks it, and its keyframe (its
    current picture passed the gate, from facts still current). Never raises: a failure holds every shot."""
    board = {f.get("shot_id"): f for f in (storyboard_doc.get("storyboard") or {}).get("frames") or []
             if isinstance(f, dict)}
    docs = {f.get("shotId"): f for f in frames or [] if isinstance(f, dict)}
    earlier = (storyboard_doc.get("factGate") or {}).get("shots") or {}
    try:
        from app.config import get_settings
        from app.core import rc3_step5_request_fixes as fixes

        results = {}
        with fixes.applied(fixes.enabled(get_settings())):
            fixes.prime(direction_doc)
            for shot_id in board:
                result = shot(direction_doc, shot_id, built=built, refused=refused, sources=sources,
                              frame=board[shot_id], keyframe_fixes=keyframe_fixes, earlier=earlier.get(shot_id),
                              rooms=rooms)
                results[shot_id] = gate.with_findings(
                    result, gate.keyframe_findings(docs.get(shot_id), result["versions"], shot_id, gate.state_checker(
                        direction_doc, state_sheets, rc3_step3_approvers.configured())))
        return gate.episode(results)
    except Exception:  # noqa: BLE001 - a failed gate holds every shot
        logger.warning("[RC4-FACT-GATE] the Step 6 gate failed; every shot is held", exc_info=True)
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                               "The fact check could not run on this storyboard, so nothing in it is shown approved.")
        return gate.episode({s: {"status": gate.HELD, "findings": [failed], "versions": {}} for s in board or ["*"]})
