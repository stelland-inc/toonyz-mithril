"""Fact authority, Slice 5: hard visual checks of a keyframe against its render contract, and the redraw (S5-1..S5-5,
with CC-9's hair anchors). ``rc4_visual_facts_enabled`` (off by default; its off baseline is
``test_rc4_slice5_visual_facts_off_baseline.py``).

- The questions (``rc4_visual_facts.checklist``), each computed from the contract only: the door's swing and hinge
  (S5-1), the angle (S5-2), the approved hair (S5-3), invented openings, a leaf in an archway, invented finishes (S5-4).
- Judging, the decision (S5-5), the owner's acceptance and the clip's hold.
- The solver's pitch limit (S5-2's prevention).
- Through the real keyframe and clip jobs with fake provider boundaries: the check runs on the picture just drawn and
  writes ``visualFacts``; uncalibrated, a failure waits for the owner; calibrated, it redraws with the corrections, at
  most ``rc4_visual_facts_max_redraws`` times; the clip starts only from a picture that passed (or the owner accepted).
- The owner's route and the calibration script.

Invented data only (P6). No call leaves the process: the vision model is a fake.
"""

from __future__ import annotations

import copy
import csv
from types import SimpleNamespace

import pytest

from app.core import rc3_visual_qa as vq
from app.core import rc3_world_model as wm
from app.core import rc4_visual_facts as vf
from app.core.model_routing import Route

# --- the contract's basis ------------------------------------------------------------------------------------------


def _door(**over):
    return {"openingId": "door_front", "kind": "door", "label": "front door", "rooms": ["hall", "flat"],
            "span": [[-0.5, 3.0], [0.5, 3.0]], "height": 2.1, "hinge": [-0.5, 3.0], "swingInto": "flat",
            "state": "open", **over}


def _contract(*, room="flat", pitch=0.0, openings=None, in_view=None, people=None, finishes=None, angle="eye"):
    """A contract whose camera stands at the origin looking along +y (yaw 0): a point at negative x is on the left."""
    in_view = in_view if in_view is not None else [
        {"kind": "opening", "id": "door_front", "label": "front door", "uc": 0.5, "area": 0.4},
        {"kind": "person", "id": "C_MINA", "label": "Mina", "uc": 0.3, "area": 0.2}]
    return {
        "contractId": "c-1", "factsDigest": "fd-1",
        "facts": {"camera": {"x": 0.0, "y": 0.0, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": pitch, "room": room},
                  "openings": [_door()] if openings is None else openings, "inView": in_view},
        "qa": {"schema": vf.BASIS_SCHEMA,
               "people": [{"entityId": "C_MINA", "name": "Mina", "hair": "dark brown, shoulder-length bob",
                           "colours": ["black", "brown"], "lengths": ["medium"]}] if people is None else people,
               "finishes": finishes or [], "rooms": {"flat": "flat", "hall": "hall"}, "angle": angle},
    }


def _kinds(items):
    return [it["kind"] for it in items]


def _item(items, kind):
    return next(it for it in items if it["kind"] == kind)


@pytest.mark.parametrize("room, swing_into, want", [("flat", "flat", "toward_camera"), ("flat", "hall", "away_from_camera"),
                                                    ("hall", "hall", "toward_camera"), ("hall", "flat", "away_from_camera")])
def test_s5_1_the_leaf_opens_toward_the_camera_only_into_the_camera_s_room(room, swing_into, want):
    items = vf.checklist(_contract(room=room, openings=[_door(swingInto=swing_into)]))
    swing = _item(items, vf.DOOR_SWING)
    assert swing["expect"] == [want] and swing["subject"] == "door_front"
    assert ("toward" if want == "toward_camera" else "away from") in swing["correction"]
    assert set(swing["options"]) == set(vf.SWING_OPTIONS)


@pytest.mark.parametrize("hinge, side", [([-0.5, 3.0], "left"), ([0.5, 3.0], "right")])
def test_s5_1_the_hinge_side_is_where_the_hinge_projects_through_the_contract_s_camera(hinge, side):
    items = vf.checklist(_contract(openings=[_door(hinge=hinge)]))
    assert _item(items, vf.DOOR_HINGE)["expect"] == [side]
    assert f"hinged on its {side} edge" in _item(items, vf.DOOR_SWING)["correction"]


def test_s5_1_a_hinge_behind_the_camera_asks_only_the_swing():
    door = _door(span=[[-0.5, -1.0], [0.5, 3.0]], hinge=[-0.5, -1.0])
    items = vf.checklist(_contract(openings=[door]))
    assert vf.DOOR_SWING in _kinds(items) and vf.DOOR_HINGE not in _kinds(items)


@pytest.mark.parametrize("change", [
    {"state": "closed"}, {"kind": "archway"}, {"hinge": None}, {"swingInto": None}, {"rooms": ["hall", "yard"]}])
def test_s5_1_no_swing_question_without_an_open_door_seen_from_one_of_its_rooms(change):
    assert vf.DOOR_SWING not in _kinds(vf.checklist(_contract(openings=[_door(**change)])))


def test_s5_1_a_doorway_too_small_in_the_frame_is_not_asked_about():
    in_view = [{"kind": "opening", "id": "door_front", "label": "front door", "uc": 0.5, "area": vf.MIN_AREA / 2}]
    assert vf.DOOR_SWING not in _kinds(vf.checklist(_contract(in_view=in_view)))
    in_view[0]["area"] = vf.MIN_AREA
    assert vf.DOOR_SWING in _kinds(vf.checklist(_contract(in_view=in_view)))


@pytest.mark.parametrize("pitch, angle, allowed", [
    (0.0, "eye", {"level", "looking_down", "looking_up"}),
    (-53.0, "high", {"level", "looking_down"}),  # S02_SH01 as 12-11 solved it: never top-down
    (-65.0, "high", {"level", "looking_down", "top_down"}),
    (-30.0, "overhead", {"looking_down", "top_down"}),
    (20.0, "low", {"level", "looking_up"}),
])
def test_s5_2_the_angle_question_allows_what_the_contract_s_pitch_allows(pitch, angle, allowed):
    item = _item(vf.checklist(_contract(pitch=pitch, angle=angle)), vf.ANGLE)
    assert set(item["expect"]) == allowed and item["pitch"] == round(pitch, 1)


def test_s5_2_the_limit_and_the_prompt_line():
    assert vf.max_down("high") == vf.MAX_DOWN and vf.max_down("eye") == vf.MAX_DOWN
    assert vf.max_down("overhead") is None and vf.max_down("Bird's-eye") is None and vf.max_down("top down") is None
    line = vf.angle_line(-40.0, 1.498, "high")
    assert line.startswith("CAMERA ANGLE: a high angle, looking down about 40° from about 1.5 m") and \
        "never seen from straight above" in line
    assert vf.angle_line(-5.0, 1.5, "eye") is None and vf.angle_line(-40.0, 2.2, "overhead") is None
    assert vf.angle_line(15.0, 0.6, "low").startswith("CAMERA ANGLE: a low angle, looking up about 15°")
    assert vf.angle_line(None, 1.5, "high") is None and vf.angle_line(True, 1.5, "high") is None


@pytest.mark.parametrize("size", ["ECU", "CU", "MCU"])
def test_s5_2_the_solver_lowers_a_camera_that_would_look_down_too_steeply(size):
    from tests.test_rc3_world_model import FLAT

    shot = {"shotId": "SH", "camera": {"size": size, "angle": "high", "toward": "C_MINA"},
            "inFrame": [{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}],
            "people": [{"entityId": "C_MINA", "name": "Mina", "zone": "zone_bed", "posture": "lying"}],
            "doors": {"door_front": "open"}}
    free = wm.shot_plan(copy.deepcopy(FLAT), shot)
    capped = wm.shot_plan(copy.deepcopy(FLAT), shot, max_down=vf.MAX_DOWN)
    assert free["camera"]["pitch"] < -vf.MAX_DOWN - 1  # the 12-11 S02_SH01 failure: far steeper than 40°
    assert capped["camera"]["pitch"] == pytest.approx(-vf.MAX_DOWN, abs=0.01)
    assert capped["camera"]["z"] < free["camera"]["z"] and capped["camera"]["z"] >= wm.MIN_CAMERA_Z
    assert (capped["camera"]["x"], capped["camera"]["y"]) == (free["camera"]["x"], free["camera"]["y"])
    assert "C_MINA" in {it["id"] for it in capped["view"]["items"]}
    assert wm.shot_plan(copy.deepcopy(FLAT), shot, max_down=None) == free  # no limit: unchanged


def test_s5_2_the_solver_leaves_a_shallow_camera_alone():
    from tests.test_rc3_world_model import FLAT

    shot = {"shotId": "SH", "camera": {"size": "MLS", "angle": "high", "toward": "C_MINA"},
            "inFrame": [{"entity_id": "C_MINA", "screen": "center", "depth": "mid"}],
            "people": [{"entityId": "C_MINA", "name": "Mina", "zone": "zone_bed", "posture": "standing"}],
            "doors": {"door_front": "open"}}
    free = wm.shot_plan(copy.deepcopy(FLAT), shot)
    assert -vf.MAX_DOWN < free["camera"]["pitch"] < 0
    assert wm.shot_plan(copy.deepcopy(FLAT), shot, max_down=vf.MAX_DOWN) == free


@pytest.mark.parametrize("words, colours, lengths", [
    ("dark brown, shoulder-length bob", ["black", "brown"], ["medium", "short"]),
    ("a neat chin-length bob", [], ["short"]),  # review 6: a bob or chin length may be drawn short
    ("단발", [], ["short"]),
    ("mid-back waves", [], []),  # review 6: "mid" is not medium (mid-back is long): no question, never a wrong one
    ("light brown, long waves", ["blonde", "brown"], ["long"]),
    ("silver-grey, short and neat", ["light"], ["short"]),
    ("black pixie cut", ["black"], ["short"]),
    ("어두운 갈색 어깨 길이", ["black", "brown"], ["medium"]),
    ("neat and tidy", [], []),
])
def test_s5_3_hair_words_become_the_allowed_families(words, colours, lengths):
    assert vf.hair_colours(words) == colours and vf.hair_lengths(words) == lengths


def test_s5_3_the_basis_holds_only_approved_hair_sent_to_this_draw_of_people_in_view():
    facts = {"inView": [{"kind": "person", "id": "C_MINA", "label": "Mina"},
                        {"kind": "person", "id": "C_JUN", "label": "Jun"},
                        {"kind": "person", "id": "C_SORA", "label": "Sora"},
                        {"kind": "object", "id": "flat.bed", "label": "bed"}]}
    looks = {"C_MINA": {"parts": {"hairColour": "dark brown", "hairStyle": "shoulder-length bob"}},
             "C_JUN": {"parts": {"hairColour": "black", "hairStyle": "short"}},  # approved, not sent to this draw
             "C_SORA": {"parts": {"outfit": "a red coat"}},  # no hair words
             "C_LEE": {"parts": {"hairColour": "red"}}}  # not in view
    sources = [{"id": "C_MINA", "recordKey": "characters/C_MINA", "stateKey": "default", "version": 3,
                "digest": "d3", "other": "x"}]
    qa = vf.basis(facts=facts, looks=looks, sent=["C_MINA", "C_SORA", "C_LEE"], sources=sources, names=None,
                  finishes="plain plaster walls and a tiled bathroom", rooms={"flat": "flat"}, angle="high")
    assert qa["schema"] == vf.BASIS_SCHEMA and qa["angle"] == "high" and qa["finishes"] == ["tiles"]
    (mina,) = qa["people"]
    assert mina == {"entityId": "C_MINA", "name": "Mina", "hair": "dark brown, shoulder-length bob",
                    "colours": ["black", "brown"], "lengths": ["medium", "short"],
                    "source": {"recordKey": "characters/C_MINA", "stateKey": "default", "version": 3, "digest": "d3"}}


def test_s5_3_hair_questions_for_each_person_in_view_with_approved_hair():
    gone = [{"entityId": "C_LEE", "name": "Lee", "hair": "red", "colours": ["red"], "lengths": []}]
    items = vf.checklist(_contract(people=_contract()["qa"]["people"] + gone))
    colour, length = _item(items, vf.HAIR_COLOUR), _item(items, vf.HAIR_LENGTH)
    assert colour["subject"] == length["subject"] == "C_MINA"
    assert colour["expect"] == ["black", "brown"] and length["expect"] == ["medium"]
    assert "Mina's approved hair is dark brown, shoulder-length bob" in colour["correction"]
    assert "C_LEE" not in {it["subject"] for it in items}  # not in view: never asked


def test_s5_4_the_count_is_what_the_contract_has_in_view():
    in_view = [{"kind": "opening", "id": "door_front", "label": "front door", "area": 0.4},
               {"kind": "object", "id": "flat.window", "label": "window", "area": 0.1},
               {"kind": "opening", "id": "arch_kitchen", "label": "kitchen archway", "area": 0.1}]
    openings = [_door(), {"openingId": "arch_kitchen", "kind": "archway", "label": "kitchen archway",
                          "rooms": ["flat", "kitchen"]}]
    items = vf.checklist(_contract(in_view=in_view, openings=openings, people=[]))
    count = _item(items, vf.OPENINGS)
    assert count["report"] == "counts" and count["counts"] == {"doors": 1, "windows": 1, "archways": 1}
    assert "the front door, the window, the kitchen archway" in count["correction"]
    leaf = _item(items, vf.LEAF)
    assert leaf["subject"] == "arch_kitchen" and leaf["expect"] == ["no"]


@pytest.mark.parametrize("label, object_id, door", [
    ("neighbour's door", "flat.obj_1", True), ("옆집 문", "hall.obj_2", True), ("욕실 문", "flat.obj_3", True),
    ("현관문", "flat.obj_4", True), ("cream panel", "hall.obj_side_door", True),
    ("창문", "flat.obj_window", False), ("door mat", "flat.obj_mat", False), ("신문", "flat.obj_paper", False),
    ("a door to the roof", "flat.obj_5", True), ("bathroom door (closed)", "flat.obj_6", True),
    ("glass doors", "flat.obj_7", True), ("", "flat.obj_door_neighbour", False), ("", "flat.door_neighbour", True),
    # what only has a door, or stands by one: counted, it let one invented door pass
    ("intercom by the front door", "flat.obj_i", False), ("wardrobe with sliding doors", "flat.obj_w", False),
    ("fridge door", "flat.obj_fridge_door", False), ("냉장고 문", "flat.obj_f", False), ("door frame", "flat.obj_x", False),
    ("", "flat.obj_fridge_door", False),
    ("outdoor lamp", "flat.obj_lamp", False), ("desk", "flat.obj_desk", False), (None, None, False),
])
def test_s5_4_a_door_that_is_an_object_of_the_layout_is_counted(label, object_id, door):
    """Guardians ep.1: the corridor's neighbour door is an approved object, drawn and then read as an invented door."""
    in_view = [{"kind": "opening", "id": "door_front", "label": "front door", "area": 0.4},
               {"kind": "object", "id": object_id, "label": label, "area": 0.1}]
    count = _item(vf.checklist(_contract(in_view=in_view, openings=[_door()], people=[])), vf.OPENINGS)
    assert count["counts"]["doors"] == (2 if door else 1)
    if door:
        assert f"the {label}" in count["correction"]


def test_s5_4_a_doorway_s_own_leaf_is_not_a_second_door():
    in_view = [{"kind": "opening", "id": "door_front", "label": "front door", "area": 0.4},
               {"kind": "object", "id": "flat.obj_front_door", "label": "front door", "area": 0.3, "doorOf": "door_front"}]
    count = _item(vf.checklist(_contract(in_view=in_view, openings=[_door()], people=[])), vf.OPENINGS)
    assert count["counts"]["doors"] == 1


def test_s5_4_a_view_with_no_opening_counts_zero():
    items = vf.checklist(_contract(in_view=[{"kind": "person", "id": "C_MINA", "label": "Mina", "area": 0.3}],
                                   openings=[]))
    count = _item(items, vf.OPENINGS)
    assert count["counts"] == {"doors": 0, "windows": 0, "archways": 0}
    assert "no door, window or archway" in count["correction"] and vf.DOOR_SWING not in _kinds(items)


@pytest.mark.parametrize("approved, tiles_ok", [([], False), (["tiles"], True)])
def test_s5_4_a_structural_finish_is_allowed_only_when_approved(approved, tiles_ok):
    item = _item(vf.checklist(_contract(finishes=approved)), vf.FINISH)
    assert ("tiles" in item["expect"]) is tiles_ok
    assert {"plain", "wallpaper", "other"} <= set(item["expect"]) and "brick" not in item["expect"]


def test_no_contract_or_no_basis_asks_nothing():
    contract = _contract()
    assert vf.checklist(None) == [] and vf.checklist({}) == []
    assert vf.checklist({**contract, "qa": None}) == [] and vf.checklist({**contract, "facts": None}) == []


def test_the_payload_never_shows_the_expected_answer():
    items = vf.checklist(_contract())
    payload = vf.payload(items, ["Mina"])
    assert payload["checked"] == "attachment 2" and payload["references"] == [{"image": 1, "name": "Mina"}]
    for q, it in zip(payload["questions"], items, strict=True):
        assert set(q) <= {"id", "question", "options", "report"} and q["id"] == it["id"]
    for q in payload["questions"]:
        assert not {"expect", "correction", "counts", "subject", "kind"} & set(q)
    assert "away_from_camera" not in repr([q["question"] for q in payload["questions"]])


# --- judging and deciding -----------------------------------------------------------------------------------------


def _reply(items, **choices):
    """Every answer the expected one, except ``choices`` (kind -> choice, or ``counts`` -> a dict)."""
    answers = []
    for it in items:
        if it.get("report") == "counts":
            answers.append({"id": it["id"], "seen": "x", **choices.get("counts", it["counts"])})
        else:
            answers.append({"id": it["id"], "choice": choices.get(it["kind"], it["expect"][0]), "seen": "x"})
    return {"answers": answers}


def test_judge_a_wrong_choice_is_a_finding_unsure_or_off_option_is_unverified():
    items = vf.checklist(_contract())
    reply = _reply(items, fact_door_swing="toward_camera")  # the camera's room is flat; it swings into flat: OK
    assert vf.judge(items, reply)["findings"] == []
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))
    verdict = vf.judge(items, _reply(items, fact_door_swing="toward_camera", fact_hair_length="unsure",
                                     fact_hair_colour="green"))
    (finding,) = verdict["findings"]
    assert (finding["kind"], finding["got"], finding["expected"]) == (vf.DOOR_SWING, "toward_camera",
                                                                     ["away_from_camera"])
    assert finding["severity"] == vq.HARD and "away from" in finding["correction"]
    assert {u["kind"] for u in verdict["unverified"]} == {vf.HAIR_LENGTH, vf.HAIR_COLOUR}
    assert verdict["asked"] == len(items) and verdict["passed"] == len(items) - 3


@pytest.mark.parametrize("counts, over", [({"doors": 2, "windows": 0, "archways": 0}, ["doors"]),
                                          ({"doors": 1, "windows": 1, "archways": 1}, ["windows", "archways"]),
                                          ({"doors": 0, "windows": 0, "archways": 0}, None)])
def test_judge_counts_more_than_planned_fail_fewer_is_occlusion(counts, over):
    items = vf.checklist(_contract())
    verdict = vf.judge(items, _reply(items, counts=counts))
    found = [f for f in verdict["findings"] if f["kind"] == vf.OPENINGS]
    assert (found[0]["over"] if found else None) == over


@pytest.mark.parametrize("answer", [{"doors": 1, "windows": 0}, {"doors": "1", "windows": 0, "archways": 0},
                                    {"doors": True, "windows": 0, "archways": 0}, {}])
def test_judge_an_incomplete_count_is_unverified(answer):
    items = [it for it in vf.checklist(_contract()) if it["kind"] == vf.OPENINGS]
    verdict = vf.judge(items, {"answers": [{"id": items[0]["id"], "seen": "", **answer}]})
    assert verdict["findings"] == [] and verdict["passed"] == 0 and len(verdict["unverified"]) == 1


def test_the_reply_schema():
    items = vf.checklist(_contract())
    assert vf.reply_errors(_reply(items)) == []
    assert vf.reply_errors({"answers": [{"id": "q1", "choice": "maybe", "seen": ""}]})
    assert vf.reply_errors({"answers": [{"id": "q1", "seen": "", "doors": -1}]})
    assert vf.reply_errors({}) and vf.reply_errors({"answers": [{"id": "q1"}]})


HARD = [{"kind": vf.DOOR_SWING, "severity": vq.HARD, "correction": "c1"}]


@pytest.mark.parametrize("findings, error, acting, attempt, answered, want", [
    ([], None, set(), 0, 5, vf.PASSED),
    ([], "boom", {vf.DOOR_SWING}, 0, 5, vf.UNCHECKED),
    ([], None, set(), 0, 0, vf.UNCHECKED),  # nothing verified is never a pass
    (HARD, None, set(), 0, 5, vf.OWNER_REVIEW),  # uncalibrated: no redraw is spent
    (HARD, None, {vf.ANGLE}, 0, 5, vf.OWNER_REVIEW),  # calibrated, but not for this kind
    (HARD, None, {vf.DOOR_SWING}, 0, 5, vf.REDRAW),
    (HARD, None, {vf.DOOR_SWING}, 1, 5, vf.REDRAW),
    (HARD, None, {vf.DOOR_SWING}, 2, 5, vf.OWNER_REVIEW),  # two redraws spent
    ([{**HARD[0], "severity": "soft"}], None, {vf.DOOR_SWING}, 0, 5, vf.PASSED),
])
def test_decide(findings, error, acting, attempt, answered, want):
    assert vf.decide(findings, error=error, acting=acting, attempt=attempt, max_redraws=2, answered=answered) == want


def test_decide_with_no_redraws_allowed_goes_to_the_owner():
    assert vf.decide(HARD, error=None, acting={vf.DOOR_SWING}, attempt=0, max_redraws=0) == vf.OWNER_REVIEW
    assert vf.decide(HARD, error=None, acting={vf.DOOR_SWING}, attempt=0, max_redraws=-3) == vf.OWNER_REVIEW


def test_corrections_once_each_in_question_order():
    findings = [{"severity": vq.HARD, "correction": "b"}, {"severity": vq.HARD, "correction": "a"},
                {"severity": vq.HARD, "correction": "b"}, {"severity": "soft", "correction": "z"}]
    assert vf.corrections(findings) == ["b", "a"]


def _drawn(attempt, key="img-1", record_key="img-1"):
    return {"imageKey": key, "visualFacts": {"jobId": "j1", "attempt": attempt, "imageKey": record_key}}


@pytest.mark.parametrize("before, automatic, want", [
    (None, True, 0), (_drawn(0), False, 0), (_drawn(0), True, 1), (_drawn(1), True, 2),
    (_drawn(1, record_key="img-0"), True, 0),  # the record is another picture's
    (_drawn(1, key=None, record_key=None), True, 0), ({"imageKey": "img-1", "visualFacts": "x"}, True, 0),
    (_drawn("two"), True, 1_000),  # review 8: an unreadable count is the limit reached, never a crash
])
def test_attempt_counts_every_automatic_redraw_and_restarts_on_the_owner_s_draw(before, automatic, want):
    assert vf.attempt_of(before, automatic) == want


def test_a_must_verify_question_left_unverified_waits_for_the_owner():
    # review 2: no failure, but the door swing went unverified: never a silent pass, never a redraw
    swing = [{"id": "q1", "kind": vf.DOOR_SWING}]
    assert vf.decide([], error=None, acting={vf.DOOR_SWING}, attempt=0, max_redraws=2, answered=3,
                     unverified=swing) == vf.OWNER_REVIEW
    overruled = [{"id": "q1", "kind": vf.DOOR_SWING, "overruledBy": "m2"}]  # the escalation saw it as planned
    assert vf.decide([], error=None, acting=set(), attempt=0, max_redraws=2, answered=3,
                     unverified=overruled) == vf.PASSED
    hinge = [{"id": "q2", "kind": vf.DOOR_HINGE}, {"id": "q3", "kind": vf.FINISH}]  # listed only
    assert vf.decide([], error=None, acting=set(), attempt=0, max_redraws=2, answered=3,
                     unverified=hinge) == vf.PASSED
    assert set(vf.MUST_VERIFY) == {vf.DOOR_SWING, vf.ANGLE, vf.OPENINGS, vf.HAIR_COLOUR, vf.HAIR_LENGTH}


# --- downstream: passed, accepted, the clip -----------------------------------------------------------------------


def _frame(status, *, image="img-1", record_image="img-1", contract="c-1", record_contract="c-1", findings=None,
           owner=None):
    record = vf.record(contract={"contractId": record_contract, "factsDigest": "fd"}, image_key=record_image,
                       job_id="j1", attempt=0, items=[], answers=[],
                       verdict={"findings": findings if findings is not None else
                                [{"kind": vf.DOOR_SWING, "severity": vq.HARD, "correction": "c"}],
                                "unverified": [], "asked": 3, "passed": 2},
                       status=status, error="it broke" if status == vf.UNCHECKED else None, acting=set(),
                       max_redraws=2, stamp={"model": "m"})
    if owner:
        record["ownerAccepted"] = owner
    return {"imageKey": image, "renderContract": {"contractId": contract}, "visualFacts": record}


def test_the_record_writes_every_key():
    record = _frame(vf.PASSED, findings=[])["visualFacts"]
    assert set(record) >= {"schema", "imageKey", "jobId", "attempt", "contractId", "factsDigest", "status", "error",
                           "items", "answers", "findings", "unverified", "asked", "passed", "acting", "maxRedraws",
                           "corrections", "redrawJob", "escalation", "ownerAccepted", "model", "promptId",
                           "promptVersion", "checkedAt", "callKey", "costUsd"}
    assert record["ownerAccepted"] is None and record["schema"] == vf.SCHEMA


@pytest.mark.parametrize("frame, ok", [
    (_frame(vf.PASSED, findings=[]), True),
    (_frame(vf.PASSED, findings=[], record_image="img-0"), False),  # a check of an earlier picture
    (_frame(vf.PASSED, findings=[], record_contract="c-0"), False),  # of another contract
    (_frame(vf.OWNER_REVIEW), False),
    (_frame(vf.REDRAW), False),
    (_frame(vf.UNCHECKED), False),
    ({"imageKey": "img-1", "renderContract": {"contractId": "c-1"}}, False),
    (None, False),
])
def test_passed(frame, ok):
    assert vf.passed(frame) is ok
    assert (vf.clip_findings(frame, "SH") == []) is ok


def test_the_clip_finding_says_why():
    (failed,) = vf.clip_findings(_frame(vf.OWNER_REVIEW), "SH1")
    assert failed["code"] == vf.KEYFRAME_FAILED and failed["kinds"] == [vf.DOOR_SWING]
    assert "waits for your decision" in failed["message"]
    (pending,) = vf.clip_findings(_frame(vf.REDRAW), "SH1")
    assert pending["code"] == vf.KEYFRAME_FAILED and "being drawn again" in pending["message"]
    for frame in (_frame(vf.UNCHECKED), _frame(vf.PASSED, record_image="img-0"), {"imageKey": "img-1"},
                  _frame(vf.OWNER_REVIEW, record_contract="c-0")):
        (unchecked,) = vf.clip_findings(frame, "SH1")
        assert unchecked["code"] == vf.KEYFRAME_UNCHECKED
    assert "it broke" in vf.clip_findings(_frame(vf.UNCHECKED), "SH1")[0]["message"]
    assert "accept it as it is" in vf.clip_findings(_frame(vf.UNCHECKED), "SH1")[0]["message"]
    for frame in (_frame(vf.UNCHECKED, record_image="img-0"), _frame(vf.UNCHECKED, contract="c-2")):
        assert "accept" not in vf.clip_findings(frame, "SH1")[0]["message"]  # not this picture's check: draw again
    from app.core import rc4_fact_gate as gate

    assert gate.LEVEL[vf.KEYFRAME_FAILED] == gate.HOLD and gate.LEVEL[vf.KEYFRAME_UNCHECKED] == gate.HOLD


def test_the_owner_accepts_that_very_picture_with_a_reason():
    frame = _frame(vf.OWNER_REVIEW)
    owner = vf.acceptance(frame, image_key="img-1", reason="  the door is fine as drawn  ", by="owner:u1", at="t")
    assert owner == {"imageKey": "img-1", "contractId": "c-1", "reason": "the door is fine as drawn", "by": "owner:u1",
                     "at": "t", "kinds": [vf.DOOR_SWING], "status": vf.OWNER_REVIEW}
    frame["visualFacts"]["ownerAccepted"] = owner
    assert vf.passed(frame) and vf.accepted(frame) and vf.clip_findings(frame, "SH") == []
    redrawn = {**frame, "imageKey": "img-2"}  # a later picture is never covered
    assert not vf.passed(redrawn) and not vf.accepted(redrawn)
    recompiled = {**frame, "renderContract": {"contractId": "c-2"}}
    assert not vf.passed(recompiled)


@pytest.mark.parametrize("frame, key, reason, code", [
    (_frame(vf.OWNER_REVIEW), "img-0", "ok", "picture_changed"),
    (_frame(vf.PASSED, findings=[]), "img-1", "ok", "not_waiting"),
    (_frame(vf.OWNER_REVIEW, record_image="img-0"), "img-1", "ok", "not_waiting"),
    (_frame(vf.OWNER_REVIEW, contract="c-2"), "img-1", "ok", "picture_changed"),
    (_frame(vf.OWNER_REVIEW), "img-1", "   ", "reason_required"),
    (None, "img-1", "ok", "picture_changed"),
])
def test_an_acceptance_is_refused(frame, key, reason, code):
    with pytest.raises(vf.AcceptRefused) as refused:
        vf.acceptance(frame, image_key=key, reason=reason, by="owner:u1", at="t")
    assert refused.value.code == code


def test_calibration_rows_leave_out_unverified_and_carry_the_stamp():
    items = vf.checklist(_contract(openings=[_door(swingInto="hall")]))
    reply = _reply(items, fact_door_swing="toward_camera", fact_hair_length="unsure")
    verdict = vf.judge(items, reply)
    check = vf.record(contract={"contractId": "c"}, image_key="i", job_id="j", attempt=0, items=items,
                      answers=reply["answers"], verdict=verdict, status=vf.OWNER_REVIEW, error=None, acting=set(),
                      max_redraws=2, stamp={"model": "m", "promptId": "rc4_visual_facts", "promptVersion": "1"})
    rows = vf.calibration_rows("SH", check)
    assert len(rows) == len(items) - 1 and {r["kind"] for r in rows} >= {vf.DOOR_SWING, vf.OPENINGS}
    swing = next(r for r in rows if r["kind"] == vf.DOOR_SWING)
    assert (swing["model"], swing["answer"], swing["expected"], swing["pd"]) == ("fail", "toward_camera",
                                                                                  "away_from_camera", "")
    assert (swing["check_model"], swing["prompt_id"], swing["prompt_version"]) == ("m", "rc4_visual_facts", "1")
    count = next(r for r in rows if r["kind"] == vf.OPENINGS)
    assert count["model"] == "pass" and "doors" in count["expected"]
    assert vf.calibration_rows("SH", None) == [] and vf.calibration_rows("SH", {"items": []}) == []


# --- through the real jobs ----------------------------------------------------------------------------------------

from tests.test_rc4_fact_gate import registered  # noqa: E402, F401


class Vision:
    """The fake vision model: answers each question with the expected choice except ``wrong`` (kind -> choice); records
    every call (model, items, media). ``fail``: the call raises."""

    def __init__(self, monkeypatch, *, wrong=None, fail=False, escalated_wrong=None, calibrated=None, key="k"):
        from app.config import get_settings
        from app.workers.handlers import rc4_visual_facts_check as check

        self.calls: list[dict] = []
        self.queued: list[tuple] = []
        settings = get_settings()

        async def ask(recorder, model, items, labels, media, file_name):
            self.calls.append({"model": model, "items": copy.deepcopy(items), "labels": labels, "media": media,
                               "file": file_name})
            if fail:
                raise RuntimeError("the vision model is down")
            escalated = model == settings.rc3_visual_qa_escalation_model
            return _reply(items, **((escalated_wrong if escalated and escalated_wrong is not None else wrong) or {}))

        async def queue(job, ids, corrections):
            self.queued.append((job.id, ids, corrections))
            return "redraw-job"

        monkeypatch.setattr(check, "_ask", ask)
        # 12-18: the escalation's route is fixed (Gemini 4 Neon); this fake names its model by the setting
        monkeypatch.setattr(check, "escalation_route", lambda video=False: Route(
            "visual_qa_critical", "gemini", settings.rc3_visual_qa_escalation_model, None, None)
            if settings.rc3_visual_qa_escalation_model else None)
        monkeypatch.setattr(check, "_queue_redraw", queue)
        monkeypatch.setattr(check, "_calibration", {"at": None, "doc": None, "reason": None})
        monkeypatch.setattr(settings, "rc4_visual_facts_enabled", True)
        self.key = key
        self.calibration = None if calibrated is None else {
            "stamp": check.stamp(), "kinds": {k: {"ready": True, "n": 60, "kappa": 0.9} for k in calibrated}}


async def _keyframe(monkeypatch, vision, prepare=None, shot="S02_SH01"):
    from tests.test_rc4_slice4_render_contract_jobs import _draw

    def prep(state):
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "gemini_api_key", vision.key)
        if vision.calibration is not None:
            async def calibration():
                return copy.deepcopy(vision.calibration)

            state.runs.get_visual_facts_calibration = calibration
        if prepare:
            prepare(state)

    return await _draw(monkeypatch, prep, shot=shot)


@pytest.mark.asyncio
async def test_the_drawn_picture_is_checked_against_its_contract(monkeypatch, registered):  # noqa: F811
    vision = Vision(monkeypatch)
    state, _asked, result, _reads, paid = await _keyframe(monkeypatch, vision)
    assert result["status"] == "completed", state.queue.failures
    frame = state.runs.frame
    record, contract = frame["visualFacts"], frame["renderContract"]
    assert record["status"] == vf.PASSED and record["imageKey"] == frame["imageKey"]
    assert (record["contractId"], record["factsDigest"]) == (contract["contractId"], contract["factsDigest"])
    assert contract["qa"]["schema"] == vf.BASIS_SCHEMA and contract["qa"]["angle"]
    assert record["items"] == vf.checklist(contract)  # the questions are the contract's, nothing else
    assert record["passed"] == record["asked"] == len(record["items"]) and record["error"] is None
    (call,) = vision.calls
    assert call["model"] == record["model"] and record["promptId"] == "rc4_visual_facts"
    assert call["media"] and call["media"][-1][1].startswith("image/")  # the picture just drawn is the last
    assert vf.passed(frame) and vf.clip_findings(frame, "S02_SH01") == []
    assert paid == []


@pytest.mark.asyncio
async def test_an_uncalibrated_failure_waits_for_the_owner(monkeypatch, registered):  # noqa: F811
    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down", "counts": {"doors": 1, "windows": 0, "archways": 0}})
    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision)
    assert result["status"] == "completed"
    record = state.runs.frame["visualFacts"]
    assert record["status"] == vf.OWNER_REVIEW and record["acting"] == [] and vision.queued == []
    assert {f["kind"] for f in record["findings"]} == {vf.ANGLE, vf.OPENINGS}
    assert record["escalation"]["confirmed"] == sorted(f["id"] for f in record["findings"])
    assert record["corrections"] and any("plain" in c for c in record["corrections"])
    assert not vf.passed(state.runs.frame)


@pytest.mark.asyncio
async def test_a_calibrated_failure_redraws_with_its_corrections(monkeypatch, registered):  # noqa: F811
    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"}, calibrated=[vf.ANGLE])
    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision)
    record = state.runs.frame["visualFacts"]
    assert record["status"] == vf.REDRAW and record["acting"] == [vf.ANGLE] and record["redrawJob"] == "redraw-job"
    ((job_id, ids, corrections),) = vision.queued
    assert job_id == "frame-1" and ids[-1] == "S02_SH01" and corrections == record["corrections"]


@pytest.mark.asyncio
async def test_the_redraw_carries_the_corrections_and_counts_its_attempts(monkeypatch, registered):  # noqa: F811
    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"}, calibrated=[vf.ANGLE])
    corrections = ["the camera is level, at eye height: not from above"]

    def prepare(state):
        state.job.rc3_auto_redraw_of = "frame-0"
        state.job.rc3_qa_correction = list(corrections)
        state.runs.frame["visualFacts"] = {"jobId": "frame-0", "attempt": 1, "imageKey": "old"}
        state.runs.frame["imageKey"] = "old"
        state.runs.frame["autoRedraws"] = 1  # Batch 6's once-only count: an automatic draw never resets it

    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    assert vq.correction_block(corrections) in request.prompt
    record = state.runs.frame["visualFacts"]
    assert record["attempt"] == 2 and record["status"] == vf.OWNER_REVIEW and vision.queued == []
    assert state.runs.frame["autoRedraws"] == 1  # review 3
    assert len(vision.calls[0]["items"]) == len(record["items"]) == len(vf.checklist(state.runs.frame["renderContract"]))


@pytest.mark.asyncio
async def test_a_finding_the_escalation_model_does_not_see_is_unverified(monkeypatch, registered):  # noqa: F811
    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"}, escalated_wrong={})
    state, *_ = await _keyframe(monkeypatch, vision)
    record = state.runs.frame["visualFacts"]
    assert record["status"] == vf.PASSED and record["findings"] == []
    (overruled,) = (u for u in record["unverified"] if u.get("overruledBy"))
    assert overruled["kind"] == vf.ANGLE and len(vision.calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["call_fails", "nothing_answered"])
async def test_a_check_that_cannot_run_is_unchecked_never_a_pass(monkeypatch, registered, why):  # noqa: F811
    from app.workers.handlers import rc4_visual_facts_check as check

    vision = Vision(monkeypatch, fail=why == "call_fails")
    if why == "nothing_answered":
        async def ask(*a, **k):
            return {"answers": []}

        monkeypatch.setattr(check, "_ask", ask)
    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision)
    assert result["status"] == "completed"  # the picture stands; only its use downstream waits
    record = state.runs.frame["visualFacts"]
    assert record["status"] == vf.UNCHECKED and record["error"]
    (finding,) = vf.clip_findings(state.runs.frame, "S02_SH01")
    assert finding["code"] == vf.KEYFRAME_UNCHECKED


@pytest.mark.asyncio
@pytest.mark.parametrize("why", ["no_key", "too_large", "no_basis", "crash"])
async def test_check_frame_records_unchecked_and_never_raises(monkeypatch, why):
    from app.workers.handlers import rc4_visual_facts_check as check

    vision = Vision(monkeypatch)
    monkeypatch.setattr(check.settings, "gemini_api_key", "" if why == "no_key" else "k")
    if why == "too_large":
        monkeypatch.setattr(vq, "MAX_INLINE_BYTES", 3)
    if why == "crash":
        def boom(contract):
            raise KeyError("facts")

        monkeypatch.setattr(vf, "checklist", boom)
    contract = _contract()
    if why == "no_basis":
        contract.pop("qa")
    written = []

    async def write(fields):
        written.append(fields)

    job = SimpleNamespace(id="j1", user_id="u1", rc3_auto_redraw_of=None)
    runs = SimpleNamespace(get_frame=_current("img-1"))
    redrawn = await check.check_frame(runs=runs, job=job, ids=("p", "r", "d", "s", "SH"), contract=contract,
                                      image_key="img-1", image_bytes=b"\x89PNG....", references=[], images=[],
                                      write_frame=write, before=None)
    assert redrawn is False and vision.calls == []
    (fields,) = written
    record = fields["visualFacts"]
    assert record["status"] == vf.UNCHECKED and record["error"] and record["imageKey"] == "img-1"
    assert record["contractId"] == "c-1" and not vf.passed({"imageKey": "img-1", "renderContract": contract,
                                                            "visualFacts": record})


@pytest.mark.asyncio
async def test_a_redraw_that_cannot_be_queued_goes_to_the_owner(monkeypatch, registered):  # noqa: F811
    from app.workers.handlers import rc4_visual_facts_check as check

    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"}, calibrated=[vf.ANGLE])

    async def broken(*a, **k):
        raise RuntimeError("queue down")

    monkeypatch.setattr(check, "_queue_redraw", broken)
    state, *_ = await _keyframe(monkeypatch, vision)
    assert state.runs.frame["visualFacts"]["status"] == vf.OWNER_REVIEW


@pytest.mark.asyncio
@pytest.mark.parametrize("off", ["rc4_visual_facts_enabled", "rc4_render_contract_enabled"])
async def test_no_check_unless_every_switch_is_on(monkeypatch, registered, off):  # noqa: F811
    from app.config import get_settings

    vision = Vision(monkeypatch)

    def prepare(state):
        monkeypatch.setattr(get_settings(), off, False)

    state, _a, result, _r, _p = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed" and vision.calls == []
    assert "visualFacts" not in state.runs.frame
    assert "qa" not in (state.runs.frame.get("renderContract") or {})


@pytest.mark.asyncio
async def test_queue_redraw_creates_the_auto_redraw_job(monkeypatch):
    import app.services.firestore as fs
    from app.workers.handlers import rc3_frame_generation as handler
    from app.workers.handlers import rc4_visual_facts_check as check

    created, enqueued = [], []

    class Queue:
        async def create_rc3_frame_job(self, request, user, auto_redraw=None):
            created.append((request, user, auto_redraw))
            return SimpleNamespace(id="j2")

    async def enqueue(job_id):
        enqueued.append(job_id)

    monkeypatch.setattr(fs, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: None)
    monkeypatch.setattr(handler, "enqueue_frame", enqueue)
    job = SimpleNamespace(id="j1", user_id="u1", rc3_chain=True, rc3_chain_redraw=False)
    out = await check._queue_redraw(job, ("p", "r", "d", "s", "SH"), ["fix it"])
    ((request, user, auto),) = created
    assert out == "j2" and enqueued == ["j2"] and user == "u1" and auto == {"of": "j1", "corrections": ["fix it"]}
    assert (request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.shot_id,
            request.chain, request.redraw_following) == ("p", "r", "d", "s", "SH", True, False)


@pytest.mark.asyncio
async def test_acting_kinds_need_a_record_for_this_model_and_prompt(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as check

    docs = []

    class Runs:
        async def get_visual_facts_calibration(self):
            return docs[-1]

    good = {"stamp": check.stamp(), "kinds": {vf.ANGLE: {"ready": True, "n": 50, "kappa": 0.6},
                                              vf.DOOR_SWING: {"ready": True, "n": 49, "kappa": 0.9},
                                              vf.FINISH: {"ready": True, "n": 80, "kappa": 0.59}}}
    for doc, want in [(good, {vf.ANGLE}), ({**good, "stamp": {**good["stamp"], "promptVersion": "0"}}, set()),
                      (None, set()), ({"stamp": check.stamp(), "kinds": {}}, set())]:
        docs.append(doc)
        monkeypatch.setattr(check, "_calibration", {"at": None, "doc": None, "reason": None})
        assert await check.acting_kinds(Runs()) == want


def test_reference_pictures_are_the_asked_people_s_only():
    from app.workers.handlers import rc4_visual_facts_check as check

    contract = {"qa": {"people": [{"entityId": "C_MINA", "name": "Mina"}]}}
    refs = [{"assetId": "CHAR:C_MINA"}, {"assetId": "CHAR:C_MINA", "crop": "face"}, {"assetId": "CHAR:C_JUN"},
            {"assetId": "BG:L1"}]
    assert check.reference_pictures(contract, refs, [b"a", b"b", b"c", b"d"]) == [("Mina", b"a"), ("Mina (face)", b"b")]


# --- the clip -----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("case", ["passed", "failed", "accepted", "unchecked"])
async def test_the_clip_starts_only_from_a_keyframe_that_passed(monkeypatch, registered, case):  # noqa: F811
    from tests.test_rc4_slice4_render_contract_jobs import _clip

    wrong = {"fact_angle": "top_down"} if case in ("failed", "accepted") else None
    vision = Vision(monkeypatch, wrong=wrong, fail=case == "unchecked")
    keyframe, _a, drawn, _r, _p = await _keyframe(monkeypatch, vision)
    assert drawn["status"] == "completed"
    if case == "accepted":
        frame = keyframe.runs.frame
        frame["visualFacts"]["ownerAccepted"] = vf.acceptance(frame, image_key=frame["imageKey"], reason="as drawn",
                                                              by="owner:u1", at="t")
    state, result, submits = await _clip(monkeypatch, keyframe)
    if case in ("passed", "accepted"):
        assert result["status"] == "completed", state.queue.failures
        assert len(submits) == 1
        return
    code = vf.KEYFRAME_FAILED if case == "failed" else vf.KEYFRAME_UNCHECKED
    assert result["status"] == "failed" and code in result["error"] and submits == []
    assert state.credits.rows == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_does_not_read_the_check_with_the_switch_off(monkeypatch, registered):  # noqa: F811
    from app.config import get_settings
    from tests.test_rc4_slice4_render_contract_jobs import _clip

    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"})
    keyframe, *_ = await _keyframe(monkeypatch, vision)
    assert keyframe.runs.frame["visualFacts"]["status"] == vf.OWNER_REVIEW
    monkeypatch.setattr(get_settings(), "rc4_visual_facts_enabled", False)
    state, result, submits = await _clip(monkeypatch, keyframe)
    assert result["status"] == "completed" and len(submits) == 1


# --- a continuity picture -----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status, sent", [(vf.PASSED, True), (vf.OWNER_REVIEW, False), (None, False)])
async def test_a_previous_shot_that_did_not_pass_is_not_sent_as_continuity(monkeypatch, registered, status, sent):  # noqa: F811
    from app.core import rc3_direction
    from app.core import rc4_fact_gate as g
    from app.core import rc4_render_contract as rc
    from app.workers.handlers import rc3_frame_generation as handler

    vision = Vision(monkeypatch)
    monkeypatch.setattr(handler.settings, "rc3_sequential_keyframes_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_neighbour_redraw_enabled", False)
    monkeypatch.setattr(handler.rc4_fact_gate, "fresh", lambda *a, **k: True)

    def prepare(state):
        real = state.runs.get_frame
        frames = state.runs.storyboard["storyboard"]["frames"]
        frames.insert(0, {**copy.deepcopy(frames[0]), "shot_id": "S02_SH01"})
        frames[1]["shot_id"] = "S02_SH02"
        before = frames[0]

        async def get_frame(*ids):
            if ids[-1] == "S02_SH01":
                text = rc3_direction.shot_text(state.runs.direction["direction"], "S02_SH01")
                sources = rc.sources_digest(before, text, (state.runs.direction.get("viewpoints") or {}).get("S02_SH01"))
                doc = {"status": "done", "imageUrl": "https://cdn/prev.png", "imageKey": "prev",
                       "factGate": {"status": g.PASS, "imageKey": "prev", "snapshot": {}, "versions": {}},
                       "renderContract": {"imageKey": "prev", "sourcesDigest": sources, "factsDigest": "f",
                                          "contractId": "c-prev"}}
                if status:
                    doc["visualFacts"] = {"imageKey": "prev", "contractId": "c-prev", "status": status}
                return doc
            return await real(*ids)

        state.runs.get_frame = get_frame
        state.job.rc3_shot_id = "S02_SH02"

    state, *_ = await _keyframe(monkeypatch, vision, prepare, shot="S02_SH02")
    assert len(state.provider.requests) == 1, state.queue.failures
    assert ("https://cdn/prev.png" in state.downloads) is sent


# --- the owner's route --------------------------------------------------------------------------------------------


class _Frames:
    def __init__(self, frame):
        self.frame = frame
        self.calls = []

    async def transact_frame(self, *args):
        *ids, decide = args
        self.calls.append(tuple(ids))
        fields = decide(copy.deepcopy(self.frame))
        if fields:
            self.frame.setdefault("visualFacts", {}).update(fields["visualFacts"])
        return fields


def _accept_request(**over):
    from app.models.job import Rc3FrameFactsAcceptRequest

    return Rc3FrameFactsAcceptRequest(**{"project_id": "p", "run_id": "r", "direction_id": "d", "storyboard_id": "s",
                                         "shot_id": "SH", "image_key": "img-1", "reason": "the door is right",
                                         **over})


@pytest.fixture
def accept_route(monkeypatch, rc3_project_access_allowed):
    from app.api.routes import rc3_frame_jobs as route
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc4_visual_facts_enabled", True)
    return route, rc3_project_access_allowed


@pytest.mark.asyncio
async def test_the_route_records_the_owner_s_acceptance(monkeypatch, accept_route):
    route, owners = accept_route
    frames = _Frames(_frame(vf.OWNER_REVIEW))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: frames)
    out = await route.accept_rc3_frame_facts(_accept_request(), SimpleNamespace(uid="u1"))
    assert ("p", "u1") in owners and frames.calls == [("p", "r", "d", "s", "SH")]
    owner = frames.frame["visualFacts"]["ownerAccepted"]
    assert out["ownerAccepted"] == owner and owner["by"] == "user:u1" and owner["reason"] == "the door is right"
    assert vf.passed(frames.frame)


@pytest.mark.asyncio
@pytest.mark.parametrize("frame, over, status, code", [
    (_frame(vf.OWNER_REVIEW), {"image_key": "img-0"}, 409, "picture_changed"),
    (_frame(vf.PASSED, findings=[]), {}, 409, "not_waiting"),
    (None, {}, 404, "not_found"),
])
async def test_the_route_refuses(monkeypatch, accept_route, frame, over, status, code):
    from fastapi import HTTPException

    route, _owners = accept_route
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _Frames(frame))
    with pytest.raises(HTTPException) as refused:
        await route.accept_rc3_frame_facts(_accept_request(**over), SimpleNamespace(uid="u1"))
    assert refused.value.status_code == status and refused.value.detail["code"] == code


@pytest.mark.asyncio
async def test_the_route_needs_the_switch(monkeypatch, accept_route):
    from fastapi import HTTPException

    from app.config import get_settings

    route, _owners = accept_route
    frames = _Frames(_frame(vf.OWNER_REVIEW))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: frames)
    monkeypatch.setattr(get_settings(), "rc4_visual_facts_enabled", False)
    with pytest.raises(HTTPException) as off:
        await route.accept_rc3_frame_facts(_accept_request(), SimpleNamespace(uid="u1"))
    assert off.value.status_code == 404 and frames.calls == []
    with pytest.raises(ValueError):
        _accept_request(reason="")


# --- calibration --------------------------------------------------------------------------------------------------


def test_the_script_exports_the_current_picture_s_fact_check(tmp_path):
    from scripts import rc3_visual_qa_calibrate as script

    items = vf.checklist(_contract())
    reply = _reply(items)
    check = vf.record(contract={"contractId": "c"}, image_key="img-1", job_id="j", attempt=0, items=items,
                      answers=reply["answers"], verdict=vf.judge(items, reply), status=vf.PASSED, error=None,
                      acting=set(), max_redraws=2, stamp={"model": "m", "promptId": "rc4_visual_facts",
                                                          "promptVersion": "1"})
    frames = [{"shotId": "SH1", "imageKey": "img-1", "imageUrl": "https://cdn/1.png", "visualFacts": check},
              {"shotId": "SH2", "imageKey": "img-9", "visualFacts": check},  # a check of an earlier picture
              {"shotId": "SH3", "imageKey": "img-3", "visualQa": {"items": []}}]
    rows = script.rows_from(frames, [], "facts")
    assert len(rows) == len(items) and {r["shot_id"] for r in rows} == {"SH1"}
    assert rows[0]["image"] == "https://cdn/1.png" and set(rows[0]) <= set(script.COLUMNS)
    path = tmp_path / "labels.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=script.COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    assert script.rows_from(frames, [], "qa") == []


def test_the_script_saves_the_fact_calibration_to_its_own_record(tmp_path, monkeypatch):
    import app.services.firestore as fs
    from scripts import rc3_visual_qa_calibrate as script

    saved = {}

    class Runs:
        async def set_visual_facts_calibration(self, doc):
            saved["facts"] = doc

        async def set_qa_calibration(self, doc):
            saved["qa"] = doc

    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: Runs())
    path = tmp_path / "labels.csv"
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=script.COLUMNS)
        writer.writeheader()
        for i in range(60):
            writer.writerow({"kind": vf.DOOR_SWING, "model": "fail" if i % 2 else "pass",
                             "pd": "fail" if i % 2 else "pass", "check_model": "m", "prompt_id": "rc4_visual_facts",
                             "prompt_version": "1"})
    assert script.score(str(path), save=True, check="facts") == 0
    assert set(saved) == {"facts"} and saved["facts"]["kinds"][vf.DOOR_SWING]["ready"] is True
    assert saved["facts"]["stamp"] == {"model": "m", "promptId": "rc4_visual_facts", "promptVersion": "1"}


# --- review fixes (2026-12-14) -----------------------------------------------------------------------------------------


def _current(key):
    async def get_frame(*ids):
        return {"imageKey": key}

    return get_frame


@pytest.mark.asyncio
@pytest.mark.parametrize("escalation", ["unsure", "off_option", "no_answer"])
async def test_an_escalation_that_cannot_see_never_overrules_a_finding(monkeypatch, registered, escalation):  # noqa: F811
    # review 1: the escalation model answering unsure, off its options or not at all leaves the finding standing
    from app.config import get_settings
    from app.workers.handlers import rc4_visual_facts_check as check

    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"},
                    escalated_wrong={"fact_angle": {"unsure": "unsure", "off_option": "sideways"}.get(escalation,
                                                                                                    "unsure")})
    if escalation == "no_answer":
        asked = check._ask

        async def ask(recorder, model, items, labels, media, file_name):
            if model == get_settings().rc3_visual_qa_escalation_model:
                vision.calls.append({"model": model, "items": items})
                return {"answers": []}
            return await asked(recorder, model, items, labels, media, file_name)

        monkeypatch.setattr(check, "_ask", ask)
    state, *_ = await _keyframe(monkeypatch, vision)
    record = state.runs.frame["visualFacts"]
    assert len(vision.calls) == 2, "the escalation was asked"
    (finding,) = record["findings"]
    assert finding["kind"] == vf.ANGLE and record["status"] == vf.OWNER_REVIEW
    assert record["escalation"]["overruled"] == [] and not vf.passed(state.runs.frame)


@pytest.mark.asyncio
async def test_an_unverified_door_swing_is_never_a_silent_pass(monkeypatch, registered):  # noqa: F811
    # review 2, through the job: every answer as planned except one MUST_VERIFY question left unsure
    vision = Vision(monkeypatch, wrong={"fact_angle": "unsure"})
    state, *_ = await _keyframe(monkeypatch, vision)
    record = state.runs.frame["visualFacts"]
    assert record["findings"] == [] and record["status"] == vf.OWNER_REVIEW and vision.queued == []
    (finding,) = vf.clip_findings(state.runs.frame, "S02_SH01")
    assert finding["code"] == vf.KEYFRAME_FAILED and "could not be confirmed" in finding["message"]
    assert vf.ANGLE in finding["message"]
    owner = vf.acceptance(state.runs.frame, image_key=state.runs.frame["imageKey"], reason="the angle is fine",
                          by="user:u1", at="t")
    assert owner["kinds"] == [vf.ANGLE]


@pytest.mark.asyncio
async def test_a_record_is_never_written_over_a_newer_picture(monkeypatch, registered):  # noqa: F811
    # review 4: the owner's draw lands while the check runs: nothing is written and no redraw replaces it
    from app.workers.handlers import rc4_visual_facts_check as check

    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"}, calibrated=[vf.ANGLE])
    asked, held = check._ask, {}

    def prepare(state):
        held["state"] = state

    async def ask(*a, **k):
        reply = await asked(*a, **k)
        held["state"].runs.frame["imageKey"] = "the-owner-s-newer-picture"
        return reply

    monkeypatch.setattr(check, "_ask", ask)
    state, _a, result, *_ = await _keyframe(monkeypatch, vision, prepare)
    assert result["status"] == "completed"
    assert "visualFacts" not in state.runs.frame and vision.queued == []


@pytest.mark.asyncio
async def test_write_current_writes_in_one_transaction_only_over_the_same_picture():
    from app.workers.handlers import rc4_visual_facts_check as check

    frames = _Frames({"imageKey": "img-2"})
    fields = {"visualFacts": {"imageKey": "img-1", "status": vf.PASSED}}
    assert await check.write_current(frames, ("p", "r", "d", "s", "SH"), "img-1", None, fields) is False
    assert "visualFacts" not in frames.frame and frames.calls == [("p", "r", "d", "s", "SH")]
    frames.frame["imageKey"] = "img-1"
    assert await check.write_current(frames, ("p", "r", "d", "s", "SH"), "img-1", None, fields) is True
    assert frames.frame["visualFacts"]["status"] == vf.PASSED
    written = []

    async def write(f):
        written.append(f)

    plain = SimpleNamespace(get_frame=_current("img-2"))  # a store without transactions: read, compare, write
    assert await check.write_current(plain, ("p",), "img-1", write, fields) is False and written == []
    plain = SimpleNamespace(get_frame=_current("img-1"))
    assert await check.write_current(plain, ("p",), "img-1", write, fields) is True and written == [fields]


@pytest.mark.asyncio
async def test_the_redraw_is_queued_after_its_record_and_named_in_it(monkeypatch):
    from app.workers.handlers import rc4_visual_facts_check as check

    vision = Vision(monkeypatch, wrong={"fact_angle": "top_down"}, calibrated=[vf.ANGLE])
    monkeypatch.setattr(check.settings, "gemini_api_key", "k")
    order = []

    async def calibration():
        return copy.deepcopy(vision.calibration)

    async def queue(job, ids, corrections):
        order.append(("queued", corrections))
        return "redraw-job"

    monkeypatch.setattr(check, "_queue_redraw", queue)
    frames = _Frames({"imageKey": "img-1"})
    frames.get_visual_facts_calibration = calibration
    real = frames.transact_frame

    async def transact(*args):
        out = await real(*args)
        order.append(("written", frames.frame["visualFacts"]["status"], frames.frame["visualFacts"]["redrawJob"]))
        return out

    frames.transact_frame = transact
    job = SimpleNamespace(id="j1", user_id="u1", rc3_auto_redraw_of=None)
    redrawn = await check.check_frame(runs=frames, job=job, ids=("p", "r", "d", "s", "SH"), contract=_contract(),
                                      image_key="img-1", image_bytes=b"\x89PNG....", references=[], images=[],
                                      write_frame=None, before=None)
    assert redrawn is True
    assert [o[0] for o in order] == ["written", "queued", "written"]
    assert order[0][1:] == (vf.REDRAW, None) and order[2][1:] == (vf.REDRAW, "redraw-job")


@pytest.mark.parametrize("status, ok", [(vf.UNCHECKED, True), (vf.REDRAW, True), (vf.OWNER_REVIEW, True),
                                        (vf.PASSED, False)])
def test_a_picture_that_did_not_pass_may_be_accepted_one_that_passed_need_not_be(status, ok):
    # review 7: an unchecked picture, or one whose automatic redraw never came, is not stuck
    frame = _frame(status, findings=[] if status in (vf.UNCHECKED, vf.PASSED) else None)
    if not ok:
        with pytest.raises(vf.AcceptRefused):
            vf.acceptance(frame, image_key="img-1", reason="ok", by="user:u1", at="t")
        return
    owner = vf.acceptance(frame, image_key="img-1", reason="ok", by="user:u1", at="t")
    frame["visualFacts"]["ownerAccepted"] = owner
    assert owner["status"] == status and vf.passed(frame)


@pytest.mark.parametrize("visual_facts, record, held", [
    (True, vf.OWNER_REVIEW, True), (True, vf.PASSED, False), (False, vf.OWNER_REVIEW, False), (True, None, True)])
def test_the_06_plan_refuses_a_keyframe_that_did_not_pass_its_fact_checks(monkeypatch, visual_facts, record, held):
    # review 5: Step 6 (06) holds as the clip does
    from app.core import rc4_fact_gate as gate
    from app.services import rc4_fact_gate as service

    def shot(direction_doc, shot_id, **k):
        return {"shotId": shot_id, "status": gate.PASS, "findings": [], "versions": {}, "tasks": []}

    monkeypatch.setattr(service, "shot", shot)
    monkeypatch.setattr(gate, "keyframe_findings", lambda *a, **k: [])
    frame = {**_frame(record or vf.PASSED, findings=[] if record == vf.PASSED else None), "shotId": "SH"}
    if record is None:
        frame.pop("visualFacts")
    storyboard = {"storyboard": {"frames": [{"shot_id": "SH"}]}}
    out = service.step6_shots({"direction": {"shots": []}}, storyboard, [frame], built=None, refused=None,
                              sources=None, keyframe_fixes=False, visual_facts=visual_facts)
    codes = [f["code"] for f in out["shots"]["SH"]["findings"]] if "shots" in out else out
    assert (out["status"] == gate.HELD) is held, codes
    if held:
        assert codes == [vf.KEYFRAME_FAILED if record else vf.KEYFRAME_UNCHECKED]


@pytest.mark.asyncio
@pytest.mark.parametrize("attempt, calibrated, queued", [(0, False, True), (1, False, True), (2, False, False),
                                                        (0, True, True), (2, True, False)])
async def test_batch6_redraws_count_with_the_fact_check_s(monkeypatch, attempt, calibrated, queued):
    # review 3: with the fact check on, Batch 6 redraws only below its limit, and its job is marked automatic
    from app.config import get_settings
    from app.workers.handlers import rc3_frame_generation as handler

    settings = get_settings()
    for name in ("rc4_visual_facts_enabled", "rc4_fact_gate_enabled", "rc4_render_contract_enabled"):
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "rc3_qa_calibration_enabled", calibrated)
    monkeypatch.setattr(settings, "rc4_visual_facts_max_redraws", 2)
    monkeypatch.setattr(handler.rc3_visual_qa, "blocking_findings", lambda check, kinds, guard=False: [{"correction": "fix"}])

    async def kinds():
        return {"k"}

    monkeypatch.setattr(handler.rc3_visual_qa_check, "acting_kinds", kinds)
    frame = {"imageKey": "img-1", "visualFacts": {"imageKey": "img-1", "attempt": attempt}}

    async def get_frame(*ids):
        return frame

    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: SimpleNamespace(get_frame=get_frame))
    created, writes = [], []

    async def create(request, user_id, auto_redraw=None):
        created.append(auto_redraw)
        return SimpleNamespace(id="j2")

    async def enqueue(job_id):
        return None

    async def write(fields):
        writes.append(fields)

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: SimpleNamespace(create_rc3_frame_job=create))
    monkeypatch.setattr(handler, "enqueue_frame", enqueue)
    job = SimpleNamespace(id="j1", user_id="u1", rc3_auto_redraw_of=None)
    out = await handler._auto_redraw(job, ("p", "r", "d", "s", "SH"), {}, write)
    assert out is queued
    assert created == ([{"of": "j1", "corrections": ["fix"]}] if queued else [])


@pytest.mark.parametrize("label, object_id, door", [
    *((label, "R.o", True) for label in (
        "Door 2", "front door 2", "Door A", "Door 302", "front door - closed", "front door [closed]", "bathroom door / closed",
        "entrance: front door", "apartment 302 - front door", "door leaf", "front door panel", "locker room door",
        "walk-in closet door", "front door, closed", "현관문 (안쪽)", "욕실 문, 흰색", "정문", "자동문", "방화문")),
    *((label, "R.o", False) for label in (
        "bookcase door", "TV stand door", "fridge door", "wardrobe by the door", "door handle", "doormat", "싱크대 문",
        "책장 문", "옷장 문", "shelf - door side", "창문 (현관문 옆)")),
    ("object", "R.obj_door_1", True), ("object", "R.door_2", True), ("object", "R.door_handle_2", False),
    ("object", "R.fridge_door", False), ("", "R.obj_desk_1", False),
])
def test_a_door_is_known_by_what_its_label_names(label, object_id, door):
    """A missed door makes a correct picture fail ("add no door") and be drawn again; furniture doors hide an invented
    one."""
    assert vf.is_door(label, object_id) is door


@pytest.mark.parametrize("label, window", [
    ("큰 창문", True), ("창문", True), ("거실 큰창", True), ("유리창", True), ("창", True), ("window", True),
    ("창고", False), ("창가 의자", False), ("현관문", False), ("곱창", False), (None, False),
])
def test_a_window_is_known_by_its_korean_label(label, window):
    assert vf.is_window(label, "obj_1") is window
    assert not (window and vf.is_door(label, "obj_1"))
