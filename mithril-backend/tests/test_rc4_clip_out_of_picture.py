"""Research of the clip text 2026-12-30 (``rc4_clip_out_of_picture_enabled``): a clip that uncovers nothing its first picture
leaves out is not told of it by name. In 3-4 the video model drew the door behind the camera into the room. Which clips
those are was put right after the independent review of PR #1218 (H1: a door that opens, M1: edited camera words) and of
its second review (N2: a door that only the acting words open). Offline, $0."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.core import rc3_frame_prompt, rc4_doorway_words
from app.core import rc3_world_model as wm
from app.core import rc4_clip_review_words as rw
from app.core import rc4_clip_story as cs
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc4_clip_story import INSIDE, _clip_env, _does, _place, doc, shot

GONE = f"{rc3_frame_prompt.NOT_DRAWN}Medicine Cabinet, Bed Lamp."
AWAY = "- The Ward Door is out of this camera's view, so not drawn; should any of it show after all, it is open."  # from approved positions
BEHIND = "- Side Table: wholly behind Mira from here, so not drawn."
PLACE = ("PLACE: ward. The place is the same in every picture.\n- Iron Bed, on the left and low.\n"
         f"{BEHIND}\n{GONE}\n- Other walls are plain: no door, window or furniture.")
PICTURE = f"SHOT: wide.\n\n{PLACE}\n\nLIGHT: dusk."
BEYOND = "what stands there is"
MOVES = ("static", "pan", "tilt", "dolly_in", "dolly_out", "track", "handheld")  # rc3_staging.schema.json


def _scene(direction):
    return next(iter(direction["sceneGraphs"].values()))["graph"]["scene"]


# in the ward's doorway, looking out through it; the hall fills its picture
DOORWAY = {**INSIDE, "y": 0.15}
WORDS = {"stays": "카메라를 고정한다.", "closer": "카메라가 천천히 다가간다.", "away": "카메라가 뒤로 물러나며 방 전체를 보여준다.",
         "away_en": "The camera pulls back slowly to show the whole room."}


def _told(move="dolly_in", door="open", events=(), words=None, **said):
    d, record = doc({**shot(entry="She waits."), "camera_movement": words, **said}, door=door), _place()
    record["madeBy"] = wm.PLANNED  # only a planned place tells whether a camera is in a doorway
    scene = _scene(d)
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["shots"][0]["events"] = [{**e, "target": oid} for e in events]
    scene["shots"][0]["camera"] = {**(scene["shots"][0].get("camera") or {}), "move": move}
    record["openings"][0]["openingId"] = oid
    record["objects"] = [{"label": "Water Cooler", "room": "hall"}]
    return d, record


def _nothing_new(camera=INSIDE, **told):
    return rw.nothing_new_in_view(*(lambda d, record: (d, "SH1", record, camera))(*_told(**told)))


@pytest.mark.parametrize("move", [*MOVES, None, "crane_up"])
def test_only_a_camera_that_stays_or_comes_closer_uncovers_nothing(move):
    assert _nothing_new(DOORWAY, move=move) is (move in ("static", "dolly_in"))


def test_a_camera_that_comes_closer_does_so_from_within_the_doorway():
    """From further off it sees more of the room beyond as it comes (review H1, the lesser form: 3-8)."""
    assert _nothing_new(DOORWAY, move="dolly_in") and not _nothing_new(INSIDE, move="dolly_in")
    assert _nothing_new(INSIDE, move="static")
    assert not _nothing_new(DOORWAY, move="dolly_in", door="closed") and _nothing_new(DOORWAY, move="static", door="closed")


@pytest.mark.parametrize("camera", [INSIDE, DOORWAY])
@pytest.mark.parametrize("door,events", [
    ("closed", [_does("open")]), ("ajar", [_does("open")]), ("closed", [_does("open", to="ajar")]),
    ("closed", [_does("open"), _does("close")])])  # shut again before the shot ends
def test_a_door_that_is_opened_uncovers_what_is_behind_it(camera, door, events):
    assert not _nothing_new(camera, move="static", door=door, events=events)


def test_a_door_that_is_shut_uncovers_nothing():
    assert _nothing_new(move="static", events=[_does("close")])
    assert _nothing_new(move="static", events=[_does("close", to="ajar")]) and _nothing_new(move="static", door="ajar")


@pytest.mark.parametrize("words,camera,kept", [
    ("stays", INSIDE, True), ("closer", INSIDE, False), ("closer", DOORWAY, True), ("away", INSIDE, False),
    ("away", DOORWAY, False), ("away_en", DOORWAY, False)])
def test_the_camera_words_the_clip_is_sent_count_too(words, camera, kept):
    """A person edits the words, not the staging, which still says "static" (review M1)."""
    assert _nothing_new(camera, move="static", words=WORDS[words]) is kept


OPENED = [
    "문을 활짝 연다.", "현관문이 천천히 열린다", "나린이 현관문을 열고 나간다", "문이 벌컥 열리며 바람이 들어온다", "문손잡이를 돌려 천천히 연다", "미닫이를 드르륵 연다", "문을 열어젖힌다",
    "문을 밀치고 나온다", "문을 박차고 뛰어든다", "문을 살짝 열어 밖을 내다본다", "문이 열린 순간 숨을 멈춘다", "문을 열려고 손잡이를 당긴다", "문 앞에 선다. 잠시 망설이다 연다",
    "닫힌 문이 서서히 벌어진다", "엘리베이터 문이 열린다", "나린이 문 열며 웃는다", "문을 열기 시작한다", "Mira opens the door wide and looks out.",
    "She pushes the door open", "The door swings open", "The door slowly opens", "He is opening the front door",
    "She reaches out to open the door", "The elevator doors open", "The door flies open and he steps in",
    "She pulls the heavy steel door", "The door begins to open", "He opens his mouth, then opens the door",
    "She throws open the door", "The gate creaks open", "She slides the door open",
    "She turns the handle and the door opens", "미나가 욕실 문을 벌컥 열더니 안으로 들어간다", "철문이 삐걱거리며 열리고 빛이 새어 든다", "방문을 조심스레 당겨 연다",
    "준호가 문고리를 잡아 돌리고 문을 민다", "문이 활짝 열렸다", "대문을 두 손으로 밀어 연다", "자동문이 스르르 열린다", "현관을 열자 찬바람이 분다", "문을 반쯤 열고 고개를 내민다",
    "나린은 문을 연 뒤 한 발 물러선다", "교실 뒷문이 드르륵 열리는 소리", "그는 문을 발로 걷어차 연다", "눈을 감았다가 문을 연다", "The front door creaks as it opens",
    "Someone opens it from the other side of the door", "He yanks open the heavy door", "Slowly, the door opens inward",
    "The man kicks the door in", "She unlocks the door and opens it", "She cracks the door open an inch",
    "The sliding doors part", "He lets the door swing open", "Jun opened the door and froze",
    "With one hand she eases the door open", "The door bursts open", "The door is pushed open from outside",
    "The door is opened by a stranger", "They open the door", "She closes her eyes and opens the door",
    "She opens up the gate", "The door is thrown open", "문을 열 때 경첩이 운다", "그가 문을 열도록 옆으로 비켜선다", "은호가 먼저 현관문을 열어 준다",
    "뒷문이 덜컥 열려 모두 돌아본다", "옥상 철문을 어깨로 밀고 나선다", "She opened the bedroom door a little", "Doors slide apart in front of him",
    "He turns the knob, pushing the door inward", "The hatch opens above them", "Someone is opening the door",
]
NOT_OPENED = [
    "열린 문 너머로 본다", "문이 열려 있다", "활짝 열린 현관문 앞에 서 있다", "문을 열어 둔 채 서 있다", "문을 연 채 멈춘다", "문이 열리지 않는다", "문을 열지 못한다", "문 앞에서 입을 연다",
    "현관문을 보던 눈동자가 크게 열린다", "눈동자가 문득 크게 열린다.", "문 앞에서 가방을 열어 열쇠를 찾는다", "현관문을 힘껏 밀어 닫으려 한다.",
    "닫혀 오는 문틈 사이로 오른발을 재빨리 밀어 넣어 문이 닫히지 못하게 단단히 버틴다.", "창문을 연다", "문을 닫는다", "문 앞에서 말문을 연다", "문에서 손을 떼고 재빨리 휴대폰을 꺼낸다",
    "질문을 던지며 눈을 연다", "She stands by the open door", "The door stands open", "The door is open", "She holds the door open",
    "Her eyes open wide", "She looks at the door and opens her mouth", "She opens her bag beside the door",
    "The door does not open", "She never opens the door", "She pushes the door shut", "He closes the door",
    "She stands in the door opening", "the half-opened door", "She opens the window near the door",
    "With his mouth open he stares at the door", "Mira pulls the door closed", "열린 현관문 문턱에 선다", "반쯤 열린 문틈으로 빛이 든다",
    "문이 활짝 열린 채 바람에 흔들린다", "문은 여전히 열려 있고 그는 움직이지 않는다", "문을 등지고 서서 편지를 연다", "문 옆에서 우산을 펼친다", "문이 굳게 닫혀 있다", "문을 두드린다",
    "문 앞에서 입술을 열어 말한다", "그는 문을 열지 않고 돌아선다", "문을 잠근다", "문에 기대어 노트북을 연다", "문을 보며 두 팔을 벌린다", "The open door frames her",
    "Through the open doorway he sees her", "She leans on the open door", "The door remains wide open",
    "She knocks on the door", "He refuses to look at the door", "She leaves the door open",
    "His eyes open as the door shuts", "She opens the letter by the door", "He opens the fridge", "The door slams shut",
    "She closes the door and opens the curtains", "Standing at the door, she opens her umbrella", "She won't open the door",
    "He watches the opening of the corridor", "He pulls the door shut behind him", "Her lips part as she stares at the door",
    "열린 문 앞에 선 소년이 웃는다", "문은 열린 상태로 멈춰 있다", "문이 닫히며 빛이 사라진다", "문 앞에서 지갑을 열어 본다", "안 열리는 문을 바라본다", "The opened door swayed",
    "She waits behind the closed door", "He keeps the door open with his foot",
    "Mouth opening in surprise, she steps back from the door", "He shuts the open door",
]


@pytest.mark.parametrize("text", OPENED)
def test_the_words_have_a_door_opened(text):
    assert rc4_doorway_words.opened_in(text)


@pytest.mark.parametrize("text", [*NOT_OPENED, "", "She waits."])
def test_a_door_that_stands_open_or_another_thing_that_opens_is_not_that(text):
    """"눈동자가 문득 크게 열린다" is 3-4: eyes, and "문득" is no door."""
    assert not rc4_doorway_words.opened_in(text)


@pytest.mark.parametrize("text", ["문을 활짝 연다.", "Mira opens the door wide and looks out."])
@pytest.mark.parametrize("said", [
    lambda x: {"acting": [{"actor_ref": "C1", "instruction": "She waits."}, {"actor_ref": "C1", "instruction": x}]},
    lambda x: {"entry_state": x}, lambda x: {"exit_state": x}, lambda x: {"audio_intent": x},
    lambda x: {"camera_movement": f"카메라를 고정한다. {x}"}])
def test_a_door_that_only_the_words_open_uncovers_what_is_behind_it(text, said):
    """A person edits the words the clip is sent; staging still has the door shut, and nobody opening it (second review, N2)."""
    assert _nothing_new(move="static", door="closed")
    assert not _nothing_new(move="static", door="closed", **said(text))


@pytest.mark.parametrize("ending,door,kept", [
    ("현관문이 활짝 열려 있다.", "closed", False), ("The door stands open.", "closed", False), ("문이 반쯤 열려 있다.", "closed", False),
    ("현관문이 활짝 열려 있다.", "ajar", False), ("문이 반쯤 열려 있다.", "ajar", True), ("The door stands open.", "open", True),
    ("문이 굳게 닫혀 있다.", "closed", True), (None, "closed", True)])
def test_an_ending_in_which_a_shut_door_stands_open_counts(ending, door, kept):
    assert _nothing_new(move="static", door=door, exit_state=ending) is kept


def test_words_that_are_not_words_are_no_opening():
    assert _nothing_new(move="static", acting=None) and _nothing_new(move="static", acting=[None, {"instruction": None}], exit_state=3)


def test_the_door_is_one_of_the_camera_s_own_room():
    d, record = _told(move="static")
    record["rooms"].append({**record["rooms"][0], "roomId": "yard", "polygon": [[20, 20], [25, 20], [25, 25], [20, 25]]})
    assert rw.nothing_new_in_view(d, "SH1", record, INSIDE)
    assert not rw.nothing_new_in_view(d, "SH1", record, {**INSIDE, "room": "yard", "x": 22.0, "y": 22.0})
    assert not rw.nothing_new_in_view(d, "SH1", record, None)


def test_what_is_not_known_is_not_taken_for_nothing_new():
    d, record = _told(move="static")
    assert not rw.nothing_new_in_view(None, "SH1", record, INSIDE) and not rw.nothing_new_in_view({}, "SH1", record, INSIDE)
    assert not rw.nothing_new_in_view(d, "SH1", None, None)


def test_what_stands_beyond_an_open_door_is_not_listed_but_what_it_is_made_of_is():
    d, record = _told()
    record["rooms"][1]["finishes"] = "bare brick"
    before, now = (cs.place_stays(d, "SH1", record, INSIDE, x) for x in (False, True))
    assert before == cs.place_stays(d, "SH1", record, INSIDE) and f"{BEYOND}: Water Cooler." in before
    assert now == before.replace("; should more of it come into view, what stands there is: Water Cooler", "")
    assert "Beyond the Ward Door is the hall (bare brick). Each side keeps its own walls." in now


def test_the_place_list_loses_only_what_is_not_drawn_and_says_what_comes_into_view():
    before, now = cs.place_drawn(PICTURE), cs.place_drawn(PICTURE, True)
    assert GONE in before and cs.UNCOVERED not in before
    assert now == before.replace(f"{GONE}\n", "") + f"\n{cs.UNCOVERED}" and BEHIND in now
    assert cs.place_drawn("SHOT: wide.", True) is None and cs.place_drawn("PLACE: ", True) is None


WARD = {"name": "Ward Door", "look": "Steel door", "width": 1.0, "height": 2.1, "way": None, "gap": False, "held": False}


@pytest.mark.parametrize("door,around,kept", [
    ({}, True, False),  # behind the camera, and still: the video model drew it into the room
    ({}, False, True),  # in the picture
    ({"way": "closes"}, True, True), ({"held": True}, True, True)])  # its movement is told on its line
def test_only_a_still_door_behind_the_camera_is_not_described(monkeypatch, door, around, kept):
    d = {**WARD, **door}
    monkeypatch.setattr(cs, "door_facts", lambda *a: [d])
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: ["- doorway"] if around else [])
    before, now = (rw.block({}, "SH1", _place(), INSIDE, None, x) for x in (False, True))
    assert before == "\n".join([rw.HEAD, rw.door_line(d), *(["- doorway"] if around else [])])
    assert now == (before if kept else before.replace(f"{rw.door_line(d)}\n", ""))


def test_a_door_whose_width_is_not_known_is_not_the_one_around_the_camera(monkeypatch):
    other = {**WARD, "name": "Back Door", "width": None}
    monkeypatch.setattr(cs, "door_facts", lambda *a: [WARD, other])
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: ["- doorway"])
    assert rw.block({}, "SH1", _place(), INSIDE, None, True) == "\n".join([rw.HEAD, rw.door_line(other), "- doorway"])


async def _sent(monkeypatch, on, *, move="dolly_in", drawn=True, picture=PICTURE, story=True, event=None,
                kind="door", place_ok=True, camera=DOORWAY, door="open", words=None, acts=None):
    """The text of one clip whose camera stands in the doorway of an open door."""
    state = _clip_env(monkeypatch, story, sentPrompt=picture, worldModel={
        "ok": place_ok, "camera": camera, "record": {"placeKey": "BG:L1", "version": 3}})
    for name, value in (("rc4_clip_out_of_picture_enabled", on), ("rc4_clip_place_drawn_enabled", drawn),
                        ("rc4_clip_review_words_enabled", True)):
        monkeypatch.setattr(handler.settings, name, value)
    for s in state.runs.direction["direction"]["shots"]:
        s["camera_movement"] = words
        if acts:
            s["acting"] = [{**a, "instruction": acts} for a in s["acting"]]
    scene = _scene(state.runs.direction)
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["entry"]["openings"][0]["state"] = door
    for s in scene["shots"]:
        s["events"] = [{**event, "target": oid}] if event and s["shot_id"] == "SH2" else []
        s["camera"] = {**(s.get("camera") or {}), "move": move}

    async def get_world_record(project_id, key):
        record = _place()
        record["openings"][0].update(openingId=oid, kind=kind)
        return {**record, "madeBy": wm.PLANNED, "objects": [{"label": "Water Cooler", "room": "hall"}], "placeKey": key, "version": 3}

    state.runs.get_world_record = get_world_record
    await handler.process_rc3_clip("clip-SH2")
    return clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt


DOOR = "- Ward Door: a single steel door"
AROUND = "- The camera stands in the doorway of the Ward Door"


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("move", ["static", "dolly_in"])
async def test_the_clip_is_told_nothing_by_name_that_its_picture_does_not_show(monkeypatch, move):
    off, on = await _sent(monkeypatch, False, move=move), await _sent(monkeypatch, True, move=move)
    assert GONE in off and DOOR in off and cs.UNCOVERED not in off and (BEYOND in off) is (move == "dolly_in")
    assert GONE not in on and DOOR not in on and BEYOND not in on and AROUND in on
    assert on.count(cs.UNCOVERED) == 1 and "- Iron Bed, on the left and low." in on
    # nothing else changed, and in the same order
    left = [line for line in on.split("\n") if line != cs.UNCOVERED]
    was = [line.replace("; should more of it come into view, what stands there is: Water Cooler", "")
           for line in off.split("\n") if line != GONE and not line.startswith(DOOR)]
    assert left == was


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("case", [{"move": "dolly_out"}, {"move": "pan"}, {"move": "handheld"}, {"drawn": False},
                                  {"picture": "SHOT: wide."}, {"story": False},
                                  {"kind": "window"}, {"place_ok": False},  # no door of an approved place
                                  {"camera": INSIDE}, {"words": WORDS["away"]}, {"move": "static", "words": WORDS["away_en"]},
                                  {"move": "static", "door": "closed", "event": _does("open")},
                                  {"move": "static", "door": "closed", "acts": "문을 활짝 연다."}])
async def test_every_other_clip_is_sent_the_same_text(monkeypatch, case):
    assert await _sent(monkeypatch, True, **case) == await _sent(monkeypatch, False, **case)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_door_that_is_described_is_still_said_to_be_out_of_the_picture(monkeypatch):
    """Second review, N1: DOORS describe it, and only this line says that it is not to be seen."""
    on = await _sent(monkeypatch, True, move="static", camera={**INSIDE, "yaw": 0.0}, picture=PICTURE.replace(GONE, f"{AWAY}\n{GONE}"))
    assert cs.UNCOVERED in on and GONE not in on and DOOR in on and AWAY in on


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_door_that_moves_keeps_its_line(monkeypatch):
    on = await _sent(monkeypatch, True, event=_does("close"))
    assert DOOR in on and "It closes once" in on and cs.UNCOVERED in on and GONE not in on


def test_the_switch_is_off():
    assert Settings.model_fields["rc4_clip_out_of_picture_enabled"].default is False
