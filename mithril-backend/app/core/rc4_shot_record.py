"""One shot record per shot, in shadow (prompt optimization Slice 1, ``rc4_shot_record_enabled``; design
``docs/audit/SHOT_RECORD_DESIGN_2026-12-21.html``, git-ignored).

A shot is told by the Direction's Korean words and by staging's structured scene, and every later step (the keyframe,
the clip, their checks) rebuilds what they agree on for itself: ``rc4_shot_agreement.agreed`` lays the sure words over
the scene, ``rc3_camera_side.with_stands`` puts the camera where the words stand it, and the walked first frame
(``rc3_handoff_carry.facts_for_shot``) says who is where with what. ``build`` does that once and keeps the result as one
structured record per shot, with what each value was taken from (``from``), and lists every place where the words and
the scene differ (``conflicts``):

- ``followed_words``: the agreement made the scene follow the words (a side, who is in the picture, an open door, a
  close look at a detail, something laid down, the camera's stand);
- ``both_sent``: the scene kept its own value while the words say another, and both reach the prompts today (a shot
  size or angle, a side the agreement does not settle);
- ``needs_person``: what ``rc4_shot_agreement.findings`` holds for a person (the first moment, a person the scene does
  not have, a door, a camera on both sides).

Nothing reads the record yet: no prompt, check or picture changes with it. The Korean words are not copied into it (they
stay in ``direction.shots``); the approved Step 3 designs (doors, sizes, looks) are not either.

Pure: no I/O, no settings, no clock, no model call.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.core import (
    rc3_camera_side,
    rc3_handoff_carry,
    rc3_key_shots,
    rc3_step4_words,
    rc3_step5_request_fixes,
    rc4_shot_agreement,
    rc4_unseen_face,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_step45_consistency as consistency

SCHEMA = "rc4.shot_record.v1"
FIELD = "shotRecord"  # on the Direction document

# where a value was taken from
STAGING, WORDS, WALK, OWNER = "staging", "direction", "walk", "owner"
# how a difference between the words and the scene ends today
FOLLOWED, BOTH, PERSON = "followed_words", "both_sent", "needs_person"

# why a shot has no record
NO_WORDS, NO_SCENE, UNWALKED, UNREADABLE = "no_words", "no_scene", "unwalked", "unreadable"

_SIZE_STEP = ("size", "framing_size")
_ANGLE_STEP = ("angle", "framing_angle")
_FOLLOWED_KIND = {"moved": "position", "put_in": "in_frame", "left_out": "in_frame", "door_open": "door_at_start",
                  "on_a_detail": "camera_detail", "laid_down": "holding"}


def _staged_shot(direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
    graph = sg._current_graph_with(direction_doc, shot_id)
    if graph is None:
        return None
    return next((s for s in sg._scene(graph).get("shots") or [] if s.get("shot_id") == shot_id), None)


def _scene_look(direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any]:
    graph = sg._current_graph_with(direction_doc, shot_id)
    look = (sg._scene(graph).get("look") if graph else None) or {}
    return {"time": look.get("time_of_day"), "light": look.get("light")}


def _camera(staged: dict[str, Any], walked: dict[str, Any] | None, owner: dict[str, Any], stand: dict[str, Any] | None,
            shot_id: str, followed: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    cam = staged.get("camera") or {}
    walked = walked or {}
    out = {"size": cam.get("size"), "angle": cam.get("angle"), "move": cam.get("move"), "toward": cam.get("toward"),
           "detail": bool(cam.get(rc4_shot_agreement.DETAIL)), "stand": walked.get("zone"), "door": walked.get("opening"),
           "door_side": (stand or {}).get("side"), "line": walked.get("line")}
    origin = {"camera.size": STAGING, "camera.angle": STAGING, "camera.move": STAGING, "camera.toward": STAGING,
              "camera.detail": WORDS if any(c.get("what") == "on_a_detail" for c in followed) else STAGING}
    if out["stand"] is not None:
        origin["camera.stand"] = OWNER if (owner.get(shot_id) or {}).get("stand") else WORDS if stand else WALK
    if out["door_side"] is not None:
        origin["camera.door_side"] = WORDS
    return out, origin


def _cast(start: dict[str, Any], hidden: dict[str, dict[str, str]], followed: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    moved = {c.get("who") for c in followed if c.get("what") in ("moved", "put_in")}
    laid = {c.get("from") for c in followed if c.get("what") == "laid_down"}
    cast, origin = [], {}
    for person in start.get("in_frame") or []:
        who = person.get("ref")
        face = hidden.get(who) or {}
        cast.append({"who": who, "name": person.get("name"), "screen": person.get("screen"), "depth": person.get("depth"),
                     "where": person.get("where"), "pose": person.get("posture"), "facing": person.get("facing"),
                     "holding": list(person.get("holding") or []),
                     "face": ("from_behind" if face.get(rc4_unseen_face.BEHIND) else "hidden") if face else "seen"})
        origin[f"start.cast.{who}.screen"] = WORDS if who in moved else STAGING
        if who in laid:
            origin[f"start.cast.{who}.holding"] = WORDS
        if face:
            origin[f"start.cast.{who}.face"] = WORDS
    return cast, origin


def _acting(staged: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    acting, lines = [], []
    for p in staged.get("performances") or []:
        if not isinstance(p, dict):
            continue
        who = p.get("entity_id")
        acting.append({"who": who, "role": p.get("role"), "intent": p.get("intent"), "from": p.get("start_nuance"),
                       "to": p.get("end_nuance") or p.get("nuance"), "strength": p.get("intensity"), "gaze": p.get("gaze"),
                       "reacts_to": p.get("reacts_to")})
        line = p.get("line")
        if isinstance(line, dict):
            lines.append({"speaker": who, "to": line.get("addressee"), "loudness": line.get("loudness"),
                          "pace": line.get("pace"), "conceal": line.get("conceal")})
    return acting, lines


def _take(direction_doc: dict[str, Any], shot_id: str) -> dict[str, Any] | None:
    for shot in ((direction_doc.get("reading") or {}).get("shots") or []):
        if isinstance(shot, dict) and shot.get("shot_id") == shot_id:
            take = shot.get("take") or {}
            return {"path": take.get("path"), "faces_seen": list(take.get("faces_seen") or [])}
    return None


def _differences(shot: dict[str, Any], walk_stand: str | None, staged: dict[str, Any],
                 cast: list[dict[str, Any]], people: dict[str, dict[str, Any]], followed: list[dict[str, Any]],
                 stand: dict[str, Any] | None, owner: dict[str, Any]) -> list[dict[str, Any]]:
    """What differs between the words and the scene in one shot. ``walk_stand``: where the walk alone stands the camera
    (the scene without the words' stands), compared with the zone the words stand it in."""
    shot_id = str(shot.get("shot_id"))
    out: list[dict[str, Any]] = []
    for change in followed:
        what = change.get("what")
        item = {"shotId": shot_id, "kind": _FOLLOWED_KIND.get(what, str(what)), "outcome": FOLLOWED, "change": what}
        item.update({k: v for k, v in change.items() if k != "what"})
        out.append(item)
    if stand and not (owner.get(shot_id) or {}).get("stand") and walk_stand and walk_stand != stand.get("stand"):
        out.append({"shotId": shot_id, "kind": "camera_stand", "outcome": FOLLOWED, "walk": walk_stand,
                    "words": stand.get("stand"), "side": stand.get("side")})
    steps = rc4_shot_agreement.framing_differs(shot, staged.get("camera") or {}) or {}
    words_size, words_angle = rc3_key_shots.framing(shot)
    for key, kind in (_SIZE_STEP, _ANGLE_STEP):
        if steps.get(key):
            out.append({"shotId": shot_id, "kind": kind, "outcome": BOTH, "steps": steps[key],
                        "staging": (staged.get("camera") or {}).get(key),
                        "words": (consistency.SIZE_NAMES.get(words_size) if key == "size"
                                  else consistency.ANGLE_NAMES.get(words_angle))})
    said = rc4_shot_agreement.placed(shot, people)
    for person in cast:
        words = said.get(person["who"])
        if words and words.get("screen") and words["screen"] != person.get("screen") \
                and not any(c.get("who") == person["who"] and c.get("what") in ("moved", "put_in") for c in followed):
            out.append({"shotId": shot_id, "kind": "position", "outcome": BOTH, "who": person["who"],
                        "staging": person.get("screen"), "words": words["screen"]})
    return out


def _record(direction_doc: dict[str, Any], loaded: dict[str, Any], shot: dict[str, Any], walked: dict[str, Any],
            staged: dict[str, Any], said_names: dict[str, str] | None, followed: list[dict[str, Any]],
            owner: dict[str, Any], walk_stand: str | None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    shot_id = str(shot.get("shot_id"))
    facts = walked.get("shotFacts") or {}
    start = facts.get("start_frame") or {}
    stand = (loaded.get(rc3_camera_side.STANDS) or {}).get(shot_id)
    hidden = rc4_unseen_face.hidden(loaded, shot_id, said_names)
    camera, origin = _camera(staged, walked.get("camera"), owner, stand, shot_id, followed)
    cast, cast_origin = _cast(start, hidden, followed)
    acting, lines = _acting(staged)
    doors_from = WORDS if any(c.get("what") == "door_open" for c in followed) else WALK
    objects_from = WORDS if any(c.get("what") == "laid_down" for c in followed) else WALK
    record = {
        "shot_id": shot_id,
        "scene_id": shot.get("scene_id"),
        "beat_ids": list(shot.get("primary_beat_ids") or []),
        "assets": list(shot.get("asset_ids") or []),
        "place": {"places": [a[3:] for a in shot.get("asset_ids") or [] if str(a).startswith("BG:")],
                  "shown": list(walked.get("shown") or []), "roomless": bool(walked.get("roomless")),
                  **_scene_look(loaded, shot_id)},
        "camera": camera,
        "start": {"cast": cast,
                  "partly": [{"who": p.get("ref"), "screen": p.get("screen"), "depth": p.get("depth"),
                              "shown_as": p.get("shown_as")} for p in start.get("partly_in_frame") or []],
                  "not_in_frame": [{"who": p.get("ref"), "where": p.get("where")} for p in start.get("not_in_frame") or []],
                  "objects": list(start.get("lying") or []),
                  "doors": list(start.get("doors") or [])},
        "action": list(facts.get("during_shot_after_start_frame") or []),
        "end": {"doors": list(facts.get("doors_at_end_of_shot") or [])},
        "acting": acting,
        "lines": lines,
        "transition_in": ((staged.get("transition_in") or {}).get("kind")),
        "take": _take(direction_doc, shot_id),
        "from": {**origin, **cast_origin, "start.doors": doors_from, "start.objects": objects_from, "action": WALK,
                 "end": WALK, "acting": STAGING, "lines": STAGING, "place.places": WORDS, "place.shown": WALK,
                 "place.look": STAGING},
    }
    people = rc4_shot_agreement.people_of(loaded, shot_id, said_names)
    return record, _differences(shot, walk_stand, staged, cast, people, followed, stand, owner)


def _one(direction_doc: dict[str, Any], agreed: dict[str, Any], loaded: dict[str, Any], shot: dict[str, Any],
         said_names: dict[str, str] | None, first_frame: bool, followed_all: dict[str, Any], owner: dict[str, Any],
         records: dict[str, Any], conflicts: list[dict[str, Any]], unbuilt: list[dict[str, Any]]) -> None:
    """One shot's record into ``records`` and its differences into ``conflicts``, or why it has none into ``unbuilt``."""
    shot_id = str(shot["shot_id"])
    if not rc3_step4_words.has_words(shot):
        unbuilt.append({"shotId": shot_id, "reason": NO_WORDS})
        return
    staged = _staged_shot(loaded, shot_id)
    if staged is None:
        unbuilt.append({"shotId": shot_id, "reason": NO_SCENE})
        return
    try:
        walked = rc3_handoff_carry.facts_for_shot(loaded, shot_id, first_frame=first_frame, shot_facts=True)
        stand = (loaded.get(rc3_camera_side.STANDS) or {}).get(shot_id)
        # where the walk alone would stand the camera, only where the words stand it somewhere
        alone = (rc3_handoff_carry.facts_for_shot(agreed, shot_id, first_frame=first_frame)
                 if stand and loaded is not agreed else None)
    except sg.StampedGraphError:
        unbuilt.append({"shotId": shot_id, "reason": UNREADABLE})
        return
    if not walked:
        unbuilt.append({"shotId": shot_id, "reason": NO_SCENE})
        return
    if "unwalked" in walked:
        unbuilt.append({"shotId": shot_id, "reason": UNWALKED, "detail": walked.get("unwalked")})
        return
    walk_stand = ((alone or {}).get("camera") or {}).get("zone") if isinstance(alone, dict) else None
    record, found = _record(direction_doc, loaded, shot, walked, staged, said_names,
                            list(followed_all.get(shot_id) or []), owner, walk_stand)
    records[shot_id] = record
    conflicts += found


def build(direction_doc: dict[str, Any] | None, said_names: dict[str, str] | None = None,
          first_frame: bool = True, agree: bool = True, stands: bool = True, request_fixes: bool = False,
          hands_off: bool = False) -> dict[str, Any] | None:
    """The Direction's ``shotRecord``: ``{schema, directionDigest, graphsDigest, readers, order, shots, conflicts,
    unbuilt, counts, digest}``, or None for a Direction whose staging is not its own (``sg.graph_is_current``) or that
    has no shots. ``said_names``: the story's names (``rc3_script.entity_names``), as the readers pass them.
    ``first_frame``: the keyframe's own cast rule (``rc3_keyframe_fixes_enabled``), as ``rc3_handoff_carry.shot_facts``.
    ``agree`` and ``stands``: whether the readers lay the words over the scene (``rc4_shot_agreement.enabled``) and stand
    the camera where the words put it (``rc3_place_plan_enabled``), so the record is what they see; off, the scene as
    staged, and nothing is ``followed_words``; the agreement's own open findings (``needs_person``) are then not listed
    either. ``request_fixes`` and ``hands_off``: S2-A's wording of the hand-off facts (``rc3_step5_request_fixes.enabled``
    and ``rc3_door_hands_off.enabled``), applied as the storyboard applies them.

    Known limits (shadow): a person's edit of a storyboard card (``rc4_frame_words.with_edits``) is not in it, since a
    Direction has no storyboard; nor is the keyframe's own rewording of the first frame's acting
    (``rc3_frame_prompt.as_drawn``), so ``acting[].from`` is staging's (``readers.asDrawn`` is False).

    A shot with no words, no current scene, a scene the engine could not walk, or a stamp it cannot read has no record and
    is listed in ``unbuilt`` with why. The v2 readers must be registered by the process's own start-up (the worker-startup
    hook, the API lifespan), as for every reader of a stamped scene; without them every shot is ``unreadable``."""
    if not isinstance(direction_doc, dict) or not sg.graph_is_current(direction_doc):
        return None
    shots = [s for s in (direction_doc.get("direction") or {}).get("shots") or [] if isinstance(s, dict) and s.get("shot_id")]
    if not shots:
        return None
    agreed = (rc4_shot_agreement.agreed(direction_doc, said_names) or direction_doc) if agree else direction_doc
    loaded = (rc3_camera_side.with_stands(agreed) or agreed) if stands else agreed
    followed_all = (agreed.get("shotAgreement") or {}) if agreed is not direction_doc else {}
    owner = direction_doc.get("viewpoints") or {}
    records: dict[str, Any] = {}
    conflicts: list[dict[str, Any]] = []
    unbuilt: list[dict[str, Any]] = []
    with rc3_step5_request_fixes.applied(request_fixes, hands_off=hands_off):
        rc3_step5_request_fixes.prime(loaded)
        for shot in shots:
            _one(direction_doc, agreed, loaded, shot, said_names, first_frame, followed_all, owner, records, conflicts,
                 unbuilt)
    if agree:
        conflicts += [{"shotId": f.get("shotId"), "kind": str(f.get("code") or "").lower(), "outcome": PERSON,
                       **{k: v for k, v in f.items() if k not in ("shotId", "code")}}
                      for f in rc4_shot_agreement.findings(direction_doc, said_names)]
    counts: dict[str, int] = {}
    for c in conflicts:
        counts[c["outcome"]] = counts.get(c["outcome"], 0) + 1
    return {"schema": SCHEMA, "directionDigest": direction_doc.get("directionDigest"),
            "graphsDigest": graphs_digest(direction_doc),
            "readers": {"firstFrame": bool(first_frame), "agree": bool(agree), "stands": bool(stands),
                        "requestFixes": bool(request_fixes), "handsOff": bool(hands_off and request_fixes), "asDrawn": False},
            "order": list(records), "shots": records, "conflicts": conflicts, "unbuilt": unbuilt,
            "counts": {"shots": len(records), "unbuilt": len(unbuilt), **counts},
            "digest": _digest(records)}


def _digest(value: Any) -> str:
    """A stable digest of stored data that never raises on what a store may hold (a timestamp, NaN, a set)."""
    text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=repr)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def graphs_digest(direction_doc: dict[str, Any] | None) -> str:
    """The digest of the stored scenes themselves: ``sceneGraphDigest`` names the Direction they were staged for, so a scene
    staged again for the same Direction keeps it."""
    return _digest((direction_doc or {}).get("sceneGraphs") or {})


def current(record: dict[str, Any] | None, direction_doc: dict[str, Any] | None) -> bool:
    """Whether ``record`` was built from the Direction's words and scenes as they are now."""
    return bool(isinstance(record, dict) and isinstance(direction_doc, dict) and record.get("schema") == SCHEMA
                and record.get("directionDigest") == direction_doc.get("directionDigest")
                and record.get("graphsDigest") == graphs_digest(direction_doc))
