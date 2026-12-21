"""Step 5 reads an English project as it reads a Korean one: (a) a Korean novel told in English, where names and quoted
lines stay in Hangul ("나린 opens her eyes"), and (b) an English novel. Each pair gives the same answer in Korean, in
English and with Hangul names; each near miss gives none."""

from __future__ import annotations

import pytest

from app.core import rc3_blocking as blocking
from app.core import rc3_scene_text as scene_text
from app.core import rc3_step5_request_fixes as fixes
from app.core import rc3_step45_consistency as consistency
from app.core import rc3_visual_qa as vq
from app.core import rc3_world_model as wm
from app.core import rc4_approved_acting as acting
from app.core import rc4_direction_facts as dfacts
from app.core import rc4_fact_gate as gate
from app.core import rc4_shot_contract as contract

NAMES = {"나린": "A", "은호": "B", "Elena": "A", "Tom": "B"}
PEOPLE = [{"entity": "A", "names": ["나린", "Elena"], "gender": "female"}, {"entity": "B", "names": ["은호", "Tom"], "gender": "male"}]


def _written(text: str) -> list[str]:
    beat = {"scenes": [{"beats": [{"text": text}]}]}
    return [said for _beat, said in scene_text._lines(beat)]


# --- words written in the picture ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "said"), [
    ("문에 '출입 금지'라고 적혀 있다.", ["출입 금지"]),
    ("The sign on the door reads '출입 금지'.", ["출입 금지"]),
    ("The sign reads 'No Entry'.", ["No Entry"]),
    ("The note says \"I didn't do it\".", ["I didn't do it"]),
    ("A note that says “Back soon” hangs on the door.", ["Back soon"]),
    ("'Here lies Tom' is carved into the wall.", ["Here lies Tom"]),
    ("Carved into the stone: 'Don't wake him'.", ["Don't wake him"]),
    ("The words “Closed for good” are painted on the glass.", ["Closed for good"]),
    ("On the envelope is written \"To 나린\".", ["To 나린"]),
    ("The text message from 은호 says, “문 열어.”", ["문 열어."]),
    ("A poster reading 'MISSING' and a sign that says 'STOP'.", ["MISSING", "STOP"]),
])
def test_a_written_line_is_found(text, said):
    assert _written(text) == said


@pytest.mark.parametrize("text", [
    "나린 says, \"Open the door!\"",
    "Elena didn't move. 'Who's there?' he asks.",
    "The boys' room isn't Tom's.",
    "The man on the screen says, 'Good evening.'",
    "Tom holds the note and says, 'Go away.'",
    "He reads 'War and Peace' aloud.",
    "The voice message says, \"Call me.\"",
    "He repeats the word 'home'.",
    "The teacher writes on the board. 'Sit down,' she says.",
])
def test_a_spoken_line_is_not_a_written_one(text):
    assert _written(text) == []


# --- a momentary state of a thing --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "kept"), [
    ("알람이 울리는 휴대폰", "휴대폰"),
    ("a phone that rings", "a phone"),
    ("은호's phone, ringing", "은호's phone"),
    ("an alarm clock that beeps loudly", "an alarm clock"),
])
def test_a_momentary_state_is_settled(text, kept):
    assert fixes.settle_report(text)[0] == kept


def test_a_whole_sentence_is_kept_and_reported():
    text = "The phone screen flashes as the alarm rings"
    out, gone, unsure = fixes.settle_report(text)
    assert (out, gone) == (text, []) and unsure
    assert fixes.transient_terms(text) == ["flashes", "rings"]


@pytest.mark.parametrize("text", ["two gold rings", "a key ring", "a box of camera flashes", "the 'Ringing Bell' inn"])
def test_a_thing_named_like_a_state_is_kept(text):
    assert fixes.settle_report(text) == (text, [], [])


# --- the door and the embrace --------------------------------------------------------------------------------------------


def _door(text: str) -> list[str]:
    return [state for _n, state, _said in consistency._door_states(text, [{"name": "front door"}])]


@pytest.mark.parametrize(("text", "states"), [
    ("현관문이 닫혀 있다.", ["closed"]),
    ("The front door, still shut, fills the frame.", ["closed"]),
    ("The door isn't open.", ["closed"]),
    ("The door isn’t closed.", ["not_closed"]),
    ("The door has been left open.", ["open"]),
    ("The door has swung open.", ["open"]),
    ("나린 stands by the closed front door.", ["closed"]),
    ("The camera is locked off beside the half-open front door.", ["ajar"]),
    ("She opens the door.", []),
    ("She left the door and is now open to him.", []),
])
def test_the_door_is_read(text, states):
    assert _door(text) == states


@pytest.mark.parametrize(("text", "hug"), [
    ("은호가 나린을 끌어안고 있다.", True),
    ("은호 throws his arms around 나린.", True),
    ("나린 sleeps in 은호's arms.", True),
    ("They hold each other tightly.", True),
    ("He holds the crying baby in his arms.", True),
    ("She carries a cardboard box in her arms.", False),
    ("She wraps her arms around herself.", False),
    ("She sits with her arms wrapped around her knees.", False),
    ("They hold each other's gaze.", False),
])
def test_an_embrace_is_of_people(text, hug):
    assert bool(consistency._embrace(text)) is hug


# --- what a person does in one instant --------------------------------------------------------------------------------------


def _hits(pattern, text: str, **how) -> list:
    return [h["who"] for h in contract._hits([contract._entry("direction", "direction.entry_state", text, "frame")], pattern, NAMES, **how)]


@pytest.mark.parametrize("text", [
    "나린이 눈을 감고 있다.", "나린 lies with closed eyes.", "Elena's eyelids are gently closed.", "나린 is in deep sleep.",
])
def test_closed_eyes_are_hers(text):
    assert _hits(contract._CLOSED, text, closed=True) == ["A"]


@pytest.mark.parametrize("text", [
    "나린이 문을 응시한다.", "나린 stares straight ahead.", "나린's eyes are fixed on the door.", "Elena gazes up at the ceiling.",
    "나린 stands in three-quarter view, watching the children.", "Elena lifts her head and keeps her eyes fixed on him.",
])
def test_a_look_is_hers(text):
    assert _hits(contract._ALERT, text, nouns=True) == ["A"]


def test_a_look_is_nobody_elses():
    assert _hits(contract._ALERT, "The security guard is staring at 나린.", nouns=True) == [contract._NOBODY]
    assert _hits(contract._ALERT, "Over 은호's shoulder, her eyes wide.", nouns=True) == [None]
    # a change over time is no state of the frame, in either language
    assert _hits(contract._ALERT, "Her eyes flutter open and she looks at the ceiling.", nouns=True) == []
    assert _hits(contract._ALERT, "눈을 번쩍 뜨고 천장을 바라본다.", nouns=True) == []


def test_a_role_is_not_called_by_its_first_word():
    inputs = {"names": {"A": "Elena Cross", "B": "The Old Man", "C": "Convenience Store Clerk"}}
    assert contract._names(inputs, None, None) == {
        "Elena Cross": "A", "The Old Man": "B", "Convenience Store Clerk": "C", "Elena": "A"}


@pytest.mark.parametrize(("word", "key"), [("screen", "screen"), ("화면", "screen"), ("phones", "phone"), ("휴대폰", "phone"),
                                           ("sky", "sky"), ("smartphone", "phone")])
def test_a_thing_has_one_name_in_both_languages(word, key):
    assert contract._noun_key(word) == key


def test_one_thing_held_and_lying():
    def found(text: str) -> list[str]:
        entries = [contract._entry("direction", "direction.entry_state", text, "frame")]
        return [f["code"] for f in contract._held_and_placed(entries, "S1", NAMES, None)]

    assert found("나린 holds 나린's phone. 나린's phone lies on the desk.") == [contract.PHYSICAL_CONFLICT]
    assert found("나린 holds 나린's phone. 은호's phone lies on the desk.") == []


# --- waking and falling asleep -------------------------------------------------------------------------------------------------


def _changes(text: str) -> list[str]:
    return [c["id"] for c in dfacts.TRANSITIONS if c["doing"].search(text)]


@pytest.mark.parametrize(("text", "changes"), [
    ("나린이 눈을 번쩍 뜬다.", ["waking"]),
    ("나린's eyes snap open.", ["waking"]),
    ("She snaps her closed eyes open.", ["waking"]),
    ("Elena jolts awake.", ["waking"]),
    ("나린 wakes with a start.", ["waking"]),
    ("나린 wakes 은호.", []),
    ("Elena wakes Tom.", []),
    ("나린 opens her eyes wide in shock.", []),
    ("나린이 잠이 든다.", ["falling_asleep"]),
    ("은호 nods off at the desk.", ["falling_asleep"]),
    ("Her eyes drift shut.", ["falling_asleep"]),
    ("은호 nods off-screen.", []),
])
def test_waking_and_falling_asleep(text, changes):
    assert _changes(text) == changes


def test_shut_eyes_are_the_end_of_falling_asleep_only():
    falling = dfacts.TRANSITIONS[1]
    assert falling["result"].search("나린 lies with her eyes shut")
    assert not falling["result"].search("She snaps her closed eyes open")


@pytest.mark.parametrize(("text", "who"), [
    ("나린의 시점으로 본 복도", ["나린"]),
    ("Through 나린's eyes, the corridor.", ["나린"]),
    ("From 나린's point of view.", ["나린"]),
    ("Elena’s POV", ["Elena"]),
    ("A wide point of view of the room", []),
])
def test_whose_eyes_the_shot_is_seen_through(text, who):
    assert [m.group(1) for m in dfacts._KO_POV.finditer(text)] + [
        next(g for g in m.groups() if g) for m in dfacts._EN_POV.finditer(text)] == who


# --- clothes ---------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "worn"), [
    ("나린이 잠옷을 입고 있다.", [("A", "pajamas")]),
    ("나린, in white pajamas, sits up.", [("A", "pajamas")]),
    ("은호 stands in uniform.", [("B", "uniform")]),
    ("은호 has on a grey coat.", [("B", "coat")]),
    ("나린 isn't wearing a coat.", []),
    ("나린의 코트를 집어 든다.", []),
    ("은호 picks up 나린's coat.", []),
    ("Elena takes off her jacket.", []),
    ("Elena straightens her skirt.", [("A", "skirt")]),
    ("나린 stands in front of the uniform rack.", []),
])
def test_what_somebody_wears(text, worn):
    assert [x[:2] for x in gate.said_garments(text, PEOPLE)] == worn


def test_garments_written_as_one_word():
    assert vq.garment_families("a grey overcoat") == vq.garment_families("a grey coat") == vq.garment_families("회색 코트") == {"outer"}
    assert vq.garment_families("school uniform skirt") == vq.garment_families("교복 치마") == {"uniform", "skirt"}


# --- a face, a back -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("text", "face"), [
    ("비웃는다.", True), ("Smirks at him.", True), ("울먹인다.", True), ("Sobs quietly.", True),
    ("문을 닫는다.", False), ("Closes the door.", False), ("Starts to walk.", False),
])
def test_acting_that_is_of_the_face(text, face):
    assert bool(acting._A_FACE.search(text)) is face


@pytest.mark.parametrize(("text", "back"), [
    ("나린의 뒷모습", True), ("나린 seen from behind.", True), ("Her back is turned to the camera.", True),
    ("The back of 나린's head fills the frame.", True), ("From behind the young woman we see the street.", True),
    ("A hand reaches from behind the door.", False), ("은호의 어깨 너머로 보이는 나린", False),
    ("Over 은호's shoulder, the back of his head in the left foreground, 나린's face.", False),
])
def test_a_shot_of_a_back(text, back):
    doc = {"direction": {"shots": [{"shot_id": "S1", "composition": text}]}}
    assert wm._wants_the_back(doc, "S1") is back


def test_turned_away_from_the_camera_in_words():
    assert all(blocking._AWAY.fullmatch(t) for t in ("카메라를 등지고", "facing away from the camera", "back turned to the camera"))
    assert not blocking._AWAY.fullmatch("facing away from the door")
