"""S2-A keyframe request fixes (``rc3_step5_request_fixes_enabled``, acting only with CD-109's switches on), one group
per rule, on neutral synthetic scenes built with the engine (no client story text; none of them is the 12-09 demo's
scene 3: a garden gate between a rose garden and a street, a doorway between an attic flat's hall and a stairwell
landing, a car door, a glass sliding door), plus the keyframe, storyboard (05) and video-instruction (06) jobs on CD-106's
neutral fixture:

- A1: a camera inside the place at its open door, looking out at people who all stand beyond it, gets the room's picture
  demoted to the door's look from inside (or left out when the picture is known not to show that door) and the
  looking-out rule instead of SET_RULE; the SET block itself is kept;
- A2: a blocked door is worded as blocking in the event, the door state, STAGING and the keyframe check, never "holds …
  open" or "held by", whoever blocks it; a prop cannot block (the engine names no blocker, and nothing is invented);
- A3: a prop description carried over a scene boundary drops its momentary state (English and Korean), keeps the
  item, and is recorded; a name that holds a transient word, a description with none, a state established in the
  scene itself, a carried prop whose own condition re-states the state, and a prop the owner accepted as new are kept;
- every rule acts only inside ``applied(True)`` (the switch, with CD-109's switches); outside it every text is the
  old one (the switch off: ``tests/test_s2a_off_baseline.py``).

Offline and $0."""

from __future__ import annotations

import contextlib
import copy
import re
from types import SimpleNamespace

import pytest

from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import rc3_visual_qa as vq
from tests import rc4_e1_support as s
from tests.rc4_e1_support import ev, shot


@contextlib.contextmanager
def _on(doc: dict):
    """The fixes for ``doc`` as a job applies them: the context, then the carry map read from the direction."""
    fx = _fx()
    with fx.applied(True) as record:
        fx.prime(doc)
        yield record


def _fx():
    from app.core import rc3_step5_request_fixes as fx

    return fx


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


# --- synthetic roomless scenes (staging's own geography, stamped by the engine) ------------------------------------------

ROSA, TOMAS, IDA = "C_ROSA", "C_TOMAS", "C_IDA"
GARDEN = {"z_garden": "The rose garden inside the low stone wall",
          "z_street": "The cobbled street outside the garden"}
GATE = {"o_gate": ("z_garden", "z_street", "Green-painted wooden garden gate with an iron latch")}
RADIO_EN = "a pocket radio blaring a football match"
PHONE_KO = "알람이 울리는 은색 휴대폰"
MUG_KO = "울림 카페 머그잔"
SIGN = "the Alarm Clock Café sign"
CAN = "a green watering can"


def _char(cid: str, zone: str, name: str, facing: str = "o_gate") -> dict:
    return {"entity_id": cid, "name": name, "present": True, "zone": zone, "posture": "standing", "facing": facing,
            "outfit": "", "conditions": [], "interaction": None}


def _prop(pid: str, text: str, holder: str | None = None, zone: str | None = None, condition: str = "") -> dict:
    return {"prop_id": pid, "description": text, "zone": None if holder else zone, "holder": holder,
            "carry": "hand" if holder else None, "condition": condition, "contained_in": None}


def _scene(scene_id: str, zones: dict, openings: dict, characters: list, shots: list, props=(), doors=None) -> dict:
    return {"scene": {
        "scene_id": scene_id,
        "geography": {"zones": [{"zone_id": z, "description": d} for z, d in zones.items()],
                      "openings": [{"opening_id": o, "between": [a, b], "description": d}
                                   for o, (a, b, d) in openings.items()]},
        "entry": {"characters": characters, "props": list(props),
                  "openings": [{"opening_id": o, "state": state, "blocked_by": None}
                               for o, state in (doors or {}).items()]},
        "shots": shots}}


def _shot(shot_id: str, in_frame: list, toward: str, size: str = "MS", events=None, kind: str = "cut_in") -> dict:
    out = shot(shot_id, events, kind=kind, camera={"size": size, "angle": "eye", "toward": toward}, in_frame=in_frame)
    return out


def _stamp(g: dict, scene_id: str, release: str, inherited=None, answers=None) -> tuple[dict, dict]:
    res = v2.evaluate_scene(s.scene_input(g, scene_id, release=release, with_room=False, with_beats=False),
                            inherited, answers=answers)
    return v2.scene_record(g, res)["graph"], res


def _doc(*graphs: tuple[str, dict]) -> dict:
    return {"direction": {"shots": [{"scene_id": sid, "shot_id": x["shot_id"]} for sid, g in graphs
                                    for x in g["scene"]["shots"]]},
            "sceneGraphs": {sid: {"graph": g} for sid, g in graphs}, "sceneGraphDigest": "d",
            "directionDigest": "d", "assets": {},
            # the engine's chain (``rc3_state_review``): each scene inherits from the one before it
            "stateChain": [{"sceneId": sid, "timeline": "main", "inheritsFrom": graphs[n - 1][0] if n else None}
                           for n, (sid, _g) in enumerate(graphs)]}


def _garden_props(phone_condition: str = "") -> list[dict]:
    return [_prop("p_radio", RADIO_EN, holder=ROSA), _prop("p_phone", PHONE_KO, holder=TOMAS,
                                                          condition=phone_condition),
            _prop("p_mug", MUG_KO, holder=IDA), _prop("p_sign", SIGN, zone="z_street"),
            _prop("p_can", CAN, zone="z_garden")]


def _garden_cast() -> list[dict]:
    return [_char(ROSA, "z_garden", "Rosa"), _char(TOMAS, "z_street", "Tomas"), _char(IDA, "z_street", "Ida")]


def garden(second_condition: str = "", blocker: str = IDA) -> dict:
    """SC_A (release all): Rosa in her garden, Tomas and Ida in the street, the gate open; the radio, the Korean phone,
    the café mug, the café sign and the can are established here. SC_B (release none, from SC_A's verified exit):
    B1 a close-up of Tomas from Rosa's side of the gate (the camera inside, looking out; Rosa a shoulder); B2 Rosa
    pushes the gate to ajar and ``blocker`` stops it; B3 starts with the gate blocked; B4 Rosa holds the radio."""
    a = _scene("SC_A", GARDEN, GATE, _garden_cast(), [
        _shot("A1", [{"entity_id": ROSA, "screen": "left", "depth": "mid"},
                     {"entity_id": TOMAS, "screen": "right", "depth": "mid"}], ROSA, kind="scene_change"),
    ], props=_garden_props(), doors={"o_gate": "open"})
    stamped_a, res_a = _stamp(a, "SC_A", "all")
    b = _scene("SC_B", GARDEN, GATE, _garden_cast(), [
        _shot("B1", [{"entity_id": ROSA, "screen": "left", "depth": "fore"},
                     {"entity_id": TOMAS, "screen": "right", "depth": "mid"}], TOMAS, size="CU", kind="scene_change"),
        _shot("B2", [{"entity_id": ROSA, "screen": "left", "depth": "mid"},
                     {"entity_id": IDA, "screen": "right", "depth": "mid"}], "o_gate",
              events=[ev("close", ROSA, target="o_gate", to="ajar", refs=["P1"]),
                      ev("block", blocker, target="o_gate", refs=["P1"])]),
        _shot("B3", [{"entity_id": ROSA, "screen": "left", "depth": "mid"},
                     {"entity_id": IDA, "screen": "right", "depth": "mid"}], IDA),
        _shot("B4", [{"entity_id": ROSA, "screen": "center", "depth": "fore"}], ROSA, size="MCU"),
    ], props=_garden_props(second_condition), doors={"o_gate": "open"})
    stamped_b, res_b = _stamp(b, "SC_B", "none", inherited=res_a["effectiveExit"])
    return {"doc": _doc(("SC_A", stamped_a), ("SC_B", stamped_b)), "a": res_a, "b": res_b}


ATTIC = {"z_hall": "The attic flat's narrow hall",
         "z_landing": "The landing outside the flat, at the top of the stairwell"}
DOORWAY = {"o_way": ("z_hall", "z_landing", "The attic flat's doorway")}


def attic() -> dict:
    """One scene: a visitor on the landing in close-up from the host's side of the open doorway."""
    host, guest = "C_HOST", "C_GUEST"
    g = _scene("SC_ATTIC", ATTIC, DOORWAY, [_char(host, "z_hall", "Noor", "o_way"),
                                            _char(guest, "z_landing", "Pim", "o_way")], [
        _shot("T1", [{"entity_id": host, "screen": "left", "depth": "fore"},
                     {"entity_id": guest, "screen": "right", "depth": "mid"}], guest, size="CU", kind="scene_change"),
    ], doors={"o_way": "open"})
    stamped, res = _stamp(g, "SC_ATTIC", "all")
    return {"doc": _doc(("SC_ATTIC", stamped)), "res": res}


def _staging(doc: dict, shot_id: str, first_frame: bool = True) -> str:
    return sg.staging_for_shot(doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=first_frame,
                               split_place=True, handoff=True)


def _questions(doc: dict, shot_id: str) -> list[str]:
    return [i["question"] for i in vq.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True,
                                                         keyframe_fixes=True)]


def _facts(doc: dict) -> dict[str, dict]:
    ids = [x["shot_id"] for x in doc["direction"]["shots"]]
    return {f["shot_id"]: f for f in carry.shot_facts(doc, ids, skipped=[])}


# --- the switch ---------------------------------------------------------------------------------------------------------


def test_the_switch_acts_only_with_cd109s_switches():
    fx = _fx()
    on = {fx.SWITCH: True, "rc3_step45_consistency_enabled": True, "rc3_handoff_carry_enabled": True,
          "rc3_scene_graph_enabled": True}
    assert fx.enabled(SimpleNamespace(**on)) is True
    for name in on:
        assert fx.enabled(SimpleNamespace(**{**on, name: False})) is False, name
    assert fx.enabled(SimpleNamespace()) is False
    from app.config import Settings

    assert Settings.model_fields[fx.SWITCH].default is False


def test_applied_sets_the_record_only_inside_and_only_when_on():
    fx = _fx()
    assert fx.active() is False and fx.dropped() == []
    with fx.applied(False) as record:
        assert record is None and fx.active() is False
    with fx.applied(True) as record:
        assert record == {} and fx.active() is True
        with fx.applied(False):
            assert fx.active() is True  # an inner "off" never turns an outer "on" off
    assert fx.active() is False
    with pytest.raises(RuntimeError), fx.applied(True):
        raise RuntimeError("reset on the way out")
    assert fx.active() is False


# --- A1: looking out from inside -----------------------------------------------------------------------------------------


def _record(*elements: tuple[str, str, str]) -> dict:
    return {"elements": [{"element": e, "identity": i, "wall": w} for e, i, w in elements], "light": ""}


def _doorway(door: str) -> dict:
    return {"set": {"camera": False, "doorway": True, "door": door}}


@pytest.mark.parametrize("door, element, identity", [
    ("Green-painted wooden garden gate with an iron latch", "gate", "green-painted wooden garden gate"),
    ("rear passenger door of the taxi", "car door", "rear passenger door, yellow paint"),
    ("glass sliding door to the balcony", "sliding door", "glass sliding door with an aluminium frame"),
    ("The attic flat's doorway", "doorway", "plain painted doorway with no door"),
])
def test_a1_a_looking_out_shot_demotes_the_picture_when_it_shows_the_door(door, element, identity):
    fx = _fx()
    for wall in ("far", "left", "right"):
        record = _record(("bed", "iron bed", "far"), (element, identity, wall))
        assert fx.looking_out_picture(_doorway(door), record, {"view": "medium", "reason": "words"}) == fx.DEMOTED
    behind = _record(("bed", "iron bed", "far"), (element, identity, "behind"))
    assert fx.looking_out_picture(_doorway(door), behind, None) == fx.OMITTED  # the master never shows "behind"


def test_a1_the_picture_is_left_out_when_the_record_lists_no_door():
    fx = _fx()
    record = _record(("bed", "iron bed", "far"), ("window", "round window", "left"))
    assert fx.looking_out_picture(_doorway("The attic flat's doorway"), record, None) == fx.OMITTED
    # nothing known (no record, no elements): demoted, never left out on a guess
    assert fx.looking_out_picture(_doorway("front door"), None, None) == fx.DEMOTED
    assert fx.looking_out_picture(_doorway("front door"), {"elements": []}, None) == fx.DEMOTED


def test_a1_a_plate_shows_only_the_wall_it_faces():
    fx = _fx()
    record = _record(("front door", "red front door", "left"))
    facing_left = {"view": "plate_left", "wall": "left", "reason": "faces_wall"}
    facing_far = {"view": "plate_far", "wall": "far", "reason": "faces_wall"}
    assert fx.looking_out_picture(_doorway("front door"), record, facing_left) == fx.DEMOTED
    assert fx.looking_out_picture(_doorway("front door"), record, facing_far) == fx.OMITTED
    # the master picked for the far wall, or a wall with no plate: the master's three walls
    assert fx.looking_out_picture(_doorway("front door"), record,
                                  {"view": "medium", "wall": "far", "reason": "faces_wall"}) == fx.DEMOTED
    assert fx.looking_out_picture(_doorway("front door"), record,
                                  {"view": "medium", "wall": "left", "reason": "no_plate_for_wall"}) == fx.DEMOTED


def test_a1_several_doors_the_one_named_like_the_sets_door_decides():
    fx = _fx()
    record = _record(("front door", "red front door with a brass knocker", "behind"),
                     ("bathroom door", "white bathroom door", "right"))
    assert fx.looking_out_picture(_doorway("red front door"), record, None) == fx.OMITTED
    assert fx.looking_out_picture(_doorway("white bathroom door"), record, None) == fx.DEMOTED
    # no name decides (a tie): any of them on a shown wall keeps the picture
    assert fx.looking_out_picture(_doorway("the door"), record, None) == fx.DEMOTED


def test_a1_only_a_doorway_set_is_looking_out():
    fx = _fx()
    record = _record(("front door", "red", "far"))
    for facts in (None, {}, {"set": None}, {"set": {"camera": True, "door": "front door"}},
                  {"set": {"camera": False, "door": "front door"}}):
        assert fx.looking_out_picture(facts, record, None) is None


def test_a1_the_engine_reads_a_looking_out_shot_in_other_words(registered):
    """The attic doorway and the garden gate (no demo words): the camera inside, every shown zone beyond: doorway."""
    for doc, shot_id in ((attic()["doc"], "T1"), (garden()["doc"], "B1")):
        facts = carry.facts_for_shot(doc, shot_id, first_frame=True, partners=True, consistency=True)
        assert facts["set"]["doorway"] is True, shot_id
        assert _fx().looking_out_picture(facts, None, None) == _fx().DEMOTED  # nothing known about the picture


def test_a1_the_workers_picture_step_with_and_without_the_fix():
    from app.core import rc3_env_trace
    from app.workers.handlers import rc3_frame_generation as handler

    fx = _fx()
    refs = [{"assetId": "CHAR:C_GUEST", "role": "sheet"}, {"assetId": "BG:L9", "role": "background", "name": "Attic"}]
    trail = SimpleNamespace(picture=lambda asset_id, *a: {"source": "direction_pin"})
    facts = _doorway("The attic flat's doorway")
    shows = {"BG:L9": _record(("doorway", "plain doorway", "right"))}
    hides = {"BG:L9": _record(("doorway", "plain doorway", "behind"))}
    # without the fix (CD-109 alone): nothing is done for a looking-out shot
    assert handler._outside_picture(refs, facts, None, trail) == (refs, None)
    out, record = handler._outside_picture(refs, facts, None, trail, fixes=(shows, {}))
    assert out[0] == refs[0] and out[1] == {**refs[1], "behindDoor": True, "name": fx.LOOKING_OUT_PICTURE}
    assert record == {"action": "demoted", "assetId": "BG:L9", "reason": "camera_inside_looking_out"}
    out, record = handler._outside_picture(refs, facts, None, trail, fixes=(hides, {}))
    assert out == refs[:1] and record == {"action": "omitted", "assetId": "BG:L9",
                                          "reason": "camera_inside_looking_out"}
    zone_view = SimpleNamespace(picture=lambda asset_id, *a: {"source": rc3_env_trace.ZONE_VIEW})
    assert handler._outside_picture(refs, facts, None, zone_view, fixes=(shows, {})) == (
        refs, {"action": "kept", "assetId": "BG:L9", "reason": "zone_view"})
    # no background, or not a looking-out shot: nothing
    assert handler._outside_picture(refs[:1], facts, None, trail, fixes=(shows, {})) == (refs[:1], None)
    assert handler._outside_picture(refs, {"set": None}, None, trail, fixes=(shows, {})) == (refs, None)
    # CD-109 C is unchanged by the fix: a camera outside is still "camera_outside"
    outside = {"set": {"camera": True, "door": "D"}, "shown": ["o"], "beyond": ["o"],
               "doors": [{"door": "D", "position": "open", "moves": False}]}
    assert handler._outside_picture(refs, outside, None, trail, fixes=(shows, {}))[1]["reason"] == "camera_outside"


def test_a1_the_rule_line_names_the_looking_out_view():
    fx = _fx()
    from app.core import rc3_places

    assert fx.LOOKING_OUT_SET_RULE.startswith("The camera stands inside this place at its door, looking out")
    assert "never draw the room's interior" in fx.LOOKING_OUT_SET_RULE
    assert fx.LOOKING_OUT_SET_RULE not in (rc3_places.SET_RULE, rc3_places.OUTSIDE_SET_RULE)
    assert fx.LOOKING_OUT_PICTURE == "the door and its frame, seen from inside: only for how they look"


# --- A2: blocking, not holding -------------------------------------------------------------------------------------------


_HOLDING_A_DOOR = re.compile(r"held by|\bholds\b[^.?]*\bopen\b|\bholding\b[^.?]*\bopen\b")


def _facts_hold_no_door(facts) -> None:
    """The facts' doors say ``blocked_by`` (never ``held_by``) and no event holds a door open."""
    facts = list(facts.values()) if isinstance(facts, dict) else list(facts)
    assert "held_by" not in repr(facts)
    _no_holding(*(x for f in facts for x in f["during_shot_after_start_frame"]))


def _no_holding(*texts: str) -> None:
    """No door is held (open) by anyone: "held by", "holds … open", "holding … open"."""
    for text in texts:
        assert not _HOLDING_A_DOOR.search(text), text


def test_a2_a_second_person_blocking_a_gate_is_worded_as_blocking(registered):
    doc = garden()["doc"]
    before = {"staging": _staging(doc, "B3"), "questions": _questions(doc, "B3"), "facts": _facts(doc)}
    assert ", held by Ida." in before["staging"]  # the old wording, outside the fix
    with _on(doc):
        staging, questions, facts = _staging(doc, "B3"), _questions(doc, "B3"), _facts(doc)
    door_line = next(x for x in staging.splitlines() if x.startswith("Green-painted wooden garden gate"))
    assert door_line.endswith(", blocked by Ida.") and "ajar" in door_line
    assert "Is Ida blocking Green-painted wooden garden gate with an iron latch from closing?" in questions
    assert facts["B2"]["during_shot_after_start_frame"] == [
        "Rosa closes the garden gate.", "Ida keeps the garden gate from closing."]
    assert facts["B3"]["start_frame"]["doors"] == [{
        "door": "garden gate", "looks_like": "Green-painted wooden garden gate with an iron latch",
        "position": carry.AJAR_GLOSS, "blocked_by": "Ida"}]
    _no_holding(staging, *questions, *facts["B2"]["during_shot_after_start_frame"])
    # every other line is the old one (but for A3's carried radio)
    assert [x for x in staging.splitlines() if x != door_line] == [
        x.replace(RADIO_EN, "a pocket radio") for x in before["staging"].splitlines()
        if not x.startswith("Green-painted wooden garden gate")]
    old_q = [q.replace(RADIO_EN, "a pocket radio") for q in before["questions"] if not _HOLDING_A_DOOR.search(q)]
    assert [q for q in questions if "blocking" not in q] == old_q
    assert len(questions) == len(before["questions"])


def test_a2_the_wording_helpers():
    fx = _fx()
    assert fx.block_sentence("Ida", "the garden gate") == "Ida keeps the garden gate from closing"
    assert fx.blocked_clause("Ida") == ", blocked by Ida"
    assert fx.blocking_item("Ida", "the gate") == ("Is Ida blocking the gate from closing?",
                                                   "redraw with Ida blocking the gate from closing")
    assert fx.BLOCKED_BY == "blocked_by"


def test_a2_a_prop_cannot_block_and_nothing_names_a_blocker(registered):
    doc = garden(blocker="p_can")["doc"]
    with _on(doc):
        staging, questions, facts = _staging(doc, "B3"), _questions(doc, "B3"), _facts(doc)
    assert "blocked by" not in staging and not any("blocking" in q for q in questions)
    assert all(d.get("blocked_by") is None for d in facts["B3"]["start_frame"]["doors"])
    _no_holding(staging, *questions)


def test_a2_the_gate_message_names_the_blocker_as_blocking():
    from app.core import rc3_step45_consistency as gate

    facts = {"shot_id": "B3", "start_frame": {"doors": [{"door": "front door", "position": carry.AJAR_GLOSS,
                                                         "blocked_by": "Ida"}]}}
    held = {"shot_id": "B3", "start_frame": {"doors": [{"door": "front door", "position": carry.AJAR_GLOSS,
                                                        "held_by": "Ida"}]}}
    codes = (gate.DIRECTION_DOOR_STATE, gate.DIRECTION_DOOR_STATE)

    def explained(entry: dict) -> str:
        found = gate._door_findings("The front door is closed.", "direction.shots[0].entry_state", "direction", entry,
                                    "shot_facts[0]", "B3", codes, {}, "Direction")
        assert len(found) == 1, found
        return found[0]["explanation"]

    assert ", blocked by Ida." in explained(facts) and "held by" not in explained(facts)
    assert ", held by Ida." in explained(held)


# --- A3: momentary prop states -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("text, settled, gone", [
    ("Mina's smartphone vibrating and displaying an alarm on screen", "Mina's smartphone",
     ["vibrating and displaying an alarm on screen"]),
    (RADIO_EN, "a pocket radio", ["blaring a football match"]),
    ("a smartphone with its alarm going off", "a smartphone", ["with its alarm going off"]),
    ("a tablet showing an incoming call", "a tablet", ["showing an incoming call"]),
    ("a ringing alarm clock", "an alarm clock", ["ringing"]),
    ("Ringing phone", "phone", ["Ringing"]),
    ("a phone, ringing, on the table", "a phone, on the table", ["ringing"]),
    ("a phone that is ringing", "a phone", ["that is ringing"]),
    ("phone with its screen lit (ringing)", "phone", ["with its screen lit", "ringing"]),
    ("a lamp, flickering", "a lamp", ["flickering"]),
    # a screen state with no article (the shape replay leg K3b found; neutral words, fix pass L-4)
    ("grey handset with screen lit up displaying a call", "grey handset",
     ["with screen lit up displaying a call"]),
    ("a tablet with its screen flashing", "a tablet", ["with its screen flashing"]),
    ("a pager, display glowing", "a pager", ["display glowing"]),
    ("a watch whose alarm is beeping", "a watch", ["whose alarm is beeping"]),
    (PHONE_KO, "은색 휴대폰", ["알람이 울리는"]),
    ("진동하며 알람을 표시하는 스마트폰", "스마트폰", ["알람을 표시하는", "진동하며"]),
    ("계속 울리는 낡은 전화기", "낡은 전화기", ["계속 울리는"]),
])
def test_a3_settle_drops_the_momentary_state_and_keeps_the_item(text, settled, gone):
    assert _fx().settle(text) == (settled, gone)


@pytest.mark.parametrize("text", [
    SIGN, "the Ringing Bell Inn's painted sign", 'a "Flashing Lights" tour poster', MUG_KO, "어울리는 가방",
    CAN, "a red umbrella", "", "ringing", "깜빡 잊은 우산",
])
def test_a3_names_and_plain_descriptions_are_kept(text):
    assert _fx().settle(text) == (text, [])


def test_a3_transient_terms_find_each_state_and_skip_names():
    fx = _fx()
    assert fx.transient_terms("vibrating with morning alarm active") == ["vibrating"]
    assert fx.transient_terms("알람이 울리는 중") == ["알람이 울리는 중"]  # fix pass 2 (N-4): the aspect goes with it
    assert fx.transient_terms(SIGN) == [] and fx.transient_terms(None) == []


def test_a3_carried_props_are_those_the_previous_scenes_exit_hands_over(registered):
    """Fix pass H-1 (this test pinned the opposite before: every prop of a non-"all" scene counted as carried)."""
    doc = garden()["doc"]
    assert v2.transient_carry_v2(doc) == {"SC_B": {"p_can": "", "p_mug": "", "p_phone": "", "p_radio": "",
                                                   "p_sign": ""}}
    assert v2.transient_carry_v2({**doc, "stateChain": []}) == {}
    assert v2.transient_carry_v2(None) == {}


def test_a3_settle_entry_records_each_drop_once_and_never_changes_the_stamp():
    fx = _fx()
    entry = {"props": {"p1": {"description": RADIO_EN, "condition": ""},
                       "p2": {"description": PHONE_KO, "condition": "울리는 중"},  # re-stated here: kept
                       "p3": {"description": CAN, "condition": ""}, "p4": {"description": None}},
             "prov": {}}
    frozen = copy.deepcopy(entry)
    assert fx.settle_entry(entry, "SC_B") is entry  # off: the entry itself
    with fx.applied(True) as record:
        assert fx.settle_entry(entry, "SC_B") is entry  # no carry map: nothing is carried
        record["_carry"] = {"SC_B": {"p1": "", "p2": "", "p3": "", "p4": ""}}
        out = fx.settle_entry(entry, "SC_B")
        again = fx.settle_entry(entry, "SC_B")
        assert fx.settle_entry(entry, "SC_A") is entry
    assert entry == frozen and out == again and out is not entry
    assert out["props"]["p1"] == {"description": "a pocket radio", "condition": ""}
    assert out["props"]["p2"] is entry["props"]["p2"] and out["props"]["p3"] is entry["props"]["p3"]
    assert fx.dropped(record) == [{"sceneId": "SC_B", "prop": "p1", "from": RADIO_EN, "to": "a pocket radio",
                                   "dropped": ["blaring a football match"]}]


def test_a3_a_carried_state_is_dropped_in_the_next_scene_and_kept_where_it_is_established(registered):
    fx = _fx()
    built = garden()
    doc = built["doc"]
    assert built["b"]["status"] != "review" or not [i for i in built["b"]["reviewItems"] if i.get("open")]
    with _on(doc) as record:
        b4, a1 = _staging(doc, "B4"), _staging(doc, "A1")
        facts = _facts(doc)
        questions = _questions(doc, "B4")
    # SC_B: carried, dropped (English and Korean); the names and the can untouched
    assert "holding a pocket radio" in b4 and RADIO_EN not in b4
    assert "Is Rosa holding a pocket radio?" in questions
    assert facts["B4"]["start_frame"]["in_frame"][0]["holding"] == ["a pocket radio"]
    tomas = next(p for p in facts["B1"]["start_frame"]["in_frame"] if p["name"] == "Tomas")
    assert tomas["holding"] == ["은색 휴대폰"]
    ida = next(p for p in facts["B3"]["start_frame"]["in_frame"] if p["name"] == "Ida")
    assert ida["holding"] == [MUG_KO]
    assert SIGN in repr(facts["B1"]["start_frame"]["lying"])
    # SC_A: the state is established here: nothing changes
    assert RADIO_EN in a1 and RADIO_EN in repr(facts["A1"]) and PHONE_KO in repr(facts["A1"])
    assert [(e["sceneId"], e["prop"]) for e in fx.dropped(record)] == [("SC_B", "p_phone"), ("SC_B", "p_radio")]
    # outside the fix, SC_B still reads the carried text
    assert RADIO_EN in _staging(doc, "B4")


def test_a3_a_carried_prop_whose_condition_restates_the_state_is_kept(registered):
    fx = _fx()
    doc = garden(second_condition="ringing")["doc"]
    with _on(doc) as record:
        facts = _facts(doc)
    tomas = next(p for p in facts["B1"]["start_frame"]["in_frame"] if p["name"] == "Tomas")
    assert tomas["holding"] == [f"{PHONE_KO} (ringing)"]
    assert [e["prop"] for e in fx.dropped(record)] == ["p_radio"]


def test_a3_the_stamp_and_the_stored_entry_are_never_changed(registered):
    doc = garden()["doc"]
    frozen = copy.deepcopy(doc)
    with _on(doc):
        _staging(doc, "B4"), _facts(doc), _questions(doc, "B4")
    assert doc == frozen


# --- the jobs, on CD-106's neutral fixture (Mina inside her flat, Jun in the corridor; SCENE_02 → SCENE_03) --------------


async def _keyframe(monkeypatch, shot_id: str, on: bool = True, case: str = "demo"):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_cd109_off_baseline import run_keyframe

    monkeypatch.setattr(handler.settings, "rc3_step5_request_fixes_enabled", on)
    state, asked = await run_keyframe(monkeypatch, shot_id, case, on=True,
                                      prepare=lambda state, _handler: chain(state.runs.direction))
    from tests.test_cd109_step5_request import _questions as asked_questions

    return state.runs.frame, state.provider.requests[0][0], asked_questions(asked)


@pytest.mark.asyncio
async def test_a1_the_keyframe_looking_out_demotes_the_room_picture(monkeypatch, registered):
    from app.core import rc3_places

    fx = _fx()
    frame, request, _asked = await _keyframe(monkeypatch, "S03_SH02")
    background = next(r for r in frame["references"] if r["role"] == "background")
    assert background["behindDoor"] is True and background["name"] == fx.LOOKING_OUT_PICTURE
    assert fx.LOOKING_OUT_PICTURE in request.reference_labels
    assert frame["envTrace"]["cd109"]["picture"] == {"action": "demoted", "assetId": "BG:L1",
                                                     "reason": "camera_inside_looking_out"}
    assert fx.LOOKING_OUT_SET_RULE in frame["sentPrompt"] and rc3_places.SET_RULE not in frame["sentPrompt"]
    assert "SET (the camera stands inside this place at its door, looking out through it" in frame["sentPrompt"]
    sent = {e["assetId"]: (e["kind"], e["tier"]) for e in frame["envTrace"]["references"]["sent"]}
    assert sent["BG:L1"] == ("background_behind_door", "optional")


@pytest.mark.asyncio
async def test_a1_with_the_switch_off_the_looking_out_keyframe_is_cd109s(monkeypatch, registered):
    from app.core import rc3_places

    fx = _fx()
    frame, request, _asked = await _keyframe(monkeypatch, "S03_SH02", on=False)
    background = next(r for r in frame["references"] if r["role"] == "background")
    assert "behindDoor" not in background and background["name"] != fx.LOOKING_OUT_PICTURE
    assert rc3_places.SET_RULE in frame["sentPrompt"] and fx.LOOKING_OUT_SET_RULE not in frame["sentPrompt"]
    assert "picture" not in frame["envTrace"].get("cd109", {}) and "transient" not in frame["envTrace"]["cd109"]


@pytest.mark.asyncio
async def test_a2_the_keyframe_of_a_blocked_door(monkeypatch, registered):
    frame, request, asked = await _keyframe(monkeypatch, "S03_SH07")
    assert ", blocked by Jun." in frame["stagingBlock"]
    assert any(q.startswith("Is Jun blocking ") and q.endswith(" from closing?") for q in asked)
    _no_holding(frame["stagingBlock"], request.prompt, *asked)
    off, _request, off_asked = await _keyframe(monkeypatch, "S03_SH07", on=False)
    assert ", held by Jun." in off["stagingBlock"] and any("holding" in q and "open?" in q for q in off_asked)


@pytest.mark.asyncio
async def test_a3_the_keyframe_reads_the_carried_phone_without_its_lit_screen(monkeypatch, registered):
    frame, request, asked = await _keyframe(monkeypatch, "S03_SH08")
    assert "holding phone." in frame["stagingBlock"] and "screen lit" not in request.prompt
    assert "screen lit" not in repr(asked)
    assert frame["envTrace"]["cd109"]["transient"] == [{
        "sceneId": "SCENE_03", "prop": "prop_phone", "from": "phone with its screen lit", "to": "phone",
        "dropped": ["with its screen lit"]}]
    off, _request, _asked = await _keyframe(monkeypatch, "S03_SH08", on=False)
    assert "holding phone with its screen lit." in off["stagingBlock"]


@pytest.mark.asyncio
async def test_a3_the_scene_that_establishes_the_state_keeps_it(monkeypatch, registered):
    frame, _request, _asked = await _keyframe(monkeypatch, "S02_SH02")
    assert "phone with its screen lit" in frame["stagingBlock"]
    assert "transient" not in frame["envTrace"]["cd109"]


def chain(doc: dict) -> dict:
    """CD-106's fixture with the engine's chain: SCENE_03 inherits from SCENE_02."""
    doc["stateChain"] = [{"sceneId": "SCENE_02", "inheritsFrom": None, "timeline": "main"},
                         {"sceneId": "SCENE_03", "inheritsFrom": "SCENE_02", "timeline": "main"}]
    return doc


def _jobs_on(monkeypatch, handler, on: bool = True) -> None:
    for name in ("rc3_handoff_carry_enabled", "rc3_step45_consistency_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(handler.settings, "rc3_step5_request_fixes_enabled", on)


@pytest.mark.asyncio
async def test_a2_a3_the_storyboard_facts(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ())
    chain(state.runs.direction)
    _jobs_on(monkeypatch, handler)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "completed", state.queue.failures
    record = next(w["shotFacts"] for w in state.runs.writes if "shotFacts" in w)
    assert record["transient"] == [{"sceneId": "SCENE_03", "prop": "prop_phone", "from": "phone with its screen lit",
                                    "to": "phone", "dropped": ["with its screen lit"]}]
    if state.sent:  # the gate let 05 be called: its facts are the fixed ones
        facts = {f["shot_id"]: f for f in state.sent[0]["payload"]["shot_facts"]}
        assert "Jun keeps the front door from closing." in facts["S03_SH06"]["during_shot_after_start_frame"]
        assert facts["S03_SH07"]["start_frame"]["doors"][0]["blocked_by"] == "Jun"
        _facts_hold_no_door(facts)


@pytest.mark.asyncio
async def test_the_storyboard_facts_record_has_no_transient_key_with_the_switch_off(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ())
    _jobs_on(monkeypatch, handler, on=False)
    await handler.process_rc3_storyboard("sb-1")
    record = next(w["shotFacts"] for w in state.runs.writes if "shotFacts" in w)
    assert "transient" not in record


@pytest.mark.asyncio
async def test_a2_a3_the_video_instruction_facts(monkeypatch, registered):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import VIDEO_SHOT, video_job

    state = video_job(monkeypatch, False, False)
    chain(state.runs.direction)
    _jobs_on(monkeypatch, handler)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "completed", state.queue.failures
    facts = state.sent[0]["payload"]["shot_facts"]
    assert [f["shot_id"] for f in facts] == [VIDEO_SHOT]
    _facts_hold_no_door(facts)
    assert all("blocked_by" in d and "held_by" not in d for f in facts for d in f["start_frame"]["doors"])
    _jobs_on(monkeypatch, handler, on=False)
    state = video_job(monkeypatch, False, False)
    _jobs_on(monkeypatch, handler, on=False)
    await handler.process_rc3_video_request("plan-1")
    facts = state.sent[0]["payload"]["shot_facts"]
    assert all("held_by" in d and "blocked_by" not in d for f in facts for d in f["start_frame"]["doors"])
