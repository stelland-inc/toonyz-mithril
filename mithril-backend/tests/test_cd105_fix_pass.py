"""CD-105 fix pass (independent review ``cd105-2026-12-08/03-review.md``, READY WITH CONDITIONS): R-1 to R-7, R-9, R-10
and the information gaps the reviewer listed, on the demo's scene (``fixtures/cd105_handoff_scene.json``) and the
reviewer's probes (``cd105-2026-12-08/review/``) as failing inputs. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_carry import (
    OUTSIDE_DOOR,
    _describe,
    _on,
    _questions,
    _scene3,
    keyframe,
)
from tests.test_cd105_handoff_off_baseline import FIX, SHADOWS, _direction, clip_env, keyframe_env

DOOR = "Pale wooden front door of Mina's flat with a steel lever handle"
DOOR_MID = "pale wooden front door of Mina's flat with a steel lever handle"
ENTRY = "Tiled entryway inside Mina's flat, just inside the front door"
ENTRY_MID = "tiled entryway inside Mina's flat, just inside the front door"
HALL = "Building corridor outside Mina's front door"
HALL_MID = "building corridor outside Mina's front door"
WINS = ("Where any other text in this request disagrees with STAGING about who stands where or whether a door is open, "
        "STAGING wins.")
DOORWAY_SET = ("SET (the camera stands inside this place at its door, looking out through it; keep how the door looks):\n"
               f"- The door and its frame: {OUTSIDE_DOOR}.\n"
               "- The people in frame stand beyond the open door, outside this place; of the room, only the edge of the "
               "doorway in front of the camera may appear.")
CAMERA_IN = f"Camera: in the {ENTRY_MID}, on the inside of the {DOOR_MID}, looking toward the {HALL_MID}."
CAMERA_OUT = f"Camera: in the {HALL_MID}, on the outside of the {DOOR_MID}, looking toward the {ENTRY_MID}."


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def lines(block: str) -> list[str]:
    return block.split("\n")


def _zones(**descriptions):
    return {z: {"zone_id": z, "description": d} for z, d in descriptions.items()}


DOORS = {"d": {"opening_id": "d", "between": ["a", "b"], "description": "the door"}}


# --- R-1: the outside rule is anchored to the door, the dwelling or the building --------------------------------------


BEYOND = [
    "Apartment corridor outside Narin's front door",
    "exterior apartment building corridor just outside the front door",
    "Corridor beyond the front door",
    "현관문 바깥 복도",
    "현관 밖",
    "apartment corridor",
    "Building corridor by Mina's front door",
    "the street in front of the shop",
    "EXTERIOR walkway",
    "the landing outside the flat",
]
NOT_BEYOND = [  # (description, unsure: the far-side warning is still raised)
    ("living room, rain visible outside the window", False),
    ("Living room of Mina's flat, city lights outside the window", False),
    ("창밖으로 야경이 보이는 거실", False),
    ("방 안, 불빛밖에 없는 어두운 구석", False),
    ("inner hallway, not outside", True),  # T-2: a hallway hints
    ("the desk by the outside wall", False),
    ("the outsider's corner", False),
    ("the hall outside the bathroom", True),
    ("the landing outside the bedroom", True),
    ("the balcony outside the living room", True),
    ("corridor by the door", True),
    ("복도", True),  # spot-check S-1: a bare corridor may be the flat's own (거실 옆 복도): a hint, never beyond
]


@pytest.mark.parametrize("text", BEYOND)
def test_r1_a_zone_placed_outside_the_door_or_the_dwelling_is_beyond(text):
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a="the entryway inside the flat", b=text)
    assert set(carry.beyond_zones(zones, DOORS, roomless=True)) == {"b"}
    assert carry.unsure_zones(zones, DOORS, roomless=True) == set()


@pytest.mark.parametrize("text,unsure", NOT_BEYOND)
def test_r1_window_wall_view_negation_and_inner_rooms_are_never_beyond(text, unsure):
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a=text, b="small kitchen")
    assert carry.beyond_zones(zones, DOORS, roomless=True) == {}
    assert ("a" in carry.unsure_zones(zones, DOORS, roomless=True)) is unsure


def test_r1_two_outside_sides_or_a_room_give_nothing():
    from app.core import rc3_handoff_carry as carry

    both = _zones(a="apartment corridor", b="corridor outside the front door")
    assert carry.beyond_zones(both, DOORS, roomless=True) == {} and carry.unsure_zones(both, DOORS, True) == set()
    one = _zones(a="the entryway", b="apartment corridor")
    assert carry.beyond_zones(one, DOORS, roomless=False) == {} and carry.unsure_zones(one, DOORS, False) == set()


def test_r1_the_reviewer_s_living_room_keeps_its_interior(registered):
    """``review/probe_false_positive.py``: a living room with a window view, a kitchen through the door."""
    from app.core import rc3_handoff_carry as carry

    doc = _describe(_direction(), "zone_entry", "Living room of Mina's flat, city lights outside the window")
    _describe(doc, "zone_hallway", "Narrow kitchen of Mina's flat")
    for shot_id in ("S03_SH01", "S03_SH02", "S03_SH05", "S03_SH06", "S03_SH07"):
        facts = carry.facts_for_shot(doc, shot_id)
        assert facts["set"] is None and facts["beyond"] == [] and facts["farSide"] == [], shot_id
    block = keyframe("S03_SH01", doc)
    assert "on the outside of" not in block and "on the inside of" not in block


def test_r1_an_unsure_far_side_is_warned_about_and_nothing_else_changes(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _describe(_direction(), "zone_hallway", "corridor by the door")
    facts = carry.facts_for_shot(doc, "S03_SH07")
    assert facts["beyond"] == [] and facts["set"] is None
    assert facts["farSide"] == [{"door": DOOR, "zone": "corridor by the door"}]
    assert "on the outside of" not in keyframe("S03_SH07", doc)


# --- R-2: inside, looking out through the open door (demo S03_SH02, frame 3-2) ------------------------------------------


def test_r2_sh02_gets_the_doorway_set_and_no_interior_question(registered):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places, rc3_shot_spec

    doc = _direction()
    facts = carry.facts_for_shot(doc, "S03_SH02")
    assert facts["set"] == {"camera": False, "doorway": True, "door": DOOR}
    spec = rc3_shot_spec.build(doc, "S03_SH02", set())
    how = {"faced": None, "source": "roomless:doorway", "outside": True}
    assert rc3_places.room_set(FIX["placeRecord"], SHADOWS["no_room"], spec, beyond=facts["set"]) == (DOORWAY_SET, how)
    frame = {"placeSet": {"BG:L1": {}}, "cameraShadow": SHADOWS["no_room"], "shotSpec": spec, "roomSet": how}
    assert rc3_places.clip_room_set(FIX["placeRecord"], frame, beyond=facts["set"]) == (DOORWAY_SET,
                                                                                       {**how, "set": "placed"})
    assert not any("fixed elements" in i["question"] for i in _questions("S03_SH02"))


def test_r2_with_the_door_shut_the_doorway_set_does_not_apply(registered):  # holds today; pins the guard
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    _scene3(doc)["stamp"]["reader"]["entry"]["openings"]["door_front"]["position"] = "closed"
    assert carry.facts_for_shot(doc, "S03_SH02")["set"] is None


@pytest.mark.asyncio
async def test_r2_the_keyframe_and_the_clip_of_sh02_agree(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, "S03_SH02")
    _on(monkeypatch, handler.settings)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    frame = state.runs.frame
    assert DOORWAY_SET in frame["sentPrompt"] and "wherever the camera is" not in frame["sentPrompt"]
    assert not any("fixed elements" in q["question"] for q in asked[0])
    clip_state = clip_env(monkeypatch, "S03_SH02")
    clip_state.runs.frames[0]["roomSet"] = frame["roomSet"]
    _on(monkeypatch, clip_handler.settings)
    monkeypatch.setattr(clip_handler.settings, "rc3_visual_qa_enabled", False)
    assert (await clip_handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    assert DOORWAY_SET in clip_state.runs.clips["S03_SH02"]["sentPrompt"]


# --- R-3: a Bible room's side words stay; R-7: the room test exercises a real side clause --------------------------------


def _room_graph(frames: list[dict], inner: bool = True) -> dict:
    """``review/probe_room_inner_door.py``: REF S02 (a room, its front door to ``ext_z_door``) plus, with ``inner``, one
    staging door between the bed and the entryway."""
    from app.core import rc3_state_v2 as v2
    from tests import rc4_e1_support as s
    from tests.test_rc3_state_v2_readers_b2_3 import BOTH

    g = s.ref_s02()
    for x in g["scene"]["shots"]:
        x["in_frame"] = copy.deepcopy(BOTH)
    g["scene"]["geography"]["zones"] = [{"zone_id": "z_bed", "description": "the bed"},
                                        {"zone_id": "z_door", "description": "the entryway"}]
    if inner:
        g["scene"]["geography"]["openings"] = [{"opening_id": "d_inner", "between": ["z_bed", "z_door"],
                                                "description": "the sliding inner door"}]
        g["scene"]["entry"]["openings"].append({"opening_id": "d_inner", "state": "open"})
    next(x for x in g["scene"]["shots"] if x["shot_id"] == "SH009")["in_frame"] = frames
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING", release="all"), None)
    return v2.scene_record(g, res)["graph"]


def _host(graph: dict) -> str:
    from app.core import rc3_state_v2 as v2
    from tests.rc4_e1_support import HOST

    block = v2.compile_staging_v2(graph, "SH009", {}, first_frame=True, split_place=True, handoff=True)
    return next(x for x in block.split("\n") if x.startswith(f"In frame: {HOST}"))


def test_r3_a_room_s_inside_word_is_kept_and_no_other_door_replaces_it():
    from tests.rc4_e1_support import HOST, VISITOR

    graph = _room_graph([{"entity_id": HOST, "depth": "fore"}, {"entity_id": VISITOR, "depth": "mid"}])
    line = _host(graph)
    assert line.startswith(f"In frame: {HOST} in the foreground, inside, in the entryway, standing")
    assert "sliding inner door" not in line


def test_r7_in_a_room_with_nobody_across_the_staging_door_is_named():
    from tests.rc4_e1_support import HOST

    line = _host(_room_graph([{"entity_id": HOST, "depth": "fore"}]))
    assert line.startswith(f"In frame: {HOST} in the foreground, in the entryway, across the sliding inner door from "
                           "the bed, standing")


# --- R-4: a closed door is looked at, not through -----------------------------------------------------------------------


@pytest.mark.parametrize("toward", ["door_front", "C_JUN"])
def test_r4_the_camera_looks_toward_the_closed_door(registered, toward):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH08")["camera"]["toward"] = toward
    assert carry.facts_for_shot(doc, "S03_SH08")["camera"]["line"] == (
        f"Camera: in the {ENTRY_MID}, on the inside of the {DOOR_MID}, looking toward the closed {DOOR_MID}.")


# --- R-5: only a picture of the far side silences the warning -------------------------------------------------------------


@pytest.mark.asyncio
async def test_r5_a_zone_view_of_the_near_side_keeps_the_warning(monkeypatch, registered):
    from app.core import rc3_env_trace
    from app.workers.handlers import rc3_frame_generation as handler

    state, _asked = keyframe_env(monkeypatch, "S03_SH05")  # Mina in the entryway, the door open to the corridor
    _on(monkeypatch, handler.settings)

    async def zone_view(runs, project_id, direction_doc, shot_id, sources, enabled, **kwargs):
        out = dict(sources)
        out["BG:L1"] = {**out["BG:L1"], "imageRef": "https://cdn/entryway-view.png", "view": "entryway"}
        return out

    monkeypatch.setattr(handler, "zone_view_sources", zone_view)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    trace = state.runs.frame["envTrace"]
    assert trace["warnings"] == [rc3_env_trace.FAR_SIDE_HAS_NO_PICTURE]
    assert trace["farSide"] == [{"door": DOOR, "zone": HALL}]


# --- R-6: wording -------------------------------------------------------------------------------------------------------


def test_r6_the_precedence_line_covers_every_other_text():
    from app.core import rc3_handoff_carry as carry

    assert carry.STAGING_WINS == WINS


def test_r6_mid_sentence_words_are_lowered_and_the_door_is_short_after_its_first_mention(registered):
    block = lines(keyframe("S03_SH04"))
    assert block[2] == f"{DOOR} is open at the start."  # the full name first
    assert block[3].startswith(f"In frame: Mina at screen left, in the middle ground, in the {ENTRY_MID}, on the inside "
                               "of the front door, standing")
    assert block[4].startswith(f"In frame: Jun at screen right, in the middle ground, in the {HALL_MID}, on the outside "
                               "of the front door, standing")
    through = lines(keyframe("S03_SH05"))[3]
    assert through == f"Through the open doorway of the front door: {HALL}."


def test_r6_two_inside_zones_name_the_other_side():
    from app.core import rc3_handoff_carry as carry

    assert carry.side_words("a", "b", {}) is None  # no "that side": the clause names the other zone instead


def test_r6_two_inside_zones_read_across_the_door(registered):
    doc = _describe(_direction(), "zone_hallway", "Narrow kitchen of Mina's flat")
    block = lines(keyframe("S03_SH04", doc))
    assert any(x.startswith("In frame: Jun at screen right, in the middle ground, in the narrow kitchen of Mina's flat, "
                            f"across the front door from the {ENTRY_MID}, standing") for x in block)


def test_r6_a_door_name_shared_by_two_openings_is_never_shortened(registered):
    doc = _direction()
    graph = _scene3(doc)
    geography = graph["scene"]["geography"]
    geography["zones"].append({"zone_id": "zone_kitchen", "description": "Narrow kitchen behind the entryway"})
    geography["openings"].append({"opening_id": "door_two", "between": ["zone_entry", "zone_kitchen"],
                                  "description": "Old front door of the kitchen"})
    geo = graph["stamp"]["reader"]["geo"]
    geo["zones"]["zone_kitchen"] = {"boundary": False, "connection": None, "label": "Narrow kitchen behind the entryway",
                                    "anchors": []}
    geo["openings"]["door_two"] = {"between": ["zone_entry", "zone_kitchen"], "name": "Old front door of the kitchen"}
    graph["stamp"]["reader"]["entry"]["openings"]["door_two"] = {"blockedBy": None, "position": "closed"}
    mina = next(x for x in lines(keyframe("S03_SH04", doc)) if x.startswith("In frame: Mina"))
    assert f"on the inside of the {DOOR_MID}" in mina


# --- R-7: no raw ID in a question; R-10: no double period ---------------------------------------------------------------


def test_r7_a_nameless_person_is_not_asked_about(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    _scene3(doc)["stamp"]["reader"]["entry"]["characters"]["C_JUN"]["name"] = ""
    sides = carry.facts_for_shot(doc, "S03_SH04")["sides"]
    assert [s["name"] for s in sides] == ["Mina"]
    items = _questions("S03_SH04", carry.facts_for_shot(doc, "S03_SH04"))
    assert [i["question"][:8] for i in items if i["kind"] == "side"] == ["Is Mina "]
    assert not any("C_JUN" in i["question"] for i in items)


def test_r10_a_beyond_zone_s_final_period_is_dropped_before_any_sentence():
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_state_v2 as v2

    zones = _zones(a="the entryway inside the flat", b="Corridor outside the flat.")
    beyond = carry.beyond_zones(zones, DOORS, roomless=True)
    assert beyond["b"]["description"] == "Corridor outside the flat"
    say = lambda value: "Jun" if value == "C_JUN" else None  # noqa: E731
    sentence = v2._event_sentence_v2({"verb": "enter", "actor": "C_JUN", "to": "b"}, say, {}, {}, beyond)
    assert sentence == "Jun arrives in the Corridor outside the flat"


# --- the information gaps ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_gap_the_clip_carries_the_keyframe_s_camera_line(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = clip_env(monkeypatch, "S03_SH06")
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    block = state.runs.clips["S03_SH06"]["stagingBlock"]
    assert f"\n{CAMERA_OUT}\n{WINS}" in block and block.endswith(WINS)


def test_gap_the_camera_line_is_the_same_in_keyframe_facts_and_clip(registered):
    from app.core import rc3_handoff_carry as carry

    assert carry.facts_for_shot(_direction(), "S03_SH02")["camera"]["line"] == CAMERA_IN
    assert carry.facts_for_shot(_direction(), "S03_SH06")["camera"]["line"] == CAMERA_OUT


@pytest.mark.parametrize("shot_id", ["S03_SH02", "S03_SH07"])
def test_gap_a_single_zone_corridor_shot_asks_jun_s_side(registered, shot_id):
    items = _questions(shot_id)
    assert [i["question"] for i in items if i["kind"] == "side"] == [
        f"Is Jun in the {HALL_MID}, on the outside of the {DOOR_MID}, not in the {ENTRY_MID}?"]


@pytest.mark.parametrize("shot_id", ["S03_SH03", "S03_SH04", "S03_SH07"])
def test_gap_no_camera_side_is_invented_without_a_foreground(registered, shot_id):
    from app.core import rc3_handoff_carry as carry

    assert carry.facts_for_shot(_direction(), shot_id)["camera"] is None


@pytest.mark.parametrize("phrase", ["bathroom door", "bedroom door", "kitchen door", "closet door", "toilet door",
                                    "study door", "nursery door", "laundry door", "utility room door", "storage door",
                                    "wardrobe door", "cupboard door", "living room door", "dining room door",
                                    "guest room door", "inner door", "shower door", "dressing room door",
                                    "pantry door", "attic door", "loft door", "cellar door", "basement door",
                                    "sliding door", "kid's room door", "master suite door"])
def test_r1_outside_an_inner_room_s_door_is_only_a_hint(phrase):
    """Mutation remediation (carry on 312ed85f4): every inner-room word keeps "outside the {room} door" off the rule."""
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a=f"the hall outside the {phrase}", b="small kitchen")
    assert carry.beyond_zones(zones, DOORS, roomless=True) == {}
    assert carry.unsure_zones(zones, DOORS, roomless=True) == {"a"}
    assert carry.places_outside("the hall outside the front door") is True


def test_r1_a_place_with_a_room_has_no_unsure_zone():
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a="the entryway", b="corridor by the door")
    assert carry.unsure_zones(zones, DOORS, roomless=True) == {"b"}
    assert carry.unsure_zones(zones, DOORS, roomless=False) == set()


def test_r2_the_doorway_set_without_a_door_element_or_its_look():
    """Mutation remediation (places on 312ed85f4)."""
    from app.core import rc3_places

    rule = ("- The people in frame stand beyond the open door, outside this place; of the room, only the edge of the "
            "doorway in front of the camera may appear.")
    head = "SET (the camera stands inside this place at its door, looking out through it; keep how the door looks):"
    assert rc3_places.beyond_set_block(None, "the front door", camera=False, doorway=True) == f"{head}\n{rule}"
    bare = {"elements": [{"element": "door", "wall": "far"}]}
    assert rc3_places.beyond_set_block(bare, "the front door", camera=False, doorway=True) == (
        f"{head}\n- The door and its frame: door.\n{rule}")


@pytest.mark.parametrize("text,the,at", [
    ("Tiled entryway inside the flat", "the tiled entryway inside the flat", "in the tiled entryway inside the flat"),
    ("The hallway", "the hallway", "in the hallway"),
    ("Mina's front door", "Mina's front door", "in Mina's front door"),
    ("Seoul Station concourse", "the Seoul Station concourse", "in the Seoul Station concourse"),
    ("outside the front door", "outside the front door", "outside the front door"),  # spot-check S-2
    ("Inside the flat, by the door", "inside the flat, by the door", "inside the flat, by the door"),
])
def test_r6_descriptions_read_mid_sentence(text, the, at):
    """Mutation remediation (statev2 on 9fbac9933): the possessive and the place-word cases of the mid-sentence words."""
    from app.core import rc3_state_v2 as v2

    assert v2._carry_the(text) == the and v2._carry_at(text) == at


def test_r6_a_camera_between_two_inside_zones_reads_across_the_door(registered):
    """Mutation remediation (statev2 on 9fbac9933)."""
    from app.core import rc3_handoff_carry as carry

    doc = _describe(_direction(), "zone_hallway", "Narrow kitchen of Mina's flat")
    assert carry.facts_for_shot(doc, "S03_SH01")["camera"]["line"] == (
        f"Camera: in the {ENTRY_MID}, across the {DOOR_MID} from the narrow kitchen of Mina's flat, looking toward the "
        "narrow kitchen of Mina's flat.")


def test_r4_a_closed_door_with_a_possessive_name(registered):
    """Mutation remediation (statev2 on 9fbac9933): "Mina's front door (closed)", never "the closed Mina's …"."""
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    graph = _scene3(doc)
    graph["scene"]["geography"]["openings"][0]["description"] = "Mina's front door"
    graph["stamp"]["reader"]["geo"]["openings"]["door_front"]["name"] = "Mina's front door"
    next(s for s in graph["scene"]["shots"] if s["shot_id"] == "S03_SH08")["camera"]["toward"] = "door_front"
    assert carry.facts_for_shot(doc, "S03_SH08")["camera"]["line"] == (
        f"Camera: in the {ENTRY_MID}, on the inside of Mina's front door, looking toward Mina's front door (closed).")


# --- the spot-check of 900381542 (03-review.md, "Spot-check of the fix pass"): S-1 to S-4, L3110 -----------------------


VIEWS = [  # a room that names what it looks at is never beyond the place (S-1)
    "a sunny living room facing the street",
    "kitchen with a view of the courtyard",
    "bedroom overlooking the alley",
    "the study, its window over the road",
    "복도 끝 방",
    "거실 옆 복도",
    "Living room of Mina's flat with a window overlooking the alley",
    "the area just beyond the door, inside the flat",
    "a living room looking out onto the street",
    "창밖으로 골목이 내다보이는 방",  # holds today; a guard
]


@pytest.mark.parametrize("text", VIEWS)
def test_s1_a_room_with_a_view_is_never_beyond(text):
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a=text, b="small kitchen")
    assert carry.beyond_zones(zones, DOORS, roomless=True) == {}
    assert carry.places_outside(text) is False


@pytest.mark.parametrize("text,unsure", [
    ("복도 끝 방", True), ("거실 옆 복도", True), ("the area just beyond the door, inside the flat", False),
    ("a sunny living room facing the street", False), ("kitchen with a view of the courtyard", False),
])
def test_s1_a_corridor_of_the_flat_is_a_hint_at_most_and_an_inside_phrase_wins(text, unsure):
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a=text, b="small kitchen")
    assert ("a" in carry.unsure_zones(zones, DOORS, roomless=True)) is unsure


@pytest.mark.parametrize("text", [
    "the street in front of the shop", "dark alley behind the bar", "the courtyard of the building",
    "Apartment corridor outside Narin's front door", "Building corridor by Mina's front door",
    "exterior apartment building corridor just outside the front door",
    "hotel corridor outside room 1208",
    "문 밖에 있는 복도", "현관 밖에 선 자리", "현관문 바깥 복도", "아파트 복도",
    "the road in front of the house", "the sidewalk by the shop", "the pavement outside", "창 밖 골목길 대신 현관 밖",  # mutation remediation (carry on 5bad7673a)
])
def test_s1_the_place_noun_counts_as_the_zone_s_own_head(text):
    from app.core import rc3_handoff_carry as carry

    assert carry.places_outside(text), text


@pytest.mark.parametrize("text", ["불빛밖에 없는 어두운 구석", "창문 밖이 보이는 거실",
                                  "방문 밖 작은 복도"])
def test_s1_a_bare_or_window_or_inner_door_bakk_is_not_outside(text):
    from app.core import rc3_handoff_carry as carry

    assert not carry.places_outside(text), text


@pytest.mark.parametrize("shot_id", ["S03_SH01", "S03_SH05"])
def test_s1_the_demo_living_room_with_an_alley_view_keeps_its_interior(registered, shot_id):
    """``review/probe_false_positive_v2.py``."""
    from app.core import rc3_handoff_carry as carry

    doc = _describe(_direction(), "zone_entry", "Living room of Mina's flat with a window overlooking the alley")
    _describe(doc, "zone_hallway", "Narrow kitchen of Mina's flat")
    facts = carry.facts_for_shot(doc, shot_id)
    assert facts["set"] is None and facts["beyond"] == []
    block = keyframe(shot_id, doc)
    assert "on the outside of" not in block and "on the inside of" not in block
    mina = next(x for x in lines(block) if x.startswith("In frame: Mina"))
    assert "in the living room of Mina's flat with a window overlooking the alley, across the front door from" in mina


@pytest.mark.parametrize("text,the,at", [
    ("outside the front door", "outside the front door", "outside the front door"),
    ("Outside Mina's front door, in the building corridor", "outside Mina's front door, in the building corridor",
     "outside Mina's front door, in the building corridor"),
    ("Inside the flat, by the door", "inside the flat, by the door", "inside the flat, by the door"),
])
def test_s2_a_description_that_opens_with_a_place_word_reads_cleanly(text, the, at):
    from app.core import rc3_state_v2 as v2

    assert v2._carry_the(text) == the and v2._carry_at(text) == at


def test_s2_the_camera_and_the_question_read_a_place_word_cleanly(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _describe(_direction(), "zone_hallway", "Outside Mina's front door, in the building corridor")
    facts = carry.facts_for_shot(doc, "S03_SH01")
    assert facts["camera"]["line"].endswith("looking toward outside Mina's front door, in the building corridor.")
    assert "the Outside" not in str(facts) and "the outside" not in facts["camera"]["line"]


def test_s3_an_ajar_door_s_doorway_set_says_the_narrow_gap(registered):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places

    doc = _direction()
    _scene3(doc)["stamp"]["reader"]["entry"]["openings"]["door_front"]["position"] = "ajar"
    beyond = carry.facts_for_shot(doc, "S03_SH02")["set"]
    assert beyond == {"camera": False, "doorway": True, "ajar": True, "door": DOOR}
    block, how = rc3_places.room_set(FIX["placeRecord"], SHADOWS["no_room"], None, beyond=beyond)
    assert "beyond the narrow gap of the door, outside this place" in block and "open door" not in block
    assert how["source"] == "roomless:doorway"


def test_s4_a_bare_door_is_never_short_beside_another_door():
    from app.core import rc3_handoff_carry as carry

    assert carry.short_door({"o1": "heavy door to the street", "o2": "the bathroom door"}) == {
        "o2": "the bathroom door"}
    assert carry.short_door({"o1": "heavy door to the street"}) == {"o1": "the door"}


def test_l3110_only_a_lower_case_next_word_lowers_the_first():
    from app.core import rc3_state_v2 as v2

    assert v2._carry_mid("Building 3rd-floor corridor") == "Building 3rd-floor corridor"
    assert v2._carry_mid("Building corridor") == "building corridor"


# --- T fixes (re-spot-check of the S fixes, ``03-review.md``; ``review/probe_rule_v3.py``) -----------------------------


T1_INTERIOR = [  # (description, unsure): an interior space, never beyond the place (T-1)
    ("집 밖이 보이는 거실", False),  # a Korean view clause: 밖 inside it never counts
    ("현관 밖이 내다보이는 작은 방", False),
    ("아파트 밖 풍경이 보이는 창가", False),
    ("문 밖에서 소리가 들리는 현관 안쪽", False),  # a sound clause
    ("living room whose window looks onto the street", False),
    ("a room above the street", True),  # "above" ends the head phrase; "street" stays a hint
    ("the loft stairwell", True),  # an interior stair: a hint only
    ("the stairwell", True),
    ("a dim stairway", True),
    ("corner beyond the door, by the bed", True),  # a bare "beyond the door": a hint only
    ("office corridor inside the agency's suite", False),  # "suite" is an inside noun
    ("the inner courtyard of the house", True),  # an inner courtyard: a hint only
    ("a study below the street", True),
]


@pytest.mark.parametrize("text,unsure", T1_INTERIOR)
def test_t1_interior_spaces_are_never_beyond_the_place(text, unsure):
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a=text, b="entryway inside the flat")
    assert carry.places_outside(text) is False
    assert carry.beyond_zones(zones, DOORS, roomless=True) == {}
    assert carry.hints_outside(text) is unsure
    zones = _zones(a=text, b="small kitchen")
    assert ("a" in carry.unsure_zones(zones, DOORS, roomless=True)) is unsure


@pytest.mark.parametrize("text", [
    "Corridor beyond the front door", "the garden beyond the back door", "the corridor beyond the apartment door",
    "현관 밖 엘리베이터 앞", "문 밖 복도, 창이 보이는 쪽",
])
def test_t1_a_kind_of_door_or_a_door_bakk_outside_a_view_clause_still_places_it_beyond(text):
    from app.core import rc3_handoff_carry as carry

    assert set(carry.beyond_zones(_zones(a="entryway inside the flat", b=text), DOORS, roomless=True)) == {"b"}


T2_OUTSIDE = [  # (description, beyond): "inside the building / complex / block" is not inside the place (T-2)
    ("Apartment corridor outside Narin's front door, inside the apartment building", True),
    ("the landing outside her unit, inside the apartment complex", True),
    ("corridor outside the front door, inside the apartment block", True),
    ("Corridor outside, inside the house's shared building", False),
    ("the hallway of the apartment building", False),
    ("the hallway by the door", False),
    ("a hall near the flat", False),
]


@pytest.mark.parametrize("text,beyond", T2_OUTSIDE)
def test_t2_inside_the_building_is_not_inside_the_place_and_a_hallway_hints(text, beyond):
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a="entryway inside the flat", b=text)
    assert ("b" in carry.beyond_zones(zones, DOORS, roomless=True)) is beyond
    assert ("b" in carry.unsure_zones(zones, DOORS, roomless=True)) is (not beyond)


@pytest.mark.parametrize("text", [
    "the area just beyond the door, inside the flat", "corridor nook inside the apartment", "inside the flat's hallway",
    "the landing, inside the studio", "복도, 집 안",
])
def test_t2_an_inside_phrase_about_the_place_still_wins(text):
    from app.core import rc3_handoff_carry as carry

    assert not carry.places_outside(text) and not carry.hints_outside(text)


def test_t3_an_unnamed_opening_is_not_a_second_named_door():
    """Passes on d420c8d46: it kills the ``several`` mutant at ``rc3_handoff_carry.py:219`` ("" -> "XX")."""
    from app.core import rc3_handoff_carry as carry

    assert carry.short_door({"o1": "heavy door to the street", "o2": None}) == {"o1": "the door"}


@pytest.mark.parametrize("text,beyond", [
    pytest.param("home office beyond the front door of the study", False,
                 marks=pytest.mark.xfail(strict=True, reason="T-1: the door of an inner room")),
    pytest.param("the corridor outside the door of the guest bedroom", False,
                 marks=pytest.mark.xfail(strict=True, reason="T-1: the door of an inner room")),
    ("corridor outside the front door of the flat", True),
    ("the landing outside the door of Narin's apartment", True),
])
def test_t1_the_door_of_an_inner_room_named_after_it_is_only_a_hint(text, beyond):
    """``review/probe_rule_v3.py``: "home office beyond the front door of the study"."""
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a="entryway inside the flat", b=text)
    assert ("b" in carry.beyond_zones(zones, DOORS, roomless=True)) is beyond
    assert ("b" in carry.unsure_zones(zones, DOORS, roomless=True)) is (not beyond)
