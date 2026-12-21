"""Fact authority, Slice 4: the render contract, a structured prompt compiler for keyframes and clips
(``rc4_render_contract_enabled``, with ``rc4_fact_gate_enabled`` and an approved layout; off, nothing here runs).

Approved facts define what exists; shot instructions define how it is photographed and what happens. One contract
(``rc4.render_contract.v1``) per keyframe holds both, apart:

- ``facts``: the immutable snapshot, read only from what the fact gate already read:
  - the approved place packs (layouts, object designs with their versions, doorways);
  - the gate's world record and the solver's plan (camera, what is in view, where, which end is nearer);
  - the people's approved heights;
  - WORLD and SCALE as ``rc3_world_model.world_block`` writes them (one generator, deterministic from the plan).
- ``shot``: the mutable instructions:
  - FRAMING, the first moment, PERFORMANCE;
  - 05's prose after screening.
- ``references``: each picture sent, with the source it traces to (an object's design reference by its object, design
  and design version).
- ``validation``: what screening removed and why, the holds, and the versions.

Screening never rewrites or changes a fact. A sentence of free prose that contradicts the snapshot is removed whole and
reported. The Slice 1–3 detectors (door and object material, first moment, outfit) keep holding the shot as before.
Anything the rules below do not match is kept: framing, light, emotion, action and composition stay free.

Pure: no reads, no settings. The worker hands in what it read; ``app.services.rc4_render_contract`` does the reads that
need bytes (an object crop) or the store.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.core import rc3_world_model as wm

SCHEMA = "rc4.render_contract.v1"

# Codes (levels are in ``rc4_fact_gate.LEVEL``): a removed sentence is a note; a reference that cannot be sent holds.
PROSE_CAMERA = "RC_PROSE_CAMERA"  # the prose puts the camera in a room the solved camera is not in
PROSE_NOT_IN_VIEW = "RC_PROSE_NOT_IN_VIEW"  # the prose shows a fixed thing of the layout this camera does not see
PROSE_ORIENTATION = "RC_PROSE_ORIENTATION"  # the prose turns an object against the plan (which end is nearer)
PROSE_FINISH = "RC_PROSE_FINISH"  # the prose gives walls a finish no approved word of the place names
PROSE_LOOK = "RC_PROSE_LOOK"  # the prose gives a person another hair colour than their approved LOOK
UNAPPROVED_BLOCK = "RC_UNAPPROVED_BLOCK"  # a text block read from a picture (not an approved fact) left out
DESIGN_NOT_SHOWN = "RC_DESIGN_NOT_SHOWN"  # a design picture whose own camera does not see the thing, not sent
OBJECT_REFERENCE_MISSING = "RC_OBJECT_REFERENCE_MISSING"  # a required design picture that cannot be read or cut
OBJECT_REFERENCE_STALE = "RC_OBJECT_REFERENCE_STALE"  # a design crop of a view of an earlier layout
REFERENCE_BUDGET = "RC_REFERENCE_BUDGET"  # the required design pictures do not fit the model's reference maximum
KEYFRAME_UNCOMPILED = "RC_KEYFRAME_UNCOMPILED"  # a clip's keyframe was drawn without a contract
KEYFRAME_STALE = "RC_KEYFRAME_STALE"  # a clip's keyframe contract is not the one its facts and instructions give now
CONTRACT_UNAVAILABLE = "RC_CONTRACT_UNAVAILABLE"  # the clip's contract could not be compiled (a read failed)
PROSE_CODES = (PROSE_CAMERA, PROSE_NOT_IN_VIEW, PROSE_ORIENTATION, PROSE_FINISH, PROSE_LOOK)

KEY_CATEGORIES = ("furniture", "fixture", "structural")  # rc4_place_pack.KEY_CATEGORIES: a room's identity
REQUIRED_AREA = 0.01  # a key object covering at least this share of the frame must be sent its design picture
NO_LABELS = ("The names and reference numbers in this request tell you what is what: write none of them in the picture "
             "or beside anyone or anything.")
DESIGN_PREFIX = "DESIGN:"  # asset IDs of design references: ``DESIGN:<layout object ID>``
INLINE = "world://design/"  # imageRef of a design crop cut in memory

FACTS_HEAD = ("FACTS (approved; they define who and what exists in this place, how it looks, how big it is and where "
              "it stands; nothing under SHOT below may change them):")
SHOT_HEAD = ("SHOT (how this moment is photographed and what happens in it; free within FACTS, and where it disagrees "
             "with FACTS, FACTS win):")
RULES_HEAD = "RULES:"
CLIP_RULE = ("WORLD above is this clip's first frame: the room, its doors and every piece of furniture keep the place, "
             "size, design and direction WORLD gives them for the whole clip; only the people, and the camera as the "
             "shot says, move.")


# --- digests ---------------------------------------------------------------------------------------------------------


def digest(value: Any) -> str:
    """The canonical digest of a JSON value (keys sorted): the same facts give the same number, whoever computes it."""
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def sources_digest(frame: dict[str, Any] | None, shot_text: str, viewpoint: Any) -> str:
    """What the shot's instructions are compiled from: 05's two fields, the Direction shot's text (``shot_text``) and
    the owner's camera stand. A keyframe drawn from other sources is stale (S4-5)."""
    f = frame or {}
    return digest({"start_state": f.get("start_state"), "visual_instruction": f.get("visual_instruction"),
                   "direction": shot_text, "viewpoint": (viewpoint or {}).get("stand") if isinstance(viewpoint, dict)
                   else None})


# --- the fact snapshot -----------------------------------------------------------------------------------------------


def _r(value: Any, nd: int = 3) -> Any:
    return round(float(value), nd) if isinstance(value, int | float) else value


def _pack_object(rooms: dict[str, dict[str, Any]] | None, layout_object: dict[str, Any]) -> tuple[str, dict[str, Any],
                                                                                                   dict[str, Any]]:
    """``(room key, placement, design)`` of a world record object (its ID is ``<room key>.<pack object ID>``)."""
    key = str(layout_object.get("room") or "")
    pack = ((rooms or {}).get(key) or {}).get("pack") or {}
    local = str(layout_object.get("objectId") or "")[len(key) + 1:]
    placement = next((o for o in pack.get("objects") or [] if isinstance(o, dict) and o.get("objectId") == local), {})
    design = next((d for d in pack.get("designs") or [] if isinstance(d, dict)
                   and d.get("designId") == placement.get("designId")), {}) if placement.get("designId") else {}
    return key, placement, design


def design_digest(design: dict[str, Any] | None) -> str | None:
    if not design:
        return None
    from app.core import rc4_place_pack as place_pack

    return place_pack.design_digest(design)


def facts(record: dict[str, Any], plan: dict[str, Any], rooms: dict[str, dict[str, Any]] | None, *,
          world_text: str, base: Any = None, stand: Any = None) -> dict[str, Any]:
    """The immutable snapshot of one shot: the place's layouts (by digest), the solved camera, every fixed thing in view
    with its approved design (by version), size, placement and facing, every doorway in view with its size, hinge and
    swing, the people's approved heights, the WORLD/SCALE text, and the gate's fingerprint of the approved records
    (``base``: characters, pictures, places). ``stand``: the owner's camera stand (Slice 3), when declared."""
    from app.core import rc4_fact_gate as gate

    cam = plan.get("camera") or {}
    layouts = {k: gate.layout_digest((rooms or {}).get(k)) for k in sorted({r.get("roomId") for r in
                                                                            record.get("rooms") or []} - {None})}
    objects_by_id = {o.get("objectId"): o for o in record.get("objects") or []}
    openings_by_id = {o.get("openingId"): o for o in record.get("openings") or []}
    in_view: list[dict[str, Any]] = []
    objects: list[dict[str, Any]] = []
    openings: list[dict[str, Any]] = []
    for it in (plan.get("view") or {}).get("items") or []:
        box = it.get("box") or {}
        entry = {"kind": it.get("kind"), "id": it.get("id"), "label": it.get("label"),
                 "uc": _r(box.get("uc")), "area": _r(box.get("area"), 4),
                 **({"doorOf": it["doorOf"]} if it.get("doorOf") else {})}
        in_view.append(entry)
        if it.get("kind") == "object" and it.get("id") in objects_by_id:
            o = objects_by_id[it["id"]]
            key, placement, design = _pack_object(rooms, o)
            objects.append({
                "objectId": o.get("objectId"), "label": o.get("label"), "room": key, "category": o.get("category"),
                "designId": design.get("designId"), "designDigest": design_digest(design),
                "size": o.get("size"), "material": design.get("material"), "colour": design.get("colour"),
                "rotation": o.get("rotation"), "z": [_r(v) for v in o.get("z") or []],
                "corners": [[_r(v) for v in c] for c in o.get("corners") or []],
                "anchor": placement.get("anchor"), "wall": placement.get("wall")})
        elif it.get("kind") == "opening" and it.get("id") in openings_by_id:
            o = openings_by_id[it["id"]]
            openings.append({"openingId": o.get("openingId"), "kind": o.get("kind"), "label": o.get("label"),
                             "rooms": list(o.get("rooms") or []), "span": o.get("span"), "height": o.get("height"),
                             "hinge": o.get("hinge"), "swingInto": o.get("swingInto"), "state": it.get("state")})
    return {
        "schema": SCHEMA,
        "place": {"placeKey": record.get("placeKey"), "layouts": layouts},
        "camera": {**{k: _r(cam.get(k)) for k in ("x", "y", "z", "yaw", "hfov", "pitch")}, "room": cam.get("room"),
                   **({"stand": stand} if stand else {})},
        "inView": in_view, "objects": objects, "openings": openings,
        "people": [{"entityId": c.get("entityId"), "height": c.get("height")} for c in record.get("cast") or []],
        "worldDigest": digest(world_text), "base": base,
        # Story-world audit (2026-12-17): what of a far room shows through each open doorway, and what the walls hide;
        # only when the camera sees through one (a snapshot without a doorway in view keeps its digest).
        **({"beyond": beyond} if (beyond := wm.beyond(record, plan)) else {}),
    }


# --- camera-aware references -----------------------------------------------------------------------------------------


def picture_extras(record: dict[str, Any], plan: dict[str, Any], aspect: float = 16 / 9,
                   sent: set[str] | None = None) -> list[str]:
    """A2 (S4-2): the key objects a whole room picture sent with this shot shows that this camera does not see, by
    label. The model copies what a reference shows; WORLD says they are outside this frame. ``sent``: the asset IDs of
    the references the request sends; a whole picture that was not sent (review L8c) names nothing."""
    whole = (plan.get("references") or {}).get("whole")
    if not whole:
        return []
    pic = next((p for p in record.get("pictures") or [] if p.get("pictureId") == whole.get("pictureId")), None)
    if pic is None:
        return []
    asset = pic.get("assetId") or f"WORLD:{record.get('placeKey') or ''}:{pic.get('pictureId')}"
    if sent is not None and asset not in sent:
        return []
    shown = wm.picture_view(record, pic, aspect)
    in_view = {it.get("id") for it in (plan.get("view") or {}).get("items") or []}
    objects = {o.get("objectId"): o for o in record.get("objects") or []}
    out = []
    for oid in sorted(shown - in_view):
        o = objects.get(oid)
        if o is not None and o.get("category") in KEY_CATEGORIES:
            out.append(str(o.get("label") or oid))
    return list(dict.fromkeys(out))


def extras_line(labels: list[str]) -> str | None:
    if not labels:
        return None
    return (f"- The room picture also shows the {', the '.join(labels)}; this camera does not see "
            f"{'it' if len(labels) == 1 else 'them'}: draw {'it' if len(labels) == 1 else 'them'} nowhere in this "
            "frame.")


def design_plan(record: dict[str, Any], plan: dict[str, Any], rooms: dict[str, dict[str, Any]] | None,
                sent_world: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """S4-2: the design picture of each object in view, largest first: ``[{objectId, label, room, designId,
    designDigest, kind (picture|crop), imageRef | viewId+box+size, required, area, reason?}]``. ``required`` for a key
    object covering ``REQUIRED_AREA`` of the frame. An object with no design reference gets an entry with ``kind``
    None (``FACT_OBJECT_DESIGN_MISSING`` already holds a key one). A crop the world references already send (the same
    view cut at the same object) is marked ``sentAs`` and not sent twice. A crop of a view that is not current (an
    earlier layout) is ``stale``."""
    from app.core import rc4_place_pack as place_pack

    objects_by_id = {o.get("objectId"): o for o in record.get("objects") or []}
    world_crops = {(str(r.get("imageRef") or "").split("/")[-2], str(r.get("assetId") or "").rsplit(":", 1)[-1])
                   for r in sent_world or [] if r.get("world") == "crop"}
    items = sorted((it for it in (plan.get("view") or {}).get("items") or [] if it.get("kind") == "object"),
                   key=lambda it: (-(it.get("box") or {}).get("area", 0.0), str(it.get("id"))))
    out: list[dict[str, Any]] = []
    for it in items:
        o = objects_by_id.get(it.get("id"))
        if o is None:
            continue
        key, _placement, design = _pack_object(rooms, o)
        area = float((it.get("box") or {}).get("area") or 0.0)
        entry: dict[str, Any] = {
            "objectId": o["objectId"], "label": str(o.get("label") or "object"), "room": key,
            "designId": design.get("designId"), "designDigest": design_digest(design), "kind": None,
            # review M7: as the gate's design check, an object with no category yet counts as a key one
            "required": o.get("category") in (*KEY_CATEGORIES, None) and area >= REQUIRED_AREA, "area": round(area, 4)}
        ref = design.get("reference") if isinstance(design.get("reference"), dict) else None
        if ref and ref.get("kind") == "picture" and ref.get("imageRef"):
            entry.update(kind="picture", imageRef=ref["imageRef"])
        elif ref and ref.get("kind") == "crop":
            pack = ((rooms or {}).get(key) or {}).get("pack") or {}
            cut = str(ref.get("objectId") or o["objectId"][len(key) + 1:])
            view = next((v for v in pack.get("views") or [] if v.get("viewId") == ref.get("viewId")), None)
            current = {v.get("viewId") for v in place_pack.current_views(pack)}
            entry.update(kind="crop", viewId=ref.get("viewId"), cut=cut)
            if view is None or cut not in (view.get("crops") or {}):
                entry["reason"] = "missing"
            elif view.get("viewId") not in current:
                entry["reason"] = "stale"
            else:
                entry.update(imageRef=view["imageRef"], box=list(view["crops"][cut]), size=view.get("size"))
                if (place_pack.layout_id(key, str(view["viewId"])), o["objectId"]) in world_crops:
                    entry["sentAs"] = "world_crop"
        out.append(entry)
    return out


def design_label(entry: dict[str, Any]) -> str:
    """The provider label of an object's design picture: what it is, and that only its look comes from it."""
    return (f"the {entry['label']}: its approved design (shape, material, colour and details); where it stands, how big "
            "it is and which way it faces come from WORLD")


def _thing(record: dict[str, Any], o: dict[str, Any]) -> str:
    """What a fixed thing is called in WORLD: a door by its doorway's label (one door has an object on each side)."""
    opening = next((x for x in record.get("openings") or [] if x.get("openingId") == o.get("doorOf")), None) \
        if o.get("doorOf") else None
    return str((opening or {}).get("label") or o.get("label") or "object")


def design_words(record: dict[str, Any], plan: dict[str, Any], rooms: dict[str, dict[str, Any]] | None) -> str:
    """The approved look of each fixed thing in view in words (colour, material, details), one line each, or "". The
    pictures show it; a picture seen from another side, or one picture for two doors, does not say which is which."""
    objects = {o.get("objectId"): o for o in record.get("objects") or []}
    lines: dict[tuple[str, str], None] = {}  # review C-8: by name and look, so two chairs of two colours both stay
    for it in (plan.get("view") or {}).get("items") or []:
        o = objects.get(it.get("id")) if it.get("kind") == "object" else None
        if o is None:
            continue
        _key, _placement, design = _pack_object(rooms, o)
        said = [str(design[f]).strip() for f in ("colour", "material", "look") if str(design.get(f) or "").strip()]
        if said:
            lines.setdefault((_thing(record, o), ", ".join(said)), None)
    if not lines:
        return ""
    return "\n".join(["How these things look (approved; the same in every shot):",
                      *(f"- {name}: {said}." for name, said in lines)])


NOT_SHOWN = "not shown"


def _where_in(record: dict[str, Any], image_ref: str, o: dict[str, Any]) -> str:
    """Where an approved view of the same room shows a thing, from that view's own camera: "" when unknown (no such view)
    and ``NOT_SHOWN`` when that camera does not see it (behind it, or too small to tell)."""
    from app.core import rc3_world_model as wm

    picture = next((p for p in record.get("pictures") or [] if p.get("imageRef") == image_ref
                    and p.get("room") == o.get("room") and isinstance(p.get("pose"), dict) and not p["pose"].get("back")),
                   None)
    if picture is None:
        return ""
    box = wm.screen_box({**picture["pose"], "pitch": picture["pose"].get("pitch") or 0.0},
                        wm._box_points(o["box"], o.get("z") or [0.0, 1.0], o.get("corners")), 16 / 9)
    if not box or box["area"] < REQUIRED_AREA or not (0.0 < box["uc"] < 1.0):
        return NOT_SHOWN
    return {"left": "on the left of it", "right": "on the right of it"}.get(wm._screen_word(box["uc"]), "in the middle of it")


def share_pictures(references: list[dict[str, Any]], record: dict[str, Any],
                   not_shown: list[str] | None = None) -> list[dict[str, Any]]:
    """``references`` with each picture once, its label naming everything it was sent for. Two things can have the same
    approved picture (Narin's front door and the neighbour's door, both in the corridor's picture), which may be the
    place's own picture too: sent as duplicates, all but the first were left out and the picture kept the first one's
    name, so the model was shown the neighbour's door and never told which door is Narin's. The other things are kept
    on the reference (``alsoDesigns``). A design picture that is a view of the thing's room whose own camera does not
    see it (a bathroom door behind the camera of the room's picture) is not sent as its design: the model was shown
    another door under its name. Its look stays in words (``design_words``); its asset ID is added to ``not_shown``
    (review C-5: ``not_shown_notes`` records it with the picture)."""
    objects = {f"{DESIGN_PREFIX}{o.get('objectId')}": o for o in record.get("objects") or []}
    out: list[dict[str, Any]] = []
    things: dict[int, dict[str, str]] = {}
    for r in references:
        o = objects.get(str(r.get("assetId") or ""))
        if o is not None and _where_in(record, str(r.get("imageRef") or ""), o) == NOT_SHOWN:
            if not_shown is not None:
                not_shown.append(str(r["assetId"]))
            continue
        at = next((i for i, kept in enumerate(out) if kept.get("imageRef") == r.get("imageRef")), None)
        if o is not None:
            things.setdefault(len(out) if at is None else at, {}).setdefault(
                _thing(record, o), _where_in(record, str(r.get("imageRef") or ""), o))
        if o is None or at is None:
            out.append(r)
        else:
            out[at] = {**out[at], "alsoDesigns": [*(out[at].get("alsoDesigns") or []), str(r["assetId"])]}
    for i, shown in things.items():
        first = out[i]
        names = "; ".join(f"the {name}" + (f" ({where})" if where else "") for name, where in shown.items())
        if str(first.get("assetId") or "") in objects:
            if len(shown) > 1 or any(shown.values()):
                out[i] = {**first, "name": f"the approved design of {names}: the shape, material, colour and details of "
                                           "each; where it stands, how big it is and which way it faces come from WORLD"}
        else:
            out[i] = {**first, "name": f"{first.get('name')}. It also shows the approved design of {names}: keep the "
                                       "shape, material, colour and details of each"}
    return out


def pictures_sent(references: list[dict[str, Any]], record: dict[str, Any]) -> int:
    """How many images ``references`` sends once each picture goes once (``share_pictures``): a design picture that is
    already a picture of the request (the corridor's own picture showing its doors) takes no place of its own."""
    return len(share_pictures(references, record))


# --- screening the prose ---------------------------------------------------------------------------------------------

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=\S)")
_STOP = frozenset("a an the of in on at by to from for with and or but is are was be this that these those its it his "
                  "her their there where which who whom while into onto near over under beside behind "
                  "room place area side front back door doors wall walls floor ceiling one two small large big narrow "
                  "wide main".split())
# Review H1 (a): only a sentence that PLACES the camera is read for its room ("the camera is in the entryway", "camera
# stands inside", "from inside", "seen from the corridor"), never one where the camera looks at, through or into a room
# or follows someone there. The place is the words right after the construction, up to where looking or moving starts.
_CAMERA_PLACE = re.compile(
    r"\b(?:camera|pov|point\s+of\s+view|viewpoint|vantage)\s+(?:is|stands|sits|stays|remains|was|placed|positioned|set|"
    r"located)\s+(?:(?:placed|positioned|set|located|low|high|just|still|now|right|squarely)\s+)*"
    r"(?P<a>(?:in|inside|within|at|on|out\s+in|outside)\b[^.;,]*)"
    r"|\b(?:seen|viewed|shot|filmed|framed|photographed)\s+from\s+(?P<b>[^.;,]*)"
    r"|\bfrom\s+(?P<c>(?:inside|outside|within)\b[^.;,]*)", re.I)
_PLACE_END = re.compile(r"\b(?:looking|looks|look|facing|faces|toward|towards|at|as|while|where|with|to|into|through|"
                        r"onto|over|past|following|follows|pans|tilts|aimed|pointed)\b", re.I)
_OFF = re.compile(r"\b(?:off[-\s]?screen|out\s+of\s+(?:the\s+)?frame|not\s+(?:in\s+(?:the\s+)?frame|visible|seen|shown)|"
                  r"behind\s+the\s+camera|unseen|never\s+seen)\b", re.I)
# Review H1 (b): where a thing is in the picture, never a verb that can be about anything ("keeps thinking", "shows fear")
_SHOWN = re.compile(r"\b(?:in\s+the\s+(?:background|foreground|frame|shot|distance)|visible|across\s+the\s+room|we\s+see|"
                    r"in\s+view|behind\s+(?:her|him|them)|beyond\s+(?:her|him|them))\b", re.I)
_NEAR = r"(?:near(?:est|er)?\s+(?:to\s+)?|clos(?:e|er|est)\s+to\s+|toward(?:s)?\s+|facing\s+|pointing\s+(?:at|toward(?:s)?)\s+|aimed\s+at\s+)the\s+camera"
_FAR = r"(?:far(?:thest|ther)?\s+from|away\s+from)\s+the\s+camera"
_FINISHES = ("tiled", "tile", "tiles", "brick", "bricks", "concrete", "stone", "marble", "metal", "steel", "glass",
             "wooden", "wood", "panelled", "paneled", "plaster", "wallpapered", "wallpaper")
# Review H1 (e): a finish word (not the first half of a colour, "brick-red walls"), one plain word between at most
_FINISH_WALL = re.compile(r"\b(" + "|".join(_FINISHES) + r")(?!-)(?:\s+\w+)?\s+walls?\b|\bwalls?\s+(?:of|in|covered\s+"
                          r"(?:in|with)|lined\s+with|made\s+of)\s+(?:\w+\s+)?(" + "|".join(_FINISHES) + r")\b(?!-)", re.I)
# Review H1 (e): hair worn or held, not the hair itself ("a red hair band")
_HAIR_THING = r"(?![-\s]*(?:bands?|clips?|ties?|pins?|bows?|ribbons?|nets?|ornaments?|accessor\w*|brush\w*|dryers?|pieces?|"\
              r"sticks?|combs?|elastics?|scrunchies?))"
_HAIR_COLOURS = ("black", "brown", "blonde", "blond", "red", "silver", "grey", "gray", "white", "pink", "blue", "auburn",
                 "chestnut", "golden", "ginger", "purple", "green", "orange", "platinum")


def _words(text: Any) -> set[str]:
    return {w for w in re.findall(r"[a-z]+", str(text or "").lower()) if w not in _STOP and len(w) > 2}


def _room_vocab(record: dict[str, Any], zone_words: dict[str, str] | None = None) -> dict[str, set[str]]:
    """Each room's distinctive words: from its label, its zones' labels and the staging's words for those zones
    (``zone_words``: ``{zone ID: description}``), minus every word another room also has. A sentence naming only
    another room's words places what it says there."""
    vocab: dict[str, set[str]] = {}
    for r in record.get("rooms") or []:
        vocab.setdefault(str(r.get("roomId")), set()).update(_words(r.get("label")))
    for z in record.get("zones") or []:
        room = str(z.get("room"))
        if room in vocab:
            vocab[room].update(_words(z.get("label")))
            vocab[room].update(_words((zone_words or {}).get(z.get("zoneId"))))
    return {k: {w for w in v if not any(w in o for k2, o in vocab.items() if k2 != k)} for k, v in vocab.items()}


def _fixed_names(record: dict[str, Any], rooms: dict[str, dict[str, Any]] | None) -> dict[str, list[str]]:
    """``{layout ID: [names]}`` for every opening and object of the layout: its label and its design's name."""
    out: dict[str, list[str]] = {}
    for o in record.get("openings") or []:
        out.setdefault(str(o.get("openingId")), []).append(str(o.get("label") or ""))
    for o in record.get("objects") or []:
        names = [str(o.get("label") or "")]
        _key, _placement, design = _pack_object(rooms, o)
        if design.get("name"):
            names.append(str(design["name"]))
        out[str(o.get("objectId"))] = names
    return {k: sorted({n.strip().lower() for n in v if len(n.strip()) >= 3}, key=len, reverse=True)
            for k, v in out.items()}


def _spans(sentence: str, name: str) -> list[tuple[int, int]]:
    return [m.span() for m in re.finditer(r"(?<![a-z])" + re.escape(name) + r"(?![a-z])", sentence.lower())]


def _names_in(sentence: str, names: list[str], inside: list[tuple[int, int]] | None = None) -> str | None:
    """The first of ``names`` the sentence says on its own: a match inside a span of ``inside`` (an in-view thing's own
    name, "desk lamp" for "desk") is not one (review H1 (d))."""
    for n in names:
        for a, b in _spans(sentence, n):
            if not any(x <= a and b <= y for x, y in inside or []):
                return n
    return None


def _nearer(record: dict[str, Any], plan: dict[str, Any], obj: dict[str, Any], aspect: float) -> str | None:
    """The word (its design's front or back word) of the end of ``obj`` nearer the solved camera; None without an
    approved facing."""
    if not (obj.get("corners") and obj.get("rotation") is not None and (obj.get("front") or obj.get("back"))):
        return None
    pose = wm.pose_of(plan["camera"])
    c = obj["corners"]
    zm = (float(obj["z"][0]) + float(obj["z"][1])) / 2
    back = wm.project(pose, ((c[0][0] + c[1][0]) / 2, (c[0][1] + c[1][1]) / 2, zm), aspect)
    front = wm.project(pose, ((c[2][0] + c[3][0]) / 2, (c[2][1] + c[3][1]) / 2, zm), aspect)
    if not back or not front:
        return None
    return str(obj.get("back") or "back") if back[2] < front[2] else str(obj.get("front") or "front")


def hair_words(look_block: str | None) -> dict[str, set[str]]:
    """``{name: colour words}`` of each person's hair in the LOOK block ("Narin: ...; hair dark brown, ...;")."""
    out: dict[str, set[str]] = {}
    for line in str(look_block or "").splitlines():
        m = re.match(r"\s*([^:]{1,60}):\s*(.*)$", line)
        if not m:
            continue
        hair = re.search(r"\bhair\s+([^;]*)", m.group(2), re.I)
        if hair:
            out[m.group(1).strip()] = {c for c in _HAIR_COLOURS if re.search(rf"\b{c}\b", hair.group(1), re.I)}
    return out


def screen(text: str | None, *, record: dict[str, Any], plan: dict[str, Any],
           rooms: dict[str, dict[str, Any]] | None, look_block: str | None = None,
           zone_words: dict[str, str] | None = None, finishes: str = "", field: str = "prose",
           aspect: float = 16 / 9) -> dict[str, Any]:
    """S4-1: ``{text, removed: [{code, sentence, fact}]}`` for one piece of free prose (05's start or instruction, or
    06's video text), every sentence that contradicts the snapshot removed whole, the rest kept as written and in order.
    A sentence is removed when it

    - puts the camera in another room than the solved one (``PROSE_CAMERA``: by the rooms' distinctive words);
    - shows a fixed thing of the layout (a doorway, an object, by its label or design name) the camera does not see
      (``PROSE_NOT_IN_VIEW``; a sentence that says it is off screen is kept);
    - says an end of an object in view is nearer (or farther) than the plan has it (``PROSE_ORIENTATION``);
    - gives walls a finish no approved word of the place names (``PROSE_FINISH``; ``finishes``: those words);
    - gives one named person a hair colour their LOOK line does not have (``PROSE_LOOK``).

    Nothing else is touched; an unknown word is never guessed."""
    if not text or not str(text).strip():
        return {"text": text or "", "removed": []}
    original = str(text)
    paragraphs = str(text).split("\n")
    vocab = _room_vocab(record, zone_words)
    cam_room = str((plan.get("camera") or {}).get("room") or "")
    in_view = {str(it.get("id")) for it in (plan.get("view") or {}).get("items") or []}
    fixed = _fixed_names(record, rooms)
    objects = {str(o.get("objectId")): o for o in record.get("objects") or []}
    hair = hair_words(look_block)
    approved_finish = {w for w in re.findall(r"[a-z]+", finishes.lower())}
    removed: list[dict[str, Any]] = []
    kept_paragraphs: list[str] = []
    for paragraph in paragraphs:
        kept: list[str] = []
        for sentence in [s for s in _SENTENCE.split(paragraph) if s.strip()]:
            why = _why(sentence, vocab, cam_room, in_view, fixed, objects, record, plan, hair, approved_finish, aspect)
            if why:
                removed.append({"code": why[0], "sentence": sentence.strip(), "fact": why[1], "field": field})
            else:
                kept.append(sentence)
        kept_paragraphs.append(" ".join(s.strip() for s in kept))
    if not removed:
        return {"text": original, "removed": []}  # review L8a: nothing removed, the text exactly as written
    joined = "\n".join(kept_paragraphs)
    joined = re.sub(r"\n{3,}", "\n\n", joined).strip()
    return {"text": joined, "removed": removed}


def _why(sentence: str, vocab: dict[str, set[str]], cam_room: str, in_view: set[str], fixed: dict[str, list[str]],
         objects: dict[str, dict[str, Any]], record: dict[str, Any], plan: dict[str, Any],
         hair: dict[str, set[str]], approved_finish: set[str], aspect: float) -> tuple[str, str] | None:
    rooms_label = {str(r.get("roomId")): str(r.get("label") or r.get("roomId")) for r in record.get("rooms") or []}
    # (a) the camera's room
    for m in _CAMERA_PLACE.finditer(sentence) if cam_room else ():
        place = m.group("a") or m.group("b") or m.group("c") or ""
        stop = _PLACE_END.search(place, 1)
        place_words = set(re.findall(r"[a-z]+", (place[:stop.start()] if stop else place).lower()))
        named = {room for room, v in vocab.items() if v & place_words}
        if named and cam_room not in named:
            other = sorted(named)[0]
            return PROSE_CAMERA, (f"the camera stands in the {rooms_label.get(cam_room, cam_room)} (solved from the "
                                  f"approved layout), not the {rooms_label.get(other, other)}")
    # (b) a fixed thing this camera does not see
    if not _OFF.search(sentence) and _SHOWN.search(sentence):
        seen_spans = [sp for i in in_view for n in fixed.get(i, []) for sp in _spans(sentence, n)]
        for layout_id, names in sorted(fixed.items()):
            if layout_id in in_view:
                continue
            hit = _names_in(sentence, names, seen_spans)
            if hit:
                return PROSE_NOT_IN_VIEW, f"the {hit} is not in this camera's view (approved layout and solved camera)"
    # (c) which end of an object in view is nearer
    for oid in sorted(in_view):
        obj = objects.get(oid)
        if obj is None:
            continue
        nearer = _nearer(record, plan, obj, aspect)
        if nearer is None:
            continue
        ends = {str(obj.get("back") or "back"), str(obj.get("front") or "front")}
        label = str(obj.get("label") or "")
        for end in ends:
            # review H1 (c): the claim stays within one end's own words (never across the other end's name)
            other = next(iter(ends - {end}), "")
            between = rf"(?:(?!\b{re.escape(other)}\b)[^.])*?" if other else r"[^.]*?"
            pattern_near = rf"\b{re.escape(end)}\b{between}\b{_NEAR}"
            pattern_far = rf"\b{re.escape(end)}\b{between}\b{_FAR}"
            low = sentence.lower()
            if re.search(pattern_near, low) and nearer != end:
                return PROSE_ORIENTATION, f"the {label}'s {nearer} end is the one nearer the camera (approved facing)"
            if re.search(pattern_far, low) and nearer == end:
                return PROSE_ORIENTATION, f"the {label}'s {nearer} end is the one nearer the camera (approved facing)"
        if label and re.search(rf"\b{re.escape(label.lower())}\b[^.]*?\b(?:points?|pointing|faces|facing|aimed)\s+"
                               r"(?:at|toward(?:s)?)\s+the\s+camera", sentence.lower()):
            front = str(obj.get("front") or "front")
            if nearer != front:
                return PROSE_ORIENTATION, f"the {label}'s {nearer} end is the one nearer the camera (approved facing)"
    # (d) a wall finish no approved word names
    m = _FINISH_WALL.search(sentence)
    if m:
        finish = (m.group(1) or m.group(2) or "").lower()
        stem = finish.rstrip("s").replace("tiled", "tile").replace("wooden", "wood")
        if not ({finish, stem, finish + "s", stem + "s", stem + "d"} & approved_finish):
            return PROSE_FINISH, f"no approved word of this place gives its walls '{finish}'"
    # (e) a named person's hair colour
    present = [n for n in hair if re.search(rf"\b{re.escape(n)}\b", sentence)]
    if len(present) == 1 and hair[present[0]]:
        said = {c for c in _HAIR_COLOURS
                if re.search(rf"\b{c}(?:[-\s]+\w+)?[-\s]+(?:hair|haired)\b{_HAIR_THING}", sentence, re.I)}
        if said and not said & hair[present[0]]:
            return PROSE_LOOK, (f"{present[0]}'s approved hair is {', '.join(sorted(hair[present[0]]))}, not "
                                f"{', '.join(sorted(said))}")
    return None


def finish_words(record: dict[str, Any], rooms: dict[str, dict[str, Any]] | None) -> str:
    """The approved finishes of the layout's walls (review H3): only a wall's own finish licenses a wall finish. The
    floor's tiles, the ceiling's plaster, a zone's or a design's words describe that surface, spot or object, never the
    walls."""
    parts: list[str] = []
    for key in sorted({str(r.get("roomId")) for r in record.get("rooms") or []}):
        for wall in (((rooms or {}).get(key) or {}).get("walls") or {}).values():
            finish = (wall or {}).get("finish") if isinstance(wall, dict) else None
            value = finish.get("value") if isinstance(finish, dict) else finish
            if isinstance(value, dict):
                parts.extend(str(v) for v in value.values() if isinstance(v, str))
            elif isinstance(value, str):
                parts.append(value)
    return " ".join(parts)


# --- the request text ------------------------------------------------------------------------------------------------


STORY_HEAD = ("STORY (the approved Direction for this shot: what happens and why. This frame is the shot's first "
              "moment; where the storyboard text below disagrees, STORY wins):")
NO_STORY = "RC_NO_STORY"  # a note: people in frame, and no approved purpose or acting says what they do or why
_STORY_FIELDS = (("purpose", "What this shot is for"), ("entry_state", "The first moment (draw this)"),
                 ("focus", "What the audience must see"), ("composition", "Composition"))


def _said(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def story_block(shot: dict[str, Any] | None, names: dict[str, str] | None) -> str | None:
    """Story-world audit (2026-12-17): the Direction's own words for the shot (what it is for, its first moment, each
    person's acting over the shot, what the audience must see, the composition), approved at Step 4, or None when it
    has none. Before, only 05's prose and staging's cues reached the image model, and Shot 12 of a real run lost the
    foot in the door gap, the palm on the door's edge and the look through the gap, so the two people were drawn apart
    with nothing between them. The end state and the camera move are left out: the keyframe is the first moment."""
    if not isinstance(shot, dict):
        return None
    lines = [f"- {label}: {_said(shot.get(field))}" for field, label in _STORY_FIELDS[:2] if _said(shot.get(field))]
    for a in shot.get("acting") or []:
        if isinstance(a, dict) and _said(a.get("instruction")):
            who = (names or {}).get(str(a.get("actor_ref"))) or str(a.get("actor_ref") or "someone")
            lines.append(f"- {who}, over the shot (this frame is its start): {_said(a['instruction'])}")
    lines += [f"- {label}: {_said(shot.get(field))}" for field, label in _STORY_FIELDS[2:] if _said(shot.get(field))]
    return "\n".join([STORY_HEAD, *lines]) if lines else None


def story_findings(shot: dict[str, Any] | None, performance: str | None, people: list[str],
                   shot_id: str) -> list[dict[str, Any]]:
    """``NO_STORY`` (a note) when people are in frame and neither the Direction's purpose or acting nor a performance
    intent says what they do or why: the picture can only pose them."""
    from app.core import rc4_fact_gate as gate

    shot = shot if isinstance(shot, dict) else {}
    approved = bool(_said(shot.get("purpose")) or any(isinstance(a, dict) and _said(a.get("instruction"))
                                                       for a in shot.get("acting") or []))
    intended = bool(performance and re.search(r"\b(?:Over the shot|Intent):", performance))
    if not people or approved or intended:
        return []
    return [gate._finding(NO_STORY, "step4", shot_id,
                          f"{shot_id}: nothing approved says what the people in frame do or why (no purpose, acting or "
                          "intent in the Direction); the picture can only pose them.")]


def keyframe_text(*, constraints: str | None, look: str | None, world: str | None, extras: str | None,
                  staging: str | None, lasting: str | None, moment: str | None, framing: str | None,
                  prose: str | None, performance: str | None, abilities: str | None,
                  rules: list[str], story: str | None = None, blocking: str | None = None) -> str:
    """The keyframe request's text in two sections: FACTS (what exists and where: constraints, LOOK, WORLD/SCALE with
    its out-of-frame line, the story state STAGING sets, lasting states) and SHOT (the first moment, FRAMING, the
    Direction's STORY, the BLOCKING distances, the screened prose, PERFORMANCE, an ability's look), then the rules."""
    world_text = "\n".join(x for x in (world, extras) if x)
    fact_parts = [x for x in (constraints, look, world_text, staging, lasting) if x]
    shot_parts = [x for x in (moment, framing, story, blocking, prose, performance, abilities) if x]
    out = [FACTS_HEAD, *fact_parts, SHOT_HEAD, *shot_parts]
    rule_lines = [r for r in rules if r]
    if rule_lines:
        out.append("\n".join([RULES_HEAD, *rule_lines]))
    return "\n\n".join(out)


def clip_facts(world: str | None, extras: str | None) -> str | None:
    """The clip's FACTS block: the keyframe's WORLD/SCALE word for word, and that the set holds for the whole clip."""
    world_text = "\n".join(x for x in (world, extras) if x)
    if not world_text:
        return None
    return "\n".join([FACTS_HEAD, world_text, CLIP_RULE])


def not_shown_notes(asset_ids: list[str], record: dict[str, Any], shot_id: str,
                    rooms: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Review C-5: one finding per design picture left out by ``share_pictures`` because its own camera does not see
    the thing (sent, the model was shown another thing under its name). A note when its approved look goes in words
    (``design_words``); re-review N-2: a hold (``OBJECT_REFERENCE_MISSING``, before anything is paid) when its design
    says nothing either, since then the model would get nothing of the approved design at all."""
    from app.core import rc4_fact_gate as gate

    objects = {f"{DESIGN_PREFIX}{o.get('objectId')}": o for o in record.get("objects") or []}
    out = []
    for asset in dict.fromkeys(asset_ids):
        o = objects.get(asset) or {}
        name = _thing(record, o) if o else asset
        design = _pack_object(rooms, o)[2] if o else {}
        said = any(str(design.get(f) or "").strip() for f in ("colour", "material", "look"))
        if said:
            out.append(gate._finding(
                DESIGN_NOT_SHOWN, "step3", f"{shot_id}:{o.get('objectId') or asset}",
                f"{shot_id}: the approved picture of the {name} was not sent: its own camera does not see it. Its "
                "approved look was sent in words. A design picture that shows it would let the model match it exactly.",
                objectId=o.get("objectId"), name=name))
        else:
            out.append(gate._finding(
                OBJECT_REFERENCE_MISSING, "step3", f"{shot_id}:{o.get('objectId') or asset}",
                f"{shot_id}: the approved picture of the {name} does not show it (its own camera does not see it) and "
                "its design describes no colour, material or look, so nothing of its approved design could be sent. "
                "Add a design picture that shows it, or describe it, in Step 3; nothing was drawn.",
                objectId=o.get("objectId"), name=name))
    return out


def removed_notes(removed: list[dict[str, Any]], shot_id: str, dropped: list[str] | tuple[str, ...] = ()
                  ) -> list[dict[str, Any]]:
    """One note per sentence screening removed (what it said, and the fact it contradicted), and one per unapproved
    block left out (``dropped``)."""
    from app.core import rc4_fact_gate as gate

    out = []
    for i, r in enumerate(removed):
        out.append(gate._finding(
            r["code"], "step5", f"{shot_id}:{r.get('field') or 'prose'}:{i}",
            f"{shot_id}: removed from {r.get('field') or 'the prose'}: \"{r['sentence']}\" ({r['fact']}).",
            sentence=r["sentence"], fact=r["fact"]))
    for what in dropped:
        out.append(gate._finding(
            UNAPPROVED_BLOCK, "step5", f"{shot_id}:{what}",
            f"{shot_id}: the {what} (read from a picture, not an approved fact) was left out of the request."))
    return out


# --- the contract record ---------------------------------------------------------------------------------------------


def contract(*, facts_snapshot: dict[str, Any], shot: dict[str, Any], references: list[dict[str, Any]],
             removed: list[dict[str, Any]], sources: str, dropped: list[str] | None = None) -> dict[str, Any]:
    """The ``renderContract`` record of one draw: its facts and their digest, its shot instructions and theirs, the
    sources they were compiled from, each reference with what it traces to, and what screening removed."""
    facts_digest = digest(facts_snapshot)
    shot_digest = digest(shot)
    refs = [{k: r.get(k) for k in ("slot", "kind", "assetId", "label", "objectId", "designId", "designDigest", "viewId",
                                   "shared", "source") if r.get(k) is not None} for r in references]
    return {"schema": SCHEMA, "facts": facts_snapshot, "factsDigest": facts_digest, "shot": shot,
            "shotDigest": shot_digest, "sourcesDigest": sources, "references": refs,
            "validation": {"removed": removed, "dropped": list(dropped or [])},
            "contractId": digest({"facts": facts_digest, "shot": shot_digest, "refs": refs})}


def reference_entries(references: list[dict[str, Any]], design_refs: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Each reference sent, in order, with what it traces to: a design picture by its object, design and version; a
    world picture by its view; a person's sheet or crop by its asset."""
    out = []
    for slot, r in enumerate(references):
        asset = str(r.get("assetId") or "")
        # review C-4: a picture sent once for several things (``share_pictures``) traces to each of them
        for also in r.get("alsoDesigns") or []:
            if also in design_refs:
                d = design_refs[also]
                out.append({"slot": slot, "kind": "object", "assetId": also, "label": d.get("label"),
                            "objectId": d.get("objectId"), "designId": d.get("designId"),
                            "designDigest": d.get("designDigest"), "viewId": d.get("viewId"), "shared": True,
                            "source": f"step3:{d.get('room')}:designs/{d.get('designId')}"})
        if asset in design_refs:
            d = design_refs[asset]
            out.append({"slot": slot, "kind": "object", "assetId": asset, "label": d.get("label"),
                        "objectId": d.get("objectId"), "designId": d.get("designId"),
                        "designDigest": d.get("designDigest"), "viewId": d.get("viewId"),
                        "source": f"step3:{d.get('room')}:designs/{d.get('designId')}"})
        elif asset.startswith("WORLD:"):
            out.append({"slot": slot, "kind": "room" if r.get("world") in ("picture", None, "look", "beyond")
                        else "detail" if r.get("world") == "crop" else str(r.get("world")),
                        "assetId": asset, "source": "step3:view"})
        elif asset.startswith("CHAR:"):
            out.append({"slot": slot, "kind": "character", "assetId": asset, "source": "step3:character"})
        else:
            out.append({"slot": slot, "kind": str(r.get("role") or "other"), "assetId": asset,
                        "source": "storyboard"})
    return out


def keyframe_findings(frame: dict[str, Any] | None, *, facts_digest: str | None, sources: str,
                      shot_id: str) -> list[dict[str, Any]]:
    """S4-4/S4-5: a clip starts only from a keyframe compiled from the same facts and the same instructions it would be
    compiled from now (``KEYFRAME_UNCOMPILED`` / ``KEYFRAME_STALE``, both holds before anything is paid)."""
    from app.core import rc4_fact_gate as gate

    record = (frame or {}).get("renderContract")
    if not isinstance(record, dict) or record.get("imageKey") != (frame or {}).get("imageKey") or not record.get(
            "factsDigest"):
        return [gate._finding(KEYFRAME_UNCOMPILED, "step5", shot_id,
                              f"The keyframe of {shot_id} was not drawn through the render contract (drawn with it off, "
                              "or an older picture restored). Draw it again; nothing was rendered.")]
    if record.get("factsDigest") != facts_digest or record.get("sourcesDigest") != sources:
        what = ("its approved facts" if record.get("factsDigest") != facts_digest else
                "its shot instructions (the Direction shot or 05)")
        return [gate._finding(KEYFRAME_STALE, "step5", shot_id,
                              f"{what.capitalize()} changed after the keyframe of {shot_id} was drawn, so the clip "
                              "would start from a different world. Draw the keyframe again; nothing was rendered.",
                              was=record.get("factsDigest"), now=facts_digest)]
    return []


def current(frame: dict[str, Any] | None, sources: str) -> bool:
    """S4-5: a keyframe usable as a current reference (continuity): drawn through the contract, from the instructions
    its shot has now. Its facts are checked by the gate's own freshness (``rc4_fact_gate.fresh``)."""
    record = (frame or {}).get("renderContract")
    return (isinstance(record, dict) and record.get("imageKey") == (frame or {}).get("imageKey")
            and record.get("sourcesDigest") == sources)


# --- 05 recompiled from the Direction (S4-5) -------------------------------------------------------------------------


def start_sentence(shot: dict[str, Any], names: list[str], cues: list[str] | tuple[str, ...] = ()) -> str | None:
    """The structured start of a shot whose 05 start was emptied: the person who performs a listed change (the one
    person in frame, by name, else "the person who …"), in that change's start state."""
    from app.core import rc4_direction_facts as direction_facts

    changes = direction_facts.performed(shot, None, cues)
    if not changes:
        return None
    parts = []
    for c in changes:
        who = names[0] if len(names) == 1 else c["who"].capitalize()
        parts.append(f"{who} is {c['start']} at the start of the shot.")
    return " ".join(parts)


def _says(sentence: str, phrase: str) -> bool:
    """The sentence says ``phrase`` as words of its own (review M5: never a phrase inside another word, "open" in
    "opens")."""
    edge = r"(?<![\w])" if phrase[:1].isalnum() else ""
    tail = r"(?![\w])" if phrase[-1:].isalnum() else ""
    return re.search(edge + re.escape(phrase) + tail, sentence, re.I) is not None


def recompiled_frame(frame: dict[str, Any], removals: dict[str, list[str]], fallback_start: str | None,
                     replace: str | None = None) -> dict[str, Any]:
    """05's ``start_state`` and ``visual_instruction`` with each sentence that says a flagged phrase (``removals``:
    field → the phrases each finding quoted from that field) taken out. ``replace``: the start's own first-moment
    phrase; the sentence that says it is replaced in place by the shot's structured start (``fallback_start``), so the
    start says the corrected state where the old one said the wrong one. An emptied start gets ``fallback_start``; an
    emptied instruction gets "Draw the frame as FRAMING and STAGING give it." Nothing is appended to the old text."""
    out = {}
    for field in ("start_state", "visual_instruction"):
        text = str(frame.get(field) or "")
        flagged = [p for p in removals.get(field) or [] if p]
        if not flagged:
            out[field] = text
            continue
        swap = replace if field == "start_state" and fallback_start else None
        kept = []
        for paragraph in text.split("\n"):
            sentences = []
            for s in (x for x in _SENTENCE.split(paragraph) if x.strip()):
                if not any(_says(s, p) for p in flagged):
                    sentences.append(s.strip())
                elif swap and _says(s, swap):
                    sentences.append(fallback_start)
                    swap = None
            kept.append(" ".join(sentences))
        value = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
        if not value:
            value = (fallback_start if field == "start_state" else None) or (
                "Draw the frame as FRAMING and STAGING give it.")
        out[field] = value
    return out
