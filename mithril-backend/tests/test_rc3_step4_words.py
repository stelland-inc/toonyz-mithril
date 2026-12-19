"""Step 5 asks for its pictures in the approved Direction's own words (owner, 2026-12-19): ``rc3_step4_words``, and what
the request, the camera and the gate do with them. Invented data only. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.config import get_settings
from app.core import rc3_camera_side as cs
from app.core import rc3_frame_prompt as fp
from app.core import rc3_scene_graph as sg
from app.core import rc3_step4_words as sw
from app.core import rc3_world_model as wm
from app.services import rc3_world_model as world_service
from app.services import rc4_cast_gate as gate_service
from tests.test_rc3_frame_prompt import _compile, _plan, _record, _spec

RECORD = {
    "objects": [{"objectId": "bed", "label": "Single Bed", "labelKo": "싱글 침대"},
                {"objectId": "east", "label": "East Window", "labelKo": "동쪽 창문"},
                {"objectId": "hallwin", "label": "Corridor Window", "labelKo": "복도 창문"},
                {"objectId": "plate", "label": "Unit Number Plate", "labelKo": "호실 번호판"}],
    "openings": [{"openingId": "front", "kind": "door", "label": "Front Door", "labelKo": "자취방 현관문"}]}


def names(entry="", composition=""):
    return sw.named({"entry_state": entry, "composition": composition}, RECORD)


# --- what the words name --------------------------------------------------------------------------------------------


def test_things_are_found_by_their_step_3_names():
    assert set(names("배경으로 침대와 동쪽 창문에서 들어오는 빛이 보인다.")) == {"bed", "east"}
    assert set(names("문 옆 벽에 호수판이 붙어 있고, 뒤편으로 복도 창문이 보인다.")) == {"plate", "hallwin"}
    assert set(names("She sits on the single bed.")) == {"bed"}
    assert names("창문으로 빛이 든다.") == {}  # two windows: which one is not said
    assert names() == {} and sw.named(None, RECORD) == {}


def test_the_first_picture_counts_more_than_the_framing_of_the_whole_shot():
    found = names("침대가 보인다.", "화면 왼쪽에 현관문을 두고, 오른쪽 벽의 침대가 보인다.")
    assert found["bed"]["first"] is True and found["front"] == {"side": "left", "first": False}


def test_a_side_is_one_of_the_picture_and_not_of_the_room():
    assert names("오른쪽 벽의 침대가 보인다.")["bed"]["side"] is None
    assert names("The bed stands on the left of the frame.")["bed"]["side"] == "left"


@pytest.mark.parametrize("entry,staged,now", [
    ("나린이 현관문을 바깥 복도 쪽으로 밀어 열며 내딛는 순간.", {"d": "closed"}, {"d": "open"}),
    ("굳게 닫힌 현관문 안쪽에 선 나린.", {"d": "closed"}, {"d": "closed"}),
    ("나린이 현관문을 밀어 열며 내딛는 순간.", {"d": "ajar"}, {"d": "ajar"}),
    ("나린이 서 있다.", {"d": "closed"}, {"d": "closed"}),
])
def test_a_door_the_first_words_open_is_open(entry, staged, now):
    assert sw.doors({"entry_state": entry}, RECORD, staged) == now


def test_touch_shut_eyes_and_hands():
    assert sw.touching({"entry_state": "은호가 나린을 꼭 끌어안고 있다."}) and sw.touching({"entry_state": "He hugs her."})
    assert not sw.touching({"entry_state": "두 사람이 마주 서 있다."}) and not sw.touching(None)
    assert sw.eyes_shut({"entry_state": "나린이 눈을 감고 있다."}) and not sw.eyes_shut({"entry_state": "눈을 크게 뜬다."})
    assert sw.hands_shown({"composition": "하단에 오른손 끝만 걸린다."}) and not sw.hands_shown({"composition": "얼굴만."})


# --- who and what is in the shot -------------------------------------------------------------------------------------

DOC = {"assets": [{"asset_id": "ITEM:PHONE", "description": "Mina's phone"}],
       "direction": {"shots": [
           {"shot_id": "A", "entry_state": "미나가 걷는다.", "asset_ids": ["CHAR:MINA", "CHAR:JOON", "BG:FLAT"]},
           {"shot_id": "B", "entry_state": "미나가 phone을 든다.", "asset_ids": ["CHAR:MINA"]},
           {"shot_id": "C", "entry_state": "미나.", "asset_ids": ["ITEM:PHONE"]},
           {"shot_id": "D", "asset_ids": []}]}}
HELD = {"props": [{"entityId": "PHONE", "heldBy": "MINA", "description": "Mina's phone"},
                  {"entityId": "BAG", "heldBy": "MINA", "description": "bag"}]}


def test_the_frame_gets_back_whom_the_storyboard_left_out():
    frame = {"shot_id": "A", "asset_ids": ["CHAR:MINA", "ITEM:X"]}
    assert sw.as_directed(DOC, frame)["asset_ids"] == ["CHAR:MINA", "ITEM:X", "CHAR:JOON", "BG:FLAT"]
    assert frame["asset_ids"] == ["CHAR:MINA", "ITEM:X"]
    whole = {"shot_id": "B", "asset_ids": ["CHAR:MINA"]}
    assert sw.as_directed(DOC, whole) is whole and sw.as_directed(None, whole) is whole


@pytest.mark.parametrize("shot_id,left", [("A", ["BAG"]), ("B", ["PHONE", "BAG"]), ("C", ["PHONE", "BAG"]), ("D", ["PHONE", "BAG"])])
def test_an_object_the_direction_neither_lists_nor_names_is_in_no_hand(shot_id, left):
    """Only a Step 3 object: the bag has no card, and a shot without words (D) is left as staging has it."""
    assert [p["entityId"] for p in sw.directed_spec(DOC, shot_id, HELD)["props"]] == left


def test_a_close_two_shot_keeps_both_people():
    graph = {"scene": {"shots": [{"shot_id": "A", "camera": {"size": "CU", "toward": "J"},
                                  "in_frame": [{"entity_id": "M"}, {"entity_id": "J"}]}]}}
    state = {"characters": {"M": {"present": True}, "J": {"present": True}}}
    cast = lambda g: [i["entity_id"] for i in sg.first_frame_cast(state, g["scene"]["shots"][0])]  # noqa: E731
    doc = {"direction": {"shots": [{"shot_id": "A", "composition": "클로즈업 투샷."}, {"shot_id": "B", "composition": "원샷."}]}}
    read = cs.with_stands(doc)
    assert read[cs.TWO_SHOTS] == ["A"] and cs.TWO_SHOTS not in doc and cs.with_stands(read) is read
    assert cast(graph) == ["J"]
    assert cast(sg.with_stands(graph, {}, read[cs.TWO_SHOTS])) == ["M", "J"]
    assert sg.with_stands(graph, {}, ["B"]) is graph


# --- the request -----------------------------------------------------------------------------------------------------

WORDS = {"shot_id": "A", "entry_state": "나린이 책상 앞에 서 있다.", "composition": "미디엄 샷.", "focus": "나린의 얼굴."}


def test_what_happens_is_the_directions_own_words_and_not_the_retelling():
    made = _compile("Narin dances on the roof.", words=WORDS)
    assert "WHAT HAPPENS (the approved direction, word for word" in made["text"]
    assert "“나린이 책상 앞에 서 있다.”" in made["text"] and "“미디엄 샷. 나린의 얼굴.”" in made["text"]
    assert "roof" not in made["text"]
    assert made["removed"] == [{"text": "Narin dances on the roof.", "why": "direction"}]
    assert "eyes glaring" in made["text"] and "cream cardigan" in made["text"]  # who she is and feels stays


def test_without_words_the_storyboards_text_is_sent_as_before():
    assert _compile("Narin holds her phone.", words={"shot_id": "A"})["text"] == _compile("Narin holds her phone.")["text"]


def test_the_persons_own_sentence_still_wins_over_the_direction():
    made = _compile("Narin waits. She holds a red cup.", words=WORDS, own=["She holds a red cup."])["text"]
    assert "ASKED FOR THIS PICTURE (these words win over any line above): She holds a red cup." in made


def test_what_the_words_name_and_the_camera_does_not_see_is_said_to_be_left_out():
    record = _record(labelKo="현관문")
    words = {**WORDS, "entry_state": "나린이 현관문 앞에 서 있다."}
    made = _compile(words=words, record=record, plan=_plan(record))["text"]  # the camera has the door behind it
    assert "out of this camera's view, so leave it out: Front Door." in made
    assert not fp.conflicts(spec=_spec(), record=record, plan=_plan(record), text=made)


def test_shut_eyes_have_no_look_in_them():
    made = _compile(words={**WORDS, "entry_state": "나린이 눈을 감고 누워 있다."})["text"]
    assert "Expression" not in made and "눈을 감고" in made


def test_a_hand_the_framing_names_is_not_cut_away():
    spec = {**_spec("CU"), "props": [{"entityId": "P", "heldBy": "C_NARIN", "description": "a phone"}]}
    plain, hands = (_compile(words={**WORDS, "composition": c}, spec=spec)["text"] for c in ("얼굴만.", "오른손 끝만 걸린다."))
    assert "no chest, hands or legs" in plain and "In hand" not in plain
    assert "no chest, hands or legs" not in hands and "In hand: a phone." in hands


# --- where the camera and the people stand, as the words say it (owner, 2026-12-19: the limits of the 14 prompts) -------


@pytest.mark.parametrize("entry,composition,says", [
    ("현관 문턱에 멍하니 서 있는 나린 앞으로 은호가 다가온다.", "", {"doorway": True}),
    ("나린이 현관문을 밀어 열며 한 발자국을 내딛는 순간.", "", {"doorway": True}),
    ("She stands in the doorway.", "", {"doorway": True}),
    ("현관 바닥과 문턱을 바닥 높이에서 비춘 근접 화면.", "왼쪽에서 닫혀 오는 문짝 하단.", {"floor": True, "leafFrom": "left"}),
    ("A floor-level view.", "The door is closing in from the right.", {"floor": True, "leafFrom": "right"}),
    ("나린이 문턱을 바라본다.", "문턱에서 마주 선 두 사람.", {}),  # the framing tells the whole shot, not where it starts
    ("나린이 바닥에 앉아 있다.", "눈높이 미디엄 샷.", {}),
])
def test_the_words_say_where_the_camera_and_the_people_stand(entry, composition, says):
    assert sw.camera_hints({"entry_state": entry, "composition": composition}) == says


def test_both_faces_are_asked_for_only_when_said():
    assert sw.both_faces({"composition": "두 사람의 키 차이와 얼굴 표정이 동시에 잘 보이게 구성한다."})
    assert sw.both_faces({"focus": "Both faces are in sharp focus."})
    assert not sw.both_faces({"composition": "나린의 얼굴에 초점을 맞춘다."}) and not sw.both_faces(None)


def test_two_walls_named_are_the_sides_of_the_picture():
    found = names("오른쪽 벽의 침대 앞에 나린이 있다. 왼쪽 벽의 복도 창문이 배경에 보인다.")
    assert (found["bed"]["side"], found["hallwin"]["side"]) == ("right", "left")


def test_light_through_a_window_does_not_need_the_window():
    assert names("동쪽 창문에서 들어온 아침 햇살이 밝다.")["east"]["first"] is False
    assert names("뒤편으로 동쪽 창문이 보인다.")["east"]["first"] is True


def _pair(**over):
    from tests.test_rc3_place_plan import world

    record, _ = world()
    door = next(o for o in record["openings"] if o["kind"] == "door")
    people = [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"},
              {"entityId": "CE", "name": "Eunho", "zone": "corridor_by_front", "posture": "standing"}]
    return record, door, {"shotId": "S", "camera": {"size": "MS", "angle": "eye", "toward": door["openingId"]},
                          "doors": {door["openingId"]: "open"}, "doorZones": {}, "people": people,
                          "inFrame": [{"entity_id": "CN", "screen": "left", "depth": "mid"},
                                      {"entity_id": "CE", "screen": "right", "depth": "mid"}], **over}


def test_whoever_steps_over_the_threshold_stands_in_the_open_doorway():
    record, door, inputs = _pair()
    plain, stepped = wm.shot_plan(record, inputs), wm.shot_plan(record, {**inputs, "doorway": True})
    middle = [sum(p[k] for p in door["span"]) / 2 for k in (0, 1)]

    def off(plan):
        me = plan["placed"]["CN"]
        return ((me["x"] - middle[0]) ** 2 + (me["y"] - middle[1]) ** 2) ** 0.5

    assert off(plain) > 0.5 and off(stepped) == pytest.approx(wm.DOORWAY_STEP, abs=0.01)
    assert stepped["inDoorway"]["entityId"] == "CN" and "inDoorway" not in plain
    line = " ".join(wm.people_lines(record, stepped))
    assert "Narin stands in the open doorway of the" in line and "Eunho right in front" in line
    assert not any("hinged on its" in q["question"] for q in stepped["questions"])  # seen along the wall: no plain answer
    closed = wm.shot_plan(record, {**inputs, "doorway": True, "doors": {door["openingId"]: "closed"}})
    assert "inDoorway" not in closed  # nobody stands in a door that is shut


def test_a_floor_level_camera_is_on_the_floor_and_sees_the_leaf_come_from_the_side_said():
    record, door, inputs = _pair()
    inputs = {**inputs, "camera": {**inputs["camera"], "size": "ECU", "angle": "low"}, "doors": {door["openingId"]: "ajar"},
              "inFrame": inputs["inFrame"][1:], "floor": True}
    rooms = {}
    for side in ("left", "right"):
        plan = wm.shot_plan(record, {**inputs, "leafFrom": side})
        assert plan["camera"]["z"] == wm.FLOOR_Z and plan["guide"] is True
        words = wm.door_words(record, door, wm.pose_of(plan["camera"]), plan["camera"]["room"])
        assert f"{wm.HINGED} {side} edge" in words
        rooms[side] = plan["camera"]["room"]
    assert rooms["left"] != rooms["right"]


def test_the_floor_camera_is_told_in_words_too():
    record = _record()
    plan = {**_plan(record), "floor": True}
    made = _compile(words=WORDS, record=record, plan=plan, angle="CAMERA ANGLE: a high angle, looking down about 9°.")["text"]
    assert "The camera is at floor height" in made and "high angle" not in made


def test_a_floor_cameras_close_up_ends_below_the_handle():
    from app.core import rc3_frame_prompt as fp

    door = {"label": "Front Door", "span": [[1.0, 0.0], [2.0, 0.0]]}
    low = {"camera": {"x": 1.5, "y": 0.8, "z": 0.12, "hfov": 50.0, "pitch": 0.0}}
    said = fp._low_frame({}, low, door)
    assert "30 cm" in said and "Front Door" in said and "shoes" in said
    assert fp._low_frame({}, {"camera": {**low["camera"], "y": 3.5}}, door) == ""  # from far off the door shows higher up
    assert fp._low_frame({}, low, {"label": "Window"}) == ""


def test_a_wider_lens_shows_what_the_words_name_and_never_loses_the_person():
    from tests.test_rc3_place_plan import HOME, world

    record, _ = world()
    inputs = {"shotId": "S", "camera": {"size": "MLS", "angle": "eye", "toward": "CN"}, "doors": {"op_1": "closed"},
              "inFrame": [{"entity_id": "CN", "screen": "center", "depth": "mid"}], "doorZones": {},
              "people": [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"}]}
    every = {o["objectId"]: {"side": None, "first": True} for o in record["objects"] if o["room"] == HOME}
    plain, wide = wm.shot_plan(record, inputs), wm.shot_plan(record, {**inputs, "named": every})
    count = [len({it["id"] for it in p["view"]["items"]} & set(every)) for p in (plain, wide)]
    assert count[1] > count[0] and "CN" in {it["id"] for it in wide["view"]["items"]}
    assert wide["camera"]["hfov"] <= wm.MAX_HFOV


def test_a_look_is_said_once_and_loses_no_fact():
    assert fp._look_words("hair colour dark brown; eyes large, round brown eyes; face soft oval face; skin pale; build tall; "
                          "age about 21 years old; hairstyle neat straight hair", "MLS") == \
        "dark brown hair; neat straight hair; large, round brown eyes; soft oval face; skin pale; tall; about 21 years old"


# --- the camera, the check and the gate ------------------------------------------------------------------------------


def test_the_camera_turns_to_what_the_first_words_name():
    from tests.test_rc3_place_plan import HOME, world

    record, _ = world()
    inputs = {"shotId": "S", "camera": {"size": "MS", "angle": "eye", "toward": "CN"}, "doors": {"op_1": "closed"},
              "inFrame": [{"entity_id": "CN", "screen": "center", "depth": "mid"}], "doorZones": {},
              "people": [{"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing"}]}

    def seen(named):
        plan = wm.shot_plan(record, {**inputs, "named": named}, 16 / 9)
        items = {it["id"]: it["box"]["uc"] for it in plan["view"]["items"]}
        assert plan["ok"] and "CN" in items  # never at the price of the person
        return items

    plain = seen({})
    things = [o["objectId"] for o in record["objects"] if o["room"] == HOME]
    hidden = [k for k in things if k not in plain]
    assert hidden == ["bed", "desk"]
    assert [k for k in hidden if k in seen({k: {"side": None, "first": True}})] == hidden


def test_the_check_does_not_stand_a_hug_apart_nor_ask_for_a_phone_nobody_holds():
    hug = {"entry_state": "은호가 나린을 끌어안고 있다."}
    apart = [{"kind": "story", "severity": "soft", "question": "Do A and B stand close to each other (about 0.9 m apart)?"}]
    items = [{"kind": "holding", "question": "Is Narin holding Narin's phone?"}, {"kind": "cast", "question": "Is Narin visible?"}]
    asked = world_service.qa_items(copy.deepcopy(items), apart, ["Narin's phone"], hug)
    assert [i["question"] for i in asked] == ["Is Narin visible?"]
    assert len(world_service.qa_items(copy.deepcopy(items), apart, None, None)) == 3


def test_the_gate_checks_whom_the_request_shows(monkeypatch):
    settings = get_settings()
    frames = {"A": {"asset_ids": ["CHAR:MINA"]}}
    monkeypatch.setattr(settings, "rc3_place_plan_enabled", True)
    assert gate_service._frames(DOC, frames)["A"]["asset_ids"] == ["CHAR:MINA", "CHAR:JOON", "BG:FLAT"]
    monkeypatch.setattr(settings, "rc3_place_plan_enabled", False)
    assert gate_service._frames(DOC, frames) is frames


# --- how tall people are in the sketch -------------------------------------------------------------------------------


@pytest.mark.parametrize("build,age,gender,about", [
    ("petite height with a slim build", "about 21 years old", "female", 1.56),
    ("tall with broad shoulders", "about 21 years old", "male", 1.83),
    ("small, slight frame of a young girl", "about 8 years old", "female", 1.28),
    ("slim build", "about 30 years old", "male", None),  # nothing said of the height
    ("", "", "", None),
    ("큰 키와 넓은 어깨", "약 21세", "남성", 1.83),
])
def test_about_how_tall_the_cards_words_make_someone(build, age, gender, about):
    from app.core import rc3_place_plan

    assert rc3_place_plan.height_from_words(build, age, gender) == about


def test_a_height_from_words_moves_the_sketch_and_is_never_told():
    record, _, inputs = _pair()
    record = {**record, "cast": [{"entityId": "CN", "height": 1.56, "guess": True}, {"entityId": "CE", "height": 1.83, "guess": True}]}
    plan = wm.shot_plan(record, inputs)
    assert (plan["placed"]["CN"]["top"], plan["placed"]["CE"]["top"]) == (1.56, 1.83)
    told = " ".join([*plan["scale"], *(f"{q['question']} {q['correction']}" for q in plan["questions"])])
    assert "1.56" not in told and "1.83" not in told
    known = wm.shot_plan({**record, "cast": [{k: v for k, v in c.items() if k != "guess"} for c in record["cast"]]}, inputs)
    assert "clearly taller" in " ".join(q["question"] for q in known["questions"])


@pytest.mark.asyncio
async def test_every_reader_of_a_place_gets_its_people(monkeypatch):
    """A card with a height in centimetres used to break the plan: the people came as a dict where a list is read."""
    from app.services import rc3_place_plan as places

    record, _, inputs = _pair()
    record = {**record, "cast": [{"entityId": "CN", "height": 1.5, "name": "Narin"}]}

    async def now(project_id, words=False):
        return {"CN": {"height": 1.7, "guess": True}, "CE": {"height": 1.85, "name": "Eunho"}}

    class Runs:
        async def get_world_record(self, project_id, place):
            return record

    monkeypatch.setattr(places, "cast_of", now)
    monkeypatch.setattr(get_settings(), "rc3_place_plan_enabled", True)
    found = await world_service.record_for(Runs(), "p", ["BG:HOME"])
    assert wm.validate(found) == [] and wm.shot_plan(found, inputs)["ok"]
    assert {c["entityId"]: c["height"] for c in found["cast"]} == {"CN": 1.5, "CE": 1.85}  # a known height is not guessed over


def test_no_camera_stands_inside_the_furniture():
    record, _, inputs = _pair()
    for size in ("CU", "MS", "MLS"):
        for angle in ("low", "eye", "high"):
            for who in ("CN", "CE"):
                plan = wm.shot_plan(record, {**inputs, "camera": {"size": size, "angle": angle, "toward": who}})
                cam = plan["camera"]
                assert wm.in_a_thing(record, (cam["x"], cam["y"], cam["z"])) is None, (size, angle, who)
    bed = next(o for o in record["objects"] if o["objectId"] == "bed")
    x, y = (bed["box"][0] + bed["box"][2]) / 2, (bed["box"][1] + bed["box"][3]) / 2
    assert wm.in_a_thing(record, (x, y, 0.3)) == "bed" and wm.in_a_thing(record, (x, y, 1.6)) is None  # over it is fine


def test_a_low_camera_on_two_people_keeps_both_faces():
    record, _, inputs = _pair()
    plan = wm.shot_plan(record, {**inputs, "camera": {"size": "CU", "angle": "low", "toward": "CE"}})
    faces = {k: wm.project(plan["camera"], (p["x"], p["y"], p["top"] * wm.EYE_FRACTION), 16 / 9) for k, p in plan["placed"].items()}
    assert set(faces) == {"CN", "CE"} and all(f and 0.06 < f[1] < 0.94 for f in faces.values()), faces
    assert plan["camera"]["pitch"] > 0  # still from below


def test_a_low_camera_beside_a_counter_is_lifted_over_it():
    record, _, inputs = _pair()
    inputs = {**inputs, "camera": {"size": "CU", "angle": "low", "toward": "CE"}}
    cam = wm.shot_plan(record, inputs)["camera"]
    box = [cam["x"] - 0.1, cam["y"] - 0.1, cam["x"] + 0.1, cam["y"] + 0.1]
    counter = {"objectId": "counter", "label": "Counter", "room": cam["room"], "box": box, "z": [0.0, 0.85], "category": "furniture"}
    moved = wm.shot_plan({**record, "objects": [*record["objects"], counter]}, inputs)["camera"]
    assert wm.in_a_thing({"objects": [counter]}, (moved["x"], moved["y"], moved["z"])) is None and moved["pitch"] > 0


# --- a side said right before the thing (2026-12-20) ----------------------------------------------------------------


@pytest.mark.parametrize("words,side", [
    ("오른쪽 침대 옆에 미나가 서 있다.", "right"), ("오른편 침대 앞 역광 속에서 실루엣이 흔들린다.", "right"),
    ("왼편 침대가 어둡게 잠긴다.", "left"), ("오른쪽 벽의 침대가 보인다.", None), ("침대가 보인다.", None),
])
def test_a_side_right_before_the_thing_is_its_side(words, side):
    assert names(composition=words)["bed"]["side"] == side
