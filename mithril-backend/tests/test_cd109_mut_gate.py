"""CD-109 mutation remediation for the Step 4 gate (``app/core/rc3_step45_consistency.py``): the tests the targeted
mutation campaign of 2026-12-09 (``docs/audit/cd109-2026-12-09/mutation/gate.toml``, commit 9ec446682) showed missing.

- the stored contract: every code, level, the schema, the field names and the exact finding texts (they reach the
  storyboard's ``consistency`` record, the page and the report);
- every word of every vocabulary, one by one: each must on its own change what the gate reads, and each exclusion must
  on its own keep a mention out;
- the readers' edges: windows, sentence and clause splits, two doors, the subject and modifier paths of Korean, the
  phrase each finding quotes, the inputs that are not well formed.

Every text is synthetic (names 민아/Mina, 민준, Jun; no story text of any project). Offline and $0.
"""

from __future__ import annotations

import pytest

from app.core import rc3_step45_consistency as gate
from app.prompts.rc3 import contracts
from tests.test_cd109_step4_gate import (
    AJAR,
    APART,
    RECORD_PLAIN,
    RECORD_WOOD,
    _board,
    _cam,
    _codes,
    _doc,
    _facts,
    _person,
)

RECORD_STEEL = "A small flat. The front door is a grey steel door."
STATE = (gate.STORYBOARD_DOOR_STATE, "error")
OPENING = (gate.STORYBOARD_DOOR_OPENING, "warning")
D_STATE = (gate.DIRECTION_DOOR_STATE, "error")
D_OPENING = (gate.DIRECTION_DOOR_OPENING, "warning")
D_MATERIAL = (gate.DIRECTION_DOOR_MATERIAL, "warning")
S_MATERIAL = (gate.STORYBOARD_DOOR_MATERIAL, "warning")
EMBRACE = (gate.DIRECTION_EMBRACE_APART, "warning")


def _door(position="open", name="front door", looks_like="Front door of the flat", held_by=None):
    return {"door": name, "looks_like": looks_like, "position": position, "held_by": held_by}


def _facts_with(shot_id, doors=(), people=None):
    facts = _facts(shot_id, people=people)
    facts["start_frame"]["doors"] = list(doors)
    return facts


def _story(start="Mina stands.", doors=(), vi="Draw it.", record=RECORD_PLAIN, size="MS", angle="eye"):
    """after_storyboard on one shot: the storyboard's start state and visual instruction against ``doors``."""
    doc = _doc(("S1", _cam(size, angle), {}), record=record)
    return gate.after_storyboard(_board(("S1", start, vi)), doc, [_facts_with("S1", doors)])


def _direction(entry_state="", doors=(), record=RECORD_PLAIN, people=None, during=(), **fields):
    """before_storyboard on one shot: Direction's fields against ``doors`` and ``people``."""
    doc = _doc(("S1", _cam(), {"entry_state": entry_state, **fields}), record=record)
    facts = _facts_with("S1", doors, people)
    facts["during_shot_after_start_frame"] = list(during)
    return gate.before_storyboard(doc, [facts])


def _size_codes(size, prose, angle="eye"):
    return _codes(_story(vi=prose, size=size, angle=angle))


# --- the stored contract ----------------------------------------------------------------------------------------------


def test_codes_levels_schema_and_field_names_are_the_stored_contract():
    assert gate.SCHEMA == "rc4.step45_consistency.v1"
    assert (gate.ERROR, gate.WARNING) == ("error", "warning")
    assert gate.LEVELS == {
        "STEP45_DIRECTION_DOOR_STATE": "error", "STEP45_DIRECTION_DOOR_STATE_LATER": "warning",
        "STEP45_DIRECTION_DOOR_OPENING": "warning",
        "STEP45_DIRECTION_DOOR_MATERIAL": "warning", "STEP45_DIRECTION_EMBRACE_APART": "warning",
        "STEP45_STORYBOARD_SHOT_SIZE": "error", "STEP45_STORYBOARD_SHOT_SIZE_NEAR": "warning",
        "STEP45_STORYBOARD_CAMERA_ANGLE": "error", "STEP45_STORYBOARD_CAMERA_ANGLE_NEAR": "warning",
        "STEP45_STORYBOARD_DOOR_STATE": "error", "STEP45_STORYBOARD_DOOR_OPENING": "warning",
        "STEP45_STORYBOARD_DOOR_MATERIAL": "warning",
    }
    assert (gate.DIRECTION_DOOR_STATE, gate.DIRECTION_DOOR_OPENING, gate.DIRECTION_DOOR_MATERIAL,
            gate.DIRECTION_EMBRACE_APART) == ("STEP45_DIRECTION_DOOR_STATE", "STEP45_DIRECTION_DOOR_OPENING",
                                              "STEP45_DIRECTION_DOOR_MATERIAL", "STEP45_DIRECTION_EMBRACE_APART")
    assert (gate.STORYBOARD_SHOT_SIZE, gate.STORYBOARD_SHOT_SIZE_NEAR, gate.STORYBOARD_CAMERA_ANGLE,
            gate.STORYBOARD_CAMERA_ANGLE_NEAR, gate.STORYBOARD_DOOR_STATE, gate.STORYBOARD_DOOR_OPENING,
            gate.STORYBOARD_DOOR_MATERIAL) == (
        "STEP45_STORYBOARD_SHOT_SIZE", "STEP45_STORYBOARD_SHOT_SIZE_NEAR", "STEP45_STORYBOARD_CAMERA_ANGLE",
        "STEP45_STORYBOARD_CAMERA_ANGLE_NEAR", "STEP45_STORYBOARD_DOOR_STATE", "STEP45_STORYBOARD_DOOR_OPENING",
        "STEP45_STORYBOARD_DOOR_MATERIAL")
    assert gate.DIRECTION_FIELDS == ("entry_state", "composition", "focus", "camera_movement", "exit_state", "purpose")
    assert gate.FRAME_FIELDS == ("start_state", "visual_instruction")


def test_the_size_and_angle_scales_and_their_names():
    assert gate.STAGING_SIZE_CLASS == {"ECU": 0, "CU": 1, "MCU": 2, "MS": 3, "MLS": 4, "WS": 6, "EWS": 6}
    assert gate.SIZE_NAMES == {0: "extreme close-up", 1: "close-up", 2: "medium close-up", 3: "medium shot",
                               4: "medium long (medium full) shot", 5: "full shot", 6: "wide shot"}
    assert [c for _, c in gate._SIZE_PHRASES] == [0, 2, 6, 4, 5, 1, 3]
    assert gate.STAGING_ANGLE == {"top": 2, "high": 1, "eye": 0, "low": -1}
    assert gate.ANGLE_NAMES == {2: "bird's-eye (top-down)", 1: "high angle", 0: "eye level", -1: "low angle",
                                -2: "worm's-eye"}
    assert [c for _, c in gate._ANGLE_PHRASES] == [2, -2, 1, -1, 0]
    assert gate._DOOR_WORDS == {"open": "open", "open_full": "wide open", "ajar": "ajar (open only a narrow gap)",
                                "closed": "closed", "not_closed": "not closed"}


def test_the_vocabularies_are_pinned_word_for_word():
    """A change to any reading vocabulary is deliberate: it changes what the gate stops."""
    assert gate._EN_PREPOSITIONS == frozenset({
        "on", "onto", "at", "to", "toward", "towards", "in", "into", "by", "near", "beside", "behind", "from",
        "through", "past", "of", "with", "under", "over", "against", "across", "around", "beyond", "inside",
        "outside", "upon"})
    assert gate._EN_FUNCTION == gate._EN_PREPOSITIONS | frozenset({
        "the", "a", "an", "her", "his", "their", "its", "my", "your", "our", "this", "that", "these", "those", "and",
        "or", "but", "is", "are", "was", "were", "as", "while", "so", "then", "now", "she", "he", "they", "it", "we",
        "i", "you", "him", "them", "me", "us", "eyes", "eye", "lips", "mouth", "hand", "hands", "fist", "fists"})
    assert gate._EN_AJAR_DEGREE == ("half", "partially", "partly", "slightly", "barely", "just", "a little",
                                    "a crack")
    assert gate._EN_FULL_DEGREE == ("wide", "fully", "completely", "all the way")
    assert gate._OTHER_DOOR == frozenset({
        "wardrobe", "closet", "cabinet", "cupboard", "fridge", "refrigerator", "car", "elevator", "lift", "train",
        "bus", "taxi", "oven", "locker", "shower", "bathroom", "toilet", "bedroom", "kitchen", "balcony", "garage",
        "back", "side", "glass", "sliding", "screen", "cell", "store", "shop", "neighbor's", "neighbour's", "next"})
    assert gate._KO_DOOR_PREFIXES == ("현관철", "현관", "철제", "강철", "스틸", "금속", "철", "쇠", "나무", "목재",
                                      "원목", "유리", "출입", "대", "앞", "뒷", "정", "미닫이", "여닫이", "방화", "")
    assert gate._KO_AJAR_DEGREE == ("살짝", "조금", "약간", "반쯤", "빼꼼", "빼꼼히", "빠끔", "빠끔히", "비좁게",
                                    "좁게", "가늘게", "틈만")
    assert gate._KO_FULL_DEGREE == ("활짝", "완전히", "크게", "한껏")
    assert gate._KO_COLOURS == frozenset({
        "회색", "회색빛", "잿빛", "흰", "하얀", "흰색", "검은", "검정", "까만", "검정색", "갈색", "밤색", "고동색", "녹색",
        "초록", "초록색", "파란", "푸른", "붉은", "빨간", "은색", "은빛", "금색", "베이지색", "짙은", "옅은", "어두운",
        "밝은"})
    assert gate._KO_STATE_ADVERBS == frozenset({"굳게", "꽉", "단단히", "이미", "여전히", "아직", "아직도", "계속",
                                                "그대로", "꼭", "살며시", "조용히", "반", "다시"})
    assert gate._KO_OTHER_DOOR == {
        "옷장": "wardrobe", "장롱": "wardrobe", "붙박이장": "wardrobe", "냉장고": "fridge", "엘리베이터": "elevator",
        "승강기": "elevator", "차": "car", "자동차": "car", "화장실": "bathroom", "욕실": "bathroom",
        "베란다": "balcony", "발코니": "balcony", "창고": "store", "서랍": "drawer", "침실": "bedroom",
        "부엌": "kitchen", "주방": "kitchen"}
    assert gate._MATERIALS == {
        "wood": ("wood", "wooden", "timber", "oak", "pine", "walnut", "mahogany", "teak", "plywood"),
        "metal": ("metal", "metallic", "steel", "iron", "aluminium", "aluminum"),
        "glass": ("glass", "glazed")}
    assert gate._KO_MATERIALS == {"wood": ("나무", "목재", "원목"),
                                  "metal": ("철제", "강철", "스틸", "금속", "철판", "철", "쇠"), "glass": ("유리",)}
    assert gate._KO_MADE == frozenset({"된", "만든", "만들어진"})
    assert gate._EN_COLOURS == frozenset({
        "grey", "gray", "green", "blue", "red", "black", "white", "brown", "silver", "gold", "golden", "beige",
        "cream", "ivory", "navy", "teal", "yellow", "orange", "pink", "purple", "charcoal", "tan", "bronze", "copper",
        "coloured", "colored", "toned", "tone", "tinted", "hued", "dark", "light", "pale", "blonde", "olive",
        "slate"})
    assert gate._EN_MATERIAL_SUFFIXES == frozenset({"clad", "plated", "sheathed", "faced", "covered"})
    assert gate._EN_MATERIAL_STOP == frozenset({
        "handle", "handles", "knob", "knobs", "lever", "levers", "frame", "frames", "hinge", "hinges", "lock",
        "locks", "plate", "and", "or", "with", "of", "on", "to", "toward", "towards", "at", "in", "into", "by",
        "from", "beside", "behind", "near", "past", "through", "is", "are", "was", "were", "while", "as"})
    assert gate._KO_PERSON_WORDS == (
        "아이", "아기", "애", "동생", "엄마", "어머니", "아빠", "아버지", "친구", "소년", "소녀", "남자", "여자", "그", "그녀",
        "언니", "누나", "오빠", "형", "딸", "아들", "할머니", "할아버지", "연인", "사람", "아내", "남편", "서로", "둘",
        "두 사람")
    assert gate._KO_BODY == ("어깨", "품", "손", "손목", "얼굴", "눈", "눈동자", "머리", "머리칼", "머리카락", "등",
                             "귓가", "뺨", "입술", "표정", "전신", "몸", "팔", "허리", "목", "목소리", "시선", "이마", "볼")
    assert gate._HEAD_WORDS == frozenset({
        "a", "an", "the", "slight", "slightly", "tight", "tighter", "loose", "looser", "very", "static", "steady",
        "handheld", "locked-off", "gentle", "slow", "quick", "intimate", "cinematic", "dramatic", "clean", "simple",
        "frontal", "profile", "over-the-shoulder", "symmetrical", "centered", "centred", "single", "two-shot",
        "framing", "camera", "shot"})


# --- the exact finding texts ------------------------------------------------------------------------------------------


def _vd(board=None, sg_digest=True):
    out = {"directionDigest": "dd", "sceneGraphDigest": "dd"} if sg_digest else {"directionDigest": "dd"}
    if board is not None:
        out["storyboardDigest"] = contracts.digest(board)
    return out


def test_a_size_error_and_a_size_warning_word_for_word():
    board = _board(("S1", "Mina stands.", "Full shot of the room."))
    (error,) = gate.after_storyboard(board, _doc(("S1", _cam("MS"), {})), [_facts("S1")])
    assert error == {
        "code": "STEP45_STORYBOARD_SHOT_SIZE", "level": "error", "shot_id": "S1",
        "fields": [{"source": "storyboard", "path": "frames[0].visual_instruction", "value": "Full shot"},
                   {"source": "staging", "path": "sceneGraphs.SC1.graph.scene.shots[0].camera.size", "value": "MS"}],
        "versions": _vd(board),
        "explanation": "The storyboard frame of S1 asks for a full shot, but STAGING frames the shot as MS (medium "
                       "shot), 2 size steps away. The keyframe's FRAMING block says MS; the prose must not say "
                       "otherwise."}
    board = _board(("S1", "Mina stands.", "Medium shot of Mina."))
    (near,) = gate.after_storyboard(board, _doc(("S1", _cam("MCU"), {})), [_facts("S1")])
    assert near["explanation"] == (
        "The storyboard frame of S1 asks for a medium shot, but STAGING frames the shot as MCU (medium close-up), 1 "
        "size step away. The keyframe's FRAMING block says MCU; the prose must not say otherwise.")
    assert (near["code"], near["level"]) == ("STEP45_STORYBOARD_SHOT_SIZE_NEAR", "warning")


@pytest.mark.parametrize("prose, name", [
    ("Extreme close-up of the cup.", "extreme close-up"), ("Close-up of Mina.", "close-up"),
    ("Medium close-up of Mina.", "medium close-up"), ("Medium shot of Mina.", "medium shot"),
    ("Medium full shot of Mina.", "medium long (medium full) shot"), ("Full shot of Mina.", "full shot"),
])
def test_each_size_class_is_named_in_the_explanation(prose, name):
    (finding,) = _story(vi=prose, size="WS")
    assert finding["explanation"].startswith(f"The storyboard frame of S1 asks for a {name}, but STAGING frames the "
                                             f"shot as WS (wide shot), ")


def test_a_wide_shot_is_named_against_an_extreme_close_up():
    (finding,) = _story(vi="Wide shot of the street.", size="ECU")
    assert finding["explanation"].startswith("The storyboard frame of S1 asks for a wide shot, but STAGING frames the "
                                             "shot as ECU (extreme close-up), 6 size steps away.")


def test_a_dutch_and_a_vertical_angle_finding_word_for_word():
    board = _board(("S1", "Mina stands.", "Dutch-angle shot. Low-angle view."))
    found = gate.after_storyboard(board, _doc(("S1", _cam("MS", "high"), {})), [_facts("S1")])
    staging = {"source": "staging", "path": "sceneGraphs.SC1.graph.scene.shots[0].camera.angle", "value": "high"}
    assert found == [
        {"code": "STEP45_STORYBOARD_CAMERA_ANGLE", "level": "error", "shot_id": "S1",
         "fields": [{"source": "storyboard", "path": "frames[0].visual_instruction", "value": "Dutch-angle"},
                    staging],
         "versions": _vd(board),
         "explanation": "The storyboard frame of S1 asks for a Dutch (tilted) angle, but STAGING's camera is level at "
                        "high angle."},
        {"code": "STEP45_STORYBOARD_CAMERA_ANGLE", "level": "error", "shot_id": "S1",
         "fields": [{"source": "storyboard", "path": "frames[0].visual_instruction", "value": "Low-angle"}, staging],
         "versions": _vd(board),
         "explanation": "The storyboard frame of S1 asks for a low angle view, but STAGING's camera is at high angle."},
    ]


@pytest.mark.parametrize("angle, prose, expected", [
    ("eye", "Bird's-eye view of the bed.",
     ("error", "asks for a bird's-eye (top-down) view, but STAGING's camera is at eye level.")),
    ("high", "Eye-level shot of Jun.", ("warning", "asks for a eye level view, but STAGING's camera is at high angle.")),
    ("low", "Worm's-eye view of Jun.", ("warning", "asks for a worm's-eye view, but STAGING's camera is at low angle.")),
    ("high", "Worm's-eye view of Jun.", ("error", "asks for a worm's-eye view, but STAGING's camera is at high angle.")),
    ("top", "High angle on the desk.", ("warning", "asks for a high angle view, but STAGING's camera is at bird's-eye "
                                                   "(top-down).")),
    ("eye", "Low-angle view of Jun.", ("warning", "asks for a low angle view, but STAGING's camera is at eye level.")),
])
def test_each_angle_class_is_named_in_the_explanation(angle, prose, expected):
    (finding,) = _story(vi=prose, angle=angle)
    assert (finding["level"], finding["explanation"].split("S1 ", 1)[1]) == expected


def test_a_door_state_finding_word_for_word_with_and_without_a_holder():
    board = _board(("S1", "The front door is closed.", "Draw it."))
    found = gate.after_storyboard(board, _doc(("S1", _cam(), {}), record=RECORD_PLAIN),
                                  [_facts_with("S1", [_door(AJAR, held_by="Jun")])])
    assert found == [{
        "code": "STEP45_STORYBOARD_DOOR_STATE", "level": "error", "shot_id": "S1",
        "fields": [{"source": "storyboard", "path": "frames[0].start_state", "value": "door is closed"},
                   {"source": "shot_facts", "path": "shot_facts[0].start_frame.doors[0].position", "value": AJAR}],
        "versions": _vd(board),
        "explanation": "The storyboard's start state says the front door is closed when S1 starts, but STAGING starts "
                       "the shot with it ajar, held by Jun. STAGING is the physical source the keyframe is drawn from; "
                       "correct the text or the staging so they agree."}]
    (unheld,) = _story("The front door is closed.", [_door(AJAR)])
    assert unheld["explanation"] == (
        "The storyboard's start state says the front door is closed when S1 starts, but STAGING starts the shot with it "
        "ajar. STAGING is the physical source the keyframe is drawn from; correct the text or the staging so they "
        "agree.")
    (nameless,) = _story("The door is closed.", [_door("open", name=None)])
    assert nameless["explanation"].startswith("The storyboard's start state says the door is closed when S1 starts, "
                                              "but STAGING starts the shot with it open. STAGING")
    (direction,) = _direction("현관문이 완전히 닫혀 있다.", [_door("open")])
    assert direction["explanation"].startswith("Direction's entry state says the front door is closed when S1 starts")
    assert direction["fields"][0] == {"source": "direction", "path": "direction.shots[0].entry_state",
                                      "value": "현관문이 완전히 닫혀"}
    assert direction["versions"] == _vd()


@pytest.mark.parametrize("position, start, said", [
    ("closed", "The front door is open.", "open"),
    (AJAR, "The front door is wide open.", "wide open"),
    ("open", "The front door is slightly open.", "ajar (open only a narrow gap)"),
    ("open", "The front door is closed.", "closed"),
    ("closed", "The front door is not closed.", "not closed"),
])
def test_each_door_class_is_named_in_the_explanation(position, start, said):
    (finding,) = _story(start, [_door(position)])
    assert f"says the front door is {said} when S1 starts" in finding["explanation"]


def test_a_material_finding_word_for_word_from_the_record_and_from_the_facts():
    found = _direction("", [_door("closed")], record=RECORD_WOOD, composition="회색 철문이 서 있다.")
    assert found == [{
        "code": "STEP45_DIRECTION_DOOR_MATERIAL", "level": "warning", "shot_id": "S1",
        "fields": [{"source": "direction", "path": "direction.shots[0].composition", "value": "철문이"},
                   {"source": "place_record", "path": "assets[1].description", "value": "a pale WOODEN door"}],
        "versions": _vd(),
        "explanation": "Direction describes the door of S1 as metal, but the place record makes it wood. The keyframe "
                       "draws the place record's door; correct the text."}]
    board = _board(("S1", "Mina stands.", "A steel door."))
    found = gate.after_storyboard(board, _doc(("S1", _cam(), {}), record=RECORD_PLAIN),
                                  [_facts_with("S1", [_door("closed", looks_like="pale wooden front door")])])
    assert found == [{
        "code": "STEP45_STORYBOARD_DOOR_MATERIAL", "level": "warning", "shot_id": "S1",
        "fields": [{"source": "storyboard", "path": "frames[0].visual_instruction", "value": "A steel door"},
                   {"source": "shot_facts", "path": "shot_facts[0].start_frame.doors[0].looks_like",
                    "value": "pale wooden front door"}],
        "versions": _vd(board),
        "explanation": "The storyboard describes the door of S1 as metal, but the place record makes it wood. The "
                       "keyframe draws the place record's door; correct the text."}]


def test_a_material_finding_joins_every_material_said_and_recorded():
    record = "A small flat. A wooden door, and beside it a glazed door."
    (finding,) = _story(vi="A steel door and a glazed door.", record=RECORD_WOOD)
    assert finding["explanation"].startswith("The storyboard describes the door of S1 as glass, metal, but the place "
                                             "record makes it wood.")
    (finding,) = _story(vi="A steel door.", record=record)
    assert "makes it glass, wood. The keyframe" in finding["explanation"]
    assert [f["value"] for f in finding["fields"]] == ["A steel door", "A wooden door", "it a glazed door"]


@pytest.mark.parametrize("text, cls", [
    ("A glazed door.", "glass"), ("A steel door.", "metal"), ("An oak door.", "wood"),
    ("유리 문이 보인다.", "glass"), ("철문이 보인다.", "metal"), ("나무 문이 보인다.", "wood"),
])
def test_each_material_class_is_named(text, cls):
    record = RECORD_STEEL if cls == "wood" else RECORD_WOOD
    (finding,) = _story(vi=text, record=record)
    assert finding["explanation"].startswith(f"The storyboard describes the door of S1 as {cls}, ")


def test_an_embrace_finding_word_for_word_with_and_without_a_hug_during_the_shot():
    (finding,) = _direction("준의 품에 안겨 있다.", people=APART, during=[None, "Jun waves.", "Jun hugs Mina."])
    assert finding == {
        "code": "STEP45_DIRECTION_EMBRACE_APART", "level": "warning", "shot_id": "S1",
        "fields": [{"source": "direction", "path": "direction.shots[0].entry_state", "value": "품에 안겨"},
                   {"source": "shot_facts", "path": "shot_facts[0].start_frame.in_frame[0].where",
                    "value": "Mina: in the entryway"},
                   {"source": "shot_facts", "path": "shot_facts[0].start_frame.in_frame[1].where",
                    "value": "Jun: in the corridor outside the front door"}],
        "versions": _vd(),
        "explanation": "Direction's entry state has the people of S1 in an embrace at the start, but STAGING's start "
                       "frame has them apart. The embrace happens during the shot (Jun hugs Mina.) The keyframe shows "
                       "the start frame, so the embrace is not drawn."}
    (plain,) = _direction("준의 품에 안겨 있다.", people=APART)
    assert plain["explanation"] == (
        "Direction's entry state has the people of S1 in an embrace at the start, but STAGING's start frame has them "
        "apart. The keyframe shows the start frame, so the embrace is not drawn.")


def test_versions_carry_the_scene_graph_digest_only_when_the_document_has_one():
    doc = _doc(("S1", _cam(), {"entry_state": "현관문이 닫혀 있다."}))
    del doc["sceneGraphDigest"]
    (finding,) = gate.before_storyboard(doc, [_facts_with("S1", [_door("open")])])
    assert finding["versions"] == {"directionDigest": "dd"}


# --- the shot size and the camera angle: readers' edges --------------------------------------------------------------


@pytest.mark.parametrize("head", ["a", "an", "the", "slight", "slightly", "tight", "tighter", "loose", "looser", "very",
                                  "static", "steady", "handheld", "locked-off", "gentle", "slow", "quick", "intimate",
                                  "cinematic", "dramatic", "clean", "simple", "frontal", "profile",
                                  "over-the-shoulder", "symmetrical", "centered", "centred", "single", "two-shot",
                                  "framing", "camera", "shot"])
def test_each_listed_head_word_counts_on_its_own(head):
    assert _size_codes("WS", f"{head.capitalize()} close-up of Mina.") == [(gate.STORYBOARD_SHOT_SIZE, "error")]


@pytest.mark.parametrize("size, prose, angle, expected", [
    ("CU", "Mina sits by the window in a medium shot.", "eye", [(gate.STORYBOARD_SHOT_SIZE, "error")]),  # camera word
    ("WS", "Mina sits by the window in a close-up shot.", "eye", [(gate.STORYBOARD_SHOT_SIZE, "error")]),  # after
    ("WS", "Mina waits. Close-up of Jun.", "eye", [(gate.STORYBOARD_SHOT_SIZE, "error")]),  # a new sentence
    ("WS", "Low-angle close-up of Jun.", "eye",
     [(gate.STORYBOARD_CAMERA_ANGLE_NEAR, "warning"), (gate.STORYBOARD_SHOT_SIZE, "error")]),
    ("MS", "Medium shot, eye level.", "high", [(gate.STORYBOARD_CAMERA_ANGLE_NEAR, "warning")]),
    ("WS", "Dutch angle, close-up of Mina.", "eye",
     [(gate.STORYBOARD_CAMERA_ANGLE, "error"), (gate.STORYBOARD_SHOT_SIZE, "error")]),
    ("WS", '"Tight" close-up of Mina.', "eye", []),  # a quoted word heads nothing
    ("EWS", "Medium shot of the town.", "eye", [(gate.STORYBOARD_SHOT_SIZE, "error")]),
    ("ECU", "Close-up of the cup.", "eye", [(gate.STORYBOARD_SHOT_SIZE_NEAR, "warning")]),
    ("ECU", "Extreme close-up of the cup.", "eye", []),
    ("WS", "Wide shot of the room; close-up of the cup.", "eye", []),  # the closest size counts
    ("XLS", "Close-up of Mina.", "eye", []),  # a size off the scale is not compared
])
def test_a_size_or_angle_reading_edge(size, prose, angle, expected):
    assert _size_codes(size, prose, angle) == expected


def test_the_closest_size_breaks_a_tie_by_the_smaller_class_and_names_its_field():
    (finding,) = _story(vi="Medium full shot; medium close-up.", size="MS")
    assert finding["fields"][0] == {"source": "storyboard", "path": "frames[0].visual_instruction",
                                    "value": "medium close-up"}
    (finding,) = _story(start="Medium shot of Mina.", vi="Full shot of the room.", size="WS")
    assert finding["fields"][0] == {"source": "storyboard", "path": "frames[0].visual_instruction", "value": "Full shot"}
    (finding,) = _story(start="Low-angle view.", vi="Eye-level view.", angle="top")
    assert (finding["code"], finding["fields"][0]) == (gate.STORYBOARD_CAMERA_ANGLE, {
        "source": "storyboard", "path": "frames[0].visual_instruction", "value": "Eye-level"})


# --- English door states: readers' edges ------------------------------------------------------------------------------


@pytest.mark.parametrize("word", [
    "on", "onto", "at", "to", "toward", "towards", "in", "into", "by", "near", "beside", "behind", "from", "through",
    "past", "of", "with", "under", "over", "against", "across", "around", "beyond", "inside", "outside", "upon", "the",
    "a", "an", "her", "his", "their", "its", "my", "your", "our", "this", "that", "these", "those", "and", "or", "but",
    "is", "are", "was", "were", "as", "while", "so", "then", "now", "she", "he", "they", "it", "we", "i", "you", "him",
    "them", "me", "us", "eyes", "eye", "lips", "mouth", "hand", "hands", "fist", "fists", "lonely"])
def test_each_listed_function_word_unties_on_its_own(word):
    assert _story(f"The closed {word} door.", [_door("open")]) == []
    assert _codes(_story("The closed front door.", [_door("open")])) == [STATE]


@pytest.mark.parametrize("degree", ["half", "partially", "partly", "slightly", "barely", "just", "a little", "a crack"])
def test_each_ajar_degree_reads_ajar(degree):
    assert _codes(_story(f"The front door is {degree} open.", [_door("open")])) == [OPENING]


@pytest.mark.parametrize("degree", ["wide", "fully", "completely", "all the way"])
def test_each_full_degree_reads_wide_open(degree):
    assert _codes(_story(f"The front door is {degree} open.", [_door(AJAR)])) == [OPENING]


@pytest.mark.parametrize("word", ["wardrobe", "closet", "cabinet", "cupboard", "fridge", "refrigerator", "car",
                                  "elevator", "lift", "train", "bus", "taxi", "oven", "locker", "shower", "bathroom",
                                  "toilet", "bedroom", "kitchen", "balcony", "garage", "back", "side", "glass",
                                  "sliding", "screen", "cell", "store", "shop", "neighbor's", "neighbour's", "next"])
def test_each_other_kind_of_door_is_not_the_place_s_door_unless_the_facts_say_so(word):
    assert _story(f"The {word} door is closed.", [_door("open")]) == []
    assert _codes(_story(f"The {word} door is closed.", [_door("open", name=f"{word} door")])) == [STATE]


def test_the_facts_door_s_look_names_its_kind_too():
    assert _codes(_story("The wardrobe door is closed.", [_door("open", name="door", looks_like="wardrobe of oak")])) \
        == [STATE]


@pytest.mark.parametrize("start, position, expected", [
    ("The front door stands cracked open.", "open", [OPENING]),
    ("The front door is ajar.", "open", [OPENING]),
    ("The front door is locked.", "open", [STATE]),
    ("A half-open front door.", "open", [OPENING]),
    ("The front door is all the way open.", AJAR, [OPENING]),
    ("The front door is not fully closed.", "closed", []),  # negated with a degree: too vague
    ("The front door is not open.", "open", [STATE]),  # not open: closed
    ("Mina waits by the not exactly closed front door.", "open", []),  # negated two words before
    ("No closed front door is seen.", "open", []),  # negated at the text's start
    ("Never " + "a" * 34 + " closed front door.", "open", [STATE]),  # the negation is beyond the 40-character window
    ("Never the closed front door.", "open", []),
    ("The front door is not fully closed. Mina sees the closed front door.", "open", [STATE]),
    ("Mina leans on the door left ajar.", "closed", []),  # the door is an object
    ("Mina leans on the door, which is ajar.", "closed", [STATE]),  # "which" names the door
    ("On the old big front door left ajar.", "closed", [STATE]),  # the preposition is five words back
    ("On it, the door is closed.", "open", [STATE]),  # another clause
    ("On the door left ajar.", "closed", []),
    ("Xon " + "a" * 56 + " door left ajar.", "closed", []),  # the preposition just inside the 60-character window
    ("The door beside the shoe racks are closed.", "open", []),  # "are": another subject
    ("The door beside the shoe racks were closed.", "open", []),
    ("Mina sees the train closed front door.", "open", [STATE]),  # the words before the state never name the door
    ("Mina waits by the locked lonely front door.", "open", []),  # an -ly word unties
    ("In the car, the front door is closed.", "open", [STATE]),  # the car is in another clause
    ("Car front door is closed.", "open", []),
    ("Xcar " + "a" * 55 + " door is closed.", "open", []),  # "car" just inside the window
    ("Mina's car old grey front door is closed.", "open", [STATE]),  # three words back only
    ("The car-lock front door is closed.", "open", [STATE]),
    ("The front door is closed. The front door is ajar.", "open", []),  # both said: ambiguous
    ("The front door is closed. The front door is wide open.", AJAR, []),
])
def test_an_english_door_state_edge(start, position, expected):
    assert _codes(_story(start, [_door(position)])) == expected


@pytest.mark.parametrize("position", ["closed (latched)", "locked", "shut", "closed"])
def test_each_closed_facts_position_is_closed(position):
    assert _codes(_story("The front door is open.", [_door(position)])) == [STATE]


def test_an_unreadable_facts_position_is_never_compared():
    assert _story("The front door is closed.", [_door("half way")]) == []


def test_two_doors_each_statement_names_its_door():
    doors = [_door("open"), _door("open", name="back door")]
    (finding,) = _story("The front door is closed.", doors)
    assert finding["fields"][1]["path"] == "shot_facts[0].start_frame.doors[0].position"
    (finding,) = _story("The back door is closed.", doors)
    assert finding["fields"][1]["path"] == "shot_facts[0].start_frame.doors[1].position"
    assert _story("The door is closed.", doors) == []  # names neither
    assert _story("현관문이 닫혀 있다.", doors) == []  # Korean names neither
    assert _story("The front door is closed.", [_door("open"), _door("open", name="front gate door")]) == []  # both
    the = [_door("open", name="the front door"), _door("open", name="the back door")]
    assert _codes(_story("The front door is closed.", the)) == [STATE]


def test_a_door_entry_that_is_not_a_mapping_is_ignored():
    assert _codes(_story("The front door is closed.", [None, _door("open")])) == [STATE]


# --- Korean door states: readers' edges -------------------------------------------------------------------------------


@pytest.mark.parametrize("prefix", ["현관철", "현관", "철제", "강철", "스틸", "금속", "철", "쇠", "나무", "목재", "원목",
                                    "유리", "출입", "대", "앞", "뒷", "정", "미닫이", "여닫이", "방화", ""])
def test_each_korean_door_prefix_names_a_door(prefix):
    assert D_STATE in _codes(_direction(f"{prefix}문이 닫혀 있다.", [_door("open")]))


@pytest.mark.parametrize("particle", ["", "이", "가", "은", "는", "도"])
def test_each_subject_particle_reads_the_state_after_the_door(particle):
    assert _codes(_direction(f"현관문{particle} 닫혀 있다.", [_door("open")])) == [D_STATE]


@pytest.mark.parametrize("degree", ["살짝", "조금", "약간", "반쯤", "빼꼼", "빼꼼히", "빠끔", "빠끔히", "비좁게", "좁게",
                                    "가늘게", "틈만"])
def test_each_korean_ajar_degree_reads_ajar(degree):
    assert _codes(_direction(f"현관문이 {degree} 열려 있다.", [_door("open")])) == [D_OPENING]


@pytest.mark.parametrize("degree", ["활짝", "완전히", "크게", "한껏"])
def test_each_korean_full_degree_reads_wide_open(degree):
    assert _codes(_direction(f"현관문이 {degree} 열려 있다.", [_door(AJAR)])) == [D_OPENING]


@pytest.mark.parametrize("adverb", ["굳게", "꽉", "단단히", "이미", "여전히", "아직", "아직도", "계속", "그대로", "꼭",
                                    "살며시", "조용히", "반", "다시"])
def test_each_korean_state_adverb_may_stand_between_door_and_state(adverb):
    assert _codes(_direction(f"현관문이 {adverb} 닫혀 있다.", [_door("open")])) == [D_STATE]


@pytest.mark.parametrize("colour", ["회색", "회색빛", "잿빛", "흰", "하얀", "흰색", "검은", "검정", "까만", "검정색", "갈색",
                                    "밤색", "고동색", "녹색", "초록", "초록색", "파란", "푸른", "붉은", "빨간", "은색", "은빛",
                                    "금색", "베이지색", "짙은", "옅은", "어두운", "밝은", "낡은"])
def test_each_korean_colour_or_adjective_may_stand_between_state_and_door(colour):
    assert _codes(_direction(f"닫힌 {colour} 현관문 앞에 선다.", [_door("open")])) == [D_STATE]


@pytest.mark.parametrize("ko, en", [
    ("옷장", "wardrobe"), ("장롱", "wardrobe"), ("붙박이장", "wardrobe"), ("냉장고", "fridge"), ("엘리베이터", "elevator"),
    ("승강기", "elevator"), ("차", "car"), ("자동차", "car"), ("화장실", "bathroom"), ("욕실", "bathroom"),
    ("베란다", "balcony"), ("발코니", "balcony"), ("창고", "store"), ("서랍", "drawer"), ("침실", "bedroom"),
    ("부엌", "kitchen"), ("주방", "kitchen")])
def test_each_korean_other_door_word_is_not_the_place_s_door_unless_the_facts_say_so(ko, en):
    assert _direction(f"{ko} 문이 닫혀 있다.", [_door("open")]) == []
    assert _codes(_direction(f"{ko} 문이 닫혀 있다.", [_door("open", name=f"{en} door")])) == [D_STATE]


@pytest.mark.parametrize("entry_state, position, expected", [
    ("현관문이 열리지 않는다.", "open", [D_STATE]),  # not opening: closed
    ("현관문이 열리지, 않는다.", "open", [D_STATE]),
    ("그녀는 닫힌 현관문, 그리고 창문을 본다.", "open", [D_STATE]),
    ("현관문에 닫힌 창문이 비친다.", "open", []),  # not the door's subject
    ("현관문이 아직 계속 그대로 닫혀 있다.", "open", []),  # the state is four eojeols on
    ("닫힌 회색 현관문 앞에 선다.", "open", [D_STATE]),
    ("닫힌 하얀 회색 나무 현관문 앞에 선다.", "open", []),  # the state is four eojeols back
    ("활짝 열린, 현관문 앞에 선다.", "closed", [D_STATE]),
    ("망가진 현관문이 닫혀 있다.", "open", [D_STATE]),
    ("문이 닫혀 있는 옷장", "open", [D_STATE]),
    ("옷장, 문이 닫혀 있다.", "open", []),
    ("현관문이 닫혀 있지 않다.", "closed", [D_STATE]),  # not closed
    ("현관문이 열려 있지 않다.", "open", [D_STATE]),  # closed
    ("현관문이 잠겨 있지 않다.", "open", []),  # negated with another state form: too vague
    ("현관문이 잠겨 있지 않다. 현관문이 닫혀 있다.", "open", [D_STATE]),
    ("현관문이 닫혀 못 들어간다.", "open", []),
    ("현관문은 잠김 아니다.", "open", []),
    ("현관문이 열려 않는다.", "closed", []),
    ("현관문이 닫혔다", "open", [D_STATE]),  # the state is the last word
    ("현관문이 닫히지 않는다", "closed", [D_STATE]),
    ("열린 현관문 앞에서 살짝", "open", []),  # a degree only before the state counts
    ("살짝, 열린 현관문 앞에 선다.", "open", [D_OPENING]),
    ("열린 현관문 앞에 선다.", AJAR, []),  # plain open agrees with ajar
    ("(현관문이 닫혀 있다)", "open", [D_STATE]),
])
def test_a_korean_door_state_edge(entry_state, position, expected):
    assert _codes(_direction(entry_state, [_door(position)])) == expected


@pytest.mark.parametrize("entry_state, phrase", [
    ("굳게 닫힌 현관문 앞에 선다.", "굳게 닫힌 현관문"),
    ("그녀가 굳게 닫힌 회색 현관문 앞에 선다.", "굳게 닫힌 회색 현관문"),
    ("현관문이 닫혀 있지 않은 채 바람이 분다.", "현관문이 닫혀 있지 않은"),
    ("현관문이 열려 있지 않다.", "현관문이 열려 있지 않다"),
])
def test_a_korean_door_finding_quotes_its_phrase(entry_state, phrase):
    position = "closed" if "닫혀 있지" in entry_state else "open"
    (finding,) = _direction(entry_state, [_door(position)])
    assert finding["fields"][0]["value"] == phrase


# --- materials: readers' edges ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("word, record", [
    *((w, RECORD_STEEL) for w in ("wood", "wooden", "timber", "oak", "pine", "walnut", "mahogany", "teak",
                                  "plywood")),
    *((w, RECORD_WOOD) for w in ("metal", "metallic", "steel", "iron", "aluminium", "aluminum", "glass", "glazed")),
])
def test_each_english_material_word_names_a_material(word, record):
    prose = "The door is made of glass." if word == "glass" else f"A {word} door."
    assert _codes(_story(vi=prose, record=record)) == [S_MATERIAL]


def test_a_glass_door_is_another_door_not_a_material():
    """"glass" is also another kind of door's word (``_OTHER_DOOR``): "a glass door" names a door other than the place's
    and is never read for the material; "made of glass" and "glazed" are."""
    assert _story(vi="A glass door.", record=RECORD_WOOD) == []


@pytest.mark.parametrize("word, record", [
    *((w, RECORD_STEEL) for w in ("나무", "목재", "원목")),
    *((w, RECORD_WOOD) for w in ("철제", "강철", "스틸", "금속", "철판", "철", "쇠", "유리")),
])
def test_each_korean_material_word_names_a_material(word, record):
    assert _codes(_direction(composition=f"{word} 문 앞에 선다.", doors=[_door("closed")], record=record)) == [
        D_MATERIAL]


@pytest.mark.parametrize("made", ["된", "만든", "만들어진"])
def test_a_korean_made_of_phrase_names_the_material(made):
    (finding,) = _direction(composition=f"나무로 {made} 문 앞에 선다.", doors=[_door("closed")], record=RECORD_STEEL)
    assert finding["fields"][0]["value"] == f"나무로 {made} 문"


@pytest.mark.parametrize("colour", [
    "grey", "gray", "green", "blue", "red", "black", "white", "brown", "silver", "gold", "golden", "beige", "cream",
    "ivory", "navy", "teal", "yellow", "orange", "pink", "purple", "charcoal", "tan", "bronze", "copper", "coloured",
    "colored", "toned", "tone", "tinted", "hued", "dark", "light", "pale", "blonde", "olive", "slate"])
def test_each_listed_colour_names_a_colour_on_its_own(colour):
    assert _story(vi=f"A steel {colour} door.", record=RECORD_WOOD) == []


@pytest.mark.parametrize("suffix", ["clad", "plated", "sheathed", "faced", "covered"])
def test_each_hyphenated_material_suffix_names_the_material(suffix):
    (finding,) = _story(vi=f"A steel-{suffix} door.", record=RECORD_WOOD)
    assert finding["fields"][0]["value"] == f"A steel-{suffix} door"


@pytest.mark.parametrize("stop", ["handle", "handles", "knob", "knobs", "lever", "levers", "frame", "frames", "hinge",
                                  "hinges", "lock", "locks", "plate", "and", "or", "with", "of", "on", "to", "toward",
                                  "towards", "at", "in", "into", "by", "from", "beside", "behind", "near", "past",
                                  "through", "is", "are", "was", "were", "while", "as"])
def test_each_stop_word_ends_the_material_modifiers(stop):
    assert _story(vi=f"A steel {stop} door.", record=RECORD_WOOD) == []


@pytest.mark.parametrize("prose, expected", [
    ("A heavy steel door.", "A heavy steel door"),
    ("A steel heavy door.", "A steel heavy door"),  # the material two words back
    ("A steel-door.", "A steel- door"),
    ("The door is made of oak.", "door is made of oak"),
])
def test_an_english_material_quotes_its_phrase(prose, expected):
    record = RECORD_STEEL if "oak" in prose else RECORD_WOOD
    (finding,) = _story(vi=prose, record=record)
    assert [f["value"] for f in finding["fields"] if f["source"] == "storyboard"] == [expected]


def test_a_hyphenated_panel_names_no_material():
    assert _story(vi="An oak-panelled door.", record=RECORD_STEEL) == []


@pytest.mark.parametrize("composition, phrase", [
    ("철제 현관 문이 보인다.", "철제 현관 문이"),
    ("현관철문이 보인다.", "현관철문이"),
    ("현관문의 금속 모서리가 보인다.", "현관문의 금속"),
    ("철제, 현관문이 보인다.", "철제, 현관문이"),
])
def test_a_korean_material_quotes_its_phrase(composition, phrase):
    (finding,) = _direction(composition=composition, doors=[_door("closed")], record=RECORD_WOOD)
    assert finding["fields"][0]["value"] == phrase


@pytest.mark.parametrize("field", ["entry_state", "composition", "focus", "camera_movement", "exit_state", "purpose"])
def test_each_direction_field_is_read_for_the_material(field):
    fields = {field: "A steel door."}
    entry_state = fields.pop("entry_state", "")
    (finding,) = _direction(entry_state, [_door("closed")], record=RECORD_WOOD, **fields)
    assert finding["fields"][0]["path"] == f"direction.shots[0].{field}"


@pytest.mark.parametrize("field", ["start_state", "visual_instruction"])
def test_each_frame_field_is_read_for_the_material(field):
    texts = {"start_state": "Mina stands.", "visual_instruction": "Draw it.", field: "A steel door."}
    (finding,) = _story(texts["start_state"], vi=texts["visual_instruction"], record=RECORD_WOOD)
    assert finding["fields"][0]["path"] == f"frames[0].{field}"


def test_an_acting_instruction_is_read_for_the_material_and_a_bad_entry_is_ignored():
    found = _direction("", [_door("closed")], record=RECORD_WOOD,
                       acting=[None, {"instruction": "Mina leans on a steel door."}])
    assert [f["path"] for f in found[0]["fields"]][0] == "direction.shots[0].acting[1].instruction"


def _record_doc(assets, ids=("CHAR:C_A", "BG:L_FLAT")):
    doc = _doc(("S1", _cam(), {}))
    doc["direction"]["shots"][0]["asset_ids"] = list(ids)
    doc["assets"] = assets
    return doc


@pytest.mark.parametrize("asset, expected", [
    ({"asset_id": "BG:L_FLAT", "kind": "background", "description": RECORD_WOOD}, [S_MATERIAL]),
    ({"asset_id": "LOC:L_FLAT", "kind": "background", "description": RECORD_WOOD}, [S_MATERIAL]),  # kind alone
    ({"asset_id": "BG:L_FLAT", "kind": "scene", "description": RECORD_WOOD}, [S_MATERIAL]),  # the ID alone
    ({"asset_id": "CHAR:C_A", "kind": "character", "description": RECORD_WOOD}, []),  # not a place
    ({"asset_id": "BG:L_OTHER", "kind": "background", "description": RECORD_WOOD}, []),  # not the shot's
])
def test_the_place_record_is_the_shot_s_background(asset, expected):
    doc = _record_doc([None, asset], ids=("CHAR:C_A", "BG:L_FLAT", "LOC:L_FLAT"))
    found = gate.after_storyboard(_board(("S1", "Mina stands.", "A steel door.")), doc, [_facts_with("S1")])
    assert _codes(found) == expected


def test_the_record_wins_over_the_facts_door_and_over_other_assets():
    doc = _record_doc([{"asset_id": "BG:L_FLAT", "kind": "background", "description": RECORD_WOOD},
                       {"asset_id": "CHAR:C_A", "kind": "character", "description": "A janitor by a steel door."},
                       {"asset_id": "BG:L_OTHER", "kind": "background", "description": RECORD_STEEL}])
    facts = [_facts_with("S1", [_door("closed", looks_like="a grey steel door")])]
    found = gate.after_storyboard(_board(("S1", "Mina stands.", "A steel door.")), doc, facts)
    assert _codes(found) == [S_MATERIAL]
    assert [f["source"] for f in found[0]["fields"]] == ["storyboard", "place_record"]


# --- the embrace: readers' edges --------------------------------------------------------------------------------------


@pytest.mark.parametrize("word", ["아이", "아기", "애", "동생", "엄마", "어머니", "아빠", "아버지", "친구", "소년", "소녀",
                                  "남자", "여자", "그", "그녀", "언니", "누나", "오빠", "형", "딸", "아들", "할머니",
                                  "연인", "사람", "아내", "남편", "둘"])
def test_each_person_word_is_a_person_to_embrace(word):
    assert _codes(_direction(f"{word}를 안고 있다.", people=APART)) == [EMBRACE]


@pytest.mark.parametrize("body", ["어깨", "품", "손", "손목", "얼굴", "눈", "눈동자", "머리", "머리칼", "머리카락", "등", "귓가",
                                  "뺨", "입술", "표정", "전신", "몸", "팔", "허리", "목", "목소리", "시선", "이마", "볼"])
def test_each_body_part_teaches_a_name(body):
    assert _codes(_direction("민아를 안고 있다.", people=APART, focus=f"민아의 {body} 너머로 본다.")) == [EMBRACE]


@pytest.mark.parametrize("entry_state, fields, expected", [
    ("아이를 두 팔로 꼭 안고 있다.", {}, []),  # the object is four eojeols back
    ("그녀는 (아이를) 안고 있다.", {}, [EMBRACE]),
    ("인형을 안고 있다.", {}, []),  # a doll ends with 형, a one-letter word
    ("옛친구를 안고 있다.", {}, [EMBRACE]),  # ends with 친구
    ("민준이를 안고 있다.", {"focus": "민준의 어깨 너머로 본다."}, [EMBRACE]),
    ("두 팔로 안고 있다.", {}, []),  # no object
    ("민아를 안고 있다.", {"acting": [None, {"instruction": "민아의 어깨를 감싼다."}]}, [EMBRACE]),
    ("포옹하지 않는다.", {}, []),  # negated, short text
    ("두 사람은 포옹하였었다     있지 않다.", {}, [EMBRACE]),  # the negation is beyond the 12-character window
])
def test_an_embrace_reading_edge(entry_state, fields, expected):
    assert _codes(_direction(entry_state, people=APART, **fields)) == expected


@pytest.mark.parametrize("entry_state, phrase", [
    ("준이 미나를 끌어안아 토닥인다.", "끌어안아"),
    ("미나를 꼭 끌어안는다", "끌어안는다"),
    (" 포옹한 채 서 있다.", "포옹한"),
    ("Jun and Mina are embracing.", "embracing"),
])
def test_an_embrace_finding_quotes_its_phrase(entry_state, phrase):
    (finding,) = _direction(entry_state, people=APART)
    assert finding["fields"][0]["value"] == phrase


@pytest.mark.parametrize("people, expected", [
    ([_person("Mina", "in the entryway", holding=["Jun"]), _person("Jun", "outside")], []),  # holds a person
    ([_person("Mina", "in the entryway", holding=["phone"]), _person("Jun", "outside")], [EMBRACE]),
    ([_person("Mina", "in the entryway", facing="Jun, arms around him"), _person("Jun", "outside")], []),
    ([{"name": "Mina", "where": "in the entryway"}, _person("Jun", "outside")], [EMBRACE]),  # no holding listed
    ([_person("Mina", "in the entryway", holding=[None]), {"where": "by the bed"}], [EMBRACE]),  # a nameless person
])
def test_the_start_frame_has_the_people_apart_only_without_contact(people, expected):
    assert _codes(_direction("준의 품에 안겨 있다.", people=people)) == expected


def test_people_partly_in_or_out_of_frame_count_and_are_named_by_their_group():
    facts = _facts_with("S1", people=[_person("Mina", "in the entryway")])
    facts["start_frame"]["partly_in_frame"] = [None, _person("Jun", "at the edge")]
    facts["start_frame"]["not_in_frame"] = [_person("Ara", "behind the camera")]
    doc = _doc(("S1", _cam(), {"entry_state": "준의 품에 안겨 있다."}))
    (finding,) = gate.before_storyboard(doc, [facts])
    assert [f["path"] for f in finding["fields"][1:]] == [
        "shot_facts[0].start_frame.in_frame[0].where", "shot_facts[0].start_frame.partly_in_frame[0].where",
        "shot_facts[0].start_frame.not_in_frame[0].where"]


# --- scope, order, unchecked ------------------------------------------------------------------------------------------


def _two_scene_doc():
    doc = _doc(("S1", _cam("MS"), {}), ("S2", _cam("MS"), {}))
    graph = doc["sceneGraphs"]["SC1"]["graph"]
    s2 = graph["scene"]["shots"].pop()
    doc["sceneGraphs"]["SC2"] = {"graph": {"scene": {"scene_id": "SC2", "shots": [s2]}}}
    return doc


def test_a_shot_of_the_second_scene_graph_names_its_own_path():
    doc = _two_scene_doc()
    board = _board(("S1", "Mina stands.", "Draw it."), ("S2", "Mina stands.", "Full shot of the room."))
    (finding,) = gate.after_storyboard(board, doc, [_facts("S1"), _facts("S2")])
    assert finding["fields"][1]["path"] == "sceneGraphs.SC2.graph.scene.shots[0].camera.size"


def test_malformed_entries_are_skipped_not_raised():
    doc = _doc(("S1", _cam(), {"entry_state": "현관문이 닫혀 있다."}))
    doc["direction"]["shots"].insert(0, None)
    facts = [None, _facts_with("S1", [_door("open")])]
    assert _codes(gate.before_storyboard(doc, facts)) == [D_STATE]
    board = {"frames": [None, {"shot_id": "S1", "start_state": "The front door is closed.", "visual_instruction": ""}]}
    assert _codes(gate.after_storyboard(board, doc, facts)) == [STATE]
    assert gate.unchecked(doc, facts, [None], board) == []


def test_the_uncompared_camera_is_listed_once_per_shot_word_for_word():
    doc = _doc(("S1", {"size": None, "angle": "pov"}, {}))
    board = _board(("S1", "Mina stands.", "Close-up."), ("S1", "Mina stands.", "Close-up."))
    camera: list = []
    assert gate.after_storyboard(board, doc, [_facts("S1")], camera) == []
    assert camera == [
        {"shot_id": "S1", "why": "STAGING's camera size (None) is not on the compared scale: the frame's shot size is "
                                 "not checked"},
        {"shot_id": "S1", "why": "STAGING's camera angle (pov) is not compared: the frame's camera angle is not "
                                 "checked"}]


def test_unchecked_word_for_word_and_each_reason_once():
    doc = _doc(("S1", _cam(), {}), ("S2", _cam(), {}), ("S3", _cam(), {}))
    facts = [_facts("S2"), _facts("S3")]
    board = _board(("S2", "Mina stands.", "Draw it."))
    out = gate.unchecked(doc, facts, [], board, camera_unchecked=[{"shot_id": "S3", "why": "w"},
                                                                    {"shot_id": "S2", "why": "v"}])
    assert out == [
        {"shot_id": "S1", "why": "no shot facts: no current stamped STAGING shot holds it; nothing of the shot is "
                                 "checked"},
        {"shot_id": "S2", "why": "v"},
        {"shot_id": "S3", "why": "no storyboard frame: 05 returned none for the shot; the frame's size, angle, door "
                                 "state and door material are not checked"}]
    skipped = [{"sceneId": "SC1", "reason": "ENGINE_ERROR", "shots": ["S1"]}]
    assert gate.unchecked(doc, facts, skipped)[0]["why"] == (
        "no shot facts: the reader skipped scene SC1 (ENGINE_ERROR); nothing of the shot is checked")
    assert gate.unchecked(doc, facts) == [out[0]]


# --- second round (campaign 20261209T042410-aaa03e): the words at the end of the text --------------------------------


@pytest.mark.parametrize("entry_state, position, expected", [
    ("현관문이 잠겨 있지", "open", [D_STATE]),  # the negation's words run past the text: the state stands
    ("현관문이 닫혀 있지", "open", [D_STATE]),
    ("현관문이 잠겨 있지 않아 바람이 분다.", "open", []),  # negated two words on, not at the text's end
    ("회색 현관문 옆 닫힌", "open", []),  # the lookback never wraps round to the text's last word
])
def test_a_korean_state_at_the_text_s_end(entry_state, position, expected):
    assert _codes(_direction(entry_state, [_door(position)])) == expected


@pytest.mark.parametrize("composition, expected", [
    ("현관문의", []),  # a genitive door word at the end has no material after it
    ("현관문의 금속.", [D_MATERIAL]),
])
def test_a_korean_genitive_material_at_the_text_s_end(composition, expected):
    assert _codes(_direction(composition=composition, doors=[_door("closed")], record=RECORD_WOOD)) == expected


def test_an_off_scale_camera_size_is_named_in_unchecked():
    camera: list = []
    gate.after_storyboard(_board(("S1", "Mina stands.", "Close-up.")), _doc(("S1", _cam("XLS"), {})), [_facts("S1")],
                          camera)
    assert camera == [{"shot_id": "S1", "why": "STAGING's camera size (XLS) is not on the compared scale: the "
                                                "frame's shot size is not checked"}]
