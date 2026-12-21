"""CD-109 (Step 4/5 consistency, 2026-12-09): the deterministic Step 4 gate of the storyboard job
(``app/core/rc3_step45_consistency.py``) and its place in ``process_rc3_storyboard`` behind
``rc3_step45_consistency_enabled``.

Every text here is synthetic (no story text of any project). The pure tests build a minimal direction document whose
scene graph is current; the handler tests run CD-106's storyboard job (``tests.test_cd106_shot_facts_off_baseline``:
CD-105's scene, names and free text replaced) with a ready 05 reply. Offline and $0: no provider is called.
"""

from __future__ import annotations

import copy
import random

import pytest

from app.core import rc3_step45_consistency as gate

# --- synthetic documents ----------------------------------------------------------------------------------------------

RECORD_WOOD = "A small flat: a bed under a window, a desk. The front door is a pale WOODEN door with a brass handle."
RECORD_PLAIN = "A small flat with a bed and a desk."


def _doc(*shots, record=RECORD_WOOD):
    """A direction document with one current scene graph: each shot ``(shot_id, camera, direction fields)``."""
    direction_shots, staging_shots = [], []
    for shot_id, camera, fields in shots:
        direction_shots.append({"shot_id": shot_id, "scene_id": "SC1", "asset_ids": ["CHAR:C_A", "BG:L_FLAT"],
                                **fields})
        staging_shots.append({"shot_id": shot_id, "camera": camera})
    return {
        "directionDigest": "dd", "sceneGraphDigest": "dd",
        "direction": {"shots": direction_shots},
        "sceneGraphs": {"SC1": {"graph": {"scene": {"scene_id": "SC1", "shots": staging_shots}}}},
        "assets": [
            {"asset_id": "CHAR:C_A", "kind": "character", "description": "a student"},
            {"asset_id": "BG:L_FLAT", "kind": "background", "description": record},
        ],
    }


def _cam(size="MS", angle="eye"):
    return {"size": size, "angle": angle, "move": "static", "toward": "C_A"}


def _person(name, where, **kw):
    return {"ref": f"C_{name.upper()}", "name": name, "screen": "left", "depth": "mid", "where": where,
            "posture": "standing", "facing": "the front door", "holding": [], **kw}


def _facts(shot_id, door=None, people=None, during=(), looks_like="Front door of the flat"):
    doors = [] if door is None else [{"door": "front door", "looks_like": looks_like, "position": door,
                                      "held_by": "Jun" if door.startswith("ajar") else None}]
    return {"shot_id": shot_id,
            "start_frame": {"in_frame": list(people or [_person("Mina", "in the entryway")]), "partly_in_frame": [],
                            "not_in_frame": [], "lying": [], "doors": doors, "camera": None},
            "during_shot_after_start_frame": list(during)}


AJAR = "ajar (open only a narrow gap; the door still covers most of the doorway)"
APART = [_person("Mina", "in the entryway"), _person("Jun", "in the corridor outside the front door")]


def _board(*frames):
    return {"frames": [{"shot_id": s, "asset_ids": [], "start_state": start, "visual_instruction": vi}
                       for s, start, vi in frames]}


def _after(size, angle, start="Mina stands.", vi="Draw it.", door=None, record=RECORD_WOOD):
    doc = _doc(("S1", _cam(size, angle), {}), record=record)
    return gate.after_storyboard(_board(("S1", start, vi)), doc, [_facts("S1", door)])


def _before(entry_state="", door=None, people=None, record=RECORD_WOOD, during=(), **fields):
    doc = _doc(("S1", _cam(), {"entry_state": entry_state, **fields}), record=record)
    return gate.before_storyboard(doc, [_facts("S1", door, people, during)])


def _codes(findings):
    return [(f["code"], f["level"]) for f in findings]


# --- the shot size --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("size, prose, expected", [
    ("MCU", "Medium shot of Mina.", [(gate.STORYBOARD_SHOT_SIZE_NEAR, "warning")]),  # one class
    ("CU", "Medium close-up on the threshold.", [(gate.STORYBOARD_SHOT_SIZE_NEAR, "warning")]),
    ("MLS", "Full shot from the corridor.", [(gate.STORYBOARD_SHOT_SIZE_NEAR, "warning")]),
    ("MS", "Full shot of the room.", [(gate.STORYBOARD_SHOT_SIZE, "error")]),  # MS -> FS: two classes
    ("WS", "Slight medium full shot of the field.", [(gate.STORYBOARD_SHOT_SIZE, "error")]),  # MFS -> WS: two
    ("MCU", "Medium two-shot across the doorway.", [(gate.STORYBOARD_SHOT_SIZE_NEAR, "warning")]),  # two-shot = MS
    ("ECU", "Wide shot of the street.", [(gate.STORYBOARD_SHOT_SIZE, "error")]),
    ("MCU", "Medium bust shot of Jun.", []),  # a bust shot is a medium close-up
    ("CU", "Over-the-shoulder close-up of Mina.", []),  # over-the-shoulder names no size
    ("MS", "Two-shot, profile view.", []),  # no size named
    ("EWS", "Establishing wide shot of the town.", []),
    ("MS", "A medium shot, not a close-up.", []),  # a negated size is not a request
    ("CU", "Close-up of her eyes; behind her, a wide shot of the room would show the bed.", []),  # the closest counts
    ("MS", "Ms Lee waits.", []),  # an honorific is no abbreviation
])
def test_the_frame_s_shot_size_against_staging(size, prose, expected):
    assert _codes(_after(size, "eye", vi=prose)) == expected


def test_a_size_finding_names_both_fields_and_the_versions():
    doc = _doc(("S1", _cam("MS"), {}))
    board = _board(("S1", "Mina stands.", "Full shot of the room."))
    (finding,) = gate.after_storyboard(board, doc, [_facts("S1")])
    assert finding["shot_id"] == "S1"
    assert finding["fields"] == [
        {"source": "storyboard", "path": "frames[0].visual_instruction", "value": "Full shot"},
        {"source": "staging", "path": "sceneGraphs.SC1.graph.scene.shots[0].camera.size", "value": "MS"},
    ]
    from app.prompts.rc3 import contracts

    assert finding["versions"] == {"directionDigest": "dd", "sceneGraphDigest": "dd",
                                   "storyboardDigest": contracts.digest(board)}
    assert "MS" in finding["explanation"] and "full shot" in finding["explanation"]


# --- the camera angle -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("angle, prose, expected", [
    ("eye", "Dutch-angle shot of Mina.", [(gate.STORYBOARD_CAMERA_ANGLE, "error")]),
    ("high", "Low-angle view of Jun.", [(gate.STORYBOARD_CAMERA_ANGLE, "error")]),  # low vs high
    ("eye", "Bird's-eye view of the bed.", [(gate.STORYBOARD_CAMERA_ANGLE, "error")]),  # two steps
    ("eye", "Slight high-angle view.", [(gate.STORYBOARD_CAMERA_ANGLE_NEAR, "warning")]),
    ("top", "High angle on the desk.", [(gate.STORYBOARD_CAMERA_ANGLE_NEAR, "warning")]),
    ("eye", "The camera stays at eye level.", []),
    ("low", "Low-angle shot of Jun.", []),
    ("eye", "A level frame, no Dutch angle.", []),  # negated
    ("pov", "Dutch-angle, low-angle view.", []),  # a point-of-view camera is never compared
])
def test_the_frame_s_camera_angle_against_staging(angle, prose, expected):
    assert _codes(_after("MS", angle, vi=prose)) == expected


# --- the door's state in the storyboard ------------------------------------------------------------------------------


@pytest.mark.parametrize("door, start, expected", [
    (AJAR, "The front door is closed.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("open", "Mina stands by the closed front door.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("closed", "Jun waits at the open front door.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("closed", "The front door, which is ajar, lets light in.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("closed", "The front door is not closed.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    (AJAR, "The front door stands wide open.", [(gate.STORYBOARD_DOOR_OPENING, "warning")]),
    ("open", "The front door is slightly open.", [(gate.STORYBOARD_DOOR_OPENING, "warning")]),
    ("closed", "The front door is closed.", []),
    (AJAR, "Jun is holding the door ajar.", []),
    (AJAR, "Mina looks at the partially opened door.", []),
    (AJAR, "The front door is open.", []),  # plain "open" agrees with ajar
    ("open", "The front door is not closed.", []),  # negation read
    ("open", "The door is not fully closed.", []),  # too vague: no finding
    ("open", "Mina reaches out to close the door.", []),  # an action, not a state
    ("open", "The wardrobe door is closed.", []),  # another door
    ("closed", "Light falls on the open door frame.", []),  # a frame, not the door
    ("closed", "Mina stands by the window.", []),
])
def test_the_storyboard_s_door_state_against_the_facts_start(door, start, expected):
    assert _codes(_after("MS", "eye", start=start, door=door)) == expected


def test_the_door_state_reads_the_start_state_only_and_a_shot_without_a_door_is_not_read():
    assert _after("MS", "eye", vi="The front door is closed.", door="open") == []
    assert _after("MS", "eye", start="The front door is closed.", door=None) == []


# --- the door's state in Direction (before 05) -----------------------------------------------------------------------


@pytest.mark.parametrize("door, entry_state, expected", [
    (AJAR, "현관문이 완전히 닫혀 있다.", [(gate.DIRECTION_DOOR_STATE, "error")]),
    ("open", "굳게 닫힌 현관 문 앞에 서 있다.", [(gate.DIRECTION_DOOR_STATE, "error")]),
    ("closed", "활짝 열린 문 앞에 서 있다.", [(gate.DIRECTION_DOOR_STATE, "error")]),
    ("closed", "문이 닫히지 않은 채 서 있다.", [(gate.DIRECTION_DOOR_STATE, "error")]),
    ("open", "살짝 열린 문 틈으로 본다.", [(gate.DIRECTION_DOOR_OPENING, "warning")]),
    (AJAR, "활짝 열린 현관문 앞에 서 있다.", [(gate.DIRECTION_DOOR_OPENING, "warning")]),
    ("open", "활짝 열린 현관문 앞에 서 있다.", []),
    (AJAR, "비좁게 열린 문 틈 사이로 손이 보인다.", []),
    ("open", "문이 닫히지 않은 채 서 있다.", []),  # negated: not closed agrees with open
    ("open", "문을 닫으려고 손을 뻗는다.", []),  # an action, not a state
    ("open", "옷장 문이 닫혀 있다.", []),  # another door
    ("open", "질문이 닫혀 있다.", []),  # not a door word
    (AJAR, "The front door is closed.", [(gate.DIRECTION_DOOR_STATE, "error")]),  # an English direction
])
def test_direction_s_entry_state_door_against_the_facts_start(door, entry_state, expected):
    assert _codes(_before(entry_state, door=door)) == expected


def _end_before(entry_state, start, end, doors=1):
    facts = _facts("S1", start)
    facts["start_frame"]["doors"] *= doors
    if end is not None:
        facts["doors_at_end_of_shot"] = [{"door": "front door", "position": end, "held_by": None}] * doors
    return gate.before_storyboard(_doc(("S1", _cam(), {"entry_state": entry_state})), [facts])


LATER = [(gate.DIRECTION_DOOR_STATE_LATER, "warning")]
HELD = [(gate.DIRECTION_DOOR_STATE, "error")]


@pytest.mark.parametrize("entry_state, start, end, expected", [
    ("활짝 열린 문 앞에 서 있다.", "closed", "open", LATER),  # the shot opens the door its words already have open
    ("The front door stands wide open.", "closed", AJAR, LATER),  # opened, only not as far: still the same moment
    ("The front door is closed.", "open", "closed", HELD),  # the reverse stays held: 05 once drew the door closed
    ("The front door is closed.", AJAR, "closed", HELD),
    ("활짝 열린 문 앞에 서 있다.", "closed", None, HELD),  # nobody moves the door in this shot
    ("활짝 열린 문 앞에 서 있다.", "closed", "closed", HELD),
    ("The front door is closed.", "open", AJAR, HELD),  # it moves, but never to what the words say
    ("The front door is closed.", "closed", "open", []),
])
def test_words_that_only_run_ahead_of_the_shot_s_own_door_are_a_warning(entry_state, start, end, expected):
    """Demo of 2026-12-19: one such shot stopped a whole storyboard, though the approved script opens the door in it."""
    found = _end_before(entry_state, start, end)
    assert _codes(found) == expected
    assert gate.error_codes(found) == ([gate.DIRECTION_DOOR_STATE] if expected == HELD else [])
    if expected == LATER:
        assert "only early" in found[0]["explanation"] and "correct the text" not in found[0]["explanation"]


def test_05_s_own_start_state_is_never_only_early():
    facts = {**_facts("S1", "closed"), "doors_at_end_of_shot": [{"door": "front door", "position": "open"}]}
    found = gate.after_storyboard(_board(("S1", "Mina stands at the open front door.", "Draw it.")), _doc(("S1", _cam(), {})), [facts])
    assert _codes(found) == [(gate.STORYBOARD_DOOR_STATE, "error")]


def test_two_doors_of_one_name_are_never_told_apart():
    assert all(not gate._opened_in_shot("front door", f) for f in [
        {"start_frame": {"doors": [{"door": "front door", "position": "closed"}] * 2},
         "doors_at_end_of_shot": [{"door": "front door", "position": "open"}] * 2},
        {"start_frame": {"doors": [{"door": "front door", "position": "closed"}]},
         "doors_at_end_of_shot": [{"door": "back door", "position": "open"}]}])


def test_only_the_entry_state_is_read_for_the_door_state():
    assert _before("", door=AJAR, composition="현관문이 완전히 닫혀 있다.") == []


def test_a_door_finding_names_the_direction_phrase_and_the_facts_position():
    (finding,) = _before("현관문이 완전히 닫혀 있다.", door=AJAR)
    assert finding["fields"] == [
        {"source": "direction", "path": "direction.shots[0].entry_state", "value": "현관문이 완전히 닫혀"},
        {"source": "shot_facts", "path": "shot_facts[0].start_frame.doors[0].position", "value": AJAR},
    ]
    assert finding["versions"] == {"directionDigest": "dd", "sceneGraphDigest": "dd"}
    assert "held by Jun" in finding["explanation"]


# --- the door's material ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("fields, record, expected", [
    ({"composition": "회색 철문이 벽처럼 서 있다."}, RECORD_WOOD, [(gate.DIRECTION_DOOR_MATERIAL, "warning")]),
    ({"composition": "현관문의 금속 모서리가 보인다."}, RECORD_WOOD, [(gate.DIRECTION_DOOR_MATERIAL, "warning")]),
    ({"focus": "A heavy steel door."}, RECORD_WOOD, [(gate.DIRECTION_DOOR_MATERIAL, "warning")]),
    ({"composition": "나무 문 앞에 선다."}, RECORD_WOOD, []),
    ({"composition": "회색 철문이 벽처럼 서 있다."}, RECORD_PLAIN, []),  # no record material, no facts material
    ({"composition": "나무 바닥과 문이 보인다."}, "The front door is a grey steel door.", []),  # the floor is wood
    ({"composition": "철문과 나무 문이 함께 보인다."}, RECORD_WOOD, []),  # one statement agrees
])
def test_direction_s_door_material_against_the_place_record(fields, record, expected):
    assert _codes(_before("", door="closed", record=record, **fields)) == expected


@pytest.mark.parametrize("prose, record, looks_like, expected", [
    ("Behind her, the grey steel front door.", RECORD_WOOD, "Front door",
     [(gate.STORYBOARD_DOOR_MATERIAL, "warning")]),  # fix pass H3: a warning until calibrated
    ("A steel lever handle on the wooden door.", RECORD_WOOD, "Front door", []),  # a handle's material
    ("A glass-paneled wooden door.", RECORD_WOOD, "Front door", []),
    ("The steel elevator door at the end.", RECORD_WOOD, "Front door", []),  # another door
    ("A metal door.", RECORD_PLAIN, "pale wooden front door with a steel lever handle",
     [(gate.STORYBOARD_DOOR_MATERIAL, "warning")]),  # no record material: STAGING's own description
    ("A metal door.", RECORD_PLAIN, "Front door", []),
])
def test_the_storyboard_s_door_material_against_the_record(prose, record, looks_like, expected):
    doc = _doc(("S1", _cam(), {}), record=record)
    found = gate.after_storyboard(_board(("S1", "Mina stands.", prose)), doc,
                                  [_facts("S1", "closed", looks_like=looks_like)])
    assert _codes(found) == expected


# --- the embrace -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("entry_state, people, expected", [
    ("준의 품에 안겨 있던 미나가 고개를 든다.", APART, [(gate.DIRECTION_EMBRACE_APART, "warning")]),
    ("준이 미나를 끌어안아 토닥인다.", APART, [(gate.DIRECTION_EMBRACE_APART, "warning")]),
    ("Jun and Mina are embracing by the door.", APART, [(gate.DIRECTION_EMBRACE_APART, "warning")]),
    ("두 사람은 포옹하지 않은 채 마주 본다.", APART, []),  # negated
    ("Jun is no longer hugging Mina.", APART, []),
    ("준의 품에 안겨 있던 미나가 고개를 든다.", [_person("Mina", "in the entryway")], []),  # one person
    ("준의 품에 안겨 있던 미나.", [_person("Mina", "in Jun's arms"), _person("Jun", "in the entryway")], []),  # contact
    ("미나가 문 안에 서 있다.", APART, []),  # 안 = inside
])
def test_an_embrace_in_the_entry_state_against_a_start_frame_with_the_people_apart(entry_state, people, expected):
    assert _codes(_before(entry_state, people=people)) == expected


def test_the_embrace_finding_lists_each_person_and_notes_a_hug_during_the_shot():
    (finding,) = _before("준의 품에 안겨 있다.", people=APART, during=["Jun hugs Mina."])
    assert [f["path"] for f in finding["fields"]] == [
        "direction.shots[0].entry_state", "shot_facts[0].start_frame.in_frame[0].where",
        "shot_facts[0].start_frame.in_frame[1].where"]
    assert "Jun hugs Mina." in finding["explanation"]


# --- order, scope, agreement, the report ------------------------------------------------------------------------------


def _three_shot_doc():
    return _doc(
        ("S1", _cam("MS", "eye"), {"entry_state": "현관문이 닫혀 있다.", "composition": "철문."}),
        ("S2", _cam("CU", "eye"), {"entry_state": "준의 품에 안겨 있다."}),
        ("S3", _cam("WS", "high"), {"entry_state": "문이 열려 있다."}),
    )


def _three_facts():
    return [_facts("S1", "open"), _facts("S2", "closed", APART), _facts("S3", "closed")]


def _three_board():
    return _board(("S1", "The front door is closed.", "Dutch-angle full shot."),
                  ("S2", "Mina stands.", "Medium shot."),
                  ("S3", "The front door is open.", "Low-angle medium shot of a steel door."))


def test_findings_come_in_shot_order_then_by_code_and_never_depend_on_the_facts_order():
    doc = _three_shot_doc()
    before = gate.before_storyboard(doc, _three_facts())
    assert [(f["shot_id"], f["code"]) for f in before] == [
        ("S1", gate.DIRECTION_DOOR_MATERIAL), ("S1", gate.DIRECTION_DOOR_STATE),
        ("S2", gate.DIRECTION_EMBRACE_APART), ("S3", gate.DIRECTION_DOOR_STATE)]
    after = gate.after_storyboard(_three_board(), doc, _three_facts())
    assert [(f["shot_id"], f["code"]) for f in after] == [
        ("S1", gate.STORYBOARD_CAMERA_ANGLE), ("S1", gate.STORYBOARD_DOOR_STATE), ("S1", gate.STORYBOARD_SHOT_SIZE),
        ("S2", gate.STORYBOARD_SHOT_SIZE), ("S3", gate.STORYBOARD_CAMERA_ANGLE),
        ("S3", gate.STORYBOARD_DOOR_MATERIAL), ("S3", gate.STORYBOARD_DOOR_STATE), ("S3", gate.STORYBOARD_SHOT_SIZE)]
    shuffled = _three_facts()
    random.Random(7).shuffle(shuffled)

    def seen(findings):  # a field's facts path names the facts list's own index; the rest never moves
        return [(f["shot_id"], f["code"], f["level"], f["explanation"]) for f in findings]

    assert seen(gate.before_storyboard(doc, shuffled)) == seen(before)
    assert seen(gate.after_storyboard(_three_board(), doc, list(reversed(_three_facts())))) == seen(after)
    assert gate.after_storyboard(_three_board(), doc, _three_facts()) == after  # the same input, the same output


def test_a_shot_the_facts_do_not_hold_is_never_read_and_inputs_are_not_changed():
    doc = _three_shot_doc()
    facts = _three_facts()[1:]
    board = _three_board()
    snapshot = copy.deepcopy((doc, facts, board))
    assert {f["shot_id"] for f in gate.before_storyboard(doc, facts)} == {"S2", "S3"}
    assert {f["shot_id"] for f in gate.after_storyboard(board, doc, facts)} == {"S2", "S3"}
    assert (doc, facts, board) == snapshot
    assert gate.before_storyboard(doc, []) == [] and gate.after_storyboard(board, doc, None) == []


def test_a_stale_scene_graph_gives_no_camera_finding():
    doc = _three_shot_doc()
    doc["sceneGraphDigest"] = "older"
    assert not [f for f in gate.after_storyboard(_three_board(), doc, _three_facts())
                if f["code"].startswith(("STEP45_STORYBOARD_SHOT", "STEP45_STORYBOARD_CAMERA"))]


def test_agreeing_texts_give_no_finding():
    doc = _doc(("S1", _cam("MCU", "low"), {"entry_state": "활짝 열린 현관문 앞에 서 있다.",
                                           "composition": "나무 현관문."}))
    board = _board(("S1", "The front door is open.", "Low-angle medium close-up of Mina by the wooden door."))
    assert gate.before_storyboard(doc, [_facts("S1", "open")]) == []
    assert gate.after_storyboard(board, doc, [_facts("S1", "open")]) == []


def test_every_code_has_a_level_and_the_report_and_error_codes():
    assert set(gate.LEVELS.values()) == {"error", "warning"}
    doc = _three_shot_doc()
    before = gate.before_storyboard(doc, _three_facts())
    after = gate.after_storyboard(_three_board(), doc, _three_facts())
    assert gate.error_codes(before) == [gate.DIRECTION_DOOR_STATE]
    assert gate.error_codes(after) == [gate.STORYBOARD_CAMERA_ANGLE, gate.STORYBOARD_DOOR_STATE,
                                       gate.STORYBOARD_SHOT_SIZE]  # fix pass H3: the material is a warning
    record = gate.report(before, after)
    assert record == {"schema": "rc4.step45_consistency.v1", "before": before, "after": after, "unchecked": [],
                      "passed": False}  # fix pass M1: unchecked is always present
    warnings = [f for f in after if f["level"] == "warning"]
    assert gate.report([], warnings)["passed"] is True
    for f in [*before, *after]:
        assert set(f) == {"code", "level", "shot_id", "fields", "versions", "explanation"}
        assert f["level"] == gate.LEVELS[f["code"]]
        assert all(set(x) == {"source", "path", "value"} for x in f["fields"])
        assert {x["source"] for x in f["fields"]} <= {"direction", "staging", "shot_facts", "storyboard",
                                                       "place_record"}


# --- fix pass (independent review): precision ------------------------------------------------------------------------
# H3: a door-state word counts only when it is tied to the door noun; a sentence with both an open and a closed word
# is ambiguous; colour compounds are no material and every material finding is a warning. M4: a size or an angle
# phrase counts only when it names the camera. L4: a plain Korean embrace verb counts only with a person as its object.


@pytest.mark.parametrize("door, start, expected", [
    ("open", "Her eyes locked on the front door.", []),  # "locked on": a gaze, not the door
    ("open", "Eyes closed beside the door.", []),  # the eyes are closed
    ("closed", "The window is open near the door.", []),  # the window is open
    ("closed", "The door that was open is now closed.", []),  # a change: both words, ambiguous
    ("open", "The door that was open is now closed.", []),
    ("open", "Her eyes on the door are closed.", []),  # the door is a preposition's object
    ("closed", "The door beside the window, which is open, creaks.", []),  # "which" may be the window
    ("open", "Mina stands by the closed front door, eyes open.", []),  # both words in one sentence
    ("open", "Mina sits with the door closed.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("closed", "The door left ajar behind Jun.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("closed", "A half-open door behind Mina.", [(gate.STORYBOARD_DOOR_STATE, "error")]),
    ("open", "The front door is closed; the window is open.", [(gate.STORYBOARD_DOOR_STATE, "error")]),  # 2 sentences
])
def test_an_english_door_state_counts_only_when_tied_to_the_door(door, start, expected):
    assert _codes(_after("MS", "eye", start=start, door=door)) == expected


@pytest.mark.parametrize("door, entry_state, expected", [
    ("closed", "열린 창문 옆 현관문 앞에 서 있다.", []),  # the window is open
    ("open", "현관문 옆 창문이 닫혀 있다.", []),  # the window is closed
    ("closed", "열려 있던 문이 닫힌다.", []),  # a change: ambiguous
    ("open", "열려 있던 문이 닫힌다.", []),
    ("open", "닫힌 현관문 앞에 선다.", [(gate.DIRECTION_DOOR_STATE, "error")]),
    ("closed", "열린 현관문 앞에 선다.", [(gate.DIRECTION_DOOR_STATE, "error")]),
    ("open", "굳게 닫힌 회색 나무 현관문 앞에 선다.", [(gate.DIRECTION_DOOR_STATE, "error")]),  # colour, material
    ("open", "현관문이 굳게 닫혀 있다.", [(gate.DIRECTION_DOOR_STATE, "error")]),  # a degree adverb between
])
def test_a_korean_door_state_counts_only_when_it_modifies_the_door_or_is_its_predicate(door, entry_state, expected):
    assert _codes(_before(entry_state, door=door)) == expected


@pytest.mark.parametrize("prose, record, expected", [
    ("Behind her, a steel-grey front door.", RECORD_WOOD, []),  # a colour compound
    ("A pine-green door.", "The front door is a grey steel door.", []),
    ("A silver-grey door.", RECORD_WOOD, []),
    ("A steel grey door.", RECORD_WOOD, []),  # a material word naming a colour
    ("A steel-clad door.", RECORD_WOOD, [(gate.STORYBOARD_DOOR_MATERIAL, "warning")]),
])
def test_a_colour_compound_is_no_material(prose, record, expected):
    doc = _doc(("S1", _cam(), {}), record=record)
    found = gate.after_storyboard(_board(("S1", "Mina stands.", prose)), doc, [_facts("S1", "closed")])
    assert _codes(found) == expected


def test_every_material_finding_is_a_warning_until_calibrated():
    assert gate.LEVELS[gate.DIRECTION_DOOR_MATERIAL] == gate.LEVELS[gate.STORYBOARD_DOOR_MATERIAL] == "warning"
    assert _codes(_before("", door="closed", composition="회색 철문이 서 있다.")) == [
        (gate.DIRECTION_DOOR_MATERIAL, "warning")]


@pytest.mark.parametrize("size, angle, prose, expected", [
    ("WS", "eye", "Close-up of Mina by the bed.", [(gate.STORYBOARD_SHOT_SIZE, "error")]),  # heads the instruction
    ("WS", "eye", "Medium close-up shot of Jun.", [(gate.STORYBOARD_SHOT_SIZE, "error")]),
    ("WS", "eye", "Tight, intimate close-up of Mina.", [(gate.STORYBOARD_SHOT_SIZE, "error")]),
    ("WS", "eye", "Mina looks at a close-up of the phone.", []),  # inside a sentence: not the camera
    ("WS", "eye", "Mina waits. She studies the close-up photo on the wall.", []),
    ("MS", "high", "Camera held at eye level.", []),  # no camera word: not counted
    ("MS", "low", "Mina reaches for a book on a high shelf.", []),
    ("MS", "high", "Eye-level shot of Jun.", [(gate.STORYBOARD_CAMERA_ANGLE_NEAR, "warning")]),
    ("CU", "high", "Low-angle close-up of Jun.", [(gate.STORYBOARD_CAMERA_ANGLE, "error")]),
    ("MS", "eye", "The Dutch tourists wait in the hall.", []),  # a nationality
    ("MS", "eye", "Dutch shot of the hall.", [(gate.STORYBOARD_CAMERA_ANGLE, "error")]),
])
def test_a_size_or_an_angle_counts_only_when_it_names_the_camera(size, angle, prose, expected):
    assert _codes(_after(size, angle, vi=prose)) == expected


@pytest.mark.parametrize("entry_state, fields, expected", [
    ("가방을 안고 서 있다.", {}, []),  # a bag is held
    ("두 팔을 안은 채 서 있다.", {}, []),
    ("무릎을 감싸 안고 앉아 있다.", {}, []),
    ("베개를 껴안고 누워 있다.", {}, []),
    ("Mina sits hugging her knees.", {}, []),
    ("아이를 꼭 안고 있다.", {}, [(gate.DIRECTION_EMBRACE_APART, "warning")]),  # a person word
    ("서로 안고 있다.", {}, [(gate.DIRECTION_EMBRACE_APART, "warning")]),
    ("준에게 안긴 채 서 있다.", {}, [(gate.DIRECTION_EMBRACE_APART, "warning")]),  # unambiguous
    ("미나를 안고 있다.", {"focus": "미나의 어깨 너머로 본다."}, [(gate.DIRECTION_EMBRACE_APART, "warning")]),  # a name
    ("미나를 안고 있다.", {}, []),  # nothing says 미나 is a person
])
def test_a_plain_korean_embrace_counts_only_with_a_person_as_its_object(entry_state, fields, expected):
    assert _codes(_before(entry_state, people=APART, **fields)) == expected


# --- fix pass M1: the shots the gate could not check ------------------------------------------------------------------


def test_unchecked_lists_each_shot_without_facts_and_why():
    doc = _three_shot_doc()
    facts = _three_facts()[1:]
    skipped = [{"sceneId": "SC1", "reason": "ENGINE_ERROR", "shots": ["S1"]}]
    before = gate.unchecked(doc, facts, skipped)
    assert [u["shot_id"] for u in before] == ["S1"]
    assert "skipped scene SC1 (ENGINE_ERROR)" in before[0]["why"]
    assert "no current stamped" in gate.unchecked(doc, facts)[0]["why"]
    assert [u["shot_id"] for u in gate.unchecked(doc, [], [])] == ["S1", "S2", "S3"]
    assert gate.unchecked(doc, _three_facts()) == [] and gate.unchecked(doc, _three_facts(), [], _three_board()) == []
    camera: list = []
    gate.after_storyboard(_three_board(), doc, _three_facts(), camera)
    assert camera == []  # every shot staged at a compared size and angle


def test_unchecked_after_05_names_a_missing_frame_a_stale_graph_and_an_uncompared_camera():
    doc = _three_shot_doc()
    board = _three_board()
    board["frames"] = board["frames"][:2]  # no frame for S3
    assert [(u["shot_id"], "no storyboard frame" in u["why"]) for u in gate.unchecked(doc, _three_facts(), [], board)] \
        == [("S3", True)]
    assert [u["shot_id"] for u in gate.unchecked(doc, _three_facts(), [], {})] == ["S1", "S2", "S3"]
    stale = _three_shot_doc()
    stale["sceneGraphDigest"] = "older"
    camera: list = []
    gate.after_storyboard(_three_board(), stale, _three_facts(), camera)
    assert [u["shot_id"] for u in gate.unchecked(stale, _three_facts(), [], _three_board(), camera)
            if "no current staged shot" in u["why"]] == ["S1", "S2", "S3"]
    pov = _doc(("S1", _cam("MS", "pov"), {}))
    pov_board = _board(("S1", "Mina stands.", "Draw it."))
    camera = []
    gate.after_storyboard(pov_board, pov, [_facts("S1")], camera)
    (one,) = gate.unchecked(pov, [_facts("S1")], [], pov_board, camera)
    assert one["shot_id"] == "S1" and "camera angle (pov)" in one["why"]
    record = gate.report([], [], [one])
    assert record["unchecked"] == [one] and record["passed"] is True  # visible, and passed is about errors only


# --- the storyboard job -----------------------------------------------------------------------------------------------

GATE = "rc3_step45_consistency_enabled"
CARRY = "rc3_handoff_carry_enabled"


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def _job(monkeypatch, gate_on: bool, frames: dict[str, tuple[str, str]] | None = None,
         entry_states: dict[str, str] | None = None):
    """CD-106's storyboard job with the facts on and a ready 05 reply: one frame per shot (``frames`` overrides a
    shot's ``(start_state, visual_instruction)``); ``entry_states`` sets Direction's entry state of a shot. Spies
    record the gate's calls and any frame job (2026-12-17: a storyboard never creates one)."""
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import storyboard_job

    state = storyboard_job(monkeypatch, ())
    monkeypatch.setattr(handler.settings, CARRY, True)
    monkeypatch.setattr(handler.settings, GATE, gate_on)
    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", False)
    monkeypatch.setattr(handler.settings, "rc3_background_binding_check_enabled", False)
    for shot in state.runs.direction["direction"]["shots"]:
        if shot["shot_id"] in (entry_states or {}):
            shot["entry_state"] = entry_states[shot["shot_id"]]
    shot_ids = [s["shot_id"] for s in state.runs.direction["direction"]["shots"]]
    reply_frames = [{"shot_id": s, "asset_ids": [], "start_state": (frames or {}).get(s, ("Mina waits.", ""))[0],
                     "visual_instruction": (frames or {}).get(s, ("", "Draw the moment."))[1]} for s in shot_ids]
    state.frame_jobs, state.gate_calls = [], []

    async def call_stage(recorder, **kwargs):
        state.sent.append({k: copy.deepcopy(v) for k, v in kwargs.items()
                           if k not in ("recorder", "provider", "template", "api_key")})
        return {"status": "ready", "payload": {"frames": copy.deepcopy(reply_frames)}, "issues": []}

    async def create_rc3_frame_job(request, user_id):
        state.frame_jobs.append(request.shot_id)
        return type("Job", (), {"id": f"frame-{request.shot_id}"})()

    for name in ("before_storyboard", "after_storyboard"):
        real = getattr(gate, name)

        def spy(*args, _real=real, _name=name):
            state.gate_calls.append(_name)
            return _real(*args)

        monkeypatch.setattr(gate, name, spy)
    monkeypatch.setattr(handler, "call_stage", call_stage)
    state.queue.create_rc3_frame_job = create_rc3_frame_job
    state.shot_ids = shot_ids
    return state


async def _run():
    from app.workers.handlers import rc3_storyboard_generation as handler

    return await handler.process_rc3_storyboard("sb-1")


def _without_consistency(writes):
    return [{k: v for k, v in w.items() if k not in ("runConfig", "envConfig", "consistency")} for w in writes]


# S02_SH01 is staged MCU at eye level, S03_SH07 starts with the front door ajar and held by Jun (CD-105's scene).
CONTRADICTING_FRAME = {"S02_SH01": ("Mina wakes.", "Wide shot of the whole flat.")}
CONTRADICTING_ENTRY = {"S03_SH07": "The front door is shut tight."}


@pytest.mark.asyncio
async def test_switch_off_the_job_is_unchanged_and_the_gate_is_never_called(monkeypatch, registered):
    off = _job(monkeypatch, False, CONTRADICTING_FRAME, CONTRADICTING_ENTRY)
    result = await _run()
    assert off.gate_calls == []
    assert all("consistency" not in w for w in off.runs.writes)
    assert result["check_errors"] == [] and off.frame_jobs == []  # as before CD-109: nothing blocks
    clean_off = _job(monkeypatch, False)
    await _run()
    clean_on = _job(monkeypatch, True)
    await _run()
    # the gate never changes the 05 request, except CD-110's framing (STAGING's camera size and angle) on each shot's
    # facts; on a clean storyboard its only write is the consistency record
    assert len(clean_on.sent) == len(clean_off.sent) == 1
    (sent_on,), (sent_off,) = clean_on.sent, clean_off.sent
    framed = sent_on["payload"]["shot_facts"]
    assert framed and all("framing" in f for f in framed)
    unframed = [{k: v for k, v in f.items() if k != "framing"} for f in framed]
    assert {**sent_on, "payload": {**sent_on["payload"], "shot_facts": unframed}} == sent_off
    assert _without_consistency(clean_on.runs.writes) == _without_consistency(clean_off.runs.writes)
    assert [list(w) for w in clean_off.runs.writes if "storyboard" in w] == [
        ["status", "storyboard", "issues", "checkErrors", "checkDetails", "storyboardDigest"]]


@pytest.mark.asyncio
async def test_switch_on_a_direction_contradiction_stops_the_job_before_05(monkeypatch, registered):
    state = _job(monkeypatch, True, entry_states=CONTRADICTING_ENTRY)
    result = await _run()
    assert state.sent == []  # 05 is never called
    assert state.gate_calls == ["before_storyboard"]
    assert state.frame_jobs == []
    assert result == {"job_id": "sb-1", "status": "completed", "storyboard_status": "review",
                      "check_errors": [gate.DIRECTION_DOOR_STATE], "frames_queued": [], "frames_carried": [],
                      "frames_not_queued": []}
    last = state.runs.writes[-1]
    assert last["status"] == "review" and last["checkErrors"] == [gate.DIRECTION_DOOR_STATE]
    record = last["consistency"]
    assert record["schema"] == gate.SCHEMA and record["after"] == [] and record["passed"] is False
    (finding,) = (f for f in record["before"] if f["level"] == "error")
    assert finding["shot_id"] == "S03_SH07" and finding["fields"][1]["value"].startswith("ajar")
    assert state.queue.failures == []


@pytest.mark.asyncio
async def test_switch_on_a_storyboard_contradiction_queues_no_frame(monkeypatch, registered):
    state = _job(monkeypatch, True, CONTRADICTING_FRAME)
    result = await _run()
    assert len(state.sent) == 1 and state.gate_calls == ["before_storyboard", "after_storyboard"]
    assert state.frame_jobs == [] and result["frames_queued"] == []
    assert result["check_errors"] == [gate.STORYBOARD_SHOT_SIZE]
    write = next(w for w in state.runs.writes if "storyboard" in w)
    assert write["checkErrors"] == [gate.STORYBOARD_SHOT_SIZE]
    record = write["consistency"]
    assert record["passed"] is False and record["before"] == []
    (finding,) = record["after"]
    assert (finding["shot_id"], finding["level"]) == ("S02_SH01", "error")
    assert {"source": "staging", "path": finding["fields"][1]["path"], "value": "MCU"} == finding["fields"][1]


@pytest.mark.asyncio
async def test_switch_on_a_clean_storyboard_is_ready_and_draws_nothing(monkeypatch, registered):
    state = _job(monkeypatch, True, {"S02_SH01": ("Mina wakes.", "Medium shot of Mina.")})  # one class: a warning
    result = await _run()
    # 2026-12-17: these tests pinned one frame job per shot of a clean storyboard; a person starts them now.
    assert result["check_errors"] == [] and result["storyboard_status"] == "ready" and state.frame_jobs == []
    record = next(w for w in state.runs.writes if "storyboard" in w)["consistency"]
    assert record["passed"] is True
    assert [(f["shot_id"], f["code"], f["level"]) for f in record["after"]] == [
        ("S02_SH01", gate.STORYBOARD_SHOT_SIZE_NEAR, "warning")]


@pytest.mark.asyncio
async def test_switch_on_without_the_facts_switch_the_gate_does_not_run(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = _job(monkeypatch, True, CONTRADICTING_FRAME, CONTRADICTING_ENTRY)
    monkeypatch.setattr(handler.settings, CARRY, False)
    result = await _run()
    assert state.gate_calls == [] and all("consistency" not in w for w in state.runs.writes)
    assert result["check_errors"] == [] and state.frame_jobs == []


@pytest.mark.asyncio
async def test_switch_on_a_blocked_05_reply_keeps_the_before_findings(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    state = _job(monkeypatch, True, entry_states={"S03_SH04": "준의 품에 안겨 있다."})  # a warning only

    async def blocked(recorder, **kwargs):
        state.sent.append(kwargs["payload"])
        return {"status": "blocked", "payload": None, "issues": []}

    monkeypatch.setattr(handler, "call_stage", blocked)
    result = await _run()
    assert result["storyboard_status"] == "blocked" and len(state.sent) == 1 and state.frame_jobs == []
    record = state.runs.writes[-1]["consistency"]
    assert record["passed"] is True and record["after"] == []
    assert [(f["shot_id"], f["code"]) for f in record["before"]] == [("S03_SH04", gate.DIRECTION_EMBRACE_APART)]
    # fix pass M1: no 05 frame was checked; the record says so for every shot
    assert [u["shot_id"] for u in record["unchecked"]] == state.shot_ids
    assert all("no storyboard frame" in u["why"] for u in record["unchecked"])


@pytest.mark.asyncio
async def test_switch_on_without_any_facts_the_record_lists_every_shot_unchecked(monkeypatch, registered):
    from app.workers.handlers import rc3_storyboard_generation as handler

    def no_facts(direction_doc, shot_ids, keyframe_fixes=True, room_sets=None, skipped=None):
        skipped.append({"sceneId": "S02", "reason": "ENGINE_ERROR", "shots": ["S02_SH01"]})
        return []

    off = _job(monkeypatch, False)
    monkeypatch.setattr(handler.rc3_handoff_carry, "shot_facts", no_facts)
    await _run()
    assert all("consistency" not in w for w in off.runs.writes)  # off: as before
    on = _job(monkeypatch, True)
    monkeypatch.setattr(handler.rc3_handoff_carry, "shot_facts", no_facts)
    result = await _run()
    assert on.sent == off.sent and result["check_errors"] == [] and on.frame_jobs == []
    assert _without_consistency(on.runs.writes) == _without_consistency(off.runs.writes)
    record = next(w for w in on.runs.writes if "storyboard" in w)["consistency"]
    assert record["before"] == [] and record["after"] == [] and record["passed"] is True
    assert [u["shot_id"] for u in record["unchecked"]] == on.shot_ids
    assert "skipped scene S02 (ENGINE_ERROR)" in next(u["why"] for u in record["unchecked"]
                                                     if u["shot_id"] == "S02_SH01")


@pytest.mark.asyncio
async def test_switch_on_every_record_carries_unchecked(monkeypatch, registered):
    clean = _job(monkeypatch, True)
    await _run()
    assert next(w for w in clean.runs.writes if "storyboard" in w)["consistency"]["unchecked"] == []
    stopped = _job(monkeypatch, True, entry_states=CONTRADICTING_ENTRY)
    await _run()
    assert stopped.runs.writes[-1]["consistency"]["unchecked"] == []
