"""The ShotSpec: one structured spec per shot, built by code (audit P1.2; VIS-09/10/11/18, STY-04).

Two authors wrote every keyframe: staging (03b) placed who is where, the storyboard (05) wrote the
framing in prose, neither saw the other, and the frame's references were picked from 05's words by
proximity. So listeners had no sheet (blocker 7), a phone from another scene rode along (the dream),
and staging contradicted the framing (QA Q2 SH005, SH011, SH012).

The spec takes each fact from one owner:

- **framing**: staging's structured camera (size, angle, move, toward), placed first in the prompt;
- **visible cast**: the characters in the shot's first frame (``first_frame_cast``), with their
  side, depth, posture and zone, plus the camera's subject; every one needs its sheet;
- **props**: what a visible character holds, or what lies in a zone on screen;
- **place**: the zone the shot shows, and the background reference the storyboard gave.

``validate`` reconciles the storyboard's references with the spec before a frame is drawn: a visible
character without a sheet blocks the draw (``VISIBLE_WITHOUT_SHEET``), a missing sheet that exists
is added, and a character or item that is not on screen is dropped.

Pure logic: no Firestore, no settings, no model call.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg

VISIBLE_WITHOUT_SHEET = "VISIBLE_WITHOUT_SHEET"

SIZE_WORDS = {
    "ECU": "extreme close-up", "CU": "close-up", "MCU": "medium close-up", "MS": "medium shot",
    "MLS": "medium long shot", "WS": "wide shot", "EWS": "extreme wide shot",
}
ANGLE_WORDS = {"eye": "eye level", "low": "low angle", "high": "high angle", "top": "top-down",
               "pov": "point of view"}
_SIDE = {"left": "left", "center": "center", "right": "right"}
_DEPTH = {"fore": "foreground", "mid": "middle ground", "back": "background"}


def _shot(graph: dict[str, Any], shot_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]] | None:
    scene = sg._scene(graph)
    shots = scene.get("shots") or []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None:
        return None
    states, _ = sg.walk(graph)
    return scene, shots[index], states[index]


def _outfit(c: dict[str, Any]) -> dict[str, Any]:
    """Audit P1.3 (VIS-12): the sheet's costume, unless a sourced event changed it before this shot."""
    if c.get("outfitChanged") and c.get("outfit"):
        return {"source": "event", "label": str(c["outfit"]).strip().rstrip(".")}
    return {"source": "sheet"}


def build(
    direction_doc: dict[str, Any] | None, shot_id: str, face_hidden: set[str] | None = None
) -> dict[str, Any] | None:
    """The shot's spec from a current scene graph, or None (no graph, stale, or not in it).

    ``face_hidden`` (audit P1.3, VIS-14): characters whose face the source never shows.
    """
    graph = sg._current_graph_with(direction_doc, shot_id)
    if not graph:
        return None
    if sg._stamped(graph):
        # SA-P4 P4-F.d-1 (QFD-1): a stamped graph's spec comes from its verified first frame, through the registered v2
        # reader; with none registered it fails closed. The v1 body below is unchanged.
        return sg._v2("shot_spec", direction_doc, shot_id, face_hidden)
    found = _shot(graph, shot_id)
    if not found:
        return None
    scene, shot, state = found
    camera = shot.get("camera") or {}
    cast_items = sg.first_frame_cast(state, shot)
    characters = state["characters"]
    cast = []
    for item in cast_items:
        entity = item.get("entity_id")
        c = characters.get(entity) or {}
        cast.append({
            "entityId": entity,
            "name": c.get("name") or entity,
            "side": item.get("screen"),
            "depth": item.get("depth"),
            "posture": c.get("posture"),
            "zone": c.get("zone"),
            "outfit": _outfit(c),
            **({"faceHidden": True} if entity in (face_hidden or set()) else {}),
        })
    toward = camera.get("toward")
    subject = toward if toward in characters else None
    if subject and subject not in {c["entityId"] for c in cast} and characters[subject].get("present"):
        # The camera's subject is seen (a point of view on them) even when staging left them out.
        c = characters[subject]
        cast.append({"entityId": subject, "name": c.get("name") or subject, "side": None, "depth": None,
                     "posture": c.get("posture"), "zone": c.get("zone"), "subjectOnly": True,
                     "outfit": _outfit(c),
                     **({"faceHidden": True} if subject in (face_hidden or set()) else {})})
    visible = {c["entityId"] for c in cast}
    zones = {c["zone"] for c in cast if c.get("zone")}
    props = []
    for prop_id, p in (state.get("props") or {}).items():
        holder = p.get("holder")
        if holder in visible or (not holder and p.get("zone") in zones):
            props.append({"entityId": prop_id, "heldBy": holder, "description": p.get("description")})
    shown_zone = next((c["zone"] for c in cast if c.get("zone")), None)
    return {
        "shotId": shot_id,
        "framing": {
            "size": camera.get("size"), "angle": camera.get("angle"), "move": camera.get("move"),
            **({"detail": True} if camera.get("detail") is True else {}),  # ``rc4_shot_agreement.DETAIL``, never stored
            "toward": (characters.get(toward) or {}).get("name") or toward,
        },
        "visibleCast": cast,
        "props": props,
        # Everything staging knows, so validate drops only what it knows is elsewhere.
        "knownCharacters": sorted(characters),
        "knownProps": sorted(state.get("props") or {}),
        "place": {"zone": shown_zone,
                  "description": (sg._zones(scene).get(shown_zone) or {}).get("description") if shown_zone else None},
        # Audit P1.4: every zone of the scene, so the wall the camera faces can be found.
        "zones": {z: (v or {}).get("description") or "" for z, v in sg._zones(scene).items() if z},
    }


_PARENTHESIS = re.compile(r"\s*\([^)]*\)")
# The id shape ``rc3_scene_graph._ID_LIKE`` uses, kept here so the FRAMING line reads no scene-graph module (P4-F).
_ID_LIKE = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+")


def _toward_words(spec: dict[str, Any], toward: Any) -> str | None:
    """W-1 (2026-11-19; GLOBAL_ROOM_CONTINUITY_TRACE §7, ROOT_CAUSE_MATRIX H1): what the camera looks at, in words.
    ``framing.toward`` keeps the id (the wall choice reads it); the line printed it, so "eye level on obj_door"
    reached the image model (``provider_text`` removes only upper-case ids). A zone reads as its description without
    its note ("the front-door area"), a Bible object as its name ("the door"), any other id as nothing; words (a
    character's name) as they are."""
    if not isinstance(toward, str) or not toward.strip():
        return None
    zone = (spec.get("zones") or {}).get(toward)
    if zone:
        words = _PARENTHESIS.sub("", str(zone)).strip().rstrip(".")
        return words if words.split(" ", 1)[0].lower() in ("the", "a", "an") else f"the {words}"
    if not _ID_LIKE.fullmatch(toward):
        # Words that hold ids ("C_NARIN_PRESENT and C_BAEK_EUNHO_PRESENT", direction #7 shot_08): each cast id in its
        # name; an id the cast does not name stays for provider_text to clean.
        names = {c.get("entityId"): c.get("name") for c in spec.get("visibleCast") or [] if c.get("name")}
        return _ID_LIKE.sub(lambda m: names.get(m.group(0)) or m.group(0), toward)
    if toward.startswith("obj_"):
        return "the " + re.sub(r"(?:_\d+)+$", "", toward[len("obj_"):]).replace("_", " ")
    return None


def _placed(c: dict[str, Any]) -> str:
    """A cast member as FRAMING names them: "Jun (right, middle ground)", or the name alone with no side or depth."""
    where = ", ".join(x for x in (_SIDE.get(c.get("side") or ""), _DEPTH.get(c.get("depth") or "")) if x)
    return f"{c['name']}" + (f" ({where})" if c.get("side") or c.get("depth") else "")


FRAMING_HEAD = "FRAMING (this shot's camera; it wins over how the background picture is framed)"
# CD-109 F (``rc3_step45_consistency_enabled``): the storyboard's prose below often names another shot size.
FRAMING_HEAD_PROSE = ("FRAMING (this shot's camera; it wins over how the background picture is framed and over any shot "
                      "size or angle named in the text below)")


def framing_line(spec: dict[str, Any] | None, named: bool = False, camera: str | None = None,
                 partners: list[dict[str, Any]] | None = None, prose: bool = False) -> str | None:
    """The FRAMING line that leads the keyframe prompt (code-written, wins over a background's view). ``named`` (W-1,
    ``rc3_room_rules_enabled``): what the camera looks at in words (``_toward_words``); without it, as before.
    ``camera`` (CD-105 F-4a, ``rc3_handoff_carry_enabled``): the sentence saying which side of a door the camera stands
    on (``rc3_state_v2._carry_camera``, through ``rc3_handoff_carry.facts_for_shot``), added at the end; None or empty, as
    before. ``partners`` (CD-106 F-4b, the same switch): a close-up's partners (``{name, side, depth}``), named after the
    cast as "At the frame edge, only a blurred shoulder: …" or, for a background one, "In the background, only small and
    blurred: …"; None or empty, as
    before. ``prose`` (CD-109 F): the head says FRAMING also wins over a shot size or angle the text below names."""
    if not spec:
        return None
    f = spec.get("framing") or {}
    parts = [SIZE_WORDS.get(f.get("size") or "", ""), ANGLE_WORDS.get(f.get("angle") or "", "")]
    if f.get("move") and f["move"] != "static":
        parts.append(f"camera {f['move'].replace('_', ' ')}")
    head = ", ".join(p for p in parts if p)
    if not head:
        return None
    toward = _toward_words(spec, f.get("toward")) if named else f.get("toward")
    on = f" on {toward}" if toward else ""
    cast = spec.get("visibleCast") or []
    who = "; ".join(_placed(c) for c in cast)
    fore = "; ".join(_placed(p) for p in partners or [] if p.get("depth") != "back")
    back = "; ".join(_placed(p) for p in partners or [] if p.get("depth") == "back")
    # Fix pass R-6: a foreground partner is a shoulder at the frame edge, a background one small and blurred.
    edge = (f" At the frame edge, only a blurred shoulder: {fore}." if fore else "") + (
        f" In the background, only small and blurred: {back}." if back else "")
    seen = f" In frame: {who}.{edge} Nobody else." if who else " No character in frame."
    where = f" {camera}" if camera else ""
    return f"{FRAMING_HEAD_PROSE if prose else FRAMING_HEAD}: {head}{on}.{seen}{where}"


def _entity(asset_id: str) -> str:
    return asset_id.split(":", 1)[-1]


def validate(spec: dict[str, Any] | None, asset_ids: list[str], asset_sources: dict[str, Any],
             items: dict[str, str] | None = None, partners: list[str] | None = None,
             strict: bool = False) -> dict[str, Any]:
    """Reconcile the storyboard's references with the spec.

    Returns ``{assetIds, missing, added, dropped}``: ``missing`` are visible characters with no drawn
    sheet (the draw is blocked); ``added`` sheets of visible characters the storyboard did not name
    (listeners); ``dropped`` characters and items that are not on screen.

    ``items`` (CD-106 F-7, ``rc3_handoff_carry_enabled``; ``rc3_handoff_carry.item_links``): ``{prop id: item asset
    id}``; a prop a visible person holds (``props`` with ``heldBy``) brings its item's drawn sheet, added after the
    others (``added``). None, as before.

    ``partners`` (CD-109 A, ``rc3_step45_consistency_enabled``): the entity IDs of a close-up's partners at the frame
    edge (``rc3_handoff_carry.facts_for_shot``'s ``partners``). Their drawn sheets are kept, or appended after the
    others, as references for hair and outfit only; they stay out of the visible cast, so a partner without a drawn
    sheet never blocks the draw and the sheet is optional (``rc3_reference_budget``: ``sheet_not_in_frame``). The
    result then has ``partners``: the partner sheets it holds, kept or appended. A partner's sheet is never in
    ``added`` (review B1: ``added`` is a person the storyboard did not name, which the acceptance gate fails). None, as
    before.

    ``strict`` (CC-8 slice 2, ``rc4_cast_integrity_enabled``; audit gap G-11): a character sheet of someone who is
    neither in the visible cast nor a partner at the frame edge is dropped even when staging does not know them (another
    scene's person, an ID the graph has never seen), where it would otherwise be kept. The result then has
    ``outsideScene``: those sheets (also in ``dropped``). Only with a spec: without a staging graph nothing is known
    about who is in frame. False, as before.
    """
    if not spec:
        return {"assetIds": list(asset_ids), "missing": [], "added": [], "dropped": []}
    visible = [c["entityId"] for c in spec.get("visibleCast") or []]
    props = {p["entityId"] for p in spec.get("props") or []}

    def drawn(asset_id: str) -> bool:
        return bool((asset_sources.get(asset_id) or {}).get("imageRef"))

    char_assets = {_entity(a): a for a in asset_sources if a.startswith("CHAR:")}
    known_characters = set(spec.get("knownCharacters") or [])
    known_props = set(spec.get("knownProps") or [])
    edge = [p for p in partners or [] if p not in visible]
    kept, dropped, outside = [], [], []
    for asset_id in asset_ids:
        entity = _entity(asset_id)
        if asset_id.startswith("CHAR:") and entity in edge and drawn(asset_id):
            kept.append(asset_id)  # CD-109 A: a partner's drawn sheet, for hair and outfit only
        elif asset_id.startswith("CHAR:") and entity in known_characters and entity not in visible:
            dropped.append(asset_id)  # staging puts this character off screen
        elif strict and asset_id.startswith("CHAR:") and entity not in visible and entity not in edge:
            dropped.append(asset_id)  # CC-8 slice 2: someone staging does not place in this shot at all
            outside.append(asset_id)
        elif asset_id.startswith("ITEM:") and entity in known_props and entity not in props:
            dropped.append(asset_id)  # staging puts this item elsewhere
        else:
            kept.append(asset_id)
    missing, added = [], []
    for entity in visible:
        asset_id = char_assets.get(entity)
        if asset_id and drawn(asset_id):
            if asset_id not in kept:
                kept.append(asset_id)
                added.append(asset_id)
        else:
            missing.append(entity)
    for prop in spec.get("props") or []:
        asset_id = (items or {}).get(prop.get("entityId"))
        if asset_id and prop.get("heldBy") and drawn(asset_id) and asset_id not in kept:
            kept.append(asset_id)  # CD-106 F-7: a held Step 3 item's sheet
            added.append(asset_id)
    # Review L-1: an alias (one prop doc, two IDs) of someone whose sheet is kept or added is that person, not someone
    # outside the scene; its duplicate sheet stays dropped.
    docs = {(asset_sources.get(a) or {}).get("docId") for a in kept if a.startswith("CHAR:")} - {None, ""}
    outside = [a for a in outside if (asset_sources.get(a) or {}).get("docId") not in docs]
    strict_part = {"outsideScene": outside} if strict else {}
    if partners is None:
        return {"assetIds": kept, "missing": missing, "added": added, "dropped": dropped, **strict_part}
    held = []
    for entity in edge:
        asset_id = char_assets.get(entity)
        if asset_id and drawn(asset_id):
            if asset_id not in kept:
                kept.append(asset_id)
            held.append(asset_id)
    return {"assetIds": kept, "missing": missing, "added": added, "dropped": dropped, "partners": held, **strict_part}
