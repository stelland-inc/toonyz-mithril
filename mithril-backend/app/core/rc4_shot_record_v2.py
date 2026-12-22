"""The resolved shot record, version 2, in shadow (``rc4_shot_record_v2_enabled``; design and audit in
``docs/audit/SHOT_RECORD_V2_IMPLEMENTATION_2026-12-21.html`` and ``docs/audit/DIRECTION_STAGING_COMPREHENSIVE_AUDIT_2026-12-21.html``,
both git-ignored).

Version 1 (``rc4_shot_record``) reads the stored Direction and staging. What reaches a paid request is something else: a
person's edit of the storyboard card replaces the Direction's words, the agreement lays the words over the scene, the camera
is stood where the words put it, the keyframe keeps only the first frame's cast, turns hidden faces away, takes out what only
comes in later and draws one expression per shot, and the place plan solves where the camera stands in the room. Each worker
does those steps on a loaded copy that is never stored.

``build`` does the same steps, with the same functions in the same order as ``rc3_frame_generation`` and
``rc3_clip_generation`` do them, and keeps one record per shot:

- ``state``: the shot as resolved for both requests (edits, agreement, camera stands), in three phases (``start``,
  ``during``, ``end``), with its camera, composition (groups and people), visibility, space, continuity and sound;
- ``requests``: what the keyframe and the clip are each built from, where their own steps change the state (the first
  frame's cast, the expression drawn, the faces kept hidden, the place plan's camera);
- ``provenance``: for each important value, where it came from, what it was there, what changed it, and whether a person
  edited it or the server derived it;
- ``conflicts``: where the sources still disagree, each classified (``TRUE_CONFLICT`` ... ``NO_MEANINGFUL_DIFFERENCE``).

No new precedence: where the pipeline sends two values (a door the words open half way, staging only a narrow gap), the
record keeps both and lists the conflict; it never picks one. Korean words are read only through the readers the pipeline
already uses, and such a reading is marked as one (``parsed``), never as the structured value.

Nothing reads the record: no prompt, check or picture changes with it. Pure: no I/O, no settings, no clock, no model call.
The caller gives what the workers read from the store (the storyboard, the approved place records with heights, the faces
the source never shows, the place plan's solver, the generated frames and clips).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.core import (
    rc3_camera_side,
    rc3_frame_prompt,
    rc3_handoff_carry,
    rc3_key_shots,
    rc3_shot_spec,
    rc3_step4_words,
    rc3_step5_request_fixes,
    rc4_approved_acting,
    rc4_clip_story,
    rc4_frame_words,
    rc4_shot_agreement,
    rc4_shot_record,
    rc4_unseen_face,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_step45_consistency as consistency
from app.core import rc3_world_model as wm
from app.core import rc4_doorway_words as doorway

SCHEMA = "rc4.shot_record.v2"
BUILDER = "2.4.0"
AUTHORITY = "shadow"  # never an approved or final record: nothing may act on it

# where a value came from
DIRECTION, STAGING, STEP3, PLACE_PLAN, WALKER, SERVER, PERSON, RESULT, SCRIPT = (
    "direction", "staging", "step3", "place_plan", "walker", "server", "person", "result", "script")

# how a difference is classified (the comprehensive audit's eight classes)
TRUE_CONFLICT = "TRUE_CONFLICT"
COMPLEMENTARY = "COMPLEMENTARY_INFORMATION"
PARSER = "PARSER_OR_INTERPRETATION_ERROR"
TEMPORAL = "TEMPORAL_MISMATCH"
SCOPE = "DIFFERENT_SCOPE"
DERIVED = "SERVER_OVERRIDE_OR_DERIVED_DIFFERENCE"
HUMAN = "UNRESOLVED_REQUIRES_HUMAN"
NONE = "NO_MEANINGFUL_DIFFERENCE"
CLASSES = (TRUE_CONFLICT, COMPLEMENTARY, PARSER, TEMPORAL, SCOPE, DERIVED, HUMAN, NONE)

# face visibility
SEEN, HIDDEN, EYES_HIDDEN, BEHIND, FACE_OUT, NEVER = (
    "seen", "hidden", "eyes_hidden_mouth_seen", "from_behind", "face_out_of_frame", "never_shown")
# where somebody is with respect to the frame
IN, PARTLY, OUT = "in_frame", "partly_in_frame", "out_of_frame"
# whether somebody is seen through a doorway (``throughOpeningStatus``; read it with ``opening_status`` only)
THROUGH, NOT_THROUGH, UNRESOLVED, NOT_ASKED = "through", "not_through", "unresolved", "not_asked"
OPENING_STATES = (THROUGH, NOT_THROUGH, UNRESOLVED, NOT_ASKED)

# why a shot has no record (as version 1)
NO_WORDS, NO_SCENE, UNWALKED, UNREADABLE = (rc4_shot_record.NO_WORDS, rc4_shot_record.NO_SCENE,
                                            rc4_shot_record.UNWALKED, rc4_shot_record.UNREADABLE)

# a door's opening in degrees, as the place plan draws it (``rc3_world_model.DOOR_ANGLE`` and ``HALF_OPEN``)
_WIDTH = {"closed": "closed", "ajar": "narrow", "open": "open"}
_WORDS_FIELD = {"start_state": "entry_state", "visual_instruction": "composition"}
_SCREEN = {"left": 0, "center": 1, "right": 2}


@dataclass(frozen=True)
class Readers:
    """The switches the keyframe and clip workers read, as they are: the record is what they would see."""

    agree: bool = False  # ``rc4_shot_agreement.enabled``
    place_plan: bool = False  # ``rc3_place_plan_enabled``
    first_frame: bool = False  # ``rc3_keyframe_fixes_enabled``
    request_fixes: bool = False  # ``rc3_step5_request_fixes.enabled``
    hands_off: bool = False  # ``rc3_door_hands_off.enabled``
    story_in_clips: bool = False  # ``rc4_story_in_clips_enabled``
    shot_spec: bool = False  # ``rc3_shot_spec_enabled``
    handoff: bool = False  # ``rc3_handoff_carry_enabled`` and ``rc3_scene_graph_enabled``
    consistency: bool = False  # ``rc3_step45_consistency_enabled`` (CD-109)
    performance: bool = False  # ``rc3_performance_enabled``
    scene_graph: bool = False  # ``rc3_scene_graph_enabled``: the keyframe's STAGING, without which no PERFORMANCE is sent
    hidden_face_rules: bool = False  # ``rc4_hidden_face_rules_enabled``
    identity: bool = False  # ``rc3_identity_assets_enabled``
    world_model: bool = False  # ``rc3_world_model_enabled``
    fact_gate: bool = False  # ``rc4_fact_gate_enabled``: its keyframe path is not resolved here (``limits``)
    # read by the place plan itself (``rc3_world_model_service``): kept so a change of them makes the record stale
    door_in_picture: bool = False  # ``rc4_door_in_picture_enabled``
    clip_joins: bool = False  # ``rc4_clip_joins_enabled``

    @classmethod
    def of(cls, settings: Any) -> Readers:
        from app.core import rc3_door_hands_off  # noqa: PLC0415 - as the workers read it

        def on(name: str) -> bool:
            return bool(getattr(settings, name, False))

        return cls(agree=rc4_shot_agreement.enabled(settings), place_plan=on("rc3_place_plan_enabled"),
                   first_frame=on("rc3_keyframe_fixes_enabled"),
                   request_fixes=rc3_step5_request_fixes.enabled(settings), hands_off=rc3_door_hands_off.enabled(settings),
                   story_in_clips=on("rc4_story_in_clips_enabled"), shot_spec=on("rc3_shot_spec_enabled"),
                   handoff=on("rc3_handoff_carry_enabled") and on("rc3_scene_graph_enabled"),
                   consistency=on("rc3_step45_consistency_enabled"), performance=on("rc3_performance_enabled"),
                   scene_graph=on("rc3_scene_graph_enabled"), door_in_picture=on("rc4_door_in_picture_enabled"),
                   clip_joins=on("rc4_clip_joins_enabled"),
                   hidden_face_rules=on("rc4_hidden_face_rules_enabled"), identity=on("rc3_identity_assets_enabled"),
                   world_model=on("rc3_world_model_enabled"), fact_gate=on("rc4_fact_gate_enabled"))

    def as_dict(self) -> dict[str, bool]:
        return {k: bool(v) for k, v in self.__dict__.items()}


# ``(approved place record, loaded Direction, shot ID, hand-off facts) -> the place plan`` (``rc3_world_model_service.plan_for``)
PlanFor = Callable[[dict[str, Any], dict[str, Any], str, dict[str, Any] | None], dict[str, Any] | None]


@dataclass
class Inputs:
    """What the workers read from the store, given by the caller (``app.services.rc4_shot_record_v2.gather``)."""

    direction: dict[str, Any]
    readers: Readers = field(default_factory=Readers)
    storyboard: dict[str, Any] | None = None
    storyboard_id: str | None = None
    said_names: dict[str, str] = field(default_factory=dict)  # ``rc3_script.entity_names`` of the run's story pack
    script: dict[str, Any] | None = None  # the run's script: dialogue text stays the beats'
    face_hidden: frozenset[str] = frozenset()  # identity records: faces the source never shows
    places: dict[str, dict[str, Any] | None] = field(default_factory=dict)  # place key -> its world record, as ``record_for``
    plan_for: PlanFor | None = None
    aspect: str | None = None  # the storyboard's picture shape, which the place plan is solved for
    v2_readers: bool = False  # whether this process can read a stamped scene: without, such a shot is recorded as unreadable
    observed: dict[str, dict[str, Any]] = field(default_factory=dict)  # shot ID -> {"frame": doc, "clip": doc}


# --- digests and staleness -------------------------------------------------------------------------------------------------


def _digest(value: Any) -> str:
    return rc4_shot_record._digest(value)


def _observed_digest(seen: dict[str, Any] | None) -> str:
    frame, clip = (seen or {}).get("frame") or {}, (seen or {}).get("clip") or {}
    return _digest({"frame": [frame.get(k) for k in ("imageKey", "drawnAt", "status")] + [_qa(frame.get("visualQa"))],
                    "clip": [clip.get(k) for k in ("chosenVideoKey", "status")] + [_qa(clip.get("visualQa"))]})


_DOC_FIELDS = ("viewpoints", "shotAgreement", "assets", "assetSources")  # stored fields the chain reads


def sources_of(inputs: Inputs) -> dict[str, Any]:
    """Every input the record is built from, by digest: the record is current only while each is the same."""
    doc, board = inputs.direction or {}, inputs.storyboard or {}
    return {
        "directionDigest": doc.get("directionDigest"),
        # what the loaded document holds beside the Direction itself (an owner's camera stand, the agreement, the assets)
        "document": _digest({k: doc.get(k) for k in _DOC_FIELDS}),
        "graphsDigest": rc4_shot_record.graphs_digest(doc),
        "storyboardId": inputs.storyboard_id,
        "storyboardDigest": board.get("storyboardDigest") if inputs.storyboard is not None else None,
        "edits": len(board.get("edits") or []) if inputs.storyboard is not None else 0,
        "places": {k: ({"version": (r or {}).get("version"), "status": (r or {}).get("status"), "digest": _digest(r)}
                       if r is not None else None) for k, r in sorted(inputs.places.items())},
        "faceHidden": sorted(inputs.face_hidden),
        "names": _digest(inputs.said_names),
        "script": _digest(_beats(inputs.script)),
        "readers": inputs.readers.as_dict(),
        "aspect": inputs.aspect,
        "v2Readers": inputs.v2_readers,
        "observed": {k: _observed_digest(v) for k, v in sorted(inputs.observed.items())},
        "builder": BUILDER,
    }


def stale_reasons(record: dict[str, Any] | None, now: dict[str, Any]) -> list[str]:
    """Which inputs changed since ``record`` was built (``now``: ``sources_of`` of the inputs as they are now); a record
    of another schema, or none, is stale as a whole."""
    if not isinstance(record, dict) or record.get("schema") != SCHEMA:
        return ["schema"]
    was = record.get("sources") or {}
    return sorted(k for k in set(was) | set(now) if was.get(k) != now.get(k))


def current(record: dict[str, Any] | None, now: dict[str, Any]) -> bool:
    return not stale_reasons(record, now)


# --- the workers' own steps ------------------------------------------------------------------------------------------------


@contextmanager
def _fixes(readers: Readers) -> Iterator[None]:
    with rc3_step5_request_fixes.applied(readers.request_fixes, hands_off=readers.hands_off):
        yield


def _agreed(inputs: Inputs) -> dict[str, Any]:
    """The Direction as both workers load it: a person's edits, then the agreement (``rc4_shot_agreement.loaded``)."""
    doc = inputs.direction
    if inputs.readers.agree:
        doc = rc4_shot_agreement.loaded(doc, inputs.storyboard, inputs.said_names) or doc
    return doc


def _stood(doc: dict[str, Any], readers: Readers) -> dict[str, Any]:
    return (rc3_camera_side.with_stands(doc) or doc) if readers.place_plan else doc


def _frame_of(inputs: Inputs, shot: dict[str, Any]) -> dict[str, Any]:
    shot_id = str(shot.get("shot_id"))
    frames = ((inputs.storyboard or {}).get("storyboard") or {}).get("frames") or []
    frame = next((f for f in frames if isinstance(f, dict) and f.get("shot_id") == shot_id), None)
    return frame if frame is not None else {"shot_id": shot_id, "asset_ids": list(shot.get("asset_ids") or [])}


def _keyframe(inputs: Inputs, agreed: dict[str, Any], shot_id: str, shot: dict[str, Any]) -> dict[str, Any]:
    """The keyframe worker's steps (``rc3_frame_generation.process_rc3_frame``, fact gate off): the loaded document, who is
    hidden, the camera stands, the frame's assets, what comes later, the expression drawn, the hand-off facts, the spec,
    and the place plan."""
    r, names = inputs.readers, inputs.said_names
    unseen: dict[str, dict[str, str]] = {}
    faces_named: set[str] = set()
    doc = agreed
    if r.agree:
        unseen = rc4_unseen_face.hidden(doc, shot_id, names)
        faces_named = rc4_unseen_face.face_named(rc3_step4_words.shot_of(doc, shot_id),
                                                 rc4_shot_agreement.people_of(doc, shot_id, names))
    frame = _frame_of(inputs, shot)
    if r.place_plan:
        doc = _stood(doc, r)
        frame = rc3_step4_words.as_directed(doc, frame)
    rc3_step5_request_fixes.prime(doc)
    later: dict[str, list[dict[str, str]]] = {"people": [], "items": []}
    if r.story_in_clips:
        later = rc4_clip_story.later(doc, shot_id, names, sg.names_for_shot(doc, shot_id))
        doc = rc4_clip_story.opening_doc(doc, shot_id, later)
        rc3_step5_request_fixes.prime(doc)
    source_faces = set(inputs.face_hidden) if r.identity else set()
    face_hidden = source_faces | set(unseen)
    no_expression = (set(inputs.face_hidden) if r.hidden_face_rules else set()) | set(unseen)
    cd109 = r.handoff and r.consistency
    acting_doc = rc3_frame_prompt.as_drawn(doc) if r.place_plan else doc
    carry = (rc3_handoff_carry.facts_for_shot(
        acting_doc, shot_id, first_frame=r.first_frame, partners=True,
        **({"consistency": True, "performance": r.performance, "face_hidden": no_expression} if cd109 else {}))
             if r.handoff else None)
    # the PERFORMANCE block the keyframe is built from (``rc3_frame_generation``, Batch 4 and CD-109 G), read as its WHO
    # lines read it (``rc3_frame_prompt._acting``)
    performance = None
    if r.performance and r.scene_graph:  # the worker sends PERFORMANCE only beside a STAGING block
        performance = (carry or {}).get("performance") if cd109 else None
        performance = performance or sg.performance_for_shot(
            acting_doc, shot_id, {}, first_frame=r.first_frame, **({"face_hidden": no_expression} if no_expression else {}))
        if performance and r.story_in_clips:
            performance = rc4_approved_acting.as_approved(performance, acting_doc, shot_id, first=True)
    spec, unnamed = None, []
    if r.shot_spec:
        spec = rc3_shot_spec.build(doc, shot_id, face_hidden)
        if r.place_plan:
            unnamed = [str(p.get("entityId")) for p in rc3_step4_words.unnamed_items(doc, shot_id, spec)]
            spec = rc3_step4_words.directed_spec(doc, shot_id, spec)
        spec = rc4_clip_story.without_later(rc4_unseen_face.turned_away(spec, unseen, faces_named), later)
    place = _place_record(inputs, frame)
    plan = None
    if r.world_model and not r.fact_gate and place is not None and place.get("status") == "approved" and inputs.plan_for:
        plan = inputs.plan_for(place, doc, shot_id, carry)
    # The keyframe's text says "half open" for a door its words have half open (``as_said``, then
    # ``rc3_frame_prompt.half_open``) only where the worker compiles it: the place plan on, a planned place planned for the
    # shot, and a spec (``plan_on and shot_spec and planRecord``). The clip's text never does.
    half = False
    if (r.place_plan and spec is not None and plan is not None and plan.get("ok") and place is not None
            and wm.planned(place) and rc3_step4_words.half_open(rc3_step4_words.shot_of(doc, shot_id))):
        said = wm.shot_inputs(doc, shot_id, None)
        half = bool(said) and any(o.get("ajarAngle") for o in wm.half_open(place, said).get("openings") or [])
    return {"doc": doc, "acting_doc": acting_doc, "frame": frame, "unseen": unseen, "later": later, "carry": carry,
            "spec": spec, "unnamed": unnamed, "place": place, "plan": plan, "face_hidden": face_hidden, "half": half,
            "acting": rc3_frame_prompt._acting(performance) if performance else {}}


def _clip(inputs: Inputs, agreed: dict[str, Any], shot_id: str) -> dict[str, Any]:
    """The clip worker's steps (``rc3_clip_generation._generate_in``): the loaded document, the faces hidden for the whole
    clip, the camera stands."""
    unseen = rc4_unseen_face.in_a_clip(agreed, shot_id, inputs.said_names) if inputs.readers.agree else {}
    doc = _stood(agreed, inputs.readers)
    rc3_step5_request_fixes.prime(doc)
    return {"doc": doc, "unseen": unseen}


def _place_record(inputs: Inputs, frame: dict[str, Any]) -> dict[str, Any] | None:
    """The first of the frame's places that has a world record, as ``rc3_world_model_service.record_for`` picks it."""
    for asset_id in frame.get("asset_ids") or []:
        if str(asset_id).startswith("BG:") and inputs.places.get(str(asset_id)) is not None:
            return inputs.places[str(asset_id)]
    return None


# --- helpers ---------------------------------------------------------------------------------------------------------------


def _beats(script: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for scene in (script or {}).get("scenes") or []:
        for beat in (scene or {}).get("beats") or []:
            if isinstance(beat, dict) and beat.get("beat_id"):
                out[str(beat["beat_id"])] = beat
    return out


def _qa(qa: Any) -> list[dict[str, Any]]:
    """A generated picture's or clip's check, as ``[{id, ok, severity, question}]``."""
    items = qa.get("items") if isinstance(qa, dict) else qa
    out = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        verdict = item.get("verdict") if "verdict" in item else item.get("answer")
        ok = item.get("ok") if "ok" in item else item.get("passed")
        if ok is None and isinstance(verdict, str):
            ok = verdict.lower() in ("yes", "pass", "passed", "true")
        out.append({"id": item.get("id") or item.get("key"), "ok": ok, "severity": item.get("severity"),
                    "question": item.get("question") or item.get("text")})
    return out


def _who_names(doc: dict[str, Any], shot_id: str, said: dict[str, str]) -> dict[str, str]:
    english = sg.names_for_shot(doc, shot_id) or {}
    return {k: (said.get(k) or v or k) for k, v in english.items()}


def _performances(staged: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(p.get("entity_id")): p for p in staged.get("performances") or [] if isinstance(p, dict) and p.get("entity_id")}


def _expression(p: dict[str, Any] | None) -> dict[str, Any]:
    p = p or {}
    start = p.get("start_nuance") or p.get("nuance")
    return {"start": start, "during": p.get("nuance"), "end": p.get("end_nuance") or p.get("nuance"),
            "path": list(p.get("nuance_path") or []), "strength": p.get("intensity")}


def _door_width(position: Any, half: bool) -> dict[str, Any]:
    """A door's opening as each source gives it: staging's state, the words' "half open", one width or several."""
    state = wm.door_state(str(position or "").split(" ")[0] if position else None)
    said = {STAGING: _WIDTH[state]}
    if half and state == "ajar":
        said[DIRECTION] = "half"
    return said


def _set(record: dict[str, Any], prov: dict[str, Any], path: str, final: Any, source: str, *, original: Any = None,
         transforms: list[str] | None = None, person: bool = False, derived: bool = False, parsed: str | None = None) -> None:
    prov[path] = {"source": source, "original": final if original is None else original, "final": final,
                  "transforms": list(transforms or []), "editedByPerson": person, "derived": derived,
                  **({"parsedBy": parsed} if parsed else {})}


# --- a person's edits ------------------------------------------------------------------------------------------------------


def _edits(inputs: Inputs, shot_id: str) -> list[dict[str, Any]]:
    """Every edit a person made of this shot's card, the last of each field first: what, before, after, by whom, when, why;
    and whether it is in force (``rc4_frame_words.with_edits`` puts it on the loaded Direction)."""
    out = []
    for e in reversed((inputs.storyboard or {}).get("edits") or []):
        if not isinstance(e, dict) or e.get("shotId") != shot_id or not e.get("field"):
            continue
        out.append({"field": _WORDS_FIELD.get(str(e["field"]), str(e["field"])), "before": e.get("before"),
                    "after": e.get("after"), "by": (e.get("by") or {}).get("id"), "at": e.get("at"),
                    "reason": e.get("reason"), "kind": e.get("kind")})
    return out


def _edited_fields(direction: dict[str, Any], edited: dict[str, Any] | None, shot_id: str) -> list[str]:
    """The Direction fields a person's edit replaces in this shot, as ``with_edits`` applies them."""
    before, after = rc3_step4_words.shot_of(direction, shot_id) or {}, rc3_step4_words.shot_of(edited, shot_id) or {}
    return [f for f in ("entry_state", "composition", "focus", "exit_state", "camera_movement", "acting")
            if before.get(f) != after.get(f)]


# --- the parts of one shot -------------------------------------------------------------------------------------------------


def _groups(shot: dict[str, Any], people: dict[str, dict[str, Any]], cast: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Who the words place together as one group, and where the group is; the people stay placed one by one in ``people``.
    Only people in the picture; a phrase the reader gives to more people than are in the picture is marked ``ambiguous``,
    never merged."""
    said = rc4_shot_agreement.placed(shot, people)
    tagged = [k for k, v in said.items() if v.get("group")]
    seen = {c["who"]: c for c in cast}
    members = [k for k in tagged if k in seen]
    if len(members) < 2:
        return []
    ordered = sorted(members, key=lambda k: (_SCREEN.get(str(seen[k].get("screen")), 1), k))
    first = said[members[0]]
    return [{"members": ordered, "screen": first.get("screen"), "depth": first.get("depth"),
             "order": [{"who": k, "screen": seen[k].get("screen")} for k in ordered],
             "relation": "embrace" if rc3_step4_words.touching(shot) else None,
             "ambiguous": len(members) != len(tagged), "parsedBy": "rc4_shot_agreement.placed"}]


def _group_fits(group: dict[str, Any]) -> bool:
    """Whether the people's own sides lie inside the group's: a group in the centre holds any sides; one at a side, the
    centre and that side."""
    screen = group.get("screen")
    sides = {o.get("screen") for o in group.get("order") or []}
    if screen in (None, "center"):
        return True
    return sides <= {"center", screen}


_NO_ZONE = "no_zone"  # the walk gives the person no zone at the first frame
_UNDESCRIBED = "undescribed_zone"  # the person's zone has no description, and a far side's zone has none either
_SHARED_DESCRIPTION = "shared_description"  # another zone has the same description as the person's far-side zone
_SEVERAL_DOORS = "several_doors"  # the zone is the far side of more than one door, or two doors lie between
_NO_CAMERA_ZONE = "no_camera_zone"  # the walk does not say in which zone the camera stands
_DOOR_UNKNOWN = "door_state_unknown"  # nothing says whether the door between is open at the first frame
_DOOR_DISAGREE = "door_state_source_disagreement"  # staging and the words differ on open or closed, and so does the answer
_POSITION_DISAGREE = "position_source_disagreement"  # the words have the person on the threshold, staging in a zone beside it
_ANGLE_UNCERTAIN = "door_opening_angle_uncertain"  # the sources give two widths, and the plan does not show them seen at both
_NOT_RECORDED = "far_side_not_recorded"  # the words speak of an open door, and nothing says on which side of it somebody is


def _beyond_door(zone_id: Any, far_side: list[Any], zones: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """``(door, unresolved)``: the door a zone lies beyond, by zone ID, never by words. The carry keeps each far side as
    its zone's description (``rc3_handoff_carry.described``); each is mapped back to the zone IDs with exactly that
    description, by the same function. ``unresolved`` (``{reason, doors}``) says why no door could be chosen: no zone, a
    description that two zones share, a zone beyond several doors, or an undescribed zone beside an undescribed far
    side. Text is never matched in part, and nothing is chosen among candidates."""
    entries = [d for d in far_side if isinstance(d, dict) and d.get("door")]
    if not entries:
        return None, None
    if not isinstance(zone_id, str) or zone_id not in zones:
        return None, {"reason": _NO_ZONE, "doors": []}
    mine = rc3_handoff_carry.described(zones, zone_id)
    if mine is None:
        doors = sorted({str(d["door"]) for d in entries if d.get("zone") is None})
        return None, ({"reason": _UNDESCRIBED, "doors": doors} if doors else None)
    doors = sorted({str(d["door"]) for d in entries if d.get("zone") == mine})
    if not doors:
        return None, None
    twins = sorted(z for z in zones if rc3_handoff_carry.described(zones, z) == mine)
    if twins != [zone_id]:
        return None, {"reason": _SHARED_DESCRIPTION, "doors": doors, "zones": twins}
    if len(doors) > 1:
        return None, {"reason": _SEVERAL_DOORS, "doors": doors}
    return doors[0], None


def _through_opening(zone_id: Any, camera_zone: Any, far_side: list[Any], zones: dict[str, Any],
                     states: dict[str, str]) -> tuple[str | None, dict[str, Any] | None]:
    """``(door, unresolved)``: the open door between the camera and a person in the frame. The far side of a door says
    where a zone is, not that anybody is seen through it: that needs the camera on the other side, and the door not
    closed at the first frame (``states``: each door's state then). A camera beyond the door sees the people inside
    through it. Nobody is seen through a door from their own zone, or from another zone on the same side of it."""
    entries = [d for d in far_side if isinstance(d, dict) and d.get("door") and states.get(str(d["door"])) != "closed"]
    if not entries:
        return None, None
    person, unresolved = _beyond_door(zone_id, entries, zones)
    if unresolved:
        return None, unresolved
    if not isinstance(camera_zone, str) or camera_zone not in zones:
        return None, {"reason": _NO_CAMERA_ZONE, "doors": sorted({str(d["door"]) for d in entries})}
    camera, unresolved = _beyond_door(camera_zone, entries, zones)
    if unresolved:
        return None, unresolved
    between = sorted({person, camera} - {None})
    if not between or person == camera:
        return None, None  # the same zone, both inside, or both beyond the same door
    if len(between) > 1:
        return None, {"reason": _SEVERAL_DOORS, "doors": between}
    if between[0] not in states:
        return None, {"reason": _DOOR_UNKNOWN, "doors": between}
    return between[0], None


def _across(zone_id: Any, camera_zone: Any, sides: dict[str, list[tuple[str, str]]], zones: dict[str, Any],
            states: dict[str, str]) -> tuple[str | None, dict[str, Any] | None]:
    """``(door, unresolved)`` as ``_through_opening``, for the doors the walk records no far side of (a door inside the
    flat, a scene with a room): by the two zones staging puts each door between. Somebody in neither is on a side nothing
    names. ``sides``: ``{door: [(zone, zone)]}``."""
    through, unknown = [], []
    for door, betweens in sides.items():
        if states.get(door) == "closed" or (zone_id == camera_zone and zone_id in zones):
            continue
        for between in betweens:
            here, there = zone_id in between, camera_zone in between
            if here and there:
                through.append(door)
            elif zone_id not in zones:
                unknown.append((_NO_ZONE, door))
            elif camera_zone not in zones:
                unknown.append((_NO_CAMERA_ZONE, door))
            elif here or there:
                unknown.append((_NOT_RECORDED, door))
    if len(through) == 1:
        if through[0] not in states:
            return None, {"reason": _DOOR_UNKNOWN, "doors": through}
        return through[0], None
    if through:
        return None, {"reason": _SEVERAL_DOORS, "doors": sorted(set(through))}
    if unknown:
        return None, {"reason": unknown[0][0], "doors": sorted({door for _reason, door in unknown})}
    return None, None


def _other_doors(openings: dict[str, Any], far_side: list[Any], zones: dict[str, Any], spoken: list[frozenset[str]],
                 present: set[Any]) -> dict[str, list[tuple[str, str]]]:
    """The doors with no far side in the walk that the shot still asks about: the words speak of one that may be this one
    (``spoken``: the kinds of door each statement names), or people, or a person and the camera (``present``: their
    zones), are on its two sides."""
    recorded, out = set(_far_doors(far_side)), {}
    for opening_id, a, b in rc3_handoff_carry.relevant_openings(zones, openings):
        door = str((openings.get(opening_id) or {}).get("description") or "").strip().rstrip(".")
        if door and door not in recorded and doorway.is_doorway(opening_id, door) and ({a, b} <= present or any(doorway.means(k, door) for k in spoken)):
            out.setdefault(door, []).append((a, b))
    return out


def _widths(doors: list[dict[str, Any]], said: list[doorway.SaidDoor], place: dict[str, Any] | None,
            plan: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """The doors the sources open to two widths (staging has ajar, a narrow gap, or open; the words any of three):
    ``{door: {staging, direction, seen}}``, ``seen`` the people whose line from the planned camera is free at both, so that
    the difference changes nothing. A line blocked at both, or a door the plan does not have open, confirms nothing. The
    planned points never answer the question themselves: they only keep an answer the zones gave."""
    out: dict[str, dict[str, Any]] = {}
    for d in doors:
        start = d.get("start") or {}
        staged = {"ajar": doorway.NARROW, "open": doorway.WIDE}.get(str(start.get("state")))
        words = {s.width for s in said if s.width and doorway.means(s.kinds, d["door"])}
        words |= {start["width"][DIRECTION]} if DIRECTION in (start.get("width") or {}) else set()
        if staged is None or not words - {staged}:
            continue
        out[d["door"]] = {STAGING: start["width"][STAGING], DIRECTION: "/".join(sorted(words)),
                          "seen": _seen_at(d, {_ANGLE[w] for w in {staged, *words}}, place, plan)}
    return out


_ANGLE = {doorway.NARROW: wm.DOOR_ANGLE["ajar"], doorway.HALF: wm.HALF_OPEN, doorway.WIDE: wm.DOOR_ANGLE["open"]}


def _seen_at(door: dict[str, Any], angles: set[float], place: dict[str, Any] | None, plan: dict[str, Any] | None) -> set[str]:
    """Who the plan's camera sees past the leaf at each of these angles; nobody where the plan cannot say."""
    key = (door.get("design") or {}).get("openingId")
    if not key or not (plan and plan.get("ok")) or (plan.get("doors") or {}).get(key) not in ("ajar", "open"):
        return set()

    def point(at: Any) -> tuple[float, float] | None:
        xy = (at.get("x"), at.get("y")) if isinstance(at, dict) else ()
        return xy if len(xy) == 2 and all(isinstance(v, int | float) for v in xy) else None

    camera = point(plan.get("camera"))
    states = {**plan["doors"], key: "ajar"}  # the one state whose angle a place record can carry
    records = [{**(place or {}), "openings": [{**o, "ajarAngle": a} if o.get("openingId") == key else o
                                              for o in (place or {}).get("openings") or []]} for a in angles]
    return {who for who, at in (plan.get("placed") or {}).items() if camera and (p := point(at))
            and not any(wm.blocked(r, camera, p, states) for r in records)}


def _asks(loaded_shot: dict[str, Any], people: dict[str, dict[str, Any]], doors: list[dict[str, Any]],
          followed: list[dict[str, Any]], openings: dict[str, Any], place: dict[str, Any] | None,
          plan: dict[str, Any] | None) -> dict[str, Any]:
    """What the Direction's words say of the shot's doors, for ``_visibility``: ``doors`` and ``threshold``
    (``rc4_doorway_words``), ``widths`` (``_widths``), the scene's ``openings``, and ``staged``: each door's own state in
    staging where the agreement opened it to follow the words (both requests get the words' state; the difference stays)."""
    entry = str(loaded_shot.get("entry_state") or "")
    said = doorway.said_doors(entry)
    ids = {c.get("door") for c in followed if c.get("what") == "door_open"}  # it opens a door staging has closed, nothing else
    return {"doors": said, "threshold": doorway.on_the_threshold(entry, people), "widths": _widths(doors, said, place, plan),
            "openings": openings,
            "staged": {str((o or {}).get("description") or "").strip().rstrip("."): "closed"
                       for i, o in openings.items() if i in ids}}


def _seen_through(who: str, zone: Any, camera_zone: Any, far_side: list[Any], others: dict[str, list[tuple[str, str]]],
                  zones: dict[str, Any], states: dict[str, str], said: dict[str, Any]) -> tuple[str | None, dict[str, Any] | None]:
    """``(door, unresolved)``: the answer by staging's zones and the doors as both requests get them, and only where the
    other source gives the same one: no source is preferred, and one that is silent disputes nothing. Unresolved keeps its
    first reason; ``also`` holds every further one, so that settling the first does not hide the next."""
    def solve(with_states: dict[str, str]) -> tuple[str | None, dict[str, Any] | None]:
        recorded = _through_opening(zone, camera_zone, far_side, zones, with_states)
        return recorded if recorded != (None, None) else _across(zone, camera_zone, others, zones, with_states)

    door, unresolved = answer = solve(states)
    open_questions = [unresolved] if unresolved else []
    asked = sorted({*_far_doors(far_side), *others})
    near = [d for d in asked if any(who in names and doorway.means(kinds, d) for names, kinds in said.get("threshold") or ())]
    if near:
        open_questions.append({"reason": _POSITION_DISAGREE, "doors": near, "sources": {STAGING: zone, DIRECTION: "on_the_threshold"}})
    for name in asked:
        state = states.get(name)
        staged = (said.get("staged") or {}).get(name, state)
        words = {s.state for s in said.get("doors") or () if doorway.means(s.kinds, name)}
        if state and any((s == "closed") != (state == "closed") and solve({**states, name: s}) != answer for s in {staged, *words}):
            open_questions.append({"reason": _DOOR_DISAGREE, "doors": [name],
                                   "sources": {STAGING: staged, DIRECTION: "/".join(sorted(words or {state}))}})
    width = (said.get("widths") or {}).get(door)
    if width and who not in width["seen"]:
        open_questions.append({"reason": _ANGLE_UNCERTAIN, "doors": [door], "sources": {k: width[k] for k in (STAGING, DIRECTION)}})
    if not open_questions:
        return answer
    first, *rest = open_questions
    return None, {**first, **({"also": rest} if rest else {})}


def _far_doors(far_side: list[Any]) -> list[str]:
    return sorted({str(d["door"]) for d in far_side if isinstance(d, dict) and d.get("door")})


def opening_status(person: dict[str, Any]) -> str:
    """Whether a person (a row of ``state.visibility``) is seen through a doorway: ``through`` (``throughOpening`` names the
    door), ``not_through``, ``unresolved`` (``throughOpeningUnresolved`` says why) or ``not_asked`` (no door
    of the scene stands between anybody here, and the words speak of none). The only way to read it: ``throughOpening`` is None for the last three, so
    None alone never means "no". A row without a status, or one its own fields contradict, raises."""
    status = person.get("throughOpeningStatus")
    fields = (person.get("throughOpening") is not None, person.get("throughOpeningUnresolved") is not None)
    if status not in OPENING_STATES or fields != (status == THROUGH, status == UNRESOLVED):
        raise ValueError(f"no readable throughOpeningStatus: {status!r} with {person.get('throughOpening')!r} and "
                         f"{person.get('throughOpeningUnresolved')!r}")
    return status


def _visibility(people: dict[str, str], start: dict[str, Any], unseen: dict[str, dict[str, str]],
                clip_unseen: dict[str, dict[str, str]], never: set[str], walk: dict[str, Any],
                characters: dict[str, Any] | None = None, zones: dict[str, Any] | None = None,
                camera_zone: Any = None, doors: list[dict[str, Any]] | None = None,
                said: dict[str, Any] | None = None) -> dict[str, dict[str, Any]]:
    """Per person: in, partly in or out of the frame, which part shows, how much of the face, and whether they are seen
    through a doorway (by the zone IDs of the person and the camera and the door's state at the first frame:
    ``_seen_through``, which keeps it only where the Direction's words, ``said`` from ``_asks``, give the same); somebody out
    of the frame is seen through nothing. ``throughOpeningStatus`` says which of the four answers it is."""
    characters, zones = characters or {}, zones or {}
    states = {d["door"]: d["start"]["state"] for d in doors or [] if d.get("start")}
    far_side = walk.get("farSide") or []
    said = said or {}
    spoken = [s.kinds for s in said.get("doors") or ()] + [kinds for _names, kinds in said.get("threshold") or ()]
    in_view = {(characters.get(str(p.get("ref"))) or {}).get("zone")
               for p in [*(start.get("in_frame") or []), *(start.get("partly_in_frame") or [])]}
    others = _other_doors(said.get("openings") or {}, far_side, zones, spoken, in_view | {camera_zone})
    rows = {**{p.get("ref"): (IN, p) for p in start.get("in_frame") or []},
            **{p.get("ref"): (PARTLY, p) for p in start.get("partly_in_frame") or []},
            **{p.get("ref"): (OUT, p) for p in start.get("not_in_frame") or []}}
    out: dict[str, dict[str, Any]] = {}
    for who, (where, p) in rows.items():
        if not who:
            continue

        def face(found: dict[str, dict[str, str]]) -> str:
            f = found.get(who)
            if not f:
                return NEVER if who in never else SEEN
            if f.get(rc4_unseen_face.BEHIND):
                return BEHIND
            return EYES_HIDDEN if f.get("mouth") else HIDDEN

        door, unresolved = None, None
        asked = bool(_far_doors(far_side) or others)
        if asked and where != OUT:
            door, unresolved = _seen_through(str(who), (characters.get(who) or {}).get("zone"), camera_zone, far_side, others,
                                             zones, states, said)
        out[who] = {"name": people.get(who) or who, "frame": where, "fragment": p.get("shown_as"),
                    "face": {"start": face(unseen) if where != OUT else None,
                             "clip": face(clip_unseen) if where != OUT else None,
                             "words": (unseen.get(who) or clip_unseen.get(who) or {}).get("words")},
                    "throughOpening": door, "throughOpeningUnresolved": unresolved,
                    "throughOpeningStatus": (NOT_ASKED if not asked else UNRESOLVED if unresolved else THROUGH if door
                                             else NOT_THROUGH)}
    return out


def _doors(start: list[dict[str, Any]], end: list[dict[str, Any]], half: bool, place: dict[str, Any] | None,
           plan: dict[str, Any] | None, keyframe_half: bool = False) -> list[dict[str, Any]]:
    """Each door of the shot: its hinge and swing (the approved place record), and at the start and end its state, its
    width by each source, what blocks it; with the place plan, the angle it is drawn at."""
    openings = {str(o.get("label") or o.get("name") or o.get("openingId")).lower(): o
                for o in (place or {}).get("openings") or [] if isinstance(o, dict)}
    by_name: dict[str, dict[str, Any]] = {}
    for phase, rows in (("start", start), ("end", end)):
        for d in rows or []:
            name = str(d.get("door") or "")
            entry = by_name.setdefault(name, {"door": name})
            width = _door_width(d.get("position"), half and phase == "start")
            entry[phase] = {"state": wm.door_state(str(d.get("position") or "").split(" ")[0]), "width": width,
                            "agreed": len(set(width.values())) == 1, "blockedBy": d.get("blocked_by"),
                            "blockedWith": d.get("blocked_with")}
            if phase == "start":
                # what each request says of it: the keyframe's text one width, the clip's both the words and staging's
                entry["sent"] = {"keyframe": ["half"] if keyframe_half and width.get(DIRECTION) else [width[STAGING]],
                                 "clip": sorted(set(width.values()))}
    for name, entry in by_name.items():
        o = openings.get(name.lower()) or next((v for k, v in openings.items() if k and k in name.lower()), None)
        if o:
            entry["design"] = {"openingId": o.get("openingId"), "hinge": o.get("hinge"), "swingInto": o.get("swingInto"),
                               "rooms": o.get("rooms"), "kind": o.get("kind"), "source": STEP3}
    if plan and plan.get("ok"):
        for key, state in (plan.get("doors") or {}).items():
            match = next((e for e in by_name.values() if (e.get("design") or {}).get("openingId") == key), None)
            if match is not None:
                match["planned"] = {"state": state, "angle": next((o.get("ajarAngle") for o in (place or {}).get("openings") or []
                                                                   if isinstance(o, dict) and o.get("openingId") == key), None)}
    return list(by_name.values())


def _lines(shot: dict[str, Any], staged: dict[str, Any], beats: dict[str, dict[str, Any]], in_frame: set[str]) -> list[dict[str, Any]]:
    """One line per dialogue beat of the shot (the script's text stays authoritative, referred to by beat), with the
    delivery staging gives its speaker. Staging has one line object per performance: a speaker with several lines shares it
    (``deliveryShared``)."""
    perf = _performances(staged)
    rows = []
    for beat_id in shot.get("primary_beat_ids") or []:
        beat = beats.get(str(beat_id)) or {}
        if beat.get("kind") != "dialogue":
            continue
        # only a real ID speaks: an empty or missing reference is no speaker, never a placeholder ID ("None", "")
        speakers = [a for a in beat.get("actor_refs") or [] if isinstance(a, str) and a]
        who = speakers[0] if speakers else None
        staged_perf = perf.get(who) if who is not None else None  # no speaker: no performer is looked up
        line = (staged_perf or {}).get("line") or {}
        rows.append({"beat": str(beat_id), "speaker": who, "to": line.get("addressee"),
                     "onScreen": (who in in_frame) if who else None, "delivery": beat.get("delivery"),
                     "loudness": line.get("loudness"), "pace": line.get("pace"), "conceal": line.get("conceal"),
                     "emotion": (staged_perf or {}).get("nuance"), "textFrom": SCRIPT,
                     # How a request says it: the script's text, each ellipsis a full stop (the text itself unchanged).
                     "spokenAs": "rc3_dialogue.calm_pauses"})
    speakers_of = [r["speaker"] for r in rows if r["speaker"] is not None]  # two lines with no speaker share nobody's
    shared = {who for who in speakers_of if speakers_of.count(who) > 1}
    for r in rows:
        r["deliveryShared"] = r["speaker"] in shared
    return rows


def _camera(staged: dict[str, Any], walk: dict[str, Any], stand: dict[str, Any] | None, owner: dict[str, Any],
            shot: dict[str, Any], plan: dict[str, Any] | None, followed: list[dict[str, Any]], shot_id: str,
            prov: dict[str, Any]) -> dict[str, Any]:
    cam = staged.get("camera") or {}
    walked = walk.get("camera") or {}
    words_size, words_angle = rc3_key_shots.framing(shot)
    out: dict[str, Any] = {
        "size": cam.get("size"), "angle": cam.get("angle"), "move": cam.get("move"), "toward": cam.get("toward"),
        "detail": bool(cam.get(rc4_shot_agreement.DETAIL)), "bothSides": bool(cam.get("both")),
        "stand": walked.get("zone"), "door": walked.get("opening"), "doorSide": (stand or {}).get("side"),
        "words": {"size": consistency.SIZE_NAMES.get(words_size), "angle": consistency.ANGLE_NAMES.get(words_angle),
                  "parsedBy": "rc3_key_shots.framing"},
        "position": None,
    }
    for key in ("size", "angle", "move", "toward"):
        _set(out, prov, f"camera.{key}", cam.get(key), STAGING)
    if out["detail"]:
        _set(out, prov, "camera.detail", True, DIRECTION, original=False, transforms=["rc4_shot_agreement.on_a_detail"],
             derived=True, parsed="rc4_shot_agreement")
    if out["stand"] is not None:
        source = PERSON if (owner.get(shot_id) or {}).get("stand") else DIRECTION if stand else WALKER
        _set(out, prov, "camera.stand", out["stand"], source, transforms=["rc3_camera_side.with_stands"] if stand else [],
             derived=source != PERSON, parsed="rc3_camera_side" if source == DIRECTION else None)
    if plan and plan.get("ok"):
        c = plan.get("camera") or {}
        out["position"] = {k: c.get(k) for k in ("room", "x", "y", "z", "yaw", "pitch", "hfov", "distance")}
        out["height"] = c.get("z")
        out["looksAt"] = plan.get("lookingAt")
        _set(out, prov, "camera.position", out["position"], PLACE_PLAN, transforms=["rc3_world_model_service.plan_for"],
             derived=True)
    if any(c.get("what") == "on_a_detail" for c in followed):
        out["detail"] = True
    return out


def _people_rows(start: dict[str, Any], perf: dict[str, dict[str, Any]], followed: list[dict[str, Any]],
                 prov: dict[str, Any]) -> list[dict[str, Any]]:
    moved = {c.get("who"): c for c in followed if c.get("what") in ("moved", "put_in")}
    laid = {c.get("from") for c in followed if c.get("what") == "laid_down"}
    rows = []
    for p in start.get("in_frame") or []:
        who = str(p.get("ref"))
        e = _expression(perf.get(who))
        rows.append({"who": who, "name": p.get("name"), "screen": p.get("screen"), "depth": p.get("depth"),
                     "where": p.get("where"), "pose": p.get("posture"), "facing": p.get("facing"),
                     "holding": [{"item": h, "hand": None} for h in p.get("holding") or []],
                     "expression": e["start"], "gaze": (perf.get(who) or {}).get("gaze")})
        change = moved.get(who)
        _set({}, prov, f"start.cast.{who}.screen", p.get("screen"), DIRECTION if change else STAGING,
             original=((change or {}).get("from") or {}).get("screen") if isinstance((change or {}).get("from"), dict)
             else (change or {}).get("from"),
             transforms=[f"rc4_shot_agreement.{change.get('what')}"] if change else [], derived=bool(change),
             parsed="rc4_shot_agreement.placed" if change else None)
        _set({}, prov, f"start.cast.{who}.expression", e["start"], STAGING)
        if who in laid:
            _set({}, prov, f"start.cast.{who}.holding", [], DIRECTION, transforms=["rc4_shot_agreement.laid_down"],
                 derived=True, parsed="rc4_shot_agreement")
    return rows


def _walked(doc: dict[str, Any], shot_id: str) -> tuple[dict[str, Any] | None, dict[str, Any] | None,
                                                             dict[str, Any], dict[str, Any]]:
    """The walker's state at the start and at the end of the shot (``walk``: ``states[i]`` starts shot i; for a stamped
    graph the same first frame the carry reads, ``walk_v2``), and the scene's zones and openings by ID."""
    graph = sg._current_graph_with(doc, shot_id)
    if graph is None:
        return None, None, {}, {}
    ids = [str(s.get("shot_id")) for s in sg._scene(graph).get("shots") or []]
    if shot_id not in ids:
        return None, None, {}, {}
    states, _ = sg.walk(graph)
    i = ids.index(shot_id)
    return ((states[i] if i < len(states) else None), (states[i + 1] if i + 1 < len(states) else None),
            sg._zones(sg._scene(graph)), sg._openings(sg._scene(graph)))


def _changes(began: dict[str, Any] | None, ended: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What the walk changes during the shot, person by person and door by door: planned, never observed."""
    out = []
    people_then, people_now = (began or {}).get("characters") or {}, (ended or {}).get("characters") or {}
    for who in sorted(set(people_then) | set(people_now)):
        a, b = people_then.get(who) or {}, people_now.get(who) or {}
        for key in ("present", "zone", "posture", "facing", "holding"):
            if a.get(key) != b.get(key):
                out.append({"who": who, "what": key, "from": a.get(key), "to": b.get(key)})
    doors_then = {k: (v or {}).get("position") for k, v in ((began or {}).get("openingsV2") or {}).items()}
    doors_now = {k: (v or {}).get("position") for k, v in ((ended or {}).get("openingsV2") or {}).items()}
    for door in sorted(set(doors_then) | set(doors_now)):
        if doors_then.get(door) != doors_now.get(door):
            out.append({"who": door, "what": "door", "from": doors_then.get(door), "to": doors_now.get(door)})
    return out


# --- conflicts -------------------------------------------------------------------------------------------------------------


def _conflict(shot_id: str, kind: str, cls: str, **detail: Any) -> dict[str, Any]:
    return {"shotId": shot_id, "kind": kind, "class": cls, **detail}


def _two_sizes(text: str) -> bool:
    """Whether the words name two size families in one framing phrase ("와이드 미디엄", "클로즈 미디엄"): the reader then
    reads one of them, and the difference is the reading's, not a decision."""
    found = {w for w in ("와이드", "미디엄", "클로즈", "풀", "롱", "익스트림") if w in text}
    return len(found) >= 2


def _conflicts(shot_id: str, shot: dict[str, Any], record: dict[str, Any], followed: list[dict[str, Any]],
               words_said: dict[str, dict[str, Any]], findings: list[dict[str, Any]], edited: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    cam = record["state"]["camera"]
    words = " ".join(str(shot.get(f) or "") for f in ("composition", "camera_movement"))
    steps = rc4_shot_agreement.framing_differs(shot, {"size": cam["size"], "angle": cam["angle"]}) or {}
    for key, kind in (("size", "framing_size"), ("angle", "framing_angle")):
        if not steps.get(key):
            continue
        cls = PARSER if key == "size" and _two_sizes(words) else TRUE_CONFLICT
        out.append(_conflict(shot_id, kind, cls, staging=cam[key], words=cam["words"][key], steps=steps[key], sent="both",
                             note="the keyframe's SHOT line is staging's; its WHAT HAPPENS quotes the words"))
    for change in followed:
        what = change.get("what")
        out.append(_conflict(shot_id, rc4_shot_record._FOLLOWED_KIND.get(what, str(what)), DERIVED, change=what,
                             **{k: v for k, v in change.items() if k != "what"},
                             note="the agreement made the scene follow the words; both requests get the words' value"))
    groups = record["state"]["composition"]["groups"]
    grouped = {m for g in groups for m in g["members"]}
    for g in groups:
        cls = COMPLEMENTARY if _group_fits(g) else TRUE_CONFLICT
        out.append(_conflict(shot_id, "group_position", cls, group=g["screen"], members=g["order"],
                             ambiguous=g["ambiguous"]))
    for person in record["state"]["start"]["cast"]:
        said = words_said.get(person["who"])
        if (not said or said.get("group") or person["who"] in grouped or not said.get("screen")
                or said["screen"] == person["screen"]
                or any(c.get("who") == person["who"] and c.get("what") in ("moved", "put_in") for c in followed)):
            continue
        out.append(_conflict(shot_id, "position", TRUE_CONFLICT, who=person["who"], staging=person["screen"],
                             words=said["screen"], sent="both"))
    for door in record["state"]["space"]["doors"]:
        start = door.get("start") or {}
        if start and not start.get("agreed"):
            sent = door.get("sent") or {}
            out.append(_conflict(shot_id, "door_width", TRUE_CONFLICT, door=door["door"], widths=start["width"],
                                 keyframe=sent.get("keyframe"), clip=sent.get("clip"),
                                 note="staging has only ajar (a narrow gap); the words have it half open. The keyframe's text "
                                      "says half open where the place is planned; the clip gets both"))
    for who, v in record["state"]["visibility"].items():
        if opening_status(v) == UNRESOLVED:
            out.append(_conflict(shot_id, "through_opening", HUMAN, who=who, **v["throughOpeningUnresolved"],
                                 note="whether they are seen through the doorway is open: neither yes nor no"))
        kf = (record["requests"]["keyframe"]["faces"] or {}).get(who)
        if v["face"]["start"] == EYES_HIDDEN and kf == "hidden":
            out.append(_conflict(shot_id, "partial_face", DERIVED, who=who, words=EYES_HIDDEN, sent=["mouth shows", "face not shown"],
                                 note="the spec holds one flag (faceHidden); the PERFORMANCE line reads it as no face"))
    for p in record["requests"]["keyframe"]["people"]:
        planned = next((c for c in record["state"]["start"]["cast"] if c["who"] == p["who"]), None)
        if planned and p.get("expression") and planned.get("expression") and p["expression"] != planned["expression"]:
            out.append(_conflict(shot_id, "first_frame_expression", TEMPORAL, who=p["who"], start=planned["expression"],
                                 drawn=p["expression"], note="rc3_frame_prompt.as_drawn draws the shot's main expression"))
    for item in record["state"]["space"]["namedNotShown"]:
        out.append(_conflict(shot_id, "named_not_shown", DERIVED, thing=item,
                             note="the words name it; the place plan leaves it out of view"))
    for f in findings:
        code = str(f.get("code") or "").lower()
        fixed = (code == "start_state" and "entry_state" in edited) or (code == "person_not_there" and "composition" in edited)
        out.append(_conflict(shot_id, code, NONE if fixed else HUMAN,
                             **{k: v for k, v in f.items() if k not in ("shotId", "code")},
                             **({"resolvedBy": PERSON} if fixed else {})))
    cont = record["state"]["continuity"]
    if cont.get("previousUnconfirmed"):
        out.append(_conflict(shot_id, "carried_unconfirmed", HUMAN, previous=cont.get("previous"),
                             failed=cont["previousUnconfirmed"],
                             note="the previous clip's check failed on what this shot inherits; the walker carries the plan"))
    return out


# --- one shot --------------------------------------------------------------------------------------------------------------


def _one(inputs: Inputs, agreed: dict[str, Any], state_doc: dict[str, Any], shot: dict[str, Any], beats: dict[str, Any],
         followed_all: dict[str, Any], owner: dict[str, Any], findings: list[dict[str, Any]],
         records: dict[str, Any], unbuilt: list[dict[str, Any]], previous: dict[str, Any] | None) -> None:
    shot_id = str(shot["shot_id"])
    loaded_shot = rc3_step4_words.shot_of(state_doc, shot_id) or shot
    if not rc3_step4_words.has_words(loaded_shot):
        unbuilt.append({"shotId": shot_id, "reason": NO_WORDS})
        return
    staged = rc4_shot_record._staged_shot(state_doc, shot_id)
    if staged is None:
        unbuilt.append({"shotId": shot_id, "reason": NO_SCENE})
        return
    try:
        rc3_step5_request_fixes.prime(state_doc)
        walk = rc3_handoff_carry.facts_for_shot(state_doc, shot_id, first_frame=False, shot_facts=True)
        key = _keyframe(inputs, agreed, shot_id, shot)
        clip = _clip(inputs, agreed, shot_id)
    except sg.StampedGraphError:
        unbuilt.append({"shotId": shot_id, "reason": UNREADABLE})
        return
    if not walk:
        unbuilt.append({"shotId": shot_id, "reason": NO_SCENE})
        return
    if "unwalked" in walk:
        unbuilt.append({"shotId": shot_id, "reason": UNWALKED, "detail": walk.get("unwalked")})
        return
    prov: dict[str, Any] = {}
    facts = walk.get("shotFacts") or {}
    start = facts.get("start_frame") or {}
    perf = _performances(staged)
    followed = list(followed_all.get(shot_id) or [])
    stand = (state_doc.get(rc3_camera_side.STANDS) or {}).get(shot_id)
    names = _who_names(state_doc, shot_id, inputs.said_names)
    people = rc4_shot_agreement.people_of(state_doc, shot_id, inputs.said_names)
    cast = _people_rows(start, perf, followed, prov)
    # a person's edits are in force where the workers load them (``rc4_shot_agreement.loaded``); kept as edits either way
    edited = (_edited_fields(inputs.direction, rc4_frame_words.with_edits(inputs.direction, inputs.storyboard), shot_id)
              if inputs.readers.agree else [])
    for f in edited:
        _set({}, prov, f"words.{f}", (loaded_shot or {}).get(f), PERSON,
             original=(rc3_step4_words.shot_of(inputs.direction, shot_id) or {}).get(f),
             transforms=["rc4_frame_words.with_edits"], person=True)
    half = rc3_step4_words.half_open(loaded_shot)
    place, plan = key["place"], key["plan"]
    doors = _doors(start.get("doors") or [], facts.get("doors_at_end_of_shot") or [], half, place, plan, key["half"])
    for d in doors:
        if d.get("start"):
            _set({}, prov, f"space.doors.{d['door']}.width", d["start"]["width"], STAGING if d["start"]["agreed"] else DIRECTION,
                 transforms=["rc3_handoff_carry.facts_for_shot"], derived=True,
                 parsed="rc3_step4_words.half_open" if DIRECTION in d["start"]["width"] else None)
    named = rc3_step4_words.named(loaded_shot, place) if place and wm.planned(place) else {}
    in_view = {str(i.get("id")) for i in ((plan or {}).get("view") or {}).get("items") or [] if isinstance(i, dict)}
    began, ended, zones, openings = _walked(state_doc, shot_id)
    changes = _changes(began, ended)
    in_frame = {c["who"] for c in cast}
    camera = _camera(staged, walk, stand, owner, loaded_shot, plan, followed, shot_id, prov)
    visibility = _visibility(names, start, key["unseen"], clip["unseen"],
                             set(inputs.face_hidden) if inputs.readers.identity else set(), walk,
                             (began or {}).get("characters") or {}, zones, camera["stand"], doors,
                             _asks(loaded_shot, people, doors, followed, openings, place, plan))
    for who, v in visibility.items():
        if v["face"]["start"] not in (None, SEEN):
            _set({}, prov, f"visibility.{who}.face", v["face"]["start"], DIRECTION, original=SEEN,
                 transforms=["rc4_unseen_face.hidden"], derived=True, parsed="rc4_unseen_face")
    groups = _groups(loaded_shot, people, cast)
    if groups:
        _set({}, prov, "composition.groups", [g["screen"] for g in groups], DIRECTION, parsed="rc4_shot_agreement.placed")
    lines = _lines(loaded_shot, staged, beats, in_frame)
    record: dict[str, Any] = {
        "shot_id": shot_id, "scene_id": shot.get("scene_id"), "beat_ids": list(shot.get("primary_beat_ids") or []),
        "assets": list(key["frame"].get("asset_ids") or shot.get("asset_ids") or []),
        "edits": _edits(inputs, shot_id), "editedFields": edited, "editsInForce": inputs.readers.agree,
        "state": {
            "camera": camera,
            "composition": {"people": {c["who"]: {"screen": c["screen"], "depth": c["depth"]} for c in cast},
                            "groups": groups},
            "visibility": visibility,
            "start": {"cast": cast,
                      "partly": [{"who": p.get("ref"), "screen": p.get("screen"), "depth": p.get("depth"),
                                  "shownAs": p.get("shown_as")} for p in start.get("partly_in_frame") or []],
                      "notInFrame": [{"who": p.get("ref"), "where": p.get("where")} for p in start.get("not_in_frame") or []],
                      "objects": list(start.get("lying") or []),
                      "contact": ("embrace" if rc3_step4_words.touching(loaded_shot) else None)},
            "during": {"changes": changes, "walked": list(facts.get("during_shot_after_start_frame") or []),
                       "cameraMove": camera["move"],
                       "expressions": {w: _expression(p)["during"] for w, p in perf.items()},
                       "gaze": {w: p.get("gaze") for w, p in perf.items()}, "gazeOverTime": False,
                       "words": {f: loaded_shot.get(f) is not None for f in ("composition", "acting", "camera_movement")}},
            "end": {"doors": [{"door": d["door"], **(d.get("end") or {})} for d in doors if d.get("end")],
                    "expressions": {w: _expression(p)["end"] for w, p in perf.items()},
                    "people": {who: {k: c.get(k) for k in ("zone", "posture", "facing", "holding", "present")}
                               for who, c in sorted(((ended or {}).get("characters") or {}).items())},
                    "held": [{"item": item, "by": who, "planned": True}
                             for who, c in sorted(((ended or {}).get("characters") or {}).items()) for item in c.get("holding") or []],
                    "exitWords": bool(loaded_shot.get("exit_state"))},
            "space": {"places": [str(a)[3:] for a in key["frame"].get("asset_ids") or [] if str(a).startswith("BG:")],
                      "shown": list(walk.get("shown") or []), "roomless": bool(walk.get("roomless")),
                      "placeRecord": ({"key": place.get("placeKey"), "version": place.get("version"),
                                       "status": place.get("status")} if place else None),
                      "doors": doors,
                      "sides": list(walk.get("sides") or []),
                      "threshold": [{"who": s.get("name"), "side": s.get("clause"), "straddle": None}
                                    for s in walk.get("sides") or [] if isinstance(s, dict)],
                      "inView": sorted(in_view),
                      "namedNotShown": sorted(k for k, v in named.items() if in_view and k not in in_view),
                      "look": rc4_shot_record._scene_look(state_doc, shot_id)},
            "continuity": {},
            "audio": {"lines": lines, "intent": bool(loaded_shot.get("audio_intent")),
                      "music": "made_later" if inputs.readers.story_in_clips else "as_words",
                      "ambience": "words", "effects": "words"},  # no structured slot: the audio words hold them
        },
        "requests": {"keyframe": _keyframe_view(key, perf, staged, inputs),
                     "clip": _clip_view(clip, loaded_shot, lines, perf)},
        "provenance": prov,
        "observed": _observed(inputs.observed.get(shot_id)),
    }
    record["state"]["continuity"] = _continuity(shot_id, record, previous, inputs)
    record["conflicts"] = _conflicts(shot_id, loaded_shot, record, followed,
                                     rc4_shot_agreement.placed(loaded_shot, people), findings, edited)
    records[shot_id] = record


def _keyframe_view(key: dict[str, Any], perf: dict[str, Any], staged: dict[str, Any], inputs: Inputs) -> dict[str, Any]:
    """What the keyframe request is built from, where its own steps change the shot's state."""
    spec = key["spec"] or {}
    acting_perf = _performances(rc4_shot_record._staged_shot(key["acting_doc"], str(staged.get("shot_id"))) or {})
    people = []
    for c in spec.get("visibleCast") or []:
        who = str(c.get("entityId"))
        people.append({"who": who, "screen": c.get("side"), "depth": c.get("depth"), "pose": c.get("posture"),
                       "zone": c.get("zone"), "subjectOnly": bool(c.get("subjectOnly")),
                       "expression": (acting_perf.get(who) or perf.get(who) or {}).get("start_nuance")
                       or (acting_perf.get(who) or {}).get("nuance"),
                       "acting": key["acting"].get(str(c.get("name")))})
    faces = {str(c.get("entityId")): (BEHIND if c.get("fromBehind") else "hidden" if c.get("faceHidden") else SEEN)
             for c in spec.get("visibleCast") or []}
    plan = key["plan"] or {}
    # the doors the keyframe carries: CD-109's key (the worker asks with ``consistency``); without CD-109 it carries none
    carry_doors = (key["carry"] or {}).get("doors") or []
    return {
        "built": bool(key["spec"]), "spec": key["spec"], "framing": spec.get("framing"), "people": people, "faces": faces,
        "props": [{"item": p.get("entityId"), "heldBy": p.get("heldBy")} for p in spec.get("props") or []],
        # Step 3 objects staging holds that the shot's words neither list nor name: left out (directed_spec)
        "unnamedLeftOut": key.get("unnamed") or [],
        # The IDs, as the worker marks the frame (rc4_clip_story.drawn_without), and the names the request says.
        "notYet": {"people": [p.get("id") for p in key["later"].get("people") or []],
                   "items": [i.get("id") for i in key["later"].get("items") or []],
                   "names": [x.get("name") for kind in ("people", "items") for x in key["later"].get(kind) or []]},
        "doors": [{"door": d.get("door"), "position": d.get("position")} for d in carry_doors],
        "camera": ({k: (plan.get("camera") or {}).get(k) for k in ("room", "x", "y", "z", "yaw", "pitch")}
                   if plan.get("ok") else None),
        "plan": ({"ok": True, "doors": plan.get("doors"), "inView": sorted(str(i.get("id")) for i in (plan.get("view") or {}).get("items") or [] if isinstance(i, dict))}
                 if plan.get("ok") else ({"ok": False, "reason": plan.get("reason")} if plan else None)),
        "words": {f: (rc3_step4_words.shot_of(key["doc"], str(staged.get("shot_id"))) or {}).get(f)
                  for f in ("entry_state", "composition", "focus")},
        "faceHiddenIds": sorted(key["face_hidden"]),
        "limits": (["fact_gate_path"] if inputs.readers.fact_gate else []),
    }


def _clip_view(clip: dict[str, Any], shot: dict[str, Any], lines: list[dict[str, Any]], perf: dict[str, Any]) -> dict[str, Any]:
    """What the clip request is built from: the story words (after a person's edits), the faces kept hidden for the whole
    clip, the lines and the music policy."""
    found = clip["unseen"]
    return {"faces": {w: (BEHIND if f.get(rc4_unseen_face.BEHIND) else EYES_HIDDEN if f.get("mouth") else HIDDEN)
                      for w, f in found.items()},
            "words": {f: shot.get(f) for f in ("entry_state", "exit_state", "camera_movement", "audio_intent")},
            "acting": [a.get("instruction") for a in shot.get("acting") or [] if isinstance(a, dict)],
            "lines": [{"beat": r["beat"], "speaker": r["speaker"], "loudness": r["loudness"]} for r in lines],
            "expressions": {w: [_expression(p)["start"], _expression(p)["end"]] for w, p in perf.items()}}


def _observed(seen: dict[str, Any] | None) -> dict[str, Any]:
    """What was generated and what its checks found: kept apart from what was planned."""
    frame, clip = (seen or {}).get("frame"), (seen or {}).get("clip")

    def one(doc: dict[str, Any] | None, key: str) -> dict[str, Any] | None:
        if not isinstance(doc, dict):
            return None
        qa = _qa(doc.get("visualQa"))
        return {"made": bool(doc.get(key)), "status": doc.get("status"),
                "failed": [q for q in qa if q["ok"] is False], "checked": len(qa)}

    return {"frame": one(frame, "imageKey"), "clip": one(clip, "chosenVideoKey")}


def _continuity(shot_id: str, record: dict[str, Any], previous: dict[str, Any] | None, inputs: Inputs) -> dict[str, Any]:
    """What this shot inherits from the one before it, as planned, and whether the previous clip's check confirmed it: a
    hard or critical failure there leaves what it planned unconfirmed (the walker still carries the plan)."""
    made = ((previous or {}).get("observed") or {}).get("clip")
    failed = [q for q in (made or {}).get("failed") or [] if q.get("severity") in ("hard", "critical")]
    return {"previous": (previous or {}).get("shot_id"),
            "inherits": {"doors": [d["door"] for d in record["state"]["space"]["doors"] if d.get("start")],
                         "held": [h for c in record["state"]["start"]["cast"] for h in c["holding"]],
                         "contact": record["state"]["start"]["contact"]},
            "planned": [f"{c['who']} {c['what']}: {c['from']} -> {c['to']}" for c in record["state"]["during"]["changes"]],
            "previousPlanned": list(((previous or {}).get("state") or {}).get("continuity", {}).get("planned") or []),
            "previousConfirmed": (not failed) if made else None,
            "previousUnconfirmed": failed if (previous or {}).get("state", {}).get("during", {}).get("changes") else []}


# --- the whole Direction ---------------------------------------------------------------------------------------------------


def build(inputs: Inputs) -> dict[str, Any] | None:
    """The record of every shot: ``{schema, builder, authority, built, complete, sources, readers, limits, order, shots,
    unbuilt, conflicts, counts, visibility, digest}``, or None for a Direction whose staging is not its own or that has no
    shots. ``built``: every shot has its record, so building it again gives nothing new; ``complete``: built, and nobody's
    doorway visibility is unresolved. ``visibility``: how many people have each doorway status. The v2 readers
    must be registered by the process's own start-up (the worker-startup hook, the API lifespan), as for every reader of a
    stamped scene; this module never registers them."""
    direction = inputs.direction
    if not isinstance(direction, dict) or not sg.graph_is_current(direction):
        return None
    shots = [s for s in (direction.get("direction") or {}).get("shots") or [] if isinstance(s, dict) and s.get("shot_id")]
    if not shots:
        return None
    inputs = copy.copy(inputs)
    agreed = _agreed(inputs)
    state_doc = _stood(agreed, inputs.readers)
    followed_all = (agreed.get("shotAgreement") or {}) if agreed is not direction else {}
    owner = direction.get("viewpoints") or {}
    beats = _beats(inputs.script)
    edited_doc = rc4_frame_words.with_edits(direction, inputs.storyboard) or direction
    findings = rc4_shot_agreement.findings(edited_doc, inputs.said_names) if inputs.readers.agree else []
    records: dict[str, Any] = {}
    unbuilt: list[dict[str, Any]] = []
    with _fixes(inputs.readers):
        rc3_step5_request_fixes.prime(state_doc)
        for shot in shots:
            prev = records[list(records)[-1]] if records else None
            if prev is not None and prev.get("scene_id") != shot.get("scene_id"):
                prev = None  # a new scene inherits nothing shot by shot
            _one(inputs, agreed, state_doc, shot, beats, followed_all, owner,
                 [f for f in findings if f.get("shotId") == shot["shot_id"]], records, unbuilt, prev)
    conflicts = [c for r in records.values() for c in r["conflicts"]]
    counts: dict[str, int] = {c: 0 for c in CLASSES}
    for c in conflicts:
        counts[c["class"]] += 1
    seen = [opening_status(v) for r in records.values() for v in r["state"]["visibility"].values()]
    visibility = {s: seen.count(s) for s in OPENING_STATES}
    limits = ((["fact_gate_path"] if inputs.readers.fact_gate else []) + (["no_storyboard"] if inputs.storyboard is None else [])
              + (["unresolved_visibility"] if visibility[UNRESOLVED] else []))
    built = not unbuilt and not inputs.readers.fact_gate
    return {"schema": SCHEMA, "builder": BUILDER, "authority": AUTHORITY,
            "built": built, "complete": built and not visibility[UNRESOLVED],
            "sources": sources_of(inputs), "readers": inputs.readers.as_dict(), "limits": limits,
            "order": list(records), "shots": records, "unbuilt": unbuilt, "conflicts": conflicts,
            "counts": {"shots": len(records), "unbuilt": len(unbuilt), **counts}, "visibility": visibility,
            "digest": _digest(records)}


def from_v1(v1: dict[str, Any] | None) -> dict[str, Any] | None:
    """Version 1's differences in version 2's classes, for comparison only (a v1 record is never upgraded in place):
    ``followed_words`` is the server's agreement, ``both_sent`` a conflict, ``needs_person`` a person's."""
    if not isinstance(v1, dict) or v1.get("schema") != rc4_shot_record.SCHEMA:
        return None
    to = {rc4_shot_record.FOLLOWED: DERIVED, rc4_shot_record.BOTH: TRUE_CONFLICT, rc4_shot_record.PERSON: HUMAN}
    rows = [{**c, "class": to.get(c.get("outcome"), HUMAN)} for c in v1.get("conflicts") or []]
    counts = {c: sum(1 for r in rows if r["class"] == c) for c in CLASSES}
    return {"schema": rc4_shot_record.SCHEMA, "conflicts": rows, "counts": counts}
