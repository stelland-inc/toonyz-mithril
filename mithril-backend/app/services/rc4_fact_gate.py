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

from app.core import rc3_handoff_carry, rc3_shot_spec, rc3_step3_approvers, rc4_place_names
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


async def check_reads(runs: Any, project_id: str, run_id: str) -> dict[str, Any]:
    """Slice 3 (review M4): what the Direction's fact check reads, as ``direction_facts``' keyword arguments: the Step 3
    package, why there is none, the approved place records, and ``reads_failed`` when a read failed (not when nothing
    is approved): a check made on a failed read is a failed check, never a pass."""
    built, refused = await package(runs, project_id, run_id)
    failed = refused == "READ_FAILED"
    try:
        rooms = await approved_places(project_id, strict=True)
    except Exception:  # noqa: BLE001 - recorded as a failed read
        logger.warning(f"[RC4-FACT-GATE] the place records of {project_id} could not be read for the check",
                       exc_info=True)
        rooms, failed = {}, True
    return {"built": built, "refused": refused, "rooms": rooms, "reads_failed": failed}


async def approved_places(project_id: str, strict: bool = False) -> dict[str, dict[str, Any]]:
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
    except Exception:  # noqa: BLE001 - unreadable: no approved place (``strict``: the caller is told)
        if strict:
            raise
        logger.warning(f"[RC4-FACT-GATE] the place records of {project_id} could not be read", exc_info=True)
        return {}


def shot(direction_doc: dict[str, Any], shot_id: str, *, built: dict[str, Any] | None, refused: Any,
         sources: dict[str, Any] | None, frame: dict[str, Any] | None, keyframe_fixes: bool,
         earlier: dict[str, Any] | None = None, rooms: dict[str, dict[str, Any]] | None = None,
         contract: bool = False) -> dict[str, Any]:
    """The gate's record for one shot (``rc4_fact_gate.check_shot``), from the stamped graph's readers. ``contract``
    (``rc4_shot_contract_enabled``, passed by the storyboard gate, the start route and the keyframe worker only): the
    shot contract's reads too (``rc4_shot_contract.read_inputs``), so its contradictions are checked."""
    try:
        direction_doc = rc4_place_names.named(direction_doc, rooms)
        spec = rc3_shot_spec.build(direction_doc, shot_id, set())
        facts = rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes, partners=True,
                                                 viewpoint=True)
    except Exception:  # noqa: BLE001 - an unreadable scene: held as unreadable
        logger.warning(f"[RC4-FACT-GATE] the staged scene of {shot_id} could not be read", exc_info=True)
        spec, facts = None, None
    try:
        door = gate.door_conflicts(direction_doc, shot_id, frame, keyframe_fixes) if spec and facts is not None else []
    except Exception:  # noqa: BLE001 - the door check is CD-109's; a failure is recorded, never a pass
        logger.warning(f"[RC4-FACT-GATE] the door check of {shot_id} failed", exc_info=True)
        spec, facts, door = None, None, []
    inputs = None
    if contract and spec and facts is not None:
        from app.core import rc4_shot_contract

        inputs = rc4_shot_contract.read_inputs(direction_doc, shot_id, keyframe_fixes)  # never raises
    return gate.check_shot(direction_doc, shot_id, spec=spec, facts=facts, package=built, package_refused=refused,
                           sources=sources, approvers=rc3_step3_approvers.configured(), frame=frame, door=door,
                           earlier=earlier, rooms=rooms, contract=inputs)


def storyboard_shots(direction_doc: dict[str, Any], *, built: dict[str, Any] | None, refused: Any,
                     sources: dict[str, Any] | None, frames: list[dict[str, Any]] | None,
                     keyframe_fixes: bool, rooms: dict[str, dict[str, Any]] | None = None,
                     aspect_ratio: Any = None, earlier: dict[str, Any] | None = None) -> dict[str, Any]:
    """The storyboard's ``factGate`` record: every shot of the Direction, against 05's frame when ``frames`` is given
    (after 05), else against the Direction alone (before 05), each also planned in its approved layout (review H4:
    every environment hold is known before 05 and before any keyframe). ``earlier`` (the stored ``factGate.shots``, when a
    storyboard is checked again before its keyframes are started) adds the keyframe's own stale check: a shot whose
    approved record changed since 05 wrote its words holds. Never raises: a failure is a hold of every shot."""
    by_frame = {f.get("shot_id"): f for f in frames or [] if isinstance(f, dict)}
    # Review L9: the facts read as the keyframe reads them (inside S2-A's context, as ``process_rc3_frame`` sets it).
    from app.config import get_settings
    from app.core import rc3_door_hands_off as hands_off
    from app.core import rc3_step5_request_fixes as fixes

    try:
        direction_doc = rc4_place_names.named(direction_doc, rooms)
        with fixes.applied(fixes.enabled(get_settings()), hands_off=hands_off.enabled(get_settings())):
            fixes.prime(direction_doc)
            return _storyboard_shots(direction_doc, by_frame, built=built, refused=refused, sources=sources,
                                     keyframe_fixes=keyframe_fixes, rooms=rooms, aspect_ratio=aspect_ratio,
                                     earlier=earlier, contract=bool(get_settings().rc4_shot_contract_enabled))
    except Exception:  # noqa: BLE001 - review L9: a failed gate holds every shot; it never discards 05's paid reply
        logger.warning("[RC4-FACT-GATE] the storyboard gate failed; every shot is held", exc_info=True)
        ids = [s.get("shot_id") for s in ((direction_doc or {}).get("direction") or {}).get("shots") or []
               if isinstance(s, dict) and s.get("shot_id")] or ["*"]
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                               "The fact check could not run on this storyboard, so nothing in it is shown approved.")
        return gate.episode({shot_id: {"status": gate.HELD, "findings": [failed], "versions": {}} for shot_id in ids})


def _cues(direction_doc: dict[str, Any], shot_id: str) -> list[str]:
    """Slice 3: staging's words for what happens in a shot (each performance's nuance cues), read only to know which
    change the shot performs (``rc4_direction_facts.first_moment``). None readable: none."""
    from app.core import rc3_scene_graph as sg

    try:
        graph = sg._current_graph_with(direction_doc, shot_id)
        shot = next((s for s in sg._scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), {}) if graph else {}
    except Exception:  # noqa: BLE001 - no cue is no cue: the Direction's own words still decide
        return []
    out: list[str] = []
    for performance in shot.get("performances") or []:
        if isinstance(performance, dict):
            out += [step["cue"] for step in performance.get("nuance_path") or []
                    if isinstance(step, dict) and isinstance(step.get("cue"), str)]
    return out


def direction_facts(direction_doc: dict[str, Any], *, built: dict[str, Any] | None, refused: Any,
                    rooms: dict[str, dict[str, Any]] | None, keyframe_fixes: bool,
                    aspect_ratio: Any = None, reads_failed: bool = False) -> dict[str, Any]:
    """Slice 3: the Direction's ``factCheck`` record (``rc4_direction_facts.summary``) before it is approved: every
    shot checked against the approved facts as the storyboard gate will check it (inside S2-A's context, as the
    keyframe reads it), plus each shot planned in its approved layout. Never raises: a check that cannot run is a
    record with ``failed``, which refuses the approval (fail closed: what cannot be shown consistent is not approved)."""
    from app.config import get_settings
    from app.core import rc3_door_hands_off as hands_off
    from app.core import rc3_step5_request_fixes as fixes
    from app.core import rc4_direction_facts as dfacts

    doc, stale = dfacts.checkable(direction_doc if isinstance(direction_doc, dict) else {})
    ids = [s.get("shot_id") for s in (doc.get("direction") or {}).get("shots") or []
           if isinstance(s, dict) and s.get("shot_id")]
    try:
        if reads_failed:
            raise RuntimeError("the approved facts could not be read")  # review M4: fail closed, as below
        with fixes.applied(fixes.enabled(get_settings()), hands_off=hands_off.enabled(get_settings())):
            fixes.prime(doc)
            by_shot: dict[str, list[dict[str, Any]]] = {}
            for shot_id in ids:
                try:
                    spec = rc3_shot_spec.build(doc, shot_id, set())
                    facts = rc3_handoff_carry.facts_for_shot(doc, shot_id, first_frame=keyframe_fixes, partners=True,
                                                             viewpoint=True)
                except Exception:  # noqa: BLE001 - an unreadable scene: reported, the shot cannot pass
                    logger.warning(f"[RC4-FACT-GATE] the staged scene of {shot_id} could not be read", exc_info=True)
                    spec, facts = None, None
                door = gate.door_conflicts(doc, shot_id, None, keyframe_fixes) if spec and facts is not None else []
                by_shot[shot_id] = dfacts.shot_findings(doc, shot_id, spec=spec, facts=facts, package=built,
                                                        sources=doc.get("assetSources"), rooms=rooms, door=door,
                                                        cues=_cues(doc, shot_id))
            eligible = [i for i, f in by_shot.items() if not {x["code"] for x in f} & _NOT_PLANNED]
            planned = plan_shots(doc, rooms, built, eligible, keyframe_fixes=keyframe_fixes, aspect_ratio=aspect_ratio)
            for shot_id, found in planned.items():
                by_shot[shot_id] = [*by_shot.get(shot_id, []), *found]
            record = dfacts.summary(by_shot, doc.get("directionDigest"), gate.viewpoints_digest(doc))
            if built is None:
                record["packageRefused"] = refused
            if stale:
                record["stagingStale"] = True  # checked against the staging made before the last edit
            return record
    except Exception:  # noqa: BLE001 - fail closed
        logger.warning("[RC4-FACT-GATE] the Direction's fact check failed", exc_info=True)
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                               "The Direction could not be checked against the approved facts, so it cannot be "
                               "approved yet. Try again.")
        record = dfacts.summary({i: [failed] for i in ids or ["*"]}, doc.get("directionDigest"),
                                gate.viewpoints_digest(doc))
        record.update({"failed": True, "status": gate.HELD})
        return record


# A shot held for these is not planned (its place, or the scene it is read from, is not an approved fact yet).
# Slice 3: nor is one whose camera side nobody decided (the solver would otherwise pick the side of whoever it frames).
_NOT_PLANNED = {gate.PLACE_NOT_APPROVED, gate.PLACE_NO_REFERENCE, gate.SOURCE_UNAVAILABLE, gate.VIEWPOINT_MISSING,
                gate.VIEWPOINT_UNKNOWN}


def _storyboard_shots(direction_doc: dict[str, Any], by_frame: dict[Any, dict[str, Any]], *, built: Any, refused: Any,
                      sources: dict[str, Any] | None, keyframe_fixes: bool,
                      rooms: dict[str, dict[str, Any]] | None = None, aspect_ratio: Any = None,
                      earlier: dict[str, Any] | None = None, contract: bool = False) -> dict[str, Any]:
    ids = [s.get("shot_id") for s in (direction_doc.get("direction") or {}).get("shots") or []
           if isinstance(s, dict) and s.get("shot_id")]
    results = {shot_id: shot(direction_doc, shot_id, built=built, refused=refused, sources=sources,
                             frame=by_frame.get(shot_id), keyframe_fixes=keyframe_fixes, rooms=rooms,
                             earlier=(earlier or {}).get(shot_id), contract=contract)
               for shot_id in ids}
    planned = plan_shots(direction_doc, rooms, built, [i for i, r in results.items()
                                                        if not {f["code"] for f in r["findings"]} & _NOT_PLANNED],
                         keyframe_fixes=keyframe_fixes, aspect_ratio=aspect_ratio, frames=by_frame)
    return gate.episode({i: gate.with_findings(r, planned.get(i) or []) for i, r in results.items()})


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
        if not isinstance(pic, dict) or not pic.get("imageRef") or str(asset_id).startswith(WORLD_PREFIX):
            continue
        base = {k: v for k, v in (out.get(asset_id) or {}).items() if k != "stateKey"}
        out[asset_id] = {**base, "imageRef": pic["imageRef"], **({"stateKey": pic["stateKey"]}
                                                                  if pic.get("stateKey") else {})}
    # Review M4: a keyframe drawn in its approved layout sent the views its camera needed, never the place's sheet; its
    # clip sends no separate place picture (the keyframe itself, the clip's first frame, shows the place from that
    # camera), so no picture facing another way reaches the video.
    # Re-review R-6: every background of the shot (each place of its layout), never only the one a crop ID names.
    if any(str(a).startswith(WORLD_PREFIX) for a in frozen_pictures):
        for asset_id in [a for a in out if str(a).startswith("BG:")]:
            out[asset_id] = {**out[asset_id], "imageRef": None}
    return out


WORLD_PREFIX = "WORLD:"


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
             rooms: dict[str, dict[str, Any]] | None = None,
             pins: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, str]]:
    """``(result with the picture holds, approved pictures)``: the shot's record (``shot``'s) with every candidate
    picture checked (``approved_pictures``), every character or object it may send checked against Step 3
    (``extra_findings``), its ``approvals`` completed and its versions covering the state sheets it sends."""
    approvers = rc3_step3_approvers.configured()
    known = set(result.get("approvals") or {})
    extra, extra_approvals = gate.extra_findings(built, sources, picture_candidates, known, result["shotId"])
    found, approved = gate.approved_pictures(direction_doc, picture_candidates, result["shotId"],
                                             state_sheets=state_sheets, approvers=approvers, rooms=rooms,
                                             **({"pins": pins, "package": built} if pins is not None else {}))
    states = {c["assetId"]: {"imageRef": c["imageRef"], "stateKey": c.get("stateKey")} for c in picture_candidates
              if c.get("kind") == "state" and approved.get(c.get("imageRef")) == gate.STATE_SHEET}
    approvals = {**(result.get("approvals") or {}), **extra_approvals}
    for asset_id in states:
        approvals[asset_id] = {**approvals.get(asset_id, {}), "picture": gate.STATE_SHEET}
    out = gate.with_findings(result, [*extra, *found])
    return {**out, "versions": gate.with_states(out["versions"], states), "approvals": dict(sorted(approvals.items()))}, approved


async def pins_for(project_id: str, built: dict[str, Any] | None,
                   picture_candidates: list[dict[str, Any]], *, failed: set[str] | None = None) -> dict[str, Any]:
    """CC-1: ``{asset_id: pin document or None}`` for each person's sheet or state sheet that may be sent, read from
    ``projects/{p}/rc3StatePictures``. A person with no approved record, or a pin that cannot be read, is None (so the
    picture is not approved and the shot holds). ``failed`` (Slice 6 review R-7): given, it collects the people whose
    pin could not be read, so a reader can tell a failed read from no pin."""
    from app.core import rc4_picture_pins as pins_core
    from app.services.firestore import get_db

    out: dict[str, Any] = {}
    for c in picture_candidates:
        asset_id = str(c.get("assetId") or "")
        if c.get("kind") not in ("sheet", "state") or not asset_id.startswith("CHAR:") or asset_id in out:
            continue
        _entry, record_key, state_key = pins_core.entry_of(built, asset_id.split(":", 1)[1])
        key = pins_core.doc_id(record_key, state_key)
        out[asset_id] = None
        if key is None:
            continue
        try:
            snap = await get_db().document(f"projects/{project_id}/{pins_core.COLLECTION}/{key}").get()
            out[asset_id] = snap.to_dict() if snap.exists else None
        except Exception:  # noqa: BLE001 - not readable: not approved
            logger.warning(f"[RC4-FACT-GATE] the picture pin {key} of {project_id} could not be read", exc_info=True)
            if failed is not None:
                failed.add(asset_id)
    return out


def keyframe_people(storyboard_doc: dict[str, Any], frames: list[dict[str, Any]] | None) -> dict[str, list[str]]:
    """Slice 6 review R-7: the people whose pins judge each shot's keyframe, as the clip gate reads them for that shot
    (its references and the shot's pictures): the people 05 lists for the shot and the people the keyframe's gate
    record says the shot showed (its ``versions.pictures``, equal to the pictures now whenever its ``base`` is). A person
    the keyframe was drawn with outside these has no pin read, so it is not fresh: never laxer than the clip gate."""
    docs = {f.get("shotId"): f for f in frames or [] if isinstance(f, dict)}
    out: dict[str, list[str]] = {}
    for board in (storyboard_doc.get("storyboard") or {}).get("frames") or []:
        if not isinstance(board, dict) or not board.get("shot_id"):
            continue
        shot_id = board["shot_id"]
        record = (docs.get(shot_id) or {}).get("factGate")
        drawn = ((record.get("versions") or {}).get("pictures") or {}) if isinstance(record, dict) else {}
        people = [*(board.get("asset_ids") or []), *(drawn if isinstance(drawn, dict) else {})]
        out[shot_id] = list(dict.fromkeys(str(a) for a in people if str(a).startswith("CHAR:")))
    return out


async def keyframe_pins(project_id: str, built: dict[str, Any] | None, storyboard_doc: dict[str, Any],
                        frames: list[dict[str, Any]] | None, *, failed: set[str] | None = None
                        ) -> dict[str, dict[str, Any]]:
    """Slice 6 review R-7 (CC-1 / CC-2, with ``rc4_picture_pins_enabled``): ``{shot_id: {asset_id: pin or None}}``, each
    shot's pins as the clip gate reads them (``pins_for`` of the shot's people, ``keyframe_people``). Each person's pin
    is read once for the episode (a pin is the person's, whatever the shot). ``failed`` collects a failed read."""
    people = keyframe_people(storyboard_doc, frames)
    every = list(dict.fromkeys(a for shot in people.values() for a in shot))
    read = await pins_for(project_id, built, [{"assetId": a, "kind": "sheet"} for a in every], failed=failed)
    return {shot_id: {a: read.get(a) for a in shot} for shot_id, shot in people.items()}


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
                rooms: dict[str, dict[str, Any]] | None = None, visual_facts: bool = False,
                pins: dict[str, dict[str, Any]] | None = None, crops: bool = False) -> dict[str, Any]:
    """Step 6 (06, the clip plan): every shot of the storyboard as its keyframe's gate checks it, and its keyframe (its
    current picture passed the gate, from facts still current; with ``visual_facts``, Slice 5 review 5: it also passed
    its hard fact checks or the owner accepted it, as the clip requires). Never raises: a failure holds every shot.

    Slice 6 review R-7: ``pins`` (``keyframe_pins``, with ``rc4_picture_pins_enabled``) judges each keyframe's state
    sheets against the person's pinned picture, and ``crops`` (the approved crops acting) its crops against what the
    owner approves for each pin now, exactly as the clip gate does (``rc3_clip_generation._fact_gate``). None: as
    before."""
    board = {f.get("shot_id"): f for f in (storyboard_doc.get("storyboard") or {}).get("frames") or []
             if isinstance(f, dict)}
    docs = {f.get("shotId"): f for f in frames or [] if isinstance(f, dict)}
    earlier = (storyboard_doc.get("factGate") or {}).get("shots") or {}
    try:
        from app.config import get_settings
        from app.core import rc3_door_hands_off as hands_off
        from app.core import rc3_step5_request_fixes as fixes

        results = {}
        with fixes.applied(fixes.enabled(get_settings()), hands_off=hands_off.enabled(get_settings())):
            fixes.prime(direction_doc)
            for shot_id in board:
                result = shot(direction_doc, shot_id, built=built, refused=refused, sources=sources,
                              frame=board[shot_id], keyframe_fixes=keyframe_fixes, earlier=earlier.get(shot_id),
                              rooms=rooms)
                shot_pins = None if pins is None else pins.get(shot_id) or {}
                results[shot_id] = gate.with_findings(
                    result, gate.keyframe_findings(docs.get(shot_id), result["versions"], shot_id, gate.state_checker(
                        direction_doc, state_sheets, rc3_step3_approvers.configured(), pins=shot_pins, package=built),
                        rooms=rooms, crops=shot_pins if crops else None))
                if visual_facts:
                    from app.core import rc4_visual_facts as vf

                    results[shot_id] = gate.with_findings(results[shot_id], vf.clip_findings(docs.get(shot_id), shot_id))
        return gate.episode(results)
    except Exception:  # noqa: BLE001 - a failed gate holds every shot
        logger.warning("[RC4-FACT-GATE] the Step 6 gate failed; every shot is held", exc_info=True)
        failed = gate._finding(gate.SOURCE_UNAVAILABLE, "step4", gate.GATE_FAILED,
                               "The fact check could not run on this storyboard, so nothing in it is shown approved.")
        return gate.episode({s: {"status": gate.HELD, "findings": [failed], "versions": {}} for s in board or ["*"]})


# --- Slice 2 (D5): the shot's camera, from the approved place packs -------------------------------------------------------


def world_frames(rooms: dict[str, dict[str, Any]] | None, asset_ids: list[Any]) -> list[str]:
    """The layouts (coordinate frames) of the approved place records the shot's backgrounds bind."""
    return sorted({str(((rooms or {})[k].get("pack") or {}).get("frameId")) for a in asset_ids or []
                   if str(a).startswith("BG:") for k in gate.bound_rooms(rooms, str(a))})


def staging_lists(direction_doc: dict[str, Any] | None, asset_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    """World builder (section 3): the Direction's story spots (zones) and doors (staging IDs) of the scenes set in a
    place, with the shots that use each, for the Step 3 editor to place a spot and map a doorway. Reads only."""
    from app.core import rc3_scene_graph as sg

    wanted = set(asset_ids or [])
    zones: dict[str, dict[str, Any]] = {}
    doors: dict[str, dict[str, Any]] = {}
    for shot in ((direction_doc or {}).get("direction") or {}).get("shots") or []:
        shot_id = shot.get("shot_id") if isinstance(shot, dict) else None
        if not shot_id or not wanted & set(shot.get("asset_ids") or []):
            continue
        try:
            scene = sg._scene(sg._current_graph_with(direction_doc, shot_id))
            found_zones, found_doors = sg._zones(scene), sg._openings(scene)
        except Exception:  # review Low: a scene the readers cannot read lists nothing; the editor still opens
            continue
        for zone_id, z in found_zones.items():
            if zone_id:
                entry = zones.setdefault(zone_id, {"zoneId": zone_id,
                                                   "label": str((z or {}).get("description") or (z or {}).get("label")
                                                               or zone_id), "shots": []})
                if shot_id not in entry["shots"]:
                    entry["shots"].append(shot_id)
        for opening_id, o in found_doors.items():
            if opening_id:
                entry = doors.setdefault(opening_id, {"stagingId": opening_id,
                                                      "label": str((o or {}).get("description") or (o or {}).get("label")
                                                                  or opening_id), "shots": []})
                if shot_id not in entry["shots"]:
                    entry["shots"].append(shot_id)
    return {"zones": sorted(zones.values(), key=lambda z: z["zoneId"]),
            "doors": sorted(doors.values(), key=lambda d: d["stagingId"])}


def shot_heights(package: dict[str, Any] | None, direction_doc: dict[str, Any], shot_id: str) -> dict[str, float]:
    """World builder (W6): each person's approved height in this shot's scene (``{script ID: metres}``): the record's
    shared height, or the height a state of this scene overrides it with (a transformation that changes their size).
    A person with no approved height is left out: never estimated."""
    from app.core import rc3_step3_records as records
    from app.core import rc4_approved_look as approved_look

    if not package:
        return {}
    scene = approved_look.scene_of(direction_doc, shot_id)
    out: dict[str, float] = {}
    for script_id in (package.get("lookup") or {}):
        text = approved_look.height_of(package, script_id, scene)  # review H1: never a look part
        metres = records.height_metres({"en": text}) if text else None
        if metres:
            out[script_id] = metres
    return out


def place_world(rooms: dict[str, dict[str, Any]] | None, asset_ids: list[Any],
                heights: dict[str, float] | None = None) -> dict[str, Any] | None:
    """The solver's record for the shot's place: the approved place record binding its background, and every approved
    record of the same coordinate frame (its connected spaces); None when the place has no approved record, or when
    its backgrounds belong to different layouts (review H3: ``world_missing`` holds both). Character heights are not
    Step 3 facts: none is given, so no SCALE line states one."""
    from app.core import rc4_place_pack as place_pack

    frames = world_frames(rooms, asset_ids)
    if len(frames) != 1 or not rooms:
        return None
    linked = {k: r for k, r in rooms.items() if (r.get("pack") or {}).get("frameId") == frames[0]}

    def words(value: Any) -> str:
        return (value or {}).get("en") or next(iter((value or {}).values()), "") if isinstance(value, dict) else ""

    objects = {k: {o: {"label": words(w.get("label")), "look": words(w.get("look"))}
                   for o, w in (r.get("objectWords") or {}).items()} for k, r in linked.items()}

    def current(pack: dict[str, Any]) -> dict[str, Any]:
        stale = set(place_pack.stale_views(pack))  # W7: a picture of an earlier layout is never a reference
        return {**pack, "views": [v for v in pack.get("views") or [] if v["viewId"] not in stale]} if stale else pack

    return place_pack.world({k: current(r["pack"]) for k, r in linked.items()}, objects=objects,
                            heights=dict(heights or {}),
                            place_key=next(str(a) for a in asset_ids
                                           if str(a).startswith("BG:") and gate.bound_rooms(rooms, str(a))),
                            names={k: words((r.get("name") or {}).get("value")) for k, r in linked.items()
                                   if words((r.get("name") or {}).get("value"))})


def world_missing(rooms: dict[str, dict[str, Any]] | None, place_ids: list[Any], shot_id: str) -> list[dict[str, Any]]:
    """Review H3: a shot whose places passed the gate but give no single layout to film in holds (Step 3): its
    backgrounds' records belong to different layouts, or none of them has one. Never drawn from prose alone."""
    frames = world_frames(rooms, place_ids)
    if len(frames) > 1:
        return [gate._finding(gate.WORLD_UNPLACED, "step3", "WORLD_FRAMES",
                              f"{shot_id} is set in places of {len(frames)} different layouts ({', '.join(frames)}); a "
                              "shot happens in one layout: put its places in one, or bind the shot to one place.")]
    if place_world(rooms, place_ids) is None:
        return [gate._finding(gate.WORLD_UNPLACED, "step3", "WORLD_NO_RECORD",
                              f"{shot_id}'s place has no approved layout to film it in; approve its place record "
                              "with its layout.")]
    return []


def design_findings(plan: dict[str, Any], record: dict[str, Any] | None, shot_id: str) -> list[dict[str, Any]]:
    """World builder: a key object in view (furniture, a fixture, a structural part, or one with no design yet) needs an
    approved design with a size and a reference picture, else the shot holds (Step 3); a person in view with no approved
    height is a note (no height is ever invented)."""
    from app.core import rc4_place_pack as place_pack

    if record is None:
        return []
    objects = {o["objectId"]: o for o in record.get("objects") or []}
    out: list[dict[str, Any]] = []
    for it in (plan.get("view") or {}).get("items") or []:
        if it.get("kind") == "object":
            obj = objects.get(it["id"])
            if obj is None or obj.get("category") not in (*place_pack.KEY_CATEGORIES, None):
                continue
            missing = [w for w, ok in (("design", obj.get("designId")), ("size", obj.get("size")),
                                       ("design picture", obj.get("referenced"))) if not ok]
            if missing:
                name = str(it.get("label") or "object")
                out.append(gate._finding(gate.OBJECT_DESIGN_MISSING, "step3", str(it["id"]),
                                         f"{shot_id} shows the {name}, which has no approved {' or '.join(missing)} "
                                         "yet. Define it in the place's object list and approve it.", name=name))
        elif it.get("kind") == "person":
            person = ((plan.get("placed") or {}).get(it["id"]) or {})
            if not person.get("heightKnown", True):
                name = str(person.get("name") or it["id"])
                out.append(gate._finding(gate.HEIGHT_UNKNOWN, "step3", str(it["id"]),
                                         f"{name} has no approved height, so no height is stated in {shot_id}.",
                                         name=name))
    return out


def plan_shots(direction_doc: dict[str, Any], rooms: dict[str, dict[str, Any]] | None, package: dict[str, Any] | None,
               shot_ids: list[str], *, keyframe_fixes: bool, aspect_ratio: Any = None,
               frames: dict[Any, dict[str, Any]] | None = None) -> dict[str, list[dict[str, Any]]]:
    """Review H4: every shot planned in its approved layout before 05 (no picture is downloaded, nothing is paid): the
    holds ``world_findings`` gives each shot, so a missing view or an unplaceable shot is known before any keyframe is
    drawn. A shot whose places do not pass the gate gets no plan here (it holds already)."""
    from app.core import rc3_handoff_carry
    from app.services import rc3_world_model as world_service

    out: dict[str, list[dict[str, Any]]] = {}
    for shot_id in shot_ids:
        place_ids = gate._place_ids(direction_doc, shot_id, (frames or {}).get(shot_id))  # re-review R-7
        missing = world_missing(rooms, place_ids, shot_id)
        if missing:
            out[shot_id] = missing
            continue
        record = place_world(rooms, place_ids, shot_heights(package, direction_doc, shot_id))
        handoff = rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes)
        planned = world_service.plan_only(direction_doc, shot_id, record, handoff, aspect_ratio)
        out[shot_id] = world_findings(planned, rooms, package, shot_id, record, aspect_ratio)
    return out


def view_needs(direction_doc: dict[str, Any], rooms: dict[str, dict[str, Any]] | None, *,
               keyframe_fixes: bool, aspect_ratio: Any = None) -> list[dict[str, Any]]:
    """``_view_needs`` under the request fixes the storyboard's gate plans with (``storyboard_shots``), so both choose
    the same cameras."""
    from app.config import get_settings
    from app.core import rc3_door_hands_off as hands_off
    from app.core import rc3_step5_request_fixes as fixes

    with fixes.applied(fixes.enabled(get_settings()), hands_off=hands_off.enabled(get_settings())):
        fixes.prime(direction_doc)
        return _view_needs(direction_doc, rooms, keyframe_fixes=keyframe_fixes, aspect_ratio=aspect_ratio)


def _view_needs(direction_doc: dict[str, Any], rooms: dict[str, dict[str, Any]] | None, *,
                keyframe_fixes: bool, aspect_ratio: Any) -> list[dict[str, Any]]:
    """Every place some shot sees with no approved picture of it looking that way (the gate's FACT_VIEW_MISSING on a
    room with a record), as the shot's camera sees it: ``[{shotId, room, why, camera, view, aspect, record}]``, for
    ``rc3_posed_view.propose``. Free; a shot that cannot be placed holds for another reason and needs no picture yet."""
    from app.core import rc3_handoff_carry
    from app.services import rc3_world_model as world_service

    out: list[dict[str, Any]] = []
    shots = ((direction_doc or {}).get("direction") or {}).get("shots") or []
    for shot_id in [s["shot_id"] for s in shots if isinstance(s, dict) and s.get("shot_id")]:
        place_ids = gate._place_ids(direction_doc, shot_id, None)
        record = None if world_missing(rooms, place_ids, shot_id) else place_world(rooms, place_ids)
        if record is None:
            continue
        handoff = rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes)
        planned = world_service.plan_only(direction_doc, shot_id, record, handoff, aspect_ratio)
        if not (planned or {}).get("ok"):
            continue
        plan = planned["plan"]
        out += [{"shotId": shot_id, "room": room, "why": why, "camera": plan["camera"], "view": plan["view"],
                 "aspect": world_service._aspect(aspect_ratio), "record": record}
                for room, why in uncovered_rooms(record, plan)]
    return out


# Review M3: a layout that cannot be read is Step 3's (the place record); staging that cannot be filmed is Step 4's.
_UNPLACED_STEP = {"WORLD_UNPLACED": "step3", "WORLD_NO_STAGING": "step4", "WORLD_NO_RECORD": "step3",
                  "WORLD_NOT_APPROVED": "step3", "WORLD_ERROR": "step3"}
# Review M5: what the solver says about a camera it did choose that would waste a draw: a person in frame left out of
# it or hidden, or the camera standing outside the room staging puts it in (Step 4: the staging). A person on the
# other side of the frame than staging names stays a note (the STAGING text still says where each one stands).
_PLAN_HOLDS = {"WORLD_OUT_OF_FRAME": "is outside the frame of every camera the layout allows",
               "WORLD_SUBJECT_BLOCKED": "is behind a wall or a closed door from every camera the layout allows",
               "WORLD_CAMERA_ROOM": "cannot be filmed from the room the staging puts the camera in"}


def _room_name(record: dict[str, Any] | None, room: Any) -> str:
    found = next((r for r in (record or {}).get("rooms") or [] if r.get("roomId") == room), None)
    return str((found or {}).get("label") or "a connected place")


def unapproved_doorways(record: dict[str, Any] | None, plan: dict[str, Any], aspect_ratio: Any = None) -> list[dict[str, Any]]:
    """The doorways of the shot's approved place whose far side has no approved place record (``record["missing"]``)
    that the solved camera sees open: an arch always, a door when the staging opens it (its staged state is in
    ``plan["doors"]``, review H1; a door the staging does not name is closed, as every door of the layout is). The
    solver never sees such a far side, so a shot looking through one would leave the image model to invent it."""
    from app.core import rc3_world_model as wm
    from app.services.rc3_world_model import _aspect

    missing = [m for m in (record or {}).get("missing") or [] if isinstance(m, dict) and m.get("openingId")]
    if not missing:
        return []
    pose = {k: plan["camera"].get(k, 0.0) for k in ("x", "y", "z", "yaw", "hfov", "pitch")}
    doors = plan.get("doors") or {}
    out = []
    for o in missing:
        if o["kind"] == "door" and doors.get(o["openingId"]) not in ("open", "ajar"):
            continue  # a closed door shows nothing beyond it
        box = wm.screen_box(pose, wm._opening_points(o, float(o.get("height") or 2.0)), _aspect(aspect_ratio))
        mid = ((o["span"][0][0] + o["span"][1][0]) / 2, (o["span"][0][1] + o["span"][1][1]) / 2)
        if box and box["area"] >= 0.002 and not wm._wall_between(record, pose, mid, o):
            out.append(o)
    return out


CROP_PICTURE_YAW = 90.0  # re-review R-2: a crop's picture looks within this of the camera to show the camera's room


def uncovered_rooms(record: dict[str, Any] | None, plan: dict[str, Any]) -> list[tuple[str, str]]:
    """Review H2: the rooms this camera sees that no approved picture shows from about its direction, with why. The
    camera's own room needs a whole picture or a look-only picture taken looking within the solver's angles, or a crop
    (of a thing in view) cut from a picture taken in that room; a room seen through a doorway needs a picture of it
    taken looking within ``BEYOND_PICTURE_YAW``; a room no picture shows at all is listed too."""
    from app.core import rc3_world_model as wm

    refs = plan.get("references") or {}
    seen = plan.get("view") or {}
    camera_room = seen.get("cameraRoom") or plan["camera"].get("room")
    pictures = (record or {}).get("pictures") or []
    room_of = {p.get("pictureId"): p.get("room") for p in pictures}
    out: list[tuple[str, str]] = [(str(r), "none") for r in refs.get("missing") or []]
    yaw_of = {p.get("pictureId"): (p.get("pose") or {}).get("yaw") for p in pictures}
    yaw = plan["camera"].get("yaw", 0.0)
    # Re-review R-2: a crop shows the camera's room only when the picture it is cut from looks about this camera's way
    # (within CROP_PICTURE_YAW); a crop from a picture facing elsewhere shows a thing, not the walls behind it.
    own = refs.get("whole") or refs.get("look") or any(
        record is None or (room_of.get(c.get("pictureId")) == camera_room and yaw_of.get(c.get("pictureId")) is not None
                           and wm._yaw_diff(yaw_of[c.get("pictureId")], yaw) <= CROP_PICTURE_YAW)
        for c in refs.get("crops") or [])
    if not own and camera_room not in {r for r, _ in out}:
        out.append((str(camera_room), "facing"))
    beyond = refs.get("beyond") or {}
    for room in seen.get("rooms") or []:
        if room == camera_room or room in {r for r, _ in out} or record is None:
            continue
        # Re-review R-4: a room beyond a doorway is shown only by the one picture the request sends for it
        if beyond.get("room") != room:
            out.append((str(room), "beyond"))
    return out


def world_findings(world: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None,
                   package: dict[str, Any] | None, shot_id: str, record: dict[str, Any] | None = None,
                   aspect_ratio: Any = None) -> list[dict[str, Any]]:
    """Holds from the shot's world plan: a shot the approved layout cannot place (a zone it does not map, a layout that
    cannot be read: Step 3; staging it cannot film: Step 4), two place records that describe a shared doorway
    differently (Step 3), a room in view no approved picture shows from about this direction (Step 3), an open doorway
    in view whose far side has no approved place record (Step 3), a person the chosen camera leaves out or hides
    (Step 4), and a designed object in view whose Step 3 item is not approved."""
    if world is None:
        return []
    if not world.get("ok"):
        reason = str((world.get("trace") or {}).get("reason") or "WORLD_ERROR")
        unplaced = (world.get("trace") or {}).get("unplaced")
        step = _UNPLACED_STEP.get(reason, "step4" if reason.startswith("WORLD_") else "step3")
        what = (f"someone stands in a zone the approved place does not map ({', '.join(map(str, unplaced))}): place "
                "that zone in the place record" if unplaced else
                "the staging cannot be filmed in the approved layout" if step == "step4" else
                "the approved layout could not be read: check the place record's layout")
        return [gate._finding(gate.WORLD_UNPLACED, step, reason,
                              f"{shot_id} cannot be placed in its approved place: {what}. Nothing was drawn.")]
    plan = world["plan"]
    cam = plan["camera"]
    where = {k: cam.get(k) for k in ("room", "x", "y", "z", "yaw", "hfov")}
    out: list[dict[str, Any]] = []
    labels = {o.get("openingId"): o.get("label") for o in [*((record or {}).get("openings") or []),
                                                             *((record or {}).get("missing") or [])]}
    for c in (record or {}).get("conflicts") or []:
        label = str(labels.get(c["openingId"]) or "a doorway")
        out.append(gate._finding(gate.WORLD_UNPLACED, "step3", str(c["openingId"]),
                                 f"The place records of {' and '.join(_room_name(record, r) for r in c['rooms'])} "
                                 f"describe the doorway {c['openingId']} differently (its kind, size, hinge or which "
                                 "way it opens); make them agree.", name=label))
    for room, why in uncovered_rooms(record, plan):
        name = _room_name(record, room)
        how = ("no approved picture of it at all" if why == "none" else
               "seen through a doorway, and no approved picture of it looks this way" if why == "beyond" else
               "and no approved picture of it looks this way")
        out.append(gate._finding(
            gate.VIEW_MISSING, "step3", str(room),
            f"{shot_id} sees the {name} from about ({cam['x']:.1f}, {cam['y']:.1f}) m looking {cam['yaw']:.0f} degrees, "
            f"{how}. Add a picture of it from about there to its place record and approve it.", camera=where,
            name=name))
    for o in unapproved_doorways(record, plan, aspect_ratio):
        beyond = "the outside" if o["leadsTo"] == "outside" else "the place beyond it"
        out.append(gate._finding(
            gate.VIEW_MISSING, "step3", str(o["leadsTo"]),
            f"{shot_id} looks through the {o['label']} of the {_room_name(record, o['room'])}, and {beyond} has no "
            "approved place record (layout and picture). Approve it at Step 3, close the door in the staging, or turn "
            "the camera away from it.", camera=where, name=str(o["label"])))
    out += design_findings(plan, record, shot_id)
    for f in plan.get("findings") or []:
        if f.get("code") in _PLAN_HOLDS:
            who = str(((plan.get("placed") or {}).get(f.get("entityId")) or {}).get("name") or "someone in frame")
            out.append(gate._finding(gate.WORLD_UNPLACED, "step4", str(f["code"]),
                                     f"In {shot_id}, {who} ({f.get('entityId')}) {_PLAN_HOLDS[f['code']]}; change the "
                                     "staging or the framing. Nothing was drawn.", name=who))
    linked = {r.get("roomId") for r in (record or {}).get("rooms") or []}
    from app.core import rc4_place_pack as place_pack

    # Review M7: this place's own items only; re-review N-1: by their layout IDs (``room.objectId``)
    items = {(place_pack.layout_id(k, i["objectId"]) if record is not None else i["objectId"]): i["itemId"]
             for k, r in (rooms or {}).items() if record is None or k in linked
             for i in ((r.get("pack") or {}).get("items") or [])}
    lookup = (package or {}).get("lookup") or {}
    for it in plan["view"]["items"]:
        item = items.get(it["id"]) if it.get("kind") == "object" else None
        if item:
            entry = lookup.get(item) or next((e for e in lookup.values()  # review L6: a record key names it too
                                              if isinstance(e, dict) and e.get("recordKey") == item), None)
            if not (isinstance(entry, dict) and entry.get("approved") is True):
                out.append(gate._finding(gate.PROP_NOT_APPROVED, "step3", item,
                                         f"{shot_id} shows the {it.get('label') or it['id']}, which is the Step 3 item "
                                         f"{item}, whose record is not approved.", name=str(it.get("label") or item)))
    return out


def world_snapshot(world: dict[str, Any] | None, record: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The snapshot entries of the world references a draw sends: each with the approved view it is (a whole or beyond
    picture) or was cut from (a crop, ``world://<place>/<viewId>/...``), so a later check sees a view removed since
    (re-review R-3)."""
    by_id = {p.get("pictureId"): p.get("imageRef") for p in (record or {}).get("pictures") or []}
    out: dict[str, dict[str, Any]] = {}
    for r in (world or {}).get("refs") or []:
        if not r.get("assetId") or not r.get("imageRef"):
            continue
        ref = str(r["imageRef"])
        if ref.startswith("world://"):  # a crop: the picture it was cut from, or none when the address names none
            parts = ref[len("world://"):].split("/")
            view = by_id.get(parts[1]) if len(parts) >= 3 else None
        else:
            view = ref
        out[r["assetId"]] = {"imageRef": ref, "source": gate.STEP3, **({"view": view} if view else {})}
    return out


def world_approved(world: dict[str, Any] | None) -> dict[str, str]:
    """The world references the request sends, each an approved Step 3 view (or a crop cut from one, in memory), as
    approved pictures for the snapshot and the final trace."""
    return {r["imageRef"]: gate.STEP3 for r in ((world or {}).get("refs") or []) if r.get("imageRef")}
