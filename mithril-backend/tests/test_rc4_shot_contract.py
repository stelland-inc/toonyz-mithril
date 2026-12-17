"""The shot contract (``app.core.rc4_shot_contract``, ``rc4_shot_contract_enabled``): contradictory instructions of one
shot are held before the paid keyframe draw, inside the fact gate.

Every name, place and sentence here is invented (P6): Sora and Taeho (소라, 태호), a workshop with one door, a pantry.
Each failure pattern seen in real runs is written as a pattern test in other words; the negatives show that wording
which tells a change over time, two different people, or a door that is opened first, is never held. Offline and $0.
"""

from __future__ import annotations

import pytest

from app.core import rc4_fact_gate as g
from app.core import rc4_shot_contract as sc

NAMES = {"C_SORA": "Sora", "C_TAEHO": "Taeho"}
ONE = {"visibleCast": [{"entityId": "C_SORA", "name": "Sora"}]}
TWO = {"visibleCast": [{"entityId": "C_SORA", "name": "Sora"}, {"entityId": "C_TAEHO", "name": "Taeho"}]}
# The workshop's door opens outward, into the yard (approved in the place pack: it swings into the other room).
PACK_OUTWARD = {"room_workshop": {"pack": {"bindings": [{"assetId": "BG:WS"}], "openings": [
    {"kind": "door", "label": "workshop door", "swingInto": "room_yard", "leadsTo": "room_yard"}]}}}


def _k4(opens: str | None, hinge: str | None = None, pack_into: str | None = None) -> dict:
    """An approved room record as the gate reads it (K-4 with its pack): one door with the owner's swing and hinge."""
    door = {"objectId": "obj_door", "kind": {"value": "door"}, "name": {"value": {"en": "pantry door"}},
            "opens": {"value": opens}, "hinge": {"value": hinge}}
    openings = [{"kind": "door", "label": "pantry door", "swingInto": pack_into}] if pack_into else []
    return {"room_pantry": {"walls": {"north": {"objects": [door]}},
                            "pack": {"bindings": [{"assetId": "BG:PT"}], "openings": openings}}}


# The approved Step 3 records give each person's Korean name (how a Korean Direction names them).
PACKAGE = {"lookup": {"C_SORA": {"approved": True, "recordKey": "chr_s"}, "C_TAEHO": {"approved": True, "recordKey": "chr_t"}},
           "entries": {"chr_s": {"display": {"ko": "소라"}}, "chr_t": {"display": {"ko": "태호"}}}}


def _run(shot=None, frame=None, perf=(), walk=None, spec=ONE, rooms=None, props=None, names=NAMES, package=PACKAGE):
    shot = {"shot_id": "S1", "acting": [], **(shot or {})}
    doc = {"direction": {"shots": [shot]}}
    spec = {**spec, **({"props": props} if props else {})}
    return sc.shot_findings(doc, "S1", frame=frame, inputs={"performances": list(perf), "names": names, "walk": walk},
                            rooms=rooms, spec=spec, package=package)


def _codes(found):
    return [(f["code"], f["level"], f["step"]) for f in found]


def _acting(text, who="C_SORA"):
    return [{"actor_ref": who, "instruction": text}]


# --- the failure patterns ------------------------------------------------------------------------------------------------


def test_a_sleeping_frame_with_an_alert_gaze_performance_holds():
    found = _run(frame={"start_state": "Sora lies asleep on the couch, her phone in her hand, eyes closed."},
                 perf=[{"entity_id": "C_SORA", "start_nuance": "fear.dread", "gaze": "C_TAEHO"}], spec=TWO)
    assert _codes(found) == [(sc.MOMENT_CONFLICT, "hold", "step5")]
    f = found[0]
    # the message names both instructions and the stage that wrote each, in English and Korean
    assert "the storyboard (Step 5)" in f["message"] and "the staging (Step 4)" in f["message"]
    assert "eyes wide" in f["message"] and "eyes closed" in f["message"]
    assert "looking at Taeho" in f["conflict"][1]["sentence"]  # the staged gaze, worded with the person's name
    assert "스토리보드(5단계)" in f["messageKo"] and "배치(4단계)" in f["messageKo"]
    assert [c["stage"] for c in f["conflict"]] == ["storyboard", "staging"] and f["person"] == "C_SORA"


@pytest.mark.parametrize("shot, frame", [
    # Korean Direction, English storyboard
    ({"entry_state": "소파에서 휴대폰을 쥔 채 잠든 소라."}, {"start_state": "Sora searches the room with alert eyes."}),
    # one sentence asks for both
    ({}, {"start_state": "Sora is asleep at her desk, eyes closed, glancing at the phone screen."}),
    # asleep and reacting
    ({"entry_state": "Sora dozes in the armchair."}, {"visual_instruction": "Sora flinches at the knock."}),
    ({"entry_state": "눈을 감은 채 벽시계를 바라보는 소라."}, {}),
])
def test_two_moments_for_one_person_hold(shot, frame):
    assert [c for c, _l, _s in _codes(_run(shot=shot, frame=frame))] == [sc.MOMENT_CONFLICT]


def test_a_doorway_embrace_while_the_door_must_stay_closed_holds():
    found = _run(shot={"acting": _acting("Sora and Taeho embrace in the doorway.")},
                 frame={"start_state": "The workshop door stays closed."}, spec=TWO)
    assert _codes(found) == [(sc.PHYSICAL_CONFLICT, "hold", "step5")]
    assert "stays closed" in found[0]["message"] and "embrace in the doorway" in found[0]["message"]
    ko = _run(shot={"entry_state": "공방 문은 닫힌 채로 둔다.", "acting": _acting("문간에서 두 사람이 포옹한다.")}, spec=TWO)
    assert _codes(ko) == [(sc.PHYSICAL_CONFLICT, "hold", "step4")]


def test_a_hand_through_a_closed_door_holds_unless_it_is_glass():
    frame = {"start_state": "The workshop door is shut.",
             "visual_instruction": "Taeho reaches his hand through the gap of the door."}
    assert [c for c, _l, _s in _codes(_run(frame=frame, spec=TWO))] == [sc.PHYSICAL_CONFLICT]
    glass = {**frame, "start_state": "The frosted glass workshop door is shut."}
    assert _run(frame={**glass, "visual_instruction": "Taeho is seen through the door, a blur."}, spec=TWO) == []


def test_a_foot_already_removed_but_the_storyboard_still_blocks_holds():
    found = _run(shot={"entry_state": "Taeho has already pulled his foot back from the door."},
                 frame={"start_state": "Taeho's foot is still wedged in the gap of the door."}, spec=TWO)
    assert _codes(found) == [(sc.STALE_STATE, "hold", "step5")]
    ko = _run(shot={"entry_state": "태호가 이미 발을 뺐다."}, frame={"start_state": "Taeho's foot blocks the door."}, spec=TWO)
    assert [c for c, _l, _s in _codes(ko)] == [sc.STALE_STATE]


def test_a_foot_in_a_door_nobody_blocks_in_the_walked_start_holds():
    walk = {"shot_id": "S1", "start_frame": {"doors": [{"door": "workshop door", "position": "closed", "held_by": None}]}}
    found = _run(frame={"start_state": "Taeho's foot blocks the door."}, walk=walk, spec=TWO)
    assert _codes(found) == [(sc.STALE_STATE, "hold", "step5")] and "checked start" in found[0]["message"]
    held = {"shot_id": "S1", "start_frame": {"doors": [{"door": "workshop door", "position": "ajar",
                                                        "held_by": "Taeho"}]}}
    assert _run(frame={"start_state": "Taeho's foot blocks the door."}, walk=held, spec=TWO) == []


def test_a_door_closed_by_the_action_while_the_storyboard_keeps_it_ajar_holds():
    found = _run(shot={"acting": _acting("Sora closes the door.")},
                 frame={"start_state": "The door stays ajar; neither of them moves it yet."}, spec=TWO)
    assert _codes(found) == [(sc.PHYSICAL_CONFLICT, "hold", "step5")]
    assert "closes the door" in found[0]["message"] and "neither of them moves it yet" in found[0]["message"]
    ko = _run(shot={"acting": _acting("소라가 문을 닫는다.")}, frame={"start_state": "아무도 문을 건드리지 않는다."})
    assert [c for c, _l, _s in _codes(ko)] == [sc.PHYSICAL_CONFLICT]
    foot = _run(shot={"acting": _acting("Taeho removes his foot from the gap.", "C_TAEHO")},
                frame={"start_state": "Taeho keeps his foot in the gap; nobody touches the door."}, spec=TWO)
    assert [c for c, _l, _s in _codes(foot)] == [sc.PHYSICAL_CONFLICT]


@pytest.mark.parametrize("entry", ["소라가 벽시계를 내려다본다.", "Sora looks down at the clock on the wall."])
def test_a_look_down_at_the_clock_while_the_storyboard_still_looks_at_the_door_holds(entry):
    found = _run(shot={"entry_state": entry}, frame={"start_state": "Sora looks at the door."})
    assert _codes(found) == [(sc.STALE_STATE, "hold", "step5")]


def test_the_same_look_only_in_the_acting_is_a_note():
    found = _run(shot={"acting": _acting("Sora looks down at the clock.")}, frame={"start_state": "Sora looks at the door."})
    assert _codes(found) == [(sc.STATE_UNCLEAR, "note", "step5")]


@pytest.mark.parametrize("where, text, step", [
    ("entry_state", "공방 문이 안쪽으로 열린다.", "step4"),
    ("entry_state", "문이 안으로 열리는 공방.", "step4"),
    ("start_state", "The workshop door swings inward as Sora steps in.", "step5"),
    ("visual_instruction", "An inward-opening door behind her.", "step5"),
])
def test_a_door_swing_reversed_against_the_approved_outward_door_holds(where, text, step):
    shot = {"asset_ids": ["BG:WS"], **({where: text} if where == "entry_state" else {})}
    frame = {where: text} if where != "entry_state" else None
    found = _run(shot=shot, frame=frame, rooms=PACK_OUTWARD)
    assert _codes(found) == [(sc.DOOR_SWING_CONFLICT, "hold", step)]
    assert "approved place record (Step 3)" in found[0]["message"] and "opens outward" in found[0]["message"]
    assert found[0]["approved"] == "outward" and found[0]["said"] == "inward"


def test_the_room_record_s_own_swing_is_read_and_two_sources_that_disagree_are_not_used():
    text = {"start_state": "The pantry door opens outward."}
    assert [c for c, _l, _s in _codes(_run(shot={"asset_ids": ["BG:PT"]}, frame=text, rooms=_k4("inward")))] == [
        sc.DOOR_SWING_CONFLICT]
    assert _run(shot={"asset_ids": ["BG:PT"]}, frame=text, rooms=_k4("outward")) == []
    # K-4 says inward, the pack says outward: which is right is the owner's to say at Step 3; nothing is claimed
    assert _run(shot={"asset_ids": ["BG:PT"]}, frame=text, rooms=_k4("inward", pack_into="room_hall")) == []


def test_push_pull_and_the_hinge_side_are_notes():
    push = _run(shot={"asset_ids": ["BG:WS"]}, frame={"start_state": "Sora pushes the door open."}, rooms=PACK_OUTWARD)
    assert _codes(push) == [(sc.DOOR_SWING_UNCLEAR, "note", "step5")]
    hinge = _run(shot={"asset_ids": ["BG:PT"]}, frame={"start_state": "The pantry door, hinged on the left."},
                 rooms=_k4("outward", hinge="right"))
    assert _codes(hinge) == [(sc.DOOR_SWING_UNCLEAR, "note", "step5")]


def test_one_object_held_and_lying_holds_and_two_owners_do_not():
    assert [c for c, _l, _s in _codes(_run(frame={"start_state": "Sora holds the phone to her ear. The phone lies on "
                                                                 "the table."}))] == [sc.PHYSICAL_CONFLICT]
    assert _run(frame={"start_state": "Sora holds her phone. His phone lies on the table."}, spec=TWO) == []
    # two phones staged: which is meant is not guessed
    two = _run(frame={"start_state": "Sora holds the phone. The phone lies on the table."},
               props=[{"entityId": "p1", "description": "Sora's phone"}, {"entityId": "p2", "description": "spare phone"}])
    assert _codes(two) == [(sc.STATE_UNCLEAR, "note", "step5")]


def test_one_person_inside_and_outside_holds():
    found = _run(frame={"start_state": "Sora stands inside, by the door.",
                        "visual_instruction": "Sora is standing outside in the hallway."})
    assert [c for c, _l, _s in _codes(found)] == [sc.PHYSICAL_CONFLICT]


# --- the negatives: progression, two people, opened first ------------------------------------------------------------------


@pytest.mark.parametrize("shot, frame, spec", [
    ({}, {"start_state": "Sora lies asleep, eyes closed.", "visual_instruction": "Sora opens her eyes and looks at the "
                                                                                  "clock."}, ONE),
    ({}, {"start_state": "Sora lies asleep, then wakes and looks at Taeho."}, TWO),
    ({}, {"start_state": "잠든 소라가 눈을 뜨고 시계를 본다."}, ONE),
    ({"entry_state": "눈을 감고 있다가 천천히 창밖을 바라보는 소라."}, {}, ONE),
    ({}, {"start_state": "Taeho watches Sora sleep on the couch."}, TWO),
    ({}, {"start_state": "Sora, asleep, does not react to the phone."}, ONE),
    ({"acting": _acting("Sora opens the door and hugs Taeho in the doorway.")},
     {"start_state": "The workshop door is closed."}, TWO),
    ({"acting": _acting("Sora closes the door.")}, {"start_state": "The door stays ajar until Sora closes it."}, TWO),
    ({"acting": _acting("Taeho removes his foot from the door.", "C_TAEHO")},
     {"start_state": "Taeho's foot blocks the door."}, TWO),
    ({"entry_state": "Sora sits at the desk, reading a letter."},
     {"start_state": "Sora sits at the desk and reads the letter, eyes on the page."}, ONE),
    ({}, {"start_state": "The camera looks at the door; Sora sleeps on the couch."}, ONE),
    ({"asset_ids": ["BG:WS"], "entry_state": "공방 문이 바깥쪽으로 열린다."}, {"start_state": "The workshop door opens "
                                                                                   "outward."}, ONE),
    ({"asset_ids": ["BG:WS"]}, {"start_state": "Sora walks inward from the yard and opens the window."}, ONE),
])
def test_clean_and_progression_wording_is_never_held(shot, frame, spec):
    found = _run(shot=shot, frame=frame, spec=spec, rooms=PACK_OUTWARD)
    assert [f for f in found if f["level"] == g.HOLD] == []


def test_the_foot_only_removed_in_the_acting_is_a_note_not_a_hold():
    found = _run(shot={"acting": _acting("Taeho removes his foot from the door.", "C_TAEHO")},
                 frame={"start_state": "Taeho's foot blocks the door."}, spec=TWO)
    assert _codes(found) == [(sc.STATE_UNCLEAR, "note", "step5")]


def test_a_waking_shot_s_whole_shot_gaze_is_a_note():
    found = _run(shot={"acting": _acting("Sora wakes up.")}, frame={"start_state": "Sora lies asleep, eyes closed."},
                 perf=[{"entity_id": "C_SORA", "start_nuance": "neutral.calm", "gaze": "C_TAEHO"}], spec=TWO)
    assert _codes(found) == [(sc.MOMENT_UNCLEAR, "note", "step5")]


def test_whose_moment_unclear_with_two_people_is_a_note():
    found = _run(frame={"start_state": "She sleeps on the couch.", "visual_instruction": "Taeho glances at the door."},
                 spec=TWO)
    assert _codes(found) == [(sc.MOMENT_UNCLEAR, "note", "step5")]


# --- the last pass over the exact request --------------------------------------------------------------------------------

FIRST_MOMENT = ("FIRST MOMENT: this keyframe is the instant before the shot's change: the person who wakes is asleep, "
                "eyes closed (the waking happens after this frame: do not draw them awake, eyes open).")


def test_the_final_text_with_two_moments_and_a_missing_picture_holds():
    prompt = "\n".join(["SHOT", "Sora lies asleep on the couch.", "PERFORMANCE (keep exactly):",
                        "Sora: soft eyes; looking at Taeho.", FIRST_MOMENT])
    found = sc.last_pass(prompt, "S1", direction_doc={}, frame=None, rooms=None, spec=TWO, package=None,
                         references=[{"assetId": "CHAR:C_TAEHO", "imageRef": "https://cdn/taeho.png"}],
                         approvals={"CHAR:C_SORA": {}, "CHAR:C_TAEHO": {}})
    assert [(f["code"], f["level"]) for f in found] == [(sc.MOMENT_CONFLICT, "hold"), (sc.REFERENCE_NOT_SENT, "hold")]
    assert found[0]["conflict"][0]["stage"] == "prompt" and "Sora" in found[1]["message"]


def test_the_final_text_s_own_first_moment_line_and_a_hidden_face_are_not_held():
    prompt = "\n".join([FIRST_MOMENT, "Sora: soft eyes.", "- Sora, over the shot (this frame is its start): looks at "
                                                         "the clock."])
    found = sc.last_pass(prompt, "S1", direction_doc={}, frame=None, rooms=None, spec=ONE, package=None,
                         references=[], approvals={"CHAR:C_SORA": {}}, no_picture={"C_SORA"})
    assert found == []


def test_the_final_text_with_the_door_swung_the_wrong_way_holds_once():
    doc = {"direction": {"shots": [{"shot_id": "S1", "asset_ids": ["BG:WS"]}]}}
    prompt = "WORLD: the workshop door opens inward, into the room."
    found = sc.last_pass(prompt, "S1", direction_doc=doc, frame=None, rooms=PACK_OUTWARD, spec=None, package=None,
                         references=[], approvals={})
    assert [f["code"] for f in found] == [sc.DOOR_SWING_CONFLICT]
    again = sc.last_pass(prompt, "S1", direction_doc=doc, frame=None, rooms=PACK_OUTWARD, spec=None, package=None,
                         references=[], approvals={}, already=found)
    assert again == []  # a finding the gate already made is not said twice


def test_the_last_pass_never_raises(monkeypatch):
    monkeypatch.setattr(sc, "prompt_findings", lambda *a, **k: 1 / 0)
    found = sc.last_pass("x", "S1", direction_doc=None, frame=None, rooms=None, spec=None, package=None,
                         references=None, approvals=None)
    assert [(f["code"], f["level"]) for f in found] == [(sc.CHECK_FAILED, "note")]


# --- inside the fact gate ----------------------------------------------------------------------------------------------------


def test_every_code_has_its_level_in_the_gate_s_table():
    assert all(g.LEVEL[code] == level for code, level in sc.LEVELS.items())
    assert g.LEVEL[sc.CHECK_FAILED] == g.NOTE
    assert {c for c, lvl in sc.LEVELS.items() if lvl == g.HOLD} == {
        sc.MOMENT_CONFLICT, sc.PHYSICAL_CONFLICT, sc.STALE_STATE, sc.DOOR_SWING_CONFLICT, sc.REFERENCE_NOT_SENT}


def test_check_shot_adds_the_contract_only_when_its_inputs_are_given():
    from tests.test_rc4_fact_gate import APPROVERS, OWNER

    shot = {"shot_id": "S1", "acting": [], "asset_ids": ["BG:WS"], "entry_state": "Sora dozes in the armchair."}
    doc = {"direction": {"shots": [shot]}, "approval": OWNER, "directionDigest": "dd"}
    frame = {"shot_id": "S1", "start_state": "Sora glances at the door, eyes searching."}
    kw = {"spec": {**ONE, "zones": {}}, "facts": {}, "package": None, "sources": {}, "approvers": APPROVERS,
          "frame": frame, "rooms": PACK_OUTWARD}
    off = g.check_shot(doc, "S1", **kw)
    assert not [f for f in off["findings"] if f["code"].startswith("SC_")]
    on = g.check_shot(doc, "S1", **kw, contract={"performances": [], "names": NAMES, "walk": None})
    added = [f for f in on["findings"] if f["code"].startswith("SC_")]
    assert [f["code"] for f in added] == [sc.MOMENT_CONFLICT] and on["status"] == g.HELD
    assert any(t["code"] == sc.MOMENT_CONFLICT and t["stepName"] == "Step 5 (Storyboard)" for t in on["tasks"])
    assert sc.MOMENT_CONFLICT in g.hold_message(on)


def test_the_storyboard_gate_on_the_staged_scene_reads_staging_and_the_walk(registered, monkeypatch):
    """Through the real readers on the stamped fixture (CD-106's neutral scene): STAGING's gaze for Mina in S02_SH01
    against a sleeping storyboard start, and the walked open front door of S03_SH01 against a closed one (CD-109's
    reader, reused)."""
    from app.config import get_settings
    from app.services import rc4_fact_gate as service
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _scene, use_places

    doc = _scene()
    frames = [{"shot_id": "S03_SH01", "start_state": "The front door is firmly closed; Mina stands in the flat."},
              {"shot_id": "S02_SH01", "start_state": "Mina lies asleep in bed, eyes closed."}]

    def run():
        return service.storyboard_shots(doc, built=SCENE_PACKAGE, refused=None, sources=doc["assetSources"],
                                        frames=frames, keyframe_fixes=True, rooms=use_places(doc))

    def contract_codes(record):
        return {(s, f["code"]) for s, r in record["shots"].items() for f in r["findings"] if f["code"].startswith("SC_")}

    reads = sc.read_inputs
    monkeypatch.setattr(sc, "read_inputs", lambda *a, **k: 1 / 0)  # off: nothing is read
    assert contract_codes(run()) == set()
    monkeypatch.setattr(sc, "read_inputs", reads)
    monkeypatch.setattr(get_settings(), "rc4_shot_contract_enabled", True)
    record = run()
    assert contract_codes(record) == {("S02_SH01", sc.MOMENT_CONFLICT), ("S03_SH01", sc.STALE_STATE)}
    assert {"S02_SH01", "S03_SH01"} <= set(record["held"])
    stale = next(f for f in record["shots"]["S03_SH01"]["findings"] if f["code"] == sc.STALE_STATE)
    assert stale["cd109"] == "STEP45_STORYBOARD_DOOR_STATE" and stale["step"] == "step5"


@pytest.fixture
def registered(monkeypatch):
    from app.config import get_settings
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from tests.test_rc4_fact_gate import _fake_places

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), "rc3_step3_approver_uids", "owner-1")
    _fake_places(monkeypatch)


# --- review round 2026-12-18 (integration review of 12295bce7 with the switch on) -------------------------------------------
# The reviewer's own sentences (Mina and Joon, invented) and the same patterns in other words. Each was held before.

MJ = {"C_MINA": "Mina", "C_JOON": "Joon"}
MJ_TWO = {"visibleCast": [{"entityId": "C_MINA", "name": "Mina"}, {"entityId": "C_JOON", "name": "Joon"}]}
MJ_ONE = {"visibleCast": [{"entityId": "C_MINA", "name": "Mina"}]}
MJ_PACKAGE = {"lookup": {"C_MINA": {"approved": True, "recordKey": "m"}, "C_JOON": {"approved": True, "recordKey": "j"}},
              "entries": {"m": {"display": {"ko": "미나"}}, "j": {"display": {"ko": "준"}}}}


def _mj(shot=None, frame=None, spec=MJ_TWO, **kw):
    return _run(shot=shot, frame=frame, spec=spec, names=MJ, package=MJ_PACKAGE, **kw)


def _holds(found):
    return [f["code"] for f in found if f["level"] == "hold"]


@pytest.mark.parametrize("text", [
    "Joon looks down at Mina sleeping on the sofa.",
    "준이 자고 있는 미나를 바라본다.",
    "준이 잠들어 있는 미나를 지켜본다.",
    "Joon sits beside Mina as she sleeps, watching her.",
    "Sora watches Taeho doze in the chair.",
])
def test_1_watching_a_sleeping_person_is_never_held_on_the_watcher(text):
    found = _mj(frame={"start_state": text}) if "Sora" not in text else _run(frame={"start_state": text}, spec=TWO)
    assert _holds(found) == []


def test_1_the_sleeper_s_own_alert_eyes_still_hold():
    found = _mj(frame={"start_state": "Mina sleeps on the sofa, eyes wide, glancing at Joon."})
    assert _holds(found) == [sc.MOMENT_CONFLICT] and found[0]["person"] == "C_MINA"


@pytest.mark.parametrize("text", [
    "Mina is asleep. A cat watches from the sill.",
    "잠든 미나. 고양이가 창가에서 지켜본다.",
    "Mina sleeps; an alert glows on her phone.",
    "Mina sleeps in the glare of the sun.",
    "Mina sleeps, the moonlight watching over her.",
    "Mina nods off at the desk.",
    "미나는 눈을 감고 고개를 끄덕인다.",
    "Mina sleeps and turns toward the wall.",
])
def test_2_an_alert_word_that_is_not_the_person_s_is_never_held(text):
    assert _holds(_mj(frame={"start_state": text}, spec=MJ_ONE)) == []


@pytest.mark.parametrize("shot, frame", [
    ({"acting": [{"actor_ref": "C_MINA", "instruction": "Mina and Joon embrace by the door."}]},
     {"start_state": "The front door is closed behind them."}),
    ({"entry_state": "닫힌 문 앞에서 미나와 준이 포옹한다."}, {}),
    ({"acting": [{"actor_ref": "C_MINA", "instruction": "They hug near the door."}]},
     {"start_state": "The door stays shut."}),
])
def test_3_an_embrace_on_one_side_of_a_closed_door_is_never_held(shot, frame):
    assert _holds(_mj(shot=shot, frame=frame)) == []


def test_3_an_embrace_across_the_threshold_of_the_closed_door_still_holds():
    found = _mj(shot={"acting": [{"actor_ref": "C_MINA", "instruction": "Mina and Joon embrace across the threshold."}]},
                frame={"start_state": "The front door stays closed."})
    assert _holds(found) == [sc.PHYSICAL_CONFLICT]
    ko = _mj(shot={"entry_state": "현관문은 닫힌 채로 둔다.", "acting": [
        {"actor_ref": "C_MINA", "instruction": "문을 사이에 두고 두 사람이 포옹한다."}]})
    assert _holds(ko) == [sc.PHYSICAL_CONFLICT]


@pytest.mark.parametrize("keep, move", [
    ("미나는 입을 열지 않는다.", "준이 문을 열고 들어온다."),
    ("Mina stands unmoved by his plea.", "Joon closes the door."),
    ("Nobody touches the food.", "Mina opens the door."),
    ("아무도 음식을 건드리지 않는다.", "미나가 문을 연다."),
    ("The front door stays closed.", "Mina opens the window."),
    ("The bedroom door remains shut.", "Joon opens the drawer."),
    ("현관문은 닫힌 채로 둔다.", "미나가 창문을 연다."),
])
def test_4_a_kept_state_and_a_move_on_another_thing_are_never_held(keep, move):
    found = _mj(shot={"acting": [{"actor_ref": "C_MINA", "instruction": move}]}, frame={"start_state": keep})
    assert _holds(found) == []


@pytest.mark.parametrize("keep, move", [
    ("The front door stays closed.", "Mina opens the front door."),
    ("The door stays closed; neither of them moves it.", "Joon opens the door."),
    ("현관문은 닫힌 채로 둔다.", "미나가 현관문을 연다."),
])
def test_4_a_kept_state_and_a_move_on_the_same_door_still_hold(keep, move):
    found = _mj(shot={"acting": [{"actor_ref": "C_MINA", "instruction": move}]}, frame={"start_state": keep})
    assert _holds(found) == [sc.PHYSICAL_CONFLICT]


def test_5_a_face_hidden_edge_partner_left_out_by_cd109_is_not_a_missing_reference():
    prompt = "Sora: soft eyes."
    kw = {"direction_doc": {}, "frame": None, "rooms": None, "spec": TWO, "package": None,
          "references": [{"assetId": "CHAR:C_SORA", "imageRef": "https://cdn/sora.png"}],
          "approvals": {"CHAR:C_SORA": {}, "CHAR:C_TAEHO": {}}}
    assert [f["code"] for f in sc.last_pass(prompt, "S1", **kw)] == [sc.REFERENCE_NOT_SENT]
    assert sc.last_pass(prompt, "S1", **kw, no_picture={"C_TAEHO"}) == []


def test_5_the_frame_worker_passes_cd109_s_own_hidden_set_to_the_last_pass():
    import inspect

    from app.workers.handlers import rc3_frame_generation as worker

    source = inspect.getsource(worker)
    # the set CD-109 sends no face image for is the one the last pass excuses (with identity and hidden-face rules off
    # it is read from the identity records, not from ``face_hidden | no_expression``, which is empty then)
    assert "edge_no_face = edge_hidden & set(edge)" in source
    assert "edge_references(references, edge, edge_no_face)" in source
    assert "no_picture=face_hidden | no_expression | edge_no_face" in source


@pytest.mark.parametrize("gaze", ["_", "", "  ", "__"])
def test_6_a_staging_gaze_with_no_word_is_skipped(gaze):
    found = _run(frame={"start_state": "Sora sits at the bench."},
                 perf=[{"entity_id": "C_SORA", "start_nuance": "neutral.attentive", "gaze": gaze}])
    assert _holds(found) == [] and not [f for f in found if f["code"] == sc.CHECK_FAILED]


def test_6_any_failure_inside_the_contract_is_one_note_never_a_crash(monkeypatch):
    monkeypatch.setattr(sc, "moment_findings", lambda *a, **k: [][1])
    found = _run(frame={"start_state": "Sora sits at the bench."})
    assert [(f["code"], f["level"]) for f in found] == [(sc.CHECK_FAILED, "note")]
    assert found[0]["messageKo"] and found[0]["error"] == "IndexError"


def test_6_the_gate_survives_a_contract_failure_and_does_not_hold_for_it(monkeypatch):
    from tests.test_rc4_fact_gate import APPROVERS, OWNER

    monkeypatch.setattr(sc, "stale_findings", lambda *a, **k: 1 / 0)
    shot = {"shot_id": "S1", "acting": [], "asset_ids": ["BG:WS"], "entry_state": "Sora sits at the bench."}
    doc = {"direction": {"shots": [shot]}, "approval": OWNER, "directionDigest": "dd"}
    kw = {"spec": {**ONE, "zones": {}}, "facts": {}, "package": None, "sources": {}, "approvers": APPROVERS,
          "frame": {"shot_id": "S1"}, "rooms": PACK_OUTWARD}
    off = g.check_shot(doc, "S1", **kw)
    on = g.check_shot(doc, "S1", **kw, contract={"performances": [], "names": NAMES, "walk": None})
    assert [f["code"] for f in on["findings"] if f["code"].startswith("SC_")] == [sc.CHECK_FAILED]
    # the failed contract changes nothing the gate decides: the same status as with the contract off
    assert on["status"] == off["status"]


def test_other_things_of_the_same_kind_are_not_one_object():
    assert _holds(_mj(frame={"start_state": "Mina holds the phone in her hand. Her other phone lies on the table."},
                      spec=MJ_ONE)) == []
    assert _holds(_mj(frame={"start_state": "미나가 컵을 손에 쥐고 있다. 다른 컵이 탁자 위에 놓여 있다."},
                      spec=MJ_ONE)) == []


@pytest.mark.parametrize("text", [
    "The door swings in the wind.",
    "Light from the window swings in across the floor.",
    "문 앞에서 소라가 가방 안으로 열쇠를 넣는다.",
])
def test_swing_words_that_are_not_a_door_opening_are_never_held(text):
    doc = {"direction": {"shots": [{"shot_id": "S1", "asset_ids": ["BG:WS"]}]}}
    found = sc.last_pass(text, "S1", direction_doc=doc, frame=None, rooms=PACK_OUTWARD, spec=None, package=None,
                         references=[], approvals={})
    assert _holds(found) == []


# Ordinary shots, Korean and English: none may hold. (The everyday wording the contract must leave alone.)
CLEAN = [
    ({}, {"start_state": "Joon looks down at Mina sleeping on the sofa."}),
    ({}, {"start_state": "준이 소파에서 잠든 미나를 내려다본다."}),
    ({}, {"start_state": "Joon pulls the blanket over Mina as she sleeps."}),
    ({}, {"start_state": "미나가 잠든 사이 준이 조용히 방을 나간다."}),
    ({"acting": [{"actor_ref": "C_MINA", "instruction": "Mina and Joon embrace by the closed door."}]},
     {"start_state": "The front door is shut behind them."}),
    ({"entry_state": "현관 앞에서 두 사람이 끌어안는다. 문은 닫혀 있다."}, {}),
    ({"entry_state": "미나는 입을 열지 않는다."}, {"visual_instruction": "준이 문을 열고 들어온다."}),
    ({"entry_state": "Mina says nothing."}, {"visual_instruction": "Joon opens the door and steps in."}),
    ({"entry_state": "Mina does not open her mouth."}, {"visual_instruction": "Joon opens the door."}),
    ({}, {"start_state": "Mina is asleep. A cat watches from the sill."}),
    ({}, {"start_state": "잠든 미나. 고양이가 창가에서 지켜본다."}),
    ({}, {"start_state": "Mina sleeps; an alert glows on her phone."}),
    ({}, {"start_state": "The glare of the sun falls across Mina's sleeping face."}),
    ({}, {"start_state": "Mina nods off over her book."}),
    ({"entry_state": "Mina stands unmoved by his plea."}, {"visual_instruction": "Joon closes the door behind him."}),
    ({"entry_state": "Nobody touches the food."}, {"visual_instruction": "Mina opens the door."}),
    ({"entry_state": "The front door stays closed."}, {"visual_instruction": "Mina opens the window."}),
    ({"entry_state": "The bedroom door remains shut."}, {"visual_instruction": "Joon opens the drawer."}),
    ({}, {"start_state": "Rain streaks the window; Mina sleeps by it."}),
    ({}, {"start_state": "Joon watches the door while Mina sleeps."}),
    ({}, {"start_state": "미나가 휴대폰을 쥐고 있고, 준의 휴대폰은 탁자 위에 놓여 있다."}),
    ({}, {"start_state": "Mina holds her cup; Joon's cup sits on the table."}),
    ({"entry_state": "Mina wakes slowly over the shot and looks at Joon."}, {"start_state": "Mina sleeps on the sofa."}),
    ({}, {"start_state": "Mina stands in the open doorway, Joon outside on the step."}),
    ({}, {"start_state": "준이 문틈으로 들어오는 빛을 바라본다."}),
]


@pytest.mark.parametrize("shot, frame", CLEAN)
def test_ordinary_shots_never_hold(shot, frame):
    assert _holds(_mj(shot=shot, frame=frame)) == []
