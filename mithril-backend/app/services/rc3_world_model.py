"""The keyframe's side of the world model (``rc3_world_model_enabled``): read the place's record, plan the shot
(``app.core.rc3_world_model``), and turn the plan into references and text. Fail-open: any fault, a missing or
unapproved record, or a shot the record cannot place returns a result with ``ok`` False and the request stays as it
was (the reason is recorded on the frame)."""

from __future__ import annotations

import copy
import io
import json
import logging
import math
import re
import threading
from collections import OrderedDict
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import (
    rc3_step4_words,
    rc3_world_guide,
    rc4_approved_picture,
    rc4_background,
    rc4_door_in_picture,
    rc4_shot_agreement,
    rc4_unseen_face,
)
from app.core import rc3_world_model as wm
from app.core.rc3_handoff_carry import SIDE

logger = logging.getLogger(__name__)

WORLD_ASSET = "WORLD:"  # asset IDs of the references made here (``WORLD:<place>:<what>``)
INLINE = "world://"  # their imageRef: bytes made here, never downloaded


def _aspect(aspect_ratio: Any) -> float:
    try:
        w, h = (float(x) for x in str(aspect_ratio or "16:9").split(":"))
        return w / h if h else 16 / 9
    except ValueError:
        return 16 / 9


def _size(aspect: float) -> tuple[int, int]:
    return (1280, max(1, round(1280 / aspect)))


async def record_for(runs: Any, project_id: str, asset_ids: list[Any]) -> dict[str, Any] | None:
    """The first approved world record among the shot's backgrounds, or None."""
    for asset_id in asset_ids or []:
        if not str(asset_id).startswith("BG:"):
            continue
        record = await runs.get_world_record(project_id, str(asset_id))
        if record and (_plan_on() or not wm.planned(record)):
            return await with_cast(project_id, record)
    return None


async def with_cast(project_id: str, record: dict[str, Any]) -> dict[str, Any]:
    """A planned place with how tall its people are: every reader (the drawing, the storyboard's words, the gate) then
    solves the same camera."""
    if not wm.planned(record):
        return record
    from app.services import rc3_place_plan  # noqa: PLC0415 - it reads the cards

    return await rc3_place_plan.with_cast(project_id, record)


def _plan_on() -> bool:
    from app.config import get_settings  # noqa: PLC0415

    return get_settings().rc3_place_plan_enabled


def as_said(record: dict[str, Any], direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any]:
    """``record`` with how far the shot's own words have its door open (``wm.half_open``), and with the things marked that its approved
    picture is not to show (``rc4_approved_picture.without_alone``); a place nobody planned: as it is."""
    picture = rc4_approved_picture.of(direction_doc, shot_id)
    if picture and picture.get("carried") and wm.planned(record):
        record = rc4_approved_picture.without_carried(record, picture)
    if picture and wm.planned(record):
        record = rc4_approved_picture.without_hidden(record, direction_doc, shot_id, picture)
    if picture and picture["restingOn"] and wm.planned(record):
        record = rc4_approved_picture.without_alone(record, picture, rc3_step4_words.named(rc3_step4_words.shot_of(direction_doc, shot_id), record))
    if not wm.planned(record) or not (picture["halfOpen"] if picture else rc3_step4_words.half_open(rc3_step4_words.shot_of(direction_doc, shot_id))):
        return record
    inputs = wm.shot_inputs(direction_doc, shot_id, None)
    return wm.half_open(record, inputs) if inputs else record


OPENING_NAMES = 2.7  # how many times more a thing of the approved opening counts than one the words of a Direction name anywhere
_PLANS: OrderedDict[str, dict[str, Any]] = OrderedDict()  # the last plans solved, by all they were solved from
_PLANS_KEPT = 64
# The shadow shot record (rc4_shot_record_v2) plans in a worker thread beside the event loop: the cache's own steps are
# held one at a time, never the solving itself.
_PLANS_LOCK = threading.Lock()


def _solved(record: dict[str, Any], inputs: dict[str, Any], aspect: float, previous: dict[str, Any] | None, **how: Any) -> dict[str, Any]:
    """``wm.shot_plan``, solved once for the same input: one drawing plans its shot, the one before and both neighbours several
    times over, and a shot with a foot in a door took more than a minute. A copy each time: a caller may change it."""
    before = {k: (previous or {}).get(k) for k in ("ok", "record", "placed", "axis", "side", "inDoorway", "shotId")}
    key = json.dumps([id(wm.shot_plan), record, inputs, aspect, before, ((previous or {}).get("camera") or {}).get("room"), how],
                     sort_keys=True, ensure_ascii=False, default=lambda x: sorted(x) if isinstance(x, set | frozenset) else str(x))
    with _PLANS_LOCK:
        kept = _PLANS.get(key)
        if kept is not None:
            _PLANS.move_to_end(key)
    if kept is None:
        kept = wm.shot_plan(record, inputs, aspect, previous, **how)
        with _PLANS_LOCK:
            _PLANS[key] = kept
            _PLANS.move_to_end(key)
            while len(_PLANS) > _PLANS_KEPT:
                _PLANS.popitem(last=False)
    return copy.deepcopy(kept)


def _plan_shot(record: dict[str, Any], direction_doc: dict[str, Any], shot_id: str, aspect: float,
               handoff: dict[str, Any] | None, previous: dict[str, Any] | None,
               back_to: dict[str, Any] | None = None) -> dict[str, Any]:
    inputs = wm.shot_inputs(direction_doc, shot_id, handoff)
    if inputs is None:
        return {"ok": False, "reason": "WORLD_NO_STAGING", "shotId": shot_id}
    record = as_said(record, direction_doc, shot_id)
    if wm.planned(record):  # owner, 2026-12-19: the picture the approved Direction's own words describe
        shot, picture = rc3_step4_words.shot_of(direction_doc, shot_id), rc4_approved_picture.of(direction_doc, shot_id)
        hints = rc3_step4_words.camera_hints(shot)
        inputs = {**inputs, "doors": inputs.get("doors") or {} if picture else rc3_step4_words.doors(shot, record, inputs.get("doors") or {}),
                  "named": rc3_step4_words.named(rc3_step4_words.without_measures(shot) if picture else shot, record),
                  # stage 5: who is in a doorway, and the camera's side of it once Direction gives it, are approved data
                  **{k: v for k, v in hints.items() if not picture or not (k == "doorway" or (k == "leafFrom" and picture["cameraTold"]))}}
        if names := direction_doc.get(rc4_shot_agreement.SAID_NAMES):
            people = rc4_shot_agreement.people_of(direction_doc, shot_id, names)
            if not picture:
                inputs["stands"] = rc4_shot_agreement.stands_by(shot, record, people)
            if above := rc4_unseen_face.cut_above(shot, people):
                inputs["cutAbove"] = above
        if picture:
            inputs["approved"] = {"doorways": {e: p["doorway"] for e, p in picture["people"].items() if p["doorway"]},
                                  **({"touching": [list(pair) for pair in picture["touching"]]} if picture["touching"] else {}),
                                  **({"cameraRoom": picture["cameraPlace"]} if picture.get("cameraPlace") else {})}
            # what the approved opening shows is part of the picture, not a wish: "the closed door behind him", "the mat in the foreground"
            inputs["named"] = {k: {**v, "weight": OPENING_NAMES} if v["first"] else v for k, v in inputs["named"].items()}
            if held := rc4_approved_picture.held_things(picture):
                inputs["approved"]["held"] = sorted(held)
            if things := rc4_approved_picture.stands_at(picture, record):
                inputs["approved"].update(things=things, stayed=sorted(e for e, t in things.items() if t not in {
                    x["id"] for x in picture["holding"].get(e) or []}))
        if picture["touching"] if picture else rc3_step4_words.touching(shot):
            inputs["together"] = True
    limit = pitch_limit(inputs)
    how = {**({"max_down": limit} if limit is not None else {}), **({"back_to": back_to} if back_to else {})}
    if (inputs.get("approved") or {}).get("things"):
        plan, inputs = _at_their_things(record, inputs, aspect, previous, how)
    else:
        plan = _solved(record, inputs, aspect, previous, **how)
    if plan.get("ok") and wm.planned(record) and inputs.get("together") and not plan.get("together"):
        plan["guide"] = False  # the sketch stands two people apart who are in each other's arms
    if plan.get("ok") and wm.planned(record) and _door_in_picture_on():
        # P3, 2026-12-20: a door the shot is about is in its first picture, so the video model never draws one of its own
        plan = rc4_door_in_picture.keep_in_view(record, direction_doc, shot_id, plan, lambda ids: _solved(
            record, {**inputs, "outOfDoorway": ids, "named": {**(inputs.get("named") or {}), **{
                i: {"side": None, "first": True} for i in ids}}}, aspect, previous,
            **({"max_down": limit} if limit is not None else {}), **({"back_to": back_to} if back_to else {})))
    return plan


def _at_their_things(record: dict[str, Any], inputs: dict[str, Any], aspect: float, previous: dict[str, Any] | None,
                     how: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """The plan with everybody beside the thing they touch (``rc4_approved_picture.stands_at``), and the inputs it was solved with. The
    side of it they were at in the shot before, unless another shows more of what staging has; with no such shot, the side that shows most.
    Who only stayed there from an earlier picture (``stayed``) does so where all staging has is shown, or more of it than any other way;
    and everybody is at the spot of their zone, as they would stand without it, only where that shows more of what staging has."""
    approved = inputs["approved"]
    things, stayed, before = approved["things"], set(approved.get("stayed") or []), (previous or {}).get("atThings") or {}
    was = {e: [q["x"], q["y"]] for e, t in things.items() if (before.get("things") or {}).get(e) == t and (q := previous["placed"].get(e))}
    rest = {k: v for k, v in approved.items() if k not in ("things", "stayed")}

    def solved(at: dict[str, str], way: int = 0) -> tuple[dict[str, Any], dict[str, Any]]:
        asked = {**inputs, "approved": {**rest, **({"things": at, "way": way, "was": {e: p for e, p in was.items() if e in at}} if at else {})}}
        return _solved(record, asked, aspect, previous, **how), asked

    def wrong(found: tuple[dict[str, Any], dict[str, Any]]) -> tuple[float, float]:
        return _wrong(record, inputs, found[0], set(things.values()), aspect)

    def staged(found: tuple[dict[str, Any], dict[str, Any]]) -> float:
        return wrong(found)[0]
    own = {e: t for e, t in things.items() if e not in stayed}
    there = [solved(things)] if stayed else []
    if there and not staged(there[0]):
        return there[0]
    tried = []
    if own:
        cost: Any = staged if set(own) & set(was) else wrong
        best = solved(own)
        for n in range(1, (best[0].get("atThings") or {}).get("sides") or 0):
            if any(wrong(best)) if cost is wrong else staged(best):
                best = min(best, solved(own, n), key=cost)
        if not staged(best) or not (stayed or best[0].get("atThings") or not best[0].get("ok")):
            return best
        tried.append(best)
    return min([*tried, solved({}), *there], key=staged)


def _wrong(record: dict[str, Any], inputs: dict[str, Any], plan: dict[str, Any], held: set[str], aspect: float) -> tuple[float, float]:
    """``(what staging asks for and the plan does not show, what the words name and it does not show)``. That somebody stands elsewhere
    than in the shot before is no fault here, and what is in somebody's hands (``held``) is drawn there."""
    if not plan.get("ok"):
        return math.inf, math.inf
    return (len([f for f in plan["findings"] if f["code"] not in (wm.MOVED, wm.NO_PICTURE)]) + len(plan["camera"].get("notes") or []),
            wm._unnamed_cost(record, plan["camera"], {k: v for k, v in (inputs.get("named") or {}).items() if k not in held}, plan["doors"], aspect))


def _door_in_picture_on() -> bool:
    from app.config import get_settings  # noqa: PLC0415

    return get_settings().rc4_door_in_picture_enabled


def comes_back_to(direction_doc: dict[str, Any], shot_id: str, record: dict[str, Any] | None = None) -> str | None:
    """The earlier shot whose view ``shot_id`` comes back to (``rc3_world_model.comes_back_to``), or None: with
    ``rc4_clip_joins_enabled`` off, and in a place nobody planned."""
    from app.config import get_settings  # noqa: PLC0415
    from app.core import rc3_handoff_carry  # noqa: PLC0415

    if not get_settings().rc4_clip_joins_enabled or (record is not None and not wm.planned(record)):
        return None
    if not sg.graph_is_current(direction_doc):
        return None
    return wm.comes_back_to(direction_doc.get("direction"), shot_id, lambda s: wm.shot_inputs(
        direction_doc, s, rc3_handoff_carry.facts_for_shot(direction_doc, s, first_frame=True)))


def _in_order(record: dict[str, Any], direction_doc: dict[str, Any], shot_id: str, aspect: float,
              handoff: dict[str, Any] | None) -> tuple[dict[str, Any], dict[str, Any] | None, str | None]:
    """``(plan, the plan of the shot before, its ID)``: the one way a shot is planned, for the drawing, the gate and the clip."""
    from app.core import rc3_handoff_carry  # noqa: PLC0415

    def first(shot: str, previous: dict[str, Any] | None = None) -> dict[str, Any]:
        return _plan_shot(record, direction_doc, shot, aspect,
                          rc3_handoff_carry.facts_for_shot(direction_doc, shot, first_frame=True), previous)

    direction = direction_doc.get("direction")
    before = wm.chain_previous(direction, shot_id)
    previous = first(before) if before else None
    plan = _plan_shot(record, direction_doc, shot_id, aspect, handoff, previous)
    view = comes_back_to(direction_doc, shot_id, record) if plan.get("ok") else None
    if view:
        # The first of its kind comes back to none itself, so it is planned as it was drawn.
        earlier = wm.chain_previous(direction, view)
        plan = wm.same_view(plan, first(view, first(earlier) if earlier else None), lambda camera: _plan_shot(
            record, direction_doc, shot_id, aspect, handoff, previous, camera))
    if plan.get("ok") and _details_on(record):
        # All that really shows through each doorway, for the request's words and the check (``rc4_background``).
        record = as_said(record, direction_doc, shot_id)
        plan = {**plan, "gaps": rc4_background.gaps(record, plan, aspect)}
        plan["questions"] = wm.asked(record, plan)
    return plan, previous, before


def plan_for(record: dict[str, Any] | None, direction_doc: dict[str, Any], shot_id: str, handoff: dict[str, Any] | None,
             aspect_ratio: Any = None) -> dict[str, Any] | None:
    """The plan ``prepare`` solves for one shot (``_in_order``), without its pictures or request text: for the shadow shot
    record (``rc4_shot_record_v2``), which reads what the keyframe would be drawn from. None without an approved record;
    never raises: a plan that cannot be made is ``{"ok": False, "reason"}``."""
    if record is None or record.get("status") != "approved":
        return None
    try:
        plan, _, _ = _in_order(record, direction_doc, shot_id, _aspect(aspect_ratio), handoff)
        return plan
    except Exception as exc:  # noqa: BLE001 - shadow only: the record says it could not be planned
        logger.warning(f"[RC3-WORLD] {shot_id}: shadow plan failed", exc_info=True)
        return {"ok": False, "reason": f"{type(exc).__name__}"}


def _details_on(record: dict[str, Any]) -> bool:
    from app.config import get_settings  # noqa: PLC0415

    return bool(get_settings().rc4_clip_joins_enabled) and wm.planned(record)


def background_questions(direction_doc: dict[str, Any], record: dict[str, Any], plan: dict[str, Any], earlier: str | None,
                         aspect_ratio: Any, shot_id: str | None = None) -> list[dict[str, Any]]:
    """What the check asks about the background thing by thing (``rc4_background.questions``): ``earlier`` is the shot whose
    picture goes to the check beside this one, or None. [] with ``rc4_clip_joins_enabled`` off. Never raises."""
    from app.core import rc3_handoff_carry  # noqa: PLC0415

    if not _details_on(record):
        return []
    try:
        then = plan_only(direction_doc, earlier, rc4_approved_picture.whole(record), rc3_handoff_carry.facts_for_shot(
            direction_doc, earlier, first_frame=True), aspect_ratio) if earlier else {}
        return rc4_background.questions(as_said(record, direction_doc, shot_id) if shot_id else record, plan, then.get("plan"))
    except Exception:  # noqa: BLE001 - the picture is drawn and paid for; the check only asks less
        logger.warning("[RC3-WORLD] the background could not be asked about", exc_info=True)
        return []


def pitch_limit(inputs: dict[str, Any]) -> float | None:
    """Fact authority Slice 5 (S5-2, ``rc4_visual_facts_enabled`` with the fact gate and the render contract): the
    steepest downward pitch the solver may use for this shot (``rc4_visual_facts.max_down``), or None with the switches
    off. Every plan goes through ``_plan_shot`` (the keyframe, the gate, the clip), so they all solve the same camera."""
    from app.config import get_settings  # noqa: PLC0415
    from app.core import rc4_visual_facts  # noqa: PLC0415

    settings = get_settings()
    if not (settings.rc4_visual_facts_enabled and settings.rc4_fact_gate_enabled
            and settings.rc4_render_contract_enabled):
        return None
    return rc4_visual_facts.max_down((inputs.get("camera") or {}).get("angle"))


def plan_only(direction_doc: dict[str, Any], shot_id: str, record: dict[str, Any], handoff: dict[str, Any] | None,
              aspect_ratio: Any) -> dict[str, Any]:
    """Fact authority (review H4): the shot planned in ``record`` as ``prepare`` plans it, without its references (no
    download, nothing made): ``{ok, plan, trace}``. Never raises (a failure is ``WORLD_ERROR``)."""
    try:
        plan, _, _ = _in_order(record, direction_doc, shot_id, _aspect(aspect_ratio), handoff)
        if not plan.get("ok"):
            return {"ok": False, "trace": {"ok": False, "reason": plan.get("reason"),
                                           **({"unplaced": plan["unplaced"]} if plan.get("unplaced") else {})}}
        return {"ok": True, "plan": plan, "trace": {"ok": True}}
    except sg.StampedGraphError:
        raise
    except Exception as exc:  # noqa: BLE001 - the gate holds a shot it could not plan (WORLD_ERROR, Step 3)
        logger.warning(f"[RC3-WORLD] {shot_id}: planning failed", exc_info=True)
        return {"ok": False, "trace": {"ok": False, "reason": "WORLD_ERROR", "error": f"{type(exc).__name__}: {exc}"}}


MOVED_CAMERA, TURNED_CAMERA = 0.3, 6.0  # metres, degrees: a picture taken from farther off than this shows another layout


def drawn_as_planned(direction_doc: dict[str, Any], record: dict[str, Any] | None, frame: dict[str, Any] | None, shot_id: str,
                     aspect_ratio: Any) -> bool:
    """Whether a neighbouring picture was taken where that shot's camera stands now. A picture from an older plan shows the
    things of the place elsewhere, and the new one was drawn after it instead of after its own sketch (the meadow's bench,
    shots 1-2 to 1-4, 2026-12-20). A place nobody planned, another place, or a picture that does not say: as before."""
    then = (frame or {}).get("worldModel") or {}
    was = then.get("camera") or {}
    if not record or not wm.planned(record) or not then.get("ok") or (then.get("record") or {}).get("placeKey") != record.get("placeKey") \
            or any(was.get(k) is None for k in ("x", "y", "z", "yaw")):
        return True
    from app.core import rc3_handoff_carry  # noqa: PLC0415

    plain = {**rc4_approved_picture.whole(record), "openings": [{k: v for k, v in o.items() if k != "ajarAngle"} for o in record.get("openings") or []]}
    made = plan_only(direction_doc, shot_id, plain, rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=True), aspect_ratio)
    if not made["ok"]:
        return True
    if made["plan"].get("guide") and isinstance(then.get("references"), list) and not any(
            str(r.get("assetId") if isinstance(r, dict) else r).endswith(":guide") for r in then["references"]):
        return False  # drawn without the sketch it would have now: nothing held its layout to the camera's (shot 1-3)
    now = made["plan"]["camera"]
    return (max(abs(now[k] - was[k]) for k in ("x", "y", "z")) <= MOVED_CAMERA
            and abs((now["yaw"] - was["yaw"] + 180) % 360 - 180) <= TURNED_CAMERA)


SAME_FRAMING, SAME_TURN = 1.3, 20.0  # how much wider or tighter, and how many degrees: still about the same picture


def framed_alike(plan: dict[str, Any] | None, frame: dict[str, Any] | None) -> bool:
    """Whether a neighbouring picture may go with a request that has its own layout sketch: only when it was taken about as
    wide and the same way. Shot 1-4 was sent the close-up before it, and came out as that close-up, with the bench where
    that one had it, and not as its own wider sketch (2026-12-20). What the neighbour says stays in the text."""
    now, was = (plan or {}).get("camera") or {}, ((frame or {}).get("worldModel") or {}).get("camera") or {}
    if not (plan or {}).get("guide") or any(not c.get(k) for c in (now, was) for k in ("distance", "hfov")) or was.get("yaw") is None:
        return True
    wide = [c["distance"] * math.tan(math.radians(c["hfov"]) / 2) for c in (now, was)]
    return (now.get("room") == was.get("room") and max(wide) <= SAME_FRAMING * min(wide)
            and abs((now["yaw"] - was["yaw"] + 180) % 360 - 180) <= SAME_TURN)


async def camera_facts(runs: Any, project_id: str, direction_doc: dict[str, Any], script: dict[str, Any] | None,
                       facts: list[dict[str, Any]], aspect_ratio: Any) -> list[dict[str, Any]]:
    """The shots' facts with ``camera_place`` (``rc3_world_model.camera_words``) at each planned place, so the frame's
    text and its drawing speak of one camera: 05 wrote "inside the front door" for a frame whose plan looked in from the
    corridor, and the picture followed the words (paid test 2026-12-19, S04_SH02). A shot without a plan is as given."""
    scenes = {s.get("scene_id"): s.get("location_ref") for s in (script or {}).get("scenes") or [] if isinstance(s, dict)}
    places = {s.get("shot_id"): scenes.get(s.get("scene_id"))
              for s in (direction_doc.get("direction") or {}).get("shots") or [] if isinstance(s, dict)}
    from app.core import rc3_handoff_carry  # noqa: PLC0415

    records: dict[Any, dict[str, Any] | None] = {}
    out = []
    for entry in facts:
        shot_id = entry.get("shot_id")
        place = places.get(shot_id)
        if place and place not in records:
            records[place] = await record_for(runs, project_id, [f"BG:{place}"])
        record = records.get(place)
        if record and wm.planned(record):
            made = plan_only(direction_doc, shot_id, record,
                             rc3_handoff_carry.facts_for_shot(direction_doc, shot_id, first_frame=True), aspect_ratio)
            if made["ok"]:
                entry = {**entry, "camera_place": wm.camera_words(record, made["plan"])}
        out.append(entry)
    return out


async def prepare(runs: Any, project_id: str, direction_doc: dict[str, Any], shot_id: str,
                  asset_ids: list[Any], references: list[dict[str, Any]], handoff: dict[str, Any] | None,
                  aspect_ratio: Any, download: Any, *, guide: bool,
                  record: dict[str, Any] | None = None, guide_early: bool = False) -> dict[str, Any]:
    """The shot's world result: ``{ok, plan, refs, bytes, text, previousLabel, questions, trace}``. ``references``:
    the request's references so far (the place's pinned picture is taken from them, so a redrawn background is never
    mistaken for the one the record was measured on). ``download``: the handler's image download. Never raises."""
    try:
        # Fact authority, Slice 2 (D5): with the fact gate the record is built from the approved place packs and given
        # here; the prototype's own store is never read then.
        record = record if record is not None else await record_for(runs, project_id, asset_ids)
        if record is None:
            return {"ok": False, "trace": {"ok": False, "reason": wm.NO_RECORD}}
        if record.get("status") != "approved":
            return {"ok": False, "trace": {"ok": False, "reason": wm.NOT_APPROVED,
                                           "record": wm._record_id(record)}}
        aspect = _aspect(aspect_ratio)
        plan, previous, before = _in_order(record, direction_doc, shot_id, aspect, handoff)
        if not plan.get("ok"):
            return {"ok": False, "trace": {"ok": False, "reason": plan.get("reason"), "record": wm._record_id(record),
                                           **({"unplaced": plan["unplaced"]} if plan.get("unplaced") else {})}}
        record = as_said(record, direction_doc, shot_id)
        refs, inline = await _references(record, plan, references, download, aspect, guide, guide_early,
                                         **({"sources": direction_doc.get("assetSources") or {}}
                                            if wm.planned(record) else {}), approved=rc4_approved_picture.of(direction_doc, shot_id) is not None)
        trace = {
            "ok": True, "record": plan["record"], "camera": {k: plan["camera"][k] for k in
                                                             ("room", "x", "y", "z", "yaw", "hfov", "pitch", "distance")},
            "inView": [it["id"] for it in plan["view"]["items"]], "rooms": plan["view"]["rooms"],
            "references": [{"assetId": r["assetId"], "name": r["name"]} for r in refs],
            "missing": plan["references"]["missing"], "findings": plan["findings"],
            "previous": before, "previousLabelled": bool(wm.previous_label(plan, previous)),
            "scale": plan["scale"],
            **({"sameViewAs": plan["sameViewAs"]} if plan.get("sameViewAs") else {}),
        }
        return {"ok": True, "plan": plan, "refs": refs, "bytes": inline, "text": wm.world_block(record, plan),
                "previousLabel": wm.previous_label(plan, previous), "questions": plan["questions"], "trace": trace,
                **({"planned": True, "planRecord": record,
                    "looksAt": wm.looks_at(record, plan["placed"], wm.shot_inputs(direction_doc, shot_id, handoff) or {})}
                   if wm.planned(record) else {})}
    except sg.StampedGraphError:
        raise  # a stamped state that cannot be read fails the frame, as every stamped read does (P4-C-2)
    except Exception as exc:  # noqa: BLE001 - fail-open: the request stays as it was
        logger.warning(f"[RC3-WORLD] {shot_id}: world model failed, drawn without it", exc_info=True)
        return {"ok": False, "trace": {"ok": False, "reason": "WORLD_ERROR", "error": f"{type(exc).__name__}: {exc}"}}


async def _references(record: dict[str, Any], plan: dict[str, Any], references: list[dict[str, Any]], download: Any,
                      aspect: float, guide: bool, guide_early: bool = False,
                      sources: dict[str, Any] | None = None, approved: bool = False) -> tuple[list[dict[str, Any]], dict[str, bytes]]:
    """The environment references for the plan: the whole room picture (the pinned one, by reference), or crops cut
    from it, and the layout guide. A picture whose pinned image is not the one the record was measured on gives no
    whole picture and no crop (``WORLD_PICTURE_STALE`` in the plan's findings). ``sources`` (a planned record only; the
    direction's ``assetSources``): the looks no picture of the record gives (``_own_looks``)."""
    from PIL import Image  # noqa: PLC0415

    place = str(record.get("placeKey") or "")
    rooms = wm._rooms(record)
    out: list[dict[str, Any]] = []
    inline: dict[str, bytes] = {}
    pictures = {p["pictureId"]: p for p in record.get("pictures") or []}

    def pinned(pic: dict[str, Any]) -> dict[str, Any] | None:
        if not pic.get("assetId") and pic.get("imageRef"):
            # A picture that is no sheet of the place (a corridor drawn for the record): referenced by its own URL.
            return {"assetId": f"{WORLD_ASSET}{place}:{pic['pictureId']}", "role": "background",
                    "imageRef": pic["imageRef"], "world": "picture"}
        ref = next((r for r in references if r.get("role") == "background" and r.get("assetId") == pic.get("assetId")),
                   None)
        if ref is None or not str(ref.get("imageRef") or "").endswith(str(pic.get("imageKey") or "\0")):
            plan["findings"].append({"code": wm.PICTURE_STALE, "pictureId": pic["pictureId"]})
            return None
        return ref

    whole = plan["references"]["whole"]
    if whole:
        pic = pictures[whole["pictureId"]]
        ref = pinned(pic)
        if ref:
            label = rooms.get(pic["room"], {}).get("label") or pic["room"]
            out.append({**ref, "name": f"the {label} seen from a similar direction: how it looks (the camera and the "
                                       "layout come from WORLD)"})
    look = plan["references"].get("look")
    if look:
        pic = pictures[look["pictureId"]]
        ref = pinned(pic)
        if ref:
            label = rooms.get(pic["room"], {}).get("label") or pic["room"]
            out.append({**ref, "name": f"how the {label} looks around the camera: only its walls, floor, ceiling and "
                                       "light, never its framing", "world": "look"})
    beyond = plan["references"].get("beyond")
    across = wm.across(record, plan)
    entered = wm.in_doorway(record, plan)
    cuts = {pictures[c["pictureId"]].get("room") for c in plan["references"]["crops"]}
    if not entered and across and beyond and across in cuts:
        # A planned place: the whole room's picture put its desk and window on this side of the door (S04_SH02, drawn
        # wrong three times of four). What shows of it goes as cuts, and WORLD says what it is made of.
        beyond = None
        # ... and one cut more than where that picture is sent: the wardrobe behind her had none, and was drawn as a wall
        # of doors (S03_SH06, 2026-12-20)
        have = plan["references"]["crops"]
        plan["references"]["crops"] = have + [c for c in wm.choose_references(record, plan["camera"], plan["view"], aspect, 3)["crops"]
                                              if c["id"] not in {h["id"] for h in have} | set(plan.get("hiddenBy") or {})][:1]
    if beyond:
        pic = pictures[beyond["pictureId"]]
        ref = pinned(pic)
        if ref:
            label = rooms.get(beyond["room"], {}).get("label") or beyond["room"]
            # Story-world audit (2026-12-17): taken from inside that room, it shows things this camera cannot see
            # (a bed copied through the front door); WORLD says what of the room shows through the doorway.
            out.append({**ref, "name": f"how the {label} looks: only its walls, floor, light and things, never this frame's "
                                       "camera or layout (WORLD gives those)"} if entered else
                       {**ref, "name": f"the {label} beyond the open doorway, seen from this side: only how it looks "
                                       "(walls, floor, light), never the camera or the layout of this frame, nor which "
                                       "of its things show through the doorway: WORLD says that",
                        "world": "beyond"})
    if sources is not None and not entered:
        out += _own_looks(record, plan, references, sources)
    elif sources is not None and approved and entered in plan["references"]["missing"]:
        # that room fills the frame, and its picture was not sent: "has no picture: keep it plain" (free replay ko_a S02_SH06, 2026-12-29)
        plan["references"]["missing"] = [entered]
        out += _own_looks(record, plan, references, sources, near=False)
    if plan.get("turnedDoors"):
        out = [await _no_wrong_side(record, plan, ref, download, aspect, inline) for ref in out]
    # Shot 3-1 (2026-12-20): a thing of which a doorway shows the plain end only was drawn as its picture has it.
    ends = {t["id"] for gap in plan.get("gaps") or [] for t in gap.get("things") or [] if t.get("endOnly")}
    images: dict[str, Any] = {}
    for crop in plan["references"]["crops"]:
        if entered and pictures[crop["pictureId"]].get("room") != entered:
            continue  # the doorway's near side is not in the frame
        pic = pictures[crop["pictureId"]]
        if crop["pictureId"] not in images:
            ref = pinned(pic)
            images[crop["pictureId"]] = Image.open(io.BytesIO(await download(ref["imageRef"]))).convert("RGB") \
                if ref else None
        image = images[crop["pictureId"]]
        if image is None:
            continue
        box = _scaled_box(crop["box"], pic.get("size"), image.size)
        buf = io.BytesIO()
        image.crop(box).save(buf, format="PNG")
        key = f"{INLINE}{place}/{crop['pictureId']}/{crop['id']}.png"
        inline[key] = buf.getvalue()
        out.append({"assetId": f"{WORLD_ASSET}{place}:{crop['id']}", "role": "background", "imageRef": key,
                    "name": _face_label(record, plan, crop) if crop.get("face") else
                            f"the colour and material of the {crop['label']}, and nothing else of it: in this frame only its plain "
                            "end shows, so nothing this picture shows on it is drawn" if crop["id"] in ends else
                            f"how the {crop['label']} looks, cut from the approved room picture: only its look, never "
                            "its place in this frame", "world": "crop"})
    if guide and plan.get("guide"):
        key = f"{INLINE}{place}/guide/{plan.get('shotId')}.png"
        inline[key] = rc3_world_guide.render(record, plan, _size(aspect))
        entry = {"assetId": f"{WORLD_ASSET}{place}:guide", "role": "background", "imageRef": key,
                 "name": wm.guide_label(plan.get("guideColours") or {}, bool(plan.get("together")), [
                     tuple(str(plan["placed"][e]["name"]) for e in pair) for pair in plan.get("pairs") or []]), "world": "guide"}
        # The render contract (``guide_early``): after the place's own picture, before the others, which are left out
        # first when the model takes no more; otherwise last, as before.
        out.insert(0 if across else 1, entry) if guide_early or across else out.append(entry)
    return out, inline


def _face_label(record: dict[str, Any], plan: dict[str, Any], crop: dict[str, Any]) -> str:
    """What the cut of an open door's own side is called: the side the camera sees, and where its handle is."""
    state = (plan.get("doors") or {}).get(crop["id"], "open")
    leaf = wm.leaf_seen(record, wm._opening_for(record, crop["id"]), wm.pose_of(plan["camera"]), state, plan.get("aspect") or 16 / 9)
    return (f"the side of the open {crop['label']} that faces the camera in this frame, shown closed: its colour, panels and handle"
            + (f", the handle at the leaf's {leaf['way']}, free end here" if leaf else "") + "; never its place in this frame")


async def _no_wrong_side(record: dict[str, Any], plan: dict[str, Any], ref: dict[str, Any], download: Any, aspect: float,
                         inline: dict[str, bytes]) -> dict[str, Any]:
    """A picture of the camera's room shows a door that stands open here closed, from its other side. One that only gives the
    room's look is sent without the door; any other, and one with too little left, says not to copy the door from it."""
    from PIL import Image  # noqa: PLC0415

    turned = plan["turnedDoors"]
    pic = next((p for p in record.get("pictures") or [] if p.get("imageRef") == ref.get("imageRef") and p.get("room") not in turned.values()
                and (p.get("pose") or {}).get("yaw") is not None), None)
    part = wm.without_doors(record, pic, turned, aspect) if pic else (0.0, 1.0)
    if part == (0.0, 1.0):
        return ref
    if part and ref.get("world") == "look":
        image = Image.open(io.BytesIO(await download(ref["imageRef"]))).convert("RGB")
        buf = io.BytesIO()
        image.crop((int(part[0] * image.width), 0, int(part[1] * image.width), image.height)).save(buf, format="PNG")
        key = f"{INLINE}{record.get('placeKey')}/{pic['pictureId']}/look.png"
        inline[key] = buf.getvalue()
        return {**ref, "imageRef": key}
    names = " and ".join(wm._the(str((wm._opening_for(record, d) or {}).get("label") or d)) for d in turned)
    return {**ref, "name": f"{ref['name']}. In it {names} is closed and shows its other side: copy nothing of that door, nor where its "
                           "handle is, from this picture"}


def _own_looks(record: dict[str, Any], plan: dict[str, Any], references: list[dict[str, Any]],
               sources: dict[str, Any], near: bool = True) -> list[dict[str, Any]]:
    """A planned place never loses its look: the camera's room (``near``) with no picture taken its way is sent the nearest one it
    has, and a room in view with none at all its own sheet picture, both for the look only (WORLD gives the layout)."""
    chosen, cam, rooms = plan["references"], plan["camera"], wm._rooms(record)
    out: list[dict[str, Any]] = []

    def add(room: str, ref: dict[str, Any]) -> None:
        label = rooms.get(room, {}).get("label") or room
        out.append({**ref, "role": "background", "world": "look",
                    "name": f"how the {label} looks: only its walls, floor, light and things, never this frame's camera "
                            "or layout (WORLD gives those)"})

    mine = [p for p in record.get("pictures") or [] if p.get("room") == cam["room"] and p.get("imageRef")]
    if near and mine and not chosen["whole"] and not chosen.get("look"):
        pic = min(mine, key=lambda p: wm._yaw_diff(p["pose"]["yaw"], cam["yaw"]))
        add(cam["room"], {"assetId": f"{WORLD_ASSET}{record.get('placeKey')}:{pic['pictureId']}",
                          "imageRef": pic["imageRef"]})
    for room in list(chosen["missing"]):
        asset_id = f"BG:{room}"
        own = next((r for r in references if r.get("assetId") == asset_id and r.get("role") == "background"), None) \
            or {"assetId": asset_id, "imageRef": (sources.get(asset_id) or {}).get("imageRef")}
        if own.get("imageRef"):
            add(room, own)
            chosen["missing"].remove(room)
    return out


def _scaled_box(box: list[int], measured: Any, actual: tuple[int, int]) -> tuple[int, int, int, int]:
    """A crop box measured on a picture of size ``measured``, on the downloaded image of size ``actual``."""
    mw, mh = (measured or actual)
    sx, sy = actual[0] / mw, actual[1] / mh
    return (int(box[0] * sx), int(box[1] * sy), int(box[2] * sx), int(box[3] * sy))


def _answerable(items: list[dict[str, Any]] | None, words: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Two questions that called a right picture wrong (demo 2026-12-19): whether someone is NOT in the picture, beside someone
    who bears the same name (the same person at another age is "visible" to whoever is asked); and which side of the door
    someone is on whom the approved words put on its threshold."""
    if not items:
        return items
    seen = [m.group(1) for it in items if it.get("kind") == "cast" and (m := _VISIBLE.match(str(it.get("question"))))]
    over = bool(rc3_step4_words.camera_hints(words).get("doorway"))
    out = []
    for it in items:
        m = _VISIBLE.match(str(it.get("question"))) if it.get("kind") == "absent" else None
        alike = [n for n in seen if m and n != m.group(1) and _same_name(n, m.group(1))]
        if alike:
            it = {**it, "question": f"Apart from {' and '.join(alike)}, is there another person in the picture who is {m.group(1)}?",
                  "correction": f"redraw without {m.group(1)}, keeping {' and '.join(alike)}"}
        if over and it.get("kind") == SIDE and _THRESHOLD.search(str(it.get("question"))):
            continue
        out.append(it)
    return out


_VISIBLE = re.compile(r"^Is (.+) visible\?$")
_THRESHOLD = re.compile(r"\b(?:threshold|doorway|doorstep|sill)\b|문턱|문지방|문간", re.I)


def _same_name(one: str, other: str) -> bool:
    """Whether one name holds the other whole: "Young Narin" and "Narin", "어린 나린" and "나린"; never "Ann" in "Annette"."""
    a, b = one.lower().split(), other.lower().split()
    short, long = sorted((a, b), key=len)
    return any(long[i:i + len(short)] == short for i in range(len(long) - len(short) + 1))


def qa_items(items: list[dict[str, Any]] | None, questions: list[dict[str, Any]] | None,
             unseen: list[str] | None = None, words: dict[str, Any] | None = None) -> list[dict[str, Any]] | None:
    """The keyframe checklist with the world's soft layout and size questions after it, renumbered. ``unseen``: what the
    planned camera does not see (``wm.out_of_frame``); a door, or who holds it, that is not in the frame is not asked about.
    ``words``: the Direction's shot (``rc3_step4_words``), whose own words win where the questions were made of staging."""
    items = _answerable(items, words) if words else items
    if rc3_step4_words.touching(words):
        questions = [q for q in questions or [] if " m apart" not in str(q.get("question"))]
    if items and unseen:
        hidden = re.compile(r"\b(?:" + "|".join(re.escape(x) for x in unseen) + r")\b", re.I)
        items = [it for it in items if it.get("kind") not in ("opening", "holding") or not hidden.search(str(it.get("question")))]
    if not questions:
        return items
    from app.core import rc3_visual_qa as vq  # noqa: PLC0415

    items = list(items or [])
    if any(q.get("kind") == wm.PLAN_CHECK for q in questions):
        # A planned place: the plan knows which doors and windows are in view; one picture of the room, taken another way,
        # does not (it called the place's own front door a second one). And where the approved card says someone's hair,
        # the words once read off an older sheet do not ask about it again ("long straight black hair" for dark brown).
        asked = {str(it.get("question")).split("'s hair look like this")[0].removeprefix("Does ")
                 for it in items if it.get("kind") == "record_hair"}
        items = [it for it in items if not (
            it.get("kind") == "place" and str(it.get("question")).startswith("Compare the place with the image")) and not (
            it.get("kind") == "identity" and any(str(it.get("question")).startswith(f"Is {who}'s hair the same colour")
                                                 for who in asked))]
        items = vq.for_what_shows(items)
    base = [{k: v for k, v in it.items() if k != "id"} for it in items]
    return vq._numbered(base + [dict(q) for q in questions])
