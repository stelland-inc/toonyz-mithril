"""Fact authority, Slice 4: the reads of the render contract (``app.core.rc4_render_contract``).

- ``design_references``: each object's approved design picture as its own reference image (a project picture, or a
  crop of a current approved view cut in memory), the required ones held before any paid call when they cannot be
  sent.
- ``for_clip``: the contract a clip is compiled from, using the same readers as its keyframe (the approved place packs,
  the gate's world record, the solver's plan without downloads); its findings hold a clip whose keyframe was compiled
  from other facts or instructions.
"""

from __future__ import annotations

import io
import logging
import re
from typing import Any

from app.core import rc4_render_contract as contract

logger = logging.getLogger(__name__)


def _hold(code: str, step: str, subject: str, message: str, **extra: Any) -> dict[str, Any]:
    from app.core import rc4_fact_gate as gate

    return gate._finding(code, step, subject, message, **extra)


async def design_references(entries: list[dict[str, Any]], download: Any, room: int, shot_id: str,
                            reserve: int = 0, have: Any = ()) -> dict[str, Any]:
    """``{refs, bytes, findings, sent}`` for the design plan ``entries`` (``rc4_render_contract.design_plan``).

    - ``refs``: the reference entries to append (role ``sheet``: an item's design is shown as a sheet).
    - ``bytes``: the crops cut in memory, by their ``world://design/`` address.
    - ``findings``: the holds.
      - ``RC_OBJECT_REFERENCE_MISSING``: a required picture that cannot be read or cut.
      - ``RC_OBJECT_REFERENCE_STALE``: a required crop of a view of an earlier layout.
      - ``RC_REFERENCE_BUDGET``: more required pictures than ``room``.
    - ``sent``: ``{assetId: entry}`` for the contract.

    Priority (review H2): the required pictures (approved facts) first, then the continuity pictures the draw may still
    add (``reserve`` places kept for them), then the optional pictures in what is left, largest first. Never raises: a
    failed read is a finding.

    ``have``: the pictures the request already sends (their ``imageRef``). A design that is one of them, whole (not a
    crop), is shared with it (``share_pictures``) and takes no place (12-17 Shot 6: three door designs that were all the
    corridor's own picture were counted as three more images, and the layout guide was dropped for room never used)."""
    findings: list[dict[str, Any]] = []
    sendable = [e for e in entries if e.get("kind") and not e.get("sentAs")]
    for e in entries:
        if not e.get("required") or not e.get("kind") or e.get("sentAs"):
            continue
        if e.get("reason") == "stale":
            findings.append(_hold(contract.OBJECT_REFERENCE_STALE, "step3", str(e["objectId"]),
                                  f"{shot_id} shows the {e['label']}, whose approved design picture is cut from a "
                                  "background picture of an earlier layout. Confirm that picture or choose a current "
                                  "one for the design.", name=e["label"]))
        elif e.get("reason") == "missing":
            findings.append(_hold(contract.OBJECT_REFERENCE_MISSING, "step3", str(e["objectId"]),
                                  f"{shot_id} shows the {e['label']}, whose approved design picture cannot be found "
                                  "(the picture or its crop is gone). Choose its design picture again.",
                                  name=e["label"]))
    sent_already = {str(ref) for ref in have}

    def free(e: dict[str, Any]) -> bool:
        return e.get("kind") == "picture" and str(e.get("imageRef")) in sent_already

    required = [e for e in sendable if e.get("required") and not e.get("reason")]
    # things on one picture share it (one image sent); a picture the request already sends costs nothing
    pictures = {(e["imageRef"], str(e.get("box"))) for e in required if not free(e)}
    if len(pictures) > max(room, 0):
        findings.append(_hold(contract.REFERENCE_BUDGET, "step4", shot_id,
                              f"{shot_id} shows {len(required)} key objects whose design pictures must be sent, and "
                              f"only {max(room, 0)} more pictures fit the image model. Frame the shot tighter at "
                              "Step 4.", objects=[e["label"] for e in required]))
    if findings:
        return {"refs": [], "bytes": {}, "findings": findings, "sent": {}}
    optional = [e for e in sendable if not e.get("required") and not e.get("reason")]
    paid = [e for e in optional if not free(e)]
    chosen = (required + [e for e in optional if free(e)]
              + paid[:max(room - reserve - len([e for e in required if not free(e)]), 0)])
    refs: list[dict[str, Any]] = []
    inline: dict[str, bytes] = {}
    sent: dict[str, dict[str, Any]] = {}
    images: dict[str, Any] = {}
    for e in chosen:
        asset = f"{contract.DESIGN_PREFIX}{e['objectId']}"
        if e["kind"] == "picture":
            # review L8b: read now, so a picture that cannot be read holds (required) or is left out (optional) here,
            # never failing the whole frame at the later fetch
            try:
                inline[e["imageRef"]] = await download(e["imageRef"])
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[RC4-CONTRACT] {shot_id}: the design picture of {e['objectId']} failed", exc_info=True)
                if e.get("required"):
                    return {"refs": [], "bytes": {}, "sent": {}, "findings": [_hold(
                        contract.OBJECT_REFERENCE_MISSING, "step3", str(e["objectId"]),
                        f"{shot_id} shows the {e['label']}, whose approved design picture could not be read "
                        f"({type(exc).__name__}); nothing was drawn.", name=e["label"])]}
                continue
            ref = {"assetId": asset, "role": "sheet", "imageRef": e["imageRef"], "name": contract.design_label(e),
                   "world": "design"}
        else:
            try:
                from PIL import Image  # noqa: PLC0415

                if e["imageRef"] not in images:
                    images[e["imageRef"]] = Image.open(io.BytesIO(await download(e["imageRef"]))).convert("RGB")
                image = images[e["imageRef"]]
                mw, mh = e.get("size") or image.size
                sx, sy = image.size[0] / mw, image.size[1] / mh
                box = e["box"]
                buf = io.BytesIO()
                image.crop((int(box[0] * sx), int(box[1] * sy), int(box[2] * sx), int(box[3] * sy))).save(
                    buf, format="PNG")
            except Exception as exc:  # noqa: BLE001 - a picture that cannot be read or cut: held if required
                logger.warning(f"[RC4-CONTRACT] {shot_id}: the design crop of {e['objectId']} failed", exc_info=True)
                if e.get("required"):
                    return {"refs": [], "bytes": {}, "sent": {}, "findings": [_hold(
                        contract.OBJECT_REFERENCE_MISSING, "step3", str(e["objectId"]),
                        f"{shot_id} shows the {e['label']}, whose approved design picture could not be read "
                        f"({type(exc).__name__}); nothing was drawn.", name=e["label"])]}
                continue
            key = f"{contract.INLINE}{e['objectId']}.png"
            inline[key] = buf.getvalue()
            ref = {"assetId": asset, "role": "sheet", "imageRef": key, "name": contract.design_label(e),
                   "world": "design"}
        refs.append(ref)
        sent[asset] = e
    return {"refs": refs, "bytes": inline, "findings": [], "sent": sent}


def aspect_of(aspect_ratio: Any) -> float:
    """The frame's aspect as a number, as the world model reads it."""
    from app.services import rc3_world_model as world_service

    return world_service._aspect(aspect_ratio)


def compile_now(direction_doc: dict[str, Any], storyboard_doc: dict[str, Any], frame: dict[str, Any], shot_id: str, *,
                built: dict[str, Any] | None, rooms: dict[str, dict[str, Any]] | None,
                keyframe_fixes: bool) -> dict[str, Any]:
    """S4-4: the contract ``shot_id`` is compiled from now, from reads already made (the Step 3 package ``built`` and the
    approved places ``rooms``): ``{facts, factsDigest, sources, world, extras, record, plan, rooms}``. No read, nothing
    made. Raises when the shot has no approved layout or cannot be planned (Slice 6 reads it for every shot of an
    episode with one package read; ``for_clip`` for one clip)."""
    from app.core import rc3_direction, rc3_handoff_carry, rc4_clip_story, rc4_place_names
    from app.core import rc3_world_model as wm
    from app.core import rc4_fact_gate as gate
    from app.services import rc3_world_model as world_service
    from app.services import rc4_fact_gate as gate_service

    direction_doc = rc4_place_names.named(direction_doc, rooms)  # as the keyframe was compiled
    # Step 6 story audit: without the people its picture was asked to leave for later in the shot (no mark: the document).
    direction_doc = rc4_clip_story.opening_doc(
        direction_doc, shot_id, {"people": [{"id": p} for p in rc4_clip_story.whom_the_picture_left_out(frame)], "items": []})
    frame05 = next((f for f in ((storyboard_doc or {}).get("storyboard") or {}).get("frames") or []
                    if f.get("shot_id") == shot_id), {}) or {}
    place_ids = gate._place_ids(direction_doc, shot_id, frame05)
    record = gate_service.place_world(rooms, place_ids, gate_service.shot_heights(built, direction_doc, shot_id))
    if record is None:
        raise ValueError("the shot has no approved layout")
    handoff = rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=keyframe_fixes)
    planned = world_service.plan_only(direction_doc, shot_id, record, handoff, frame.get("aspectRatio"))
    if not planned.get("ok"):
        raise ValueError(f"the shot cannot be planned ({(planned.get('trace') or {}).get('reason')})")
    plan = planned["plan"]
    record = world_service.as_said(record, direction_doc, shot_id)  # as the keyframe's (``prepare``)
    world = wm.world_block(record, plan)
    aspect = world_service._aspect(frame.get("aspectRatio"))
    extras = contract.extras_line(contract.picture_extras(record, plan, aspect))
    stand = ((direction_doc.get("viewpoints") or {}).get(shot_id) or {}).get("stand")
    snapshot = contract.facts(record, plan, rooms, world_text=world, stand=stand)
    sources = contract.sources_digest(frame05, rc3_direction.shot_text(direction_doc.get("direction") or {}, shot_id),
                                      (direction_doc.get("viewpoints") or {}).get(shot_id))
    return {"facts": snapshot, "factsDigest": contract.digest(snapshot), "sources": sources, "world": world,
            "extras": extras, "record": record, "plan": plan, "rooms": rooms}


async def for_clip(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any],
                   storyboard_doc: dict[str, Any], frame: dict[str, Any], shot_id: str, *,
                   keyframe_fixes: bool) -> dict[str, Any]:
    """S4-4: the clip's contract, from the same readers as its keyframe's. ``{ok, facts, factsDigest, sources, world,
    extras, record, plan, rooms, findings}``. ``findings``: the clip holds when its keyframe has no contract, or one of
    other facts or instructions. Never raises: a read that fails holds the clip (nothing is assumed)."""
    from app.services import rc4_fact_gate as gate_service

    try:
        built, _refused = await gate_service.package(runs, project_id, run_id)
        rooms = await gate_service.approved_places(project_id)
        compiled = compile_now(direction_doc, storyboard_doc, frame, shot_id, built=built, rooms=rooms,
                               keyframe_fixes=keyframe_fixes)
        findings = contract.keyframe_findings(frame, facts_digest=compiled["factsDigest"], sources=compiled["sources"],
                                              shot_id=shot_id)
        return {"ok": True, **compiled, "findings": findings}
    except Exception as exc:  # noqa: BLE001 - fail closed: the clip holds, nothing is rendered
        from app.core import rc3_scene_graph as sg

        if isinstance(exc, sg.StampedGraphError):
            raise
        logger.warning(f"[RC4-CONTRACT] {shot_id}: the clip contract could not be compiled", exc_info=True)
        return {"ok": False, "findings": [_hold(
            contract.CONTRACT_UNAVAILABLE, "step5", shot_id,
            f"The render contract of {shot_id} could not be compiled for its clip ({type(exc).__name__}: {exc}); "
            "nothing was rendered.")]}


class RecompileUnavailableError(Exception):
    """The reads a recompile needs failed: nothing is written."""


async def recompile_plan(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any],
                         frame05: dict[str, Any], shot_id: str, *, keyframe_fixes: bool) -> dict[str, Any]:
    """S4-5: what 05's frame of ``shot_id`` loses when it is compiled again from the current Direction and the approved
    facts: ``{fields, removed}``. ``fields``: the new ``start_state``/``visual_instruction`` (only those that change).
    ``removed``: ``[{field, code, phrase, fact}]``, one per sentence a Step 5 hold of Slice 1–3 flags (first moment,
    door and object material), each field with the phrase its own finding quoted from it.

    Review H1: the contract's screening (a camera room, something out of view, a facing, a finish, hair) is never written
    into 05: those sentences are removed from each request at draw time and reported there, so a false match costs one
    request, never the stored storyboard. A start whose own first moment was wrong gets the shot's structured start in
    that sentence's place. Raises ``RecompileUnavailableError`` when a read fails (nothing is written)."""
    from app.core import rc3_shot_spec
    from app.core import rc4_direction_facts as direction_facts
    from app.core import rc4_fact_gate as gate
    from app.services import rc4_fact_gate as gate_service

    try:
        rooms = await gate_service.approved_places(project_id, strict=True)
        shot = gate._shot(direction_doc, shot_id)
        cues = gate_service._cues(direction_doc, shot_id)
        findings = [*direction_facts.first_moment(shot, shot_id, frame=frame05, cues=cues),
                    *direction_facts.pack_door_conflicts(direction_doc, shot_id, rooms, frame=frame05),
                    *direction_facts.object_conflicts(direction_doc, shot_id, rooms, frame=frame05)]
        names = [c.get("name") for c in (rc3_shot_spec.build(direction_doc, shot_id, set()) or {}).get("visibleCast")
                 or [] if c.get("name")]
    except Exception as exc:
        from app.core import rc3_scene_graph as sg

        if isinstance(exc, sg.StampedGraphError):
            raise RecompileUnavailableError(f"the shot's staged scene cannot be read: {exc}") from exc
        logger.warning(f"[RC4-CONTRACT] {shot_id}: the recompile reads failed", exc_info=True)
        raise RecompileUnavailableError(f"{type(exc).__name__}: {exc}") from exc
    removals: dict[str, list[str]] = {}
    removed: list[dict[str, Any]] = []
    replace: str | None = None
    for f in findings:
        if f.get("step") != "step5":
            continue
        pairs: list[tuple[str, str]] = []
        if f.get("code") == gate.FIRST_MOMENT and str(f.get("path") or "").startswith("storyboard.") and f.get("said"):
            field = f["path"].split(".", 1)[1]
            pairs.append((field, f["said"]))
            # re-review Low 1: every phrase of the field that shows the change's result, not only the first one found,
            # so one recompile is enough
            change = next((c for c in direction_facts.TRANSITIONS if c["id"] == f.get("change")), None)
            if change is not None:
                pairs += [(field, m.group(0).strip()) for m in change["result"].finditer(str(frame05.get(field) or ""))
                          if m.group(0).strip() and m.group(0).strip() != f["said"]]
        for x in f.get("fields") or []:  # a door: each storyboard field with its own phrase (review M5)
            if x.get("source") == "storyboard" and str(x.get("path") or "").startswith("storyboard.") and x.get("value"):
                pairs.append((x["path"].split(".", 1)[1], str(x["value"])))
        if f.get("code") == gate.OBJECT_CONFLICT and str(f.get("path") or "").startswith("storyboard."):
            m = re.search(r"\('([^']+)'\)", str(f.get("message") or ""))
            if m:
                pairs.append((f["path"].split(".", 1)[1], m.group(1)))
        for field, phrase in pairs:
            removals.setdefault(field, []).append(phrase)
            removed.append({"field": field, "code": f["code"], "phrase": phrase, "fact": f["message"]})
            if f.get("code") == gate.FIRST_MOMENT and field == "start_state" and replace is None:
                replace = phrase
    fallback = contract.start_sentence(shot, names, cues)
    new = contract.recompiled_frame(frame05, removals, fallback, replace=replace)
    fields = {k: v for k, v in new.items() if v != (frame05.get(k) or "")}
    return {"fields": fields, "removed": removed}
