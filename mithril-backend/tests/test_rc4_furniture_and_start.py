"""Three faults of shot 2-1 and its room (demo 2026-12-19): a wardrobe whose doors faced another way in each picture, a bed
turned against the wall it stands along, and a woman whose eyes were open before she woke. And the owner's rule with them:
the camera changes how the picture is taken, never the plan or where anything stands. Invented rooms and people only."""
import asyncio
import copy
import random
from types import SimpleNamespace

import pytest

from app.core import (
    rc3_direction_editor,
    rc3_frame_prompt,
    rc3_posed_view,
    rc3_step4_words,
    rc3_visual_qa,
    rc4_approved_acting,
    rc4_shot_agreement,
    rc4_start_state,
)
from app.core import rc3_world_model as wm
from app.prompts import rc3_language, rc3_place_plan_blocks
from app.prompts.rc3_templates import direction_editor_template, direction_template
from app.prompts.rc4_start_state import RC4_START_STATE_RULES, with_start
from app.workers.handlers import rc3_calls
from tests.test_rc4_room_layout import BEDS, WIDE, _bedroom, _shot

ROOM = (4.0, 5.0)


def _with(record, wall, *, size=(1.0, 0.5, 1.9), along=0.5, key="chest", label="Tall Cabinet", **more):
    """``record`` with a thing of ``size`` (along its wall, deep, high) standing against ``wall`` of the bedroom."""
    (w, d), (wide, deep, high) = ROOM, size
    at = along * ((w if wall in "NS" else d) - wide)
    box = {"N": (at, d - deep, at + wide, d), "S": (at, 0.0, at + wide, deep), "W": (0.0, at, deep, at + wide),
           "E": (w - deep, at, w, at + wide)}[wall]
    record["objects"].append({"objectId": key, "label": label, "labelKo": "장", "room": "BED", "box": list(box), "z": [0.0, high],
                              "wall": wall, "size": {"w": wide, "d": deep, "h": high}, "category": "furniture", "landmark": False,
                              "look": "grey steel", **more})
    return record


def _empty():
    record = _bedroom((0.0, 3.0, 1.0, 5.0))
    record["objects"] = []
    return record


def _pose(x, y, yaw, **more):
    return {"x": x, "y": y, "z": 1.5, "yaw": yaw, "hfov": 75.0, "pitch": 0.0, **more}


# --- which way furniture faces ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("wall,yaw,way", [("E", 0, "left"), ("E", 180, "right"), ("E", 90, "camera"), ("W", 0, "right"),
                                          ("W", 180, "left"), ("N", 0, "camera"), ("N", 90, "right"), ("S", 0, "away")])
def test_a_thing_faces_away_from_its_wall_whichever_way_the_camera_looks(wall, yaw, way):
    record = _with(_empty(), wall)
    assert wm.front_seen(record, record["objects"][0], _pose(2.0, 2.5, float(yaw)))["way"] == way


def test_the_face_toward_the_camera_is_said_to_be_plain_where_the_front_is_seen_from_its_edge():
    record = _with(_empty(), "E", along=0.9)
    near, across = (wm.front_words(record, record["objects"][0], p) for p in (_pose(3.2, 0.4, 0.0), _pose(0.8, 3.0, 45.0)))
    assert "faces the left of the picture" in near and "plain side, with no door, drawer or handle on it" in near
    assert "plain side" not in across


def test_two_pictures_of_one_room_never_give_a_thing_two_fronts():
    """The front is the same spot of the room in every picture: told left of the one camera it is right of the opposite one."""
    rng = random.Random(3)
    for _ in range(300):
        wall = rng.choice("NSEW")
        record = _with(_empty(), wall, along=rng.random(), size=(rng.uniform(0.5, 1.6), rng.uniform(0.3, 0.7), rng.uniform(0.8, 2.1)))
        thing, yaw = record["objects"][0], rng.uniform(0, 360)
        here, there = (wm.front_seen(record, thing, _pose(2.0, 2.5, y % 360)) for y in (yaw, yaw + 180))
        other = {"left": "right", "right": "left", "camera": "away", "away": "camera"}
        assert (here is None) == (there is None)
        if here:
            assert there["way"] == other[here["way"]]
            out = wm.front_way(record, thing)
            rx, ry = wm._right(yaw)
            if here["way"] in ("left", "right"):
                assert (out[0] * rx + out[1] * ry > 0) == (here["way"] == "right")


@pytest.mark.parametrize("change", [{"wall": "middle"}, {"wall": None}, {"category": "window"}, {"category": "light"},
                                    {"size": {"w": 1.0, "d": 0.5, "h": 0.5}}, {"box": [1.5, 2.0, 2.5, 2.5]}])
def test_nothing_is_said_where_no_front_is_known(change):
    record = _with(_empty(), "E")
    record["objects"][0].update(change)
    assert wm.front_seen(record, record["objects"][0], _pose(2.0, 2.5, 0.0)) is None
    assert wm.front_words(record, record["objects"][0], _pose(2.0, 2.5, 0.0)) == ""


def test_a_room_that_no_plan_made_is_told_as_before():
    record = {**_with(_empty(), "E"), "madeBy": "person"}
    assert wm.front_way(record, record["objects"][0]) is None and wm.square(record, {"view": {"items": []}}) == []


def _seen(record, yaw, at=(2.0, 1.0), size="MS"):
    """A frame of somebody standing in the room, its camera turned to ``yaw``."""
    plan = wm.shot_plan(record, _shot("MLS", "eye"), WIDE, None)
    pose = {**plan["camera"], **_pose(*at, float(yaw))}
    plan["camera"], plan["view"] = pose, wm.view(record, wm.pose_of(pose), {}, plan["doors"], WIDE)
    return plan


def test_the_request_says_it_and_the_check_asks_it():
    record = _with(_bedroom((0.0, 3.0, 1.0, 5.0)), "E", along=0.8)
    plan = _seen(record, 0.0)
    assert "chest" in {it["id"] for it in plan["view"]["items"]}
    line = next(x for x in rc3_frame_prompt.place_lines(record, plan, set(), set()) if x.startswith("- Tall Cabinet"))
    assert "Its front (doors, drawers or open side) faces the left of the picture" in line
    asked = [q for q in wm.plan_checks(record, plan) if "front of the Tall Cabinet" in q["question"]]
    assert len(asked) == 1 and asked[0]["severity"] == "hard" and "face the left of the picture" in asked[0]["question"]


def test_the_room_s_own_picture_is_asked_for_with_it():
    record = _with(_bedroom((0.0, 3.0, 1.0, 5.0)), "E", along=0.8)
    plan = rc3_posed_view.plan(record, "BED", _pose(2.0, 0.6, 0.0))
    inside = next(x for x in rc3_posed_view._things(record, plan)[0] if x.startswith("Tall Cabinet"))
    assert "faces the left of the picture" in inside


# --- straight along the wall --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", list(BEDS))
@pytest.mark.parametrize("size", ["CU", "MCU", "MS"])
def test_somebody_in_bed_seen_from_above_is_not_aslant_when_the_request_says_upright(name, size):
    box, way = BEDS[name]
    record = _bedroom(box, window=(1.2, 4.95, 2.8, 5.0))
    plan = wm.shot_plan(record, _shot(size, named={"pane": {"side": None, "first": False}, "bed": {"side": None, "first": True}}), WIDE, None)
    how = wm.lies(record, plan["placed"]["MOA"])
    assert plan["ok"] and abs(wm._lean(wm.pose_of(plan["camera"]), how, WIDE)) <= 20
    assert plan["camera"]["pitch"] <= -28  # still looking down on them


def test_the_bed_is_said_and_asked_to_stand_straight_along_its_wall():
    record = _bedroom((0.0, 3.0, 1.0, 5.0), wall="W")
    plan = wm.shot_plan(record, _shot(), WIDE, None)
    said = "\n".join(rc3_frame_prompt.place_lines(record, plan, set(), set()))
    assert "The Oak Bed stands straight along the wall, not turned in the room" in said
    asked = [q for q in wm.plan_checks(record, plan) if "stand straight along the wall" in q["question"]]
    assert len(asked) == 1 and asked[0]["severity"] == "soft" and asked[0]["expect"] == "yes"


def test_a_thing_that_stands_free_is_not_said_to_stand_along_a_wall():
    record = _bedroom((1.5, 1.5, 2.5, 3.5), wall="middle")
    plan = wm.shot_plan(record, _shot(), WIDE, None)
    assert "straight along the wall" not in "\n".join(rc3_frame_prompt.place_lines(record, plan, set(), set()))


# --- the camera moves, the room does not --------------------------------------------------------------------------------


def test_no_camera_changes_the_plan_or_where_anything_stands():
    """Owner, 2026-12-19: whatever the angle, size and lens, the record is the same before and after, and every thing is in
    the picture exactly where that one record, seen through that camera, puts it."""
    rng = random.Random(11)
    for _ in range(3):
        box, _way = rng.choice(list(BEDS.values()))
        record = _bedroom(box, window=(1.2, 4.95, 2.8, 5.0))
        wall = rng.choice("EWS")
        _with(record, wall, along=rng.random())
        before = copy.deepcopy(record)
        spots = set()
        for angle in ("high", "eye", "low", "overhead"):
            for size in ("CU", "MS"):
                plan = wm.shot_plan(record, _shot(size, angle, named={"pane": {"side": None, "first": False}}), WIDE, None)
                assert record == before
                if not plan["ok"]:
                    continue
                person = plan["placed"]["MOA"]
                spots.add((round(person["x"], 3), round(person["y"], 3)))
                pose = wm.pose_of(plan["camera"])
                for it in plan["view"]["items"]:
                    thing = next((o for o in before["objects"] if o["objectId"] == it["id"]), None)
                    if thing:
                        assert it["box"] == wm.screen_box(pose, wm._box_points(thing["box"], thing["z"], thing.get("corners")), WIDE)
        assert len(spots) <= 1  # nor does the one who lies in the bed


def test_every_request_says_so():
    record = _bedroom((0.0, 3.0, 1.0, 5.0))
    said = {angle: rc3_frame_prompt.place_lines(record, wm.shot_plan(record, _shot(angle=angle), WIDE, None), set(), set())[0]
            for angle in ("high", "eye", "low")}
    assert all(rc3_frame_prompt.FIXED_PLACE in x for x in said.values()) and len(set(said.values())) == 1


# --- the first picture is before the change -----------------------------------------------------------------------------


def _wakes(entry, *instructions, who="MOA", more=(), **shot):
    return {"shot_id": "S01_SH01", "entry_state": entry,
            "acting": [*({"actor_ref": who, "beat_id": f"B{i}", "instruction": t} for i, t in enumerate(instructions)), *more], **shot}


NAMES = {"MOA": "모아", "JUN": "준서"}


@pytest.mark.parametrize("entry,acting,change", [
    ("모아가 침대에 누워 눈을 번쩍 뜨고 있다.", "감고 있던 눈을 번쩍 뜬다.", "waking"),
    ("소파에 누운 모아가 멍하니 눈을 뜨고 있다.", "알람 소리에 천천히 잠에서 깨어난다.", "waking"),
    ("Moa lies on the sofa, eyes open.", "Opens her eyes as the kettle whistles.", "waking"),
    ("Moa is awake in her bunk.", "Wakes up with a start and grabs the rail.", "waking"),
    ("모아가 의자 앞에 서 있다.", "탁자를 짚고 벌떡 일어선다.", "standing_up"),
    ("Moa is standing by the bench.", "Gets up and brushes the snow off.", "standing_up"),
    ("모아가 벤치에 앉아 있다.", "다리에 힘이 풀려 털썩 주저앉는다.", "sitting_down"),
    ("잠든 모아의 얼굴.", "하품을 하다 스르르 잠든다.", "falling_asleep"),
])
def test_a_start_that_already_shows_the_change_is_found(entry, acting, change):
    found = rc4_start_state.found(_wakes(entry, acting), NAMES)
    assert [(f["who"], f["change"]) for f in found] == [("MOA", change)] and found[0]["said"] in entry


@pytest.mark.parametrize("entry,acting,change", [
    ("Moa lies with her eyes wide open.", "Snaps her closed eyes open.", "waking"),
    ("Moa lies in bed with open eyes.", "Her eyes flutter open.", "waking"),
    ("Moa is standing by the chair.", "Jumps to her feet.", "standing_up"),
    ("Moa is on her feet.", "Rises slowly from the chair.", "standing_up"),
    ("Moa is sitting on the bench.", "Drops onto the bench.", "sitting_down"),
    ("Moa is seated.", "Takes a seat slowly.", "sitting_down"),
])
def test_the_same_is_found_in_english(entry, acting, change):
    assert [f["change"] for f in rc4_start_state.found(_wakes(entry, acting), {"MOA": "Moa"})] == [change]


@pytest.mark.parametrize("entry,acting", [
    ("Moa has her eyes open.", "Opens her eyes wide in shock."),
    ("Moa lies with her eyes closed.", "Snaps her closed eyes open."),
    ("Moa stands at the counter.", "Drops the cup on the floor."),
    ("Moa is standing.", "Steam rises from the cup."),
    ("Moa is sitting on the bench.", "Jumps to her feet."),
    ("모아가 눈을 감고 누워 있다.", "감고 있던 눈을 번쩍 뜬다."),
    ("모아가 자고 있다.", "알람 소리에 잠에서 깨어난다."),
    ("모아가 눈을 크게 뜨고 문을 본다.", "눈을 크게 뜬 채 뒤로 물러선다."),
    ("모아가 눈을 뜨고 천장을 본다.", "눈을 뜨고 가만히 빗소리를 듣는다."),
    ("모아가 눈을 뜨고 앉아 있다.", "눈을 감았다 뜨며 숨을 고른다."),
    ("모아가 멍하니 눈을 뜨고 있다.", "눈을 깜빡이며 꿈에서 깨어났음을 안다."),
    ("모아가 서 있다.", "마당에서 먼지가 일어나고 모아가 기침한다."),
    ("모아가 의자에서 반쯤 일어선 채 굳어 있다.", "천천히 일어선다."),
    ("모아가 앉아 있다.", "벌떡 일어선다."),
    ("모아가 서 있다.", "앉았다 일어서며 무릎을 턴다."),
    ("모아가 앉아 있다.", "벌떡 일어섰다가 다시 주저앉는다."),
    ("Moa sits on the step.", "Stands up slowly."),
    ("모아가 서 있다.", "손을 흔든다."),
    ("", "감고 있던 눈을 뜬다."),
])
def test_a_start_before_the_change_is_left_alone(entry, acting):
    assert rc4_start_state.found(_wakes(entry, acting), NAMES) == []


JUN_LOOKS = {"actor_ref": "JUN", "beat_id": "B9", "instruction": "창밖을 본다."}


@pytest.mark.parametrize("entry,found", [
    ("모아는 침대에서 자고 있고, 준서는 눈을 크게 뜨고 지켜본다.", False),
    ("준서가 모아를 보고 있다. 모아는 이미 눈을 뜨고 있다.", True),
    ("침대에서 눈을 번쩍 뜬 모아를 준서가 내려다본다.", True),
    ("누군가 눈을 뜨고 있다.", False),
])
def test_with_two_people_only_the_one_who_wakes_is_meant(entry, found):
    assert bool(rc4_start_state.found(_wakes(entry, "감고 있던 눈을 뜬다.", more=[JUN_LOOKS]), NAMES)) is found


def test_two_people_of_one_name_or_of_none_are_never_guessed():
    shot = _wakes("모아는 눈을 뜨고 있다.", "감고 있던 눈을 뜬다.", more=[JUN_LOOKS])
    assert rc4_start_state.found(shot, {"MOA": "모아", "JUN": "어린 모아"}) == []
    assert rc4_start_state.found(shot, None) == []


def test_a_start_that_leaves_the_closed_eyes_out_is_asked_only_when_the_acting_names_them():
    assert rc4_start_state.found(_wakes("모아가 침대에 누워 있다.", "감고 있던 눈을 번쩍 뜬다."), NAMES)[0]["said"] == ""
    quiet = _wakes("모아가 침대에 누워 있다.", "알람 소리에 잠에서 깨어난다.")
    assert rc4_start_state.found(quiet, NAMES) == [] and rc4_start_state.found(quiet, NAMES, unsaid=True)


def test_the_editor_is_told_so_it_is_right_before_anybody_is_asked():
    shot = {**_wakes("모아가 누워 눈을 번쩍 뜨고 있다.", "감고 있던 눈을 번쩍 뜬다."), "primary_beat_ids": []}
    facts = [f for f in rc3_direction_editor.code_facts({"shots": [shot]}, {"scenes": []}, None, names=NAMES)
             if f["code"] == rc4_start_state.CODE]
    assert len(facts) == 1 and facts[0]["shot_id"] == "S01_SH01" and "모아" in facts[0]["detail"] and "눈을 감은 모습" in facts[0]["detail"]
    assert rc4_start_state.CODE not in [f["code"] for f in rc3_direction_editor.code_facts({"shots": [shot]}, {"scenes": []}, None)]
    assert rc4_shot_agreement.START_STATE in rc4_shot_agreement.CODES


@pytest.mark.parametrize("base", [direction_template(True, True, True), direction_editor_template(True)])
def test_the_rule_is_added_last_and_the_template_itself_stays_as_it_was(base):
    before = base.render()
    told = with_start(base)
    assert told.render() == before + "\n\n" + RC4_START_STATE_RULES and base.render() == before
    assert told.content_hash != base.content_hash and with_start(base) is told


@pytest.mark.parametrize("made", [with_start(direction_template(True, True, True)), with_start(direction_editor_template(True)),
                                  rc3_place_plan_blocks.direction(direction_template(True, True, True))])
def test_an_english_project_is_still_directed_in_english_with_a_switch_s_block(made):
    recorder = SimpleNamespace(output_language="en", job=object())
    sent = asyncio.run(rc3_calls.stage_template(recorder, made))
    assert sent.id == f"{made.id}_en" and rc3_language.language_lines_en(rc3_language.stage_of_block(made.render())) in sent.render()
    recorder.output_language = "ko"
    assert asyncio.run(rc3_calls.stage_template(recorder, made)) is made


def test_a_first_picture_with_closed_eyes_is_asked_for_and_checked_as_that():
    asleep = _wakes("모아가 눈을 감고 누워 있다.", "감고 있던 눈을 번쩍 뜬다.")
    assert rc4_start_state.starts_asleep(asleep) and rc3_step4_words.eyes_shut(asleep)
    assert not rc4_start_state.starts_asleep(_wakes("모아가 눈을 뜨고 있다.", "웃는다."))
    assert not rc4_start_state.starts_asleep({**asleep, "acting": [*asleep["acting"], JUN_LOOKS]})  # whose eyes is not said
    assert not rc4_start_state.starts_asleep(None)


def _lines(words, look=None, **more):
    spec = {"framing": {"size": "MS"}, "visibleCast": [{"name": "Moa", "entityId": "MOA", "side": "center", **more}], "props": []}
    return "\n".join(rc3_frame_prompt.who_lines(spec, {}, look=look, staging=None, performance="Moa: brows raised, eyes wide",
                                                looks_at={}, feelings={}, words=words))


def test_the_picture_of_somebody_about_to_wake_asks_for_closed_eyes_and_not_for_the_opened_ones():
    asleep, awake = _lines(_wakes("모아가 눈을 감고 누워 있다.", "감고 있던 눈을 번쩍 뜬다.")), _lines(_wakes("모아가 서 있다.", "놀란다."))
    assert "Eyes closed in this picture" in asleep and "eyes wide" not in asleep
    assert "Eyes closed" not in awake and "eyes wide" in awake
    assert "Eyes closed" not in _lines(_wakes("모아가 눈을 감고 누워 있다.", "눈을 뜬다."), faceHidden=True)


@pytest.mark.parametrize("entry, act", [("모아가 눈을 감고 누워 있다.", "감고 있던 눈을 번쩍 뜬다."),
                                       ("Moa lies on the bed, her eyes closed.", "Her eyes snap open.")])
def test_the_shape_and_colour_of_closed_eyes_are_not_asked_for(entry, act):
    look = "Moa: hair brown; eyes large, round with warm brown irises; eyebrows thin; face oval"
    asleep, awake = _lines(_wakes(entry, act), look), _lines(_wakes("모아가 서 있다.", "놀란다."), look)
    assert "irises" not in asleep and all(x in asleep for x in ("hair brown", "eyebrows thin", "oval"))
    assert "irises" in awake


def test_the_check_of_that_picture_asks_for_closed_eyes_and_the_clip_s_end_does_not(monkeypatch):
    shot = _wakes("모아가 눈을 감고 누워 있다.", "감고 있던 눈을 번쩍 뜬다.")
    doc = {"direction": {"shots": [shot]}}
    monkeypatch.setattr(rc4_approved_acting, "_names", lambda _d, _s: ["Moa"])
    monkeypatch.setattr(rc4_approved_acting.sg, "names_for_shot", lambda _d, _s: {"MOA": "Moa"})
    item = {"kind": "expression", "question": "Does Moa show wide eyes?", "severity": "hard"}
    first, later = (rc4_approved_acting.questions([item], doc, "S01_SH01", **k)[0]["question"] for k in ({"first": True}, {}))
    assert first == "Are Moa's eyes closed?" and "closed" not in later


# --- what the script leaves open comes out natural (owner, 2026-12-20) -----------------------------------------------------


@pytest.mark.parametrize("entry,acting,odd", [
    ("모아가 눈을 감고 누워 있고, 치켜든 오른손에는 랜턴이 쥐여 있다.", "감고 있던 눈을 뜬다.", True),
    ("모아가 누운 채 천장을 향해 뻗은 손에 컵을 쥐고 있다.", "감고 있던 눈을 번쩍 뜬다.", True),
    ("Moa lies asleep, a raised hand gripping a lantern.", "Her eyes flutter open.", True),
    ("모아가 눈을 감은 채 빈 오른손을 허공으로 뻗고 있다. 베개 옆에는 랜턴이 놓여 있다.", "감고 있던 눈을 뜬다.", False),
    ("모아가 인형을 안고 잠든 채 누워 있다.", "감고 있던 눈을 뜬다.", False),
    ("모아가 책을 든 채 의자에서 잠들어 있다.", "감고 있던 눈을 뜬다.", False),
    ("모아가 랜턴을 치켜들고 서 있다.", "앞으로 걷는다.", False),
    ("Moa holds the lantern up high.", "Looks around.", False),
])
def test_a_sleeper_who_holds_something_up_is_put_right_before_anybody_is_asked(entry, acting, odd):
    shot = {**_wakes(entry, acting), "primary_beat_ids": []}
    assert rc4_start_state.holds_asleep(shot) == ("MOA" if odd else None)
    for english in (False, True):
        told = [f["detail"] for f in rc4_start_state.facts({"shots": [shot]}, NAMES, english) if f["code"] == rc4_start_state.HELD]
        assert len(told) == int(odd) and all("모아" in d for d in told)


def test_two_people_are_never_guessed_about():
    assert rc4_start_state.holds_asleep(_wakes("모아가 눈을 감고 컵을 치켜들고 있다.", "눈을 뜬다.", more=[JUN_LOOKS])) is None


def test_directing_is_told_to_fill_in_what_the_script_leaves_open():
    assert "대본이 말하지 않은 것은 실제처럼 채운다" in RC4_START_STATE_RULES and "대본에 적힌 사건, 순서, 대사는 그대로 둔다" in RC4_START_STATE_RULES


def test_the_check_looks_once_as_a_viewer_and_only_notes_it():
    asked = rc3_visual_qa.with_natural([{"id": "q1", "kind": "text"}])
    assert [i["id"] for i in asked] == ["q1", "q2"] and asked[1]["severity"] == rc3_visual_qa.SOFT and asked[1]["expect"] == "no"
    assert rc3_visual_qa.impact_of(asked[1]) == (rc3_visual_qa.PICTURE, rc3_visual_qa.MAJOR)
