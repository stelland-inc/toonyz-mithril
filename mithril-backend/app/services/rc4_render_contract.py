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


async def design_references(entries: list[dict[str, Any]], download: Any, room: int, shot_id: str
                            ) -> dict[str, Any]:
    """``{refs, bytes, findings, sent}`` for the design plan ``entries`` (``rc4_render_contract.design_plan``).

    - ``refs``: the reference entries to append (role ``sheet``: an item's design is shown as a sheet).
    - ``bytes``: the crops cut in memory, by their ``world://design/`` address.
    - ``findings``: the holds.
      - ``RC_OBJECT_REFERENCE_MISSING``: a required picture that cannot be read or cut.
      - ``RC_OBJECT_REFERENCE_STALE``: a required crop of a view of an earlier layout.
      - ``RC_REFERENCE_BUDGET``: more required pictures than ``room``.
    - ``sent``: ``{assetId: entry}`` for the contract.

    Optional pictures fill what room is left, largest first. Never raises: a failed read is a finding."""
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
    required = [e for e in sendable if e.get("required") and not e.get("reason")]
    if len(required) > max(room, 0):
        findings.append(_hold(contract.REFERENCE_BUDGET, "step4", shot_id,
                              f"{shot_id} shows {len(required)} key objects whose design pictures must be sent, and "
                              f"only {max(room, 0)} more pictures fit the image model. Frame the shot tighter at "
                              "Step 4.", objects=[e["label"] for e in required]))
    if findings:
        return {"refs": [], "bytes": {}, "findings": findings, "sent": {}}
    optional = [e for e in sendable if not e.get("required") and not e.get("reason")]
    chosen = required + optional[:max(room - len(required), 0)]
    refs: list[dict[str, Any]] = []
    inline: dict[str, bytes] = {}
    sent: dict[str, dict[str, Any]] = {}
    images: dict[str, Any] = {}
    for e in chosen:
        asset = f"{contract.DESIGN_PREFIX}{e['objectId']}"
        if e["kind"] == "picture":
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


async def for_clip(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any],
                   storyboard_doc: dict[str, Any], frame: dict[str, Any], shot_id: str, *,
                   keyframe_fixes: bool) -> dict[str, Any]:
    """S4-4: the clip's contract, from the same readers as its keyframe's. ``{ok, facts, factsDigest, sources, world,
    extras, record, plan, rooms, findings}``. ``findings``: the clip holds when its keyframe has no contract, or one of
    other facts or instructions. Never raises: a read that fails holds the clip (nothing is assumed)."""
    from app.core import rc3_direction, rc3_handoff_carry
    from app.core import rc3_world_model as wm
    from app.core import rc4_fact_gate as gate
    from app.services import rc3_world_model as world_service
    from app.services import rc4_fact_gate as gate_service

    try:
        built, _refused = await gate_service.package(runs, project_id, run_id)
        rooms = await gate_service.approved_places(project_id)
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
        world = wm.world_block(record, plan)
        aspect = world_service._aspect(frame.get("aspectRatio"))
        extras = contract.extras_line(contract.picture_extras(record, plan, aspect))
        stand = ((direction_doc.get("viewpoints") or {}).get(shot_id) or {}).get("stand")
        snapshot = contract.facts(record, plan, rooms, world_text=world, stand=stand)
        sources = contract.sources_digest(frame05, rc3_direction.shot_text(direction_doc.get("direction") or {},
                                                                            shot_id),
                                          (direction_doc.get("viewpoints") or {}).get(shot_id))
        facts_digest = contract.digest(snapshot)
        findings = contract.keyframe_findings(frame, facts_digest=facts_digest, sources=sources, shot_id=shot_id)
        return {"ok": True, "facts": snapshot, "factsDigest": facts_digest, "sources": sources, "world": world,
                "extras": extras, "record": record, "plan": plan, "rooms": rooms, "findings": findings}
    except Exception as exc:  # noqa: BLE001 - fail closed: the clip holds, nothing is rendered
        from app.core import rc3_scene_graph as sg

        if isinstance(exc, sg.StampedGraphError):
            raise
        logger.warning(f"[RC4-CONTRACT] {shot_id}: the clip contract could not be compiled", exc_info=True)
        return {"ok": False, "findings": [_hold(
            contract.KEYFRAME_STALE, "step5", shot_id,
            f"The render contract of {shot_id} could not be compiled for its clip ({type(exc).__name__}: {exc}); "
            "nothing was rendered.")]}


async def recompile_plan(runs: Any, project_id: str, run_id: str, direction_doc: dict[str, Any],
                         frame05: dict[str, Any], shot_id: str, *, keyframe_fixes: bool) -> dict[str, Any]:
    """S4-5: what 05's frame of ``shot_id`` loses when it is compiled again from the current Direction and the approved
    facts: ``{fields, removed}``. ``fields``: the new ``start_state``/``visual_instruction`` (only those that change).
    ``removed``: ``[{field, code, sentence|phrase, fact}]``, each flagged sentence:

    - by Slice 3's Step 5 detectors (first moment, door and object material);
    - by the contract's screening against the solved layout, when the shot's approved layout can be planned.

    An emptied start gets the structured start of the shot's change. Raises nothing: an unreadable layout screens with
    the Slice 3 detectors alone."""
    from app.core import rc3_handoff_carry, rc3_shot_spec
    from app.core import rc4_direction_facts as direction_facts
    from app.core import rc4_fact_gate as gate
    from app.services import rc3_world_model as world_service
    from app.services import rc4_fact_gate as gate_service

    rooms = await gate_service.approved_places(project_id)
    shot = gate._shot(direction_doc, shot_id)
    cues = gate_service._cues(direction_doc, shot_id)
    removals: dict[str, list[str]] = {}
    removed: list[dict[str, Any]] = []

    def flag(field: str, phrase: str, code: str, fact: str) -> None:
        removals.setdefault(field, []).append(phrase)
        removed.append({"field": field, "code": code, "phrase": phrase, "fact": fact})

    for f in [*direction_facts.first_moment(shot, shot_id, frame=frame05, cues=cues),
              *direction_facts.pack_door_conflicts(direction_doc, shot_id, rooms, frame=frame05),
              *direction_facts.object_conflicts(direction_doc, shot_id, rooms, frame=frame05)]:
        if f.get("step") != "step5":
            continue
        paths = [f.get("path")] + [x.get("path") for x in f.get("fields") or [] if x.get("source") == "storyboard"]
        phrase = f.get("said") or next((x.get("value") for x in f.get("fields") or []
                                        if x.get("source") == "storyboard"), None)
        if not phrase:
            m = re.search(r"\('([^']+)'\)", str(f.get("message") or ""))
            phrase = m.group(1) if m else None
        for path in [p for p in paths if isinstance(p, str) and p.startswith("storyboard.")]:
            if phrase:
                flag(path.split(".", 1)[1], phrase, f["code"], f["message"])
    try:
        built, _refused = await gate_service.package(runs, project_id, run_id)
        record = gate_service.place_world(rooms, gate._place_ids(direction_doc, shot_id, frame05),
                                          gate_service.shot_heights(built, direction_doc, shot_id))
        planned = world_service.plan_only(direction_doc, shot_id, record, rc3_handoff_carry.facts_for_shot(
            direction_doc, shot_id, first_frame=keyframe_fixes), None) if record is not None else {"ok": False}
    except Exception:  # noqa: BLE001 - screened with the Slice 3 detectors alone
        logger.warning(f"[RC4-CONTRACT] {shot_id}: no layout to screen 05 against", exc_info=True)
        planned = {"ok": False}
    if planned.get("ok"):
        for field in ("start_state", "visual_instruction"):
            screened = contract.screen(frame05.get(field), record=record, plan=planned["plan"], rooms=rooms,
                                       finishes=contract.finish_words(record, rooms), field=field,
                                       aspect=16 / 9)
            for r in screened["removed"]:
                flag(field, r["sentence"], r["code"], r["fact"])
    names = [c.get("name") for c in (rc3_shot_spec.build(direction_doc, shot_id, set()) or {}).get("visibleCast") or []
             if c.get("name")]
    fallback = contract.start_sentence(shot, names, cues)
    replace = any(r["field"] == "start_state" and r["code"] == gate.FIRST_MOMENT for r in removed)
    new = contract.recompiled_frame(frame05, removals, fallback, replace_start=replace)
    fields = {k: v for k, v in new.items() if v != (frame05.get(k) or "")}
    return {"fields": fields, "removed": removed}
