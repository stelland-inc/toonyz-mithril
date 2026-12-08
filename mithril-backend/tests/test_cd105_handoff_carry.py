"""CD-105 (owner, 2026-12-08: "make sure no information gets lost between steps"): who stands on which side of a door,
what lies beyond an open door, how far "ajar" is open and where the camera stands reach the keyframe and the clip,
also for a place without a Background Bible room. Behind ``rc3_handoff_carry_enabled`` (off; off is pinned by
``test_cd105_handoff_off_baseline.py``). Audit: ``cd105-2026-12-08/00-audit.md`` (F-1, F-2, F-3, F-4a, F-5a, F-5b, F-8).

The scene is the 2026-12-07 demo's scene 2 and scene 3 (``fixtures/cd105_handoff_scene.json``; names and free text
replaced): Mina in the entryway, Jun in the corridor outside her front door, which is open, then ajar and held by
Jun, then closed. The demo drew Jun inside the flat in 3-4, 3-6 and 3-7. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from tests.test_cd105_handoff_off_baseline import (
    DEMO_ON,
    FIX,
    SHADOWS,
    _direction,
    clip_env,
    keyframe_env,
)

DOOR = "Pale wooden front door of Mina's flat with a steel lever handle"
ENTRY = "Tiled entryway inside Mina's flat, just inside the front door"
HALL = "Building corridor outside Mina's front door"
# Mid-sentence, a capital first word is lowered and, in STAGING, the door is "the front door" after its door line
# (review R-6); a question or FRAMING names the door in full.
DOOR_MID = "pale wooden front door of Mina's flat with a steel lever handle"
ENTRY_MID = "tiled entryway inside Mina's flat, just inside the front door"
HALL_MID = "building corridor outside Mina's front door"
IN_ENTRY = f"in the {ENTRY_MID}, on the inside of the front door"
IN_HALL = f"in the {HALL_MID}, on the outside of the front door"
Q_ENTRY = f"in the {ENTRY_MID}, on the inside of the {DOOR_MID}"
Q_HALL = f"in the {HALL_MID}, on the outside of the {DOOR_MID}"
WINS = ("Where any other text in this request disagrees with STAGING about who stands where or whether a door is open, "
        "STAGING wins.")
AJAR = "ajar (open only a narrow gap; the door still covers most of the doorway)"
CAMERA_IN = f"Camera: in the {ENTRY_MID}, on the inside of the {DOOR_MID}, looking toward the {HALL_MID}."
CAMERA_CLOSED = f"Camera: in the {ENTRY_MID}, on the inside of the {DOOR_MID}, looking toward the closed {DOOR_MID}."
CAMERA_OUT = f"Camera: in the {HALL_MID}, on the outside of the {DOOR_MID}, looking toward the {ENTRY_MID}."
THROUGH_TO_HALL = f"Through the open doorway of the front door: {HALL}."
THROUGH_TO_ENTRY = f"Through the open doorway of the front door: {ENTRY}."


@pytest.fixture
def registered(monkeypatch):
    from app.core import rc3_state_v2 as v2

    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def keyframe(shot_id: str, doc: dict | None = None, **flags) -> str:
    """The keyframe STAGING block as the demo's switches build it, with the hand-off carry on."""
    return sg.staging_for_shot(doc or _direction(), shot_id, {}, continuity=True, sheet_look=True, first_frame=True,
                               split_place=True, handoff=True, **flags)


def lines(block: str) -> list[str]:
    return block.split("\n")


def _scene3(doc: dict) -> dict:
    return doc["sceneGraphs"]["SCENE_03"]["graph"]


def _describe(doc: dict, zone_id: str, text: str) -> dict:
    """The doc with one zone of scene 3 described anew, in the scene and in the stamp's room geometry."""
    graph = _scene3(doc)
    next(z for z in graph["scene"]["geography"]["zones"] if z["zone_id"] == zone_id)["description"] = text
    graph["stamp"]["reader"]["geo"]["zones"][zone_id]["label"] = text
    return doc


# --- the fixture is the demo's scene ---------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id", sorted(FIX["stored"]))
def test_the_fixture_reproduces_the_demo_s_stored_blocks_with_the_carry_off(registered, shot_id):
    from app.core import rc3_shot_spec

    doc = _direction()
    block = sg.staging_for_shot(doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=True, split_place=True)
    performance = sg.performance_for_shot(doc, shot_id, {}, first_frame=True)
    assert f"{block}\n\n{performance}" == FIX["stored"][shot_id]["stagingBlock"]
    assert rc3_shot_spec.framing_line(rc3_shot_spec.build(doc, shot_id, set()), named=True) == \
        FIX["stored"][shot_id]["framing"]


# --- F-5b: which zone is beyond the place -----------------------------------------------------------------------------


def _zones(**descriptions):
    return {z: {"zone_id": z, "description": d} for z, d in descriptions.items()}


DOORS = {"d": {"opening_id": "d", "between": ["a", "b"], "description": "the front door"}}


@pytest.mark.parametrize("text,beyond", [
    ("Apartment corridor outside the front door", True),
    ("exterior building corridor just outside the front door", True),
    ("EXTERIOR walkway", True),
    ("the corridor outside", False),  # review R-1: "outside" with no door or dwelling is only a hint (warning)
    ("문 밖 복도", True),
    ("the outsider's corner", False),
    ("an exteriorised hall", False),
    ("inner hall by the front door", False),
    ("", False),
])
def test_a_zone_is_beyond_the_place_only_when_its_words_say_outside(text, beyond):
    from app.core import rc3_handoff_carry as carry

    found = carry.beyond_zones(_zones(a="entryway inside the flat", b=text), DOORS, roomless=True)
    assert ("b" in found) is beyond
    if beyond:
        assert found["b"] == {"zone_id": "b", "description": text, "outside": True}
    assert "a" not in found


def test_nothing_is_beyond_with_a_room_with_two_outside_sides_or_off_an_opening():
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a="entryway inside the flat", b="corridor outside the door", c="yard outside")
    assert carry.beyond_zones(zones, DOORS, roomless=False) == {}  # a room: its own geometry decides
    both = _zones(a="apartment corridor", b="corridor outside the door")
    assert carry.beyond_zones(both, DOORS, roomless=True) == {}  # two outside sides: ambiguous, nothing
    inner = _zones(a="landing outside the bathroom", b="corridor outside the door")
    assert set(carry.beyond_zones(inner, DOORS, roomless=True)) == {"b"}  # an inner room's landing is not outside
    assert set(carry.beyond_zones(zones, DOORS, roomless=True)) == {"b"}  # c is outside but no side of an opening
    undescribed = {"a": {"zone_id": "a", "description": "entryway"}}
    assert carry.beyond_zones(undescribed, {"d": {"between": ["a", "b_outside"]}}, roomless=True) == {}


# --- F-2: each in-frame line says its zone and its side ---------------------------------------------------------------


def test_sh04_each_person_is_on_their_own_side_of_the_door(registered):
    block = lines(keyframe("S03_SH04"))
    assert block[1].startswith(f"Place: Either side of {DOOR}: Mina in {ENTRY}; Jun in {HALL};")  # as before
    assert block[2] == f"{DOOR} is open at the start."
    assert block[3] == (f"In frame: Mina at screen left, in the middle ground, {IN_ENTRY}, standing, facing {DOOR}, "
                        "wearing grey hoodie, jeans, canvas shoes and a backpack.")
    assert block[4] == f"In frame: Jun at screen right, in the middle ground, {IN_HALL}, standing, facing {DOOR}."
    assert block[5] == "Nobody else is in the frame."
    assert not any(x.startswith("Through ") for x in block)  # both sides shown, no camera side: the place names both


@pytest.mark.parametrize("shot_id", ["S03_SH06", "S03_SH07"])
def test_jun_is_in_the_corridor_outside_the_door(registered, shot_id):
    jun = next(x for x in lines(keyframe(shot_id)) if x.startswith("In frame: Jun"))
    assert IN_HALL in jun and "entryway" not in jun


def test_sh02_the_close_up_keeps_jun_s_side(registered):
    block = lines(keyframe("S03_SH02"))
    assert block[1].startswith(f"Place: {HALL};")
    assert f"In frame: Jun at screen right, in the middle ground, {IN_HALL}, standing, facing {DOOR}." in block
    assert f"Not in frame: Mina ({ENTRY})." in block


def test_a_zone_that_is_no_side_of_the_door_is_still_named(registered):
    first = lines(keyframe("S02_SH01"))
    assert first[3] == ("In frame: Mina at screen right, in the middle ground, in the corner with the single bed under the "
                        "window, lying, facing ceiling.")
    second = lines(keyframe("S02_SH02"))
    assert ("In frame: Mina at screen right, in the middle ground, in the small tiled entrance with a shoe shelf by the "
            "front door, on the inside of the front door, sitting, facing pale "
            "wooden front door with a steel lever handle, wearing grey hoodie, jeans, canvas shoes and a backpack, "
            "holding phone with its screen lit (ringing).") in second


def test_a_door_between_two_inside_zones_says_that_side(registered):
    doc = _describe(_direction(), "zone_hallway", "Narrow kitchen of Mina's flat")
    block = lines(keyframe("S03_SH04", doc))
    jun = f"in the narrow kitchen of Mina's flat, across the front door from the {ENTRY_MID}"
    mina = f"in the {ENTRY_MID}, across the front door from the narrow kitchen of Mina's flat"
    assert f"In frame: Jun at screen right, in the middle ground, {jun}, standing, facing {DOOR}." in block
    assert any(x.startswith(f"In frame: Mina at screen left, in the middle ground, {mina}, standing") for x in block)


def test_the_clip_block_carries_the_sides_and_the_split_place(registered):
    block = sg.staging_for_shot(_direction(), "S03_SH04", {}, continuity=True, sheet_look=True, split_place=True,
                                handoff=True)
    assert f"Place: Either side of {DOOR}: Mina in {ENTRY}; Jun in {HALL};" in block
    assert IN_HALL in block and IN_ENTRY in block
    assert "In this shot: Mina pushes Jun." in block


def test_the_carry_off_passes_no_new_argument_and_v1_ignores_it(registered, monkeypatch):
    from app.core import rc3_handoff_carry as carry  # noqa: F401  (the switch's module exists)

    seen = []
    real = sg._V2_READERS["compile_staging"]

    def spy(*args, **kwargs):
        seen.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setitem(sg._V2_READERS, "compile_staging", spy)
    sg.staging_for_shot(_direction(), "S03_SH04", {}, split_place=True)
    sg.staging_for_shot(_direction(), "S03_SH04", {}, split_place=True, handoff=True)
    # Every scene graph is asked (scene 2 answers None first): two calls each way.
    assert len(seen) == 4 and not any("handoff" in k for k in seen[:2])
    assert all(k["handoff"] is True for k in seen[2:])
    from tests.test_rc3_visual_qa import doc as v1_doc

    assert sg.staging_for_shot(v1_doc(), "SH1", {}, handoff=True) == sg.staging_for_shot(v1_doc(), "SH1", {})


# --- F-3: what lies beyond an open door, and how far "ajar" is open ---------------------------------------------------


def test_sh05_the_corridor_is_named_through_the_open_door(registered):
    block = lines(keyframe("S03_SH05"))
    assert block[2] == f"{DOOR} is open at the start."
    assert block[3] == THROUGH_TO_HALL
    assert block[4].startswith(f"In frame: Mina at screen left, in the foreground, {IN_ENTRY}, standing")


def test_sh06_from_the_corridor_the_entryway_lies_through_the_door(registered):
    assert THROUGH_TO_ENTRY in lines(keyframe("S03_SH06"))


def test_sh07_ajar_is_glossed_once_and_the_gap_shows_the_entryway(registered):
    block = keyframe("S03_SH07")
    assert f"{DOOR} is {AJAR} at the start, held by Jun." in lines(block)
    assert f"Through the narrow gap of the front door: {ENTRY}." in lines(block)
    assert block.count("narrow gap") == 2 and block.count("ajar") == 1  # the gloss and the through line; one "ajar"


@pytest.mark.parametrize("shot_id", ["S03_SH03", "S03_SH04", "S03_SH08", "S02_SH02"])
def test_no_through_line_where_both_sides_show_or_the_door_is_shut(registered, shot_id):
    assert not any(x.startswith("Through ") for x in lines(keyframe(shot_id)))


def test_gloss_ajar_glosses_the_first_given_line_that_says_it():
    from app.core import rc3_handoff_carry as carry

    assert carry.gloss_ajar(["Door is open at the start.", "In this shot: Mina closes the door to ajar."], {1}) == [
        "Door is open at the start.", f"In this shot: Mina closes the door to {AJAR}."]
    assert carry.gloss_ajar(["Door is ajar at the start.", "In this shot: it stays ajar."], {0, 1}) == [
        f"Door is {AJAR} at the start.", "In this shot: it stays ajar."]
    assert carry.gloss_ajar(["Place: a hall with a door ajar.", "Door is open."], {1}) == [
        "Place: a hall with a door ajar.", "Door is open."]  # only the lines it is given


# --- F-4a: where the camera stands -------------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id,line", [
    ("S03_SH01", CAMERA_IN), ("S03_SH02", CAMERA_IN), ("S03_SH05", CAMERA_IN), ("S03_SH06", CAMERA_OUT),
    ("S03_SH03", None), ("S03_SH04", None), ("S03_SH07", None), ("S03_SH08", None), ("S02_SH01", None),
    ("S02_SH02", None),
])
def test_the_camera_side_comes_from_the_foreground_before_the_close_up_rule(registered, shot_id, line):
    from app.core import rc3_handoff_carry as carry

    facts = carry.facts_for_shot(_direction(), shot_id)
    assert ((facts["camera"] or {}).get("line")) == line


def test_framing_ends_with_the_camera_line(registered):
    from app.core import rc3_shot_spec

    spec = rc3_shot_spec.build(_direction(), "S03_SH02", set())
    base = rc3_shot_spec.framing_line(spec, named=True)
    assert base == FIX["stored"]["S03_SH02"]["framing"]
    assert rc3_shot_spec.framing_line(spec, named=True, camera=CAMERA_IN) == f"{base} {CAMERA_IN}"
    assert rc3_shot_spec.framing_line(spec, named=True, camera=None) == base
    assert rc3_shot_spec.framing_line(None, camera=CAMERA_IN) is None


def test_a_foreground_on_both_sides_or_a_shot_that_does_not_look_across_has_no_camera_line(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    shot = next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH01")
    shot["in_frame"][1]["depth"] = "fore"  # Jun in the foreground too: two zones
    assert carry.facts_for_shot(doc, "S03_SH01")["camera"] is None
    doc = _direction()
    shot = next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH08")
    shot["camera"]["toward"] = "door_front"  # Mina in the foreground, the camera on the door: it looks across
    assert carry.facts_for_shot(doc, "S03_SH08")["camera"]["line"] == CAMERA_CLOSED  # SH08's door is shut (R-4)


# --- F-5a: the far side has no picture --------------------------------------------------------------------------------


@pytest.mark.parametrize("shot_id,warned", [
    ("S03_SH01", True), ("S03_SH02", True), ("S03_SH03", True), ("S03_SH04", True), ("S03_SH05", True),
    ("S03_SH06", True), ("S03_SH07", True), ("S03_SH08", False), ("S02_SH01", False), ("S02_SH02", False),
])
def test_the_far_side_of_the_door_is_named_where_it_shows_or_is_seen_through(registered, shot_id, warned):
    from app.core import rc3_handoff_carry as carry

    facts = carry.facts_for_shot(_direction(), shot_id)
    assert facts["roomless"] is True
    assert facts["farSide"] == ([{"door": DOOR, "zone": HALL}] if warned else [])


def test_the_env_trace_says_so_in_its_warnings():
    from app.core import rc3_env_trace

    far = [{"door": DOOR, "zone": HALL}]
    kw = dict(staging={"status": "sent"}, camera_shadow=SHADOWS["no_room"], backgrounds=[], set_kind="plain",
              set_record=None, binding=None, references=None)
    trace = rc3_env_trace.frame_trace(**kw, far_side=far)
    assert trace["warnings"] == [rc3_env_trace.FAR_SIDE_HAS_NO_PICTURE] and trace["farSide"] == far
    assert rc3_env_trace.frame_trace(**kw) == rc3_env_trace.frame_trace(**kw, far_side=[])
    assert "farSide" not in rc3_env_trace.frame_trace(**kw)


def test_a_place_with_a_room_raises_no_warning(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    _scene3(doc)["stamp"]["reader"]["geo"]["roomless"] = False
    facts = carry.facts_for_shot(doc, "S03_SH07")
    assert facts["roomless"] is False and facts["farSide"] == [] and facts["set"] is None


# --- F-5b: the outside SET --------------------------------------------------------------------------------------------


OUTSIDE_DOOR = "door (pale wooden panel door with a steel lever handle)"
CAMERA_SET = ("SET (the camera is outside this place, facing its door; keep how it looks):\n"
              f"- In front of the camera: {OUTSIDE_DOOR}.\n"
              "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.")
ZONE_SET = ("SET (this shot is outside this place, beyond its door; keep how the door looks):\n"
            f"- Its door: {OUTSIDE_DOOR}.\n"
            "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.")


@pytest.mark.parametrize("shot_id,expected", [
    ("S03_SH06", (CAMERA_SET, {"faced": None, "source": "roomless:camera", "outside": True})),
    ("S03_SH07", (ZONE_SET, {"faced": None, "source": "roomless:zone", "outside": True})),
    ("S03_SH04", (None, None)),  # S03_SH02: the doorway SET (review R-2), test_cd105_fix_pass ("S03_SH05", (None, None)), ("S03_SH08", (None, None)),
])
def test_a_shot_beyond_the_place_gets_the_outside_set(registered, shot_id, expected):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places, rc3_shot_spec

    doc = _direction()
    facts = carry.facts_for_shot(doc, shot_id)
    spec = rc3_shot_spec.build(doc, shot_id, set())
    assert rc3_places.room_set(FIX["placeRecord"], SHADOWS["no_room"], spec, beyond=facts["set"]) == expected
    assert rc3_places.room_set(FIX["placeRecord"], SHADOWS["no_room"], spec) == (None, None)  # without it, as before


def test_the_solver_and_the_doorway_rule_still_win(registered):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places, rc3_shot_spec

    doc = _direction()
    beyond = carry.facts_for_shot(doc, "S03_SH06")["set"]
    spec = rc3_shot_spec.build(doc, "S03_SH06", set())
    for shadow in (SHADOWS["solved"], SHADOWS["doorway"]):
        assert rc3_places.room_set(FIX["placeRecord"], shadow, spec, beyond=beyond) == \
            rc3_places.room_set(FIX["placeRecord"], shadow, spec)


def test_the_door_is_the_record_s_best_named_door_or_left_out():
    from app.core import rc3_places

    record = {"elements": [{"element": "bathroom door", "identity": "white door", "wall": "left"},
                           {"element": "front door", "identity": "pale wooden door", "wall": "right"},
                           {"element": "bed", "identity": "bed", "wall": "far"}]}
    block = rc3_places.beyond_set_block(record, "the pale wooden front door", camera=True)
    assert "- In front of the camera: front door (pale wooden door)." in block and "bathroom" not in block
    tie = {"elements": [{"element": "door", "identity": "a", "wall": "left"}, {"element": "door", "identity": "b",
                                                                               "wall": "right"}]}
    plain = rc3_places.beyond_set_block(tie, "the front door", camera=False)
    assert plain == ("SET (this shot is outside this place, beyond its door; keep how the door looks):\n"
                     "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.")
    assert rc3_places.beyond_set_block(None, "the front door", camera=True).startswith("SET (the camera is outside")


def test_the_clip_rebuilds_its_keyframe_s_outside_set(registered):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places, rc3_shot_spec

    doc = _direction()
    beyond = carry.facts_for_shot(doc, "S03_SH07")["set"]
    spec = rc3_shot_spec.build(doc, "S03_SH07", set())
    frame = {"placeSet": {"BG:L1": {}}, "cameraShadow": SHADOWS["no_room"], "shotSpec": spec,
             "roomSet": {"faced": None, "source": "roomless:zone", "outside": True}}
    assert rc3_places.clip_room_set(FIX["placeRecord"], frame, beyond=beyond) == (
        ZONE_SET, {"faced": None, "source": "roomless:zone", "outside": True, "set": "placed"})
    assert rc3_places.clip_room_set(FIX["placeRecord"], frame)[1] == {"set": "plain", "reason": "keyframe_set_changed"}


# --- F-8: visual QA ---------------------------------------------------------------------------------------------------


def _questions(shot_id: str, facts: dict | None = None) -> list[dict]:
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_visual_qa

    items = rc3_visual_qa.keyframe_checklist(_direction(), shot_id, conditions=True, sheet_look=True,
                                             keyframe_fixes=True, place_record=FIX["placeRecord"])
    return carry.checklist(items, facts if facts is not None else carry.facts_for_shot(_direction(), shot_id))


def test_a_split_shot_asks_each_person_s_side(registered):
    items = _questions("S03_SH04")
    side = [i for i in items if i["kind"] == "side"]
    assert [(i["question"], i["severity"], i["expect"]) for i in side] == [
        (f"Is Mina {Q_ENTRY}, not in the {HALL_MID}?", "soft", "yes"),
        (f"Is Jun {Q_HALL}, not in the {ENTRY_MID}?", "soft", "yes")]
    assert side[1]["correction"] == f"redraw with Jun {Q_HALL}, not in the {ENTRY_MID}"
    kinds = [i["kind"] for i in items]
    assert kinds.index("side") < kinds.index("place") and kinds[-1] == "text"
    assert [i["id"] for i in items] == [f"q{n + 1}" for n in range(len(items))]


@pytest.mark.parametrize("shot_id", ["S03_SH06", "S03_SH07"])
def test_a_shot_beyond_the_place_is_not_checked_against_the_interior(registered, shot_id):
    items = _questions(shot_id)
    assert not any("fixed elements" in i["question"] for i in items)
    assert items[-1]["kind"] == "text"


@pytest.mark.parametrize("shot_id", ["S03_SH08", "S02_SH02"])  # S03_SH02 now asks Jun's side (test_cd105_fix_pass)
def test_other_shots_keep_their_checklist(registered, shot_id):
    from app.core import rc3_visual_qa

    items = rc3_visual_qa.keyframe_checklist(_direction(), shot_id, conditions=True, sheet_look=True,
                                             keyframe_fixes=True, place_record=FIX["placeRecord"])
    assert _questions(shot_id) == items


def test_no_facts_or_no_items_change_nothing():
    from app.core import rc3_handoff_carry as carry

    items = [{"id": "q1", "kind": "text", "question": "?"}]
    assert carry.checklist(items, None) == items and carry.checklist(None, {"sides": []}) is None


# --- the handlers -----------------------------------------------------------------------------------------------------


def _on(monkeypatch, settings, on: bool = True) -> None:
    for name in DEMO_ON:
        monkeypatch.setattr(settings, name, True)
    monkeypatch.setattr(settings, "rc3_handoff_carry_enabled", on)


@pytest.mark.asyncio
async def test_the_keyframe_of_sh07_is_sent_the_corridor(monkeypatch, registered):
    from app.core import rc3_env_trace
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, "S03_SH07")
    _on(monkeypatch, handler.settings)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    frame = state.runs.frame
    sent = frame["sentPrompt"]
    assert ZONE_SET in sent and "wherever the camera is" not in sent
    assert frame["stagingBlock"].endswith(WINS) and f"{DOOR} is {AJAR} at the start, held by Jun." in sent
    assert frame["roomSet"] == {"faced": None, "source": "roomless:zone", "outside": True}
    assert frame["envTrace"]["set"]["kind"] == "outside"
    assert frame["envTrace"]["warnings"] == [rc3_env_trace.FAR_SIDE_HAS_NO_PICTURE]
    assert frame["envTrace"]["farSide"] == [{"door": DOOR, "zone": HALL}]
    assert not any("fixed elements" in q["question"] for q in asked[0])
    assert state.provider.requests[0][0].prompt == sent


@pytest.mark.asyncio
async def test_the_keyframe_of_sh06_is_framed_from_the_corridor(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, "S03_SH06")
    _on(monkeypatch, handler.settings)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    sent = state.runs.frame["sentPrompt"]
    assert sent.split("\n\n", 1)[0].endswith(f"Nobody else. {CAMERA_OUT}")
    assert CAMERA_SET in sent and THROUGH_TO_ENTRY in sent and IN_HALL in sent
    assert [q["question"] for q in asked[0] if q["kind"] == "side"] == [
        f"Is Mina {Q_ENTRY}, not in the {HALL_MID}?", f"Is Jun {Q_HALL}, not in the {ENTRY_MID}?"]


@pytest.mark.asyncio
async def test_the_keyframe_of_sh04_keeps_the_interior_set_and_states_the_precedence(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    state, _asked = keyframe_env(monkeypatch, "S03_SH04")
    _on(monkeypatch, handler.settings)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    frame = state.runs.frame
    assert "SET (this place's fixed elements; keep how each looks, wherever the camera is):" in frame["sentPrompt"]
    assert "roomSet" not in frame
    block = frame["stagingBlock"]
    assert block.index("PERFORMANCE (keep exactly):") < block.index(WINS) and block.endswith(f".\n{WINS}")


@pytest.mark.asyncio
async def test_a_zone_view_sent_for_the_shot_silences_the_warning(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    state, _asked = keyframe_env(monkeypatch, "S03_SH07")
    _on(monkeypatch, handler.settings)

    async def zone_view(runs, project_id, direction_doc, shot_id, sources, enabled, **kwargs):
        out = dict(sources)
        out["BG:L1"] = {**out["BG:L1"], "imageRef": "https://cdn/corridor-view.png", "view": "corridor"}
        return out

    monkeypatch.setattr(handler, "zone_view_sources", zone_view)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    trace = state.runs.frame["envTrace"]
    assert trace["warnings"] == [] and "farSide" not in trace


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_keeps_the_split_place_and_the_sides(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = clip_env(monkeypatch, "S03_SH04")
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    clip = state.runs.clips["S03_SH04"]
    assert f"Place: Either side of {DOOR}: Mina in {ENTRY}; Jun in {HALL};" in clip["stagingBlock"]
    assert IN_HALL in clip["sentPrompt"] and clip["stagingBlock"].endswith(f".\n{WINS}")


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_is_lent_its_keyframe_s_outside_set(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler

    state = clip_env(monkeypatch, "S03_SH07")
    state.runs.frames[0]["roomSet"] = {"faced": None, "source": "roomless:zone", "outside": True}
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    clip = state.runs.clips["S03_SH07"]
    assert ZONE_SET in clip["sentPrompt"]
    assert clip["roomSet"]["set"] == "placed" and clip["roomSet"]["source"] == "roomless:zone"


def test_an_unregistered_reader_fails_closed(monkeypatch):
    from app.core import rc3_handoff_carry as carry

    monkeypatch.setattr(sg, "_V2_READERS", {})
    with pytest.raises(sg.StampedGraphError):
        carry.facts_for_shot(_direction(), "S03_SH04")


def test_an_unstamped_or_unknown_shot_has_no_facts(registered):
    from app.core import rc3_handoff_carry as carry
    from tests.test_rc3_visual_qa import doc as v1_doc

    assert carry.facts_for_shot(v1_doc(), "SH1") is None
    assert carry.facts_for_shot(_direction(), "NO_SUCH_SHOT") is None
    assert carry.facts_for_shot(None, "S03_SH04") is None


# --- the switch -------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_in_no_profile_and_recorded():
    from app.config import Settings
    from app.core import rc3_env_config
    from app.core.rc3_profiles import PROFILES
    from tests.contracts.switch_matrix.registry import SWITCHES

    assert Settings.model_fields["rc3_handoff_carry_enabled"].default is False
    assert not any("rc3_handoff_carry_enabled" in p for p in PROFILES.values())
    assert "rc3_handoff_carry_enabled" in rc3_env_config.recorded_keys(Settings())
    assert any(s.name == "rc3_handoff_carry_enabled" for s in SWITCHES)


def test_the_new_test_scene_holds_no_name_from_the_source():
    import json
    import re
    from pathlib import Path

    text = (Path(__file__).parent / "fixtures" / "cd105_handoff_scene.json").read_text()
    assert not re.search(r"[가-힣]", text) and "Narin" not in text and "Eunho" not in text
    assert copy.deepcopy(json.loads(text))["direction"]["roomResolution"]["roomless"] == ["L_FLAT"]


# --- edges -------------------------------------------------------------------------------------------------------------


def test_the_rule_s_inputs_are_read_strictly():
    from app.core import rc3_handoff_carry as carry

    zones = _zones(a="entryway.", b="corridor outside the door.")  # the final period dropped (review R-10)
    assert carry.described(zones, "a") == "entryway" and carry.described(zones, ["a"]) is None
    assert carry.described(zones, "zz") is None and carry.described({"a": {"description": " . "}}, "a") is None
    odd = {"three": {"between": ["a", "b", "c"]}, "self": {"between": ["a", "a"]}, "text": "d", "none": {},
           "d": {"between": ["a", "b"]}}
    assert carry.relevant_openings(zones, odd) == [("d", "a", "b")]
    assert carry.other_side("a", "b", "a") == "b" and carry.other_side("a", "b", "b") == "a"
    assert carry.beyond_zones(zones, odd, roomless=True)["b"]["description"] == "corridor outside the door"


def test_ajar_is_glossed_once_in_a_line_that_says_it_twice():
    from app.core import rc3_handoff_carry as carry

    assert carry.gloss_ajar(["x", "The door is ajar, still ajar."], {1, 0}) == [
        "x", f"The door is {AJAR}, still ajar."]
    assert carry.gloss_ajar(["ajar first", "ajar second"], {1, 0})[0] == f"{AJAR} first"  # the earliest line wins


def test_a_described_zone_with_a_final_period_reads_once(registered):
    doc = _describe(_direction(), "zone_hallway", f"{HALL}.")
    block = lines(keyframe("S03_SH05", doc))
    assert block[3] == THROUGH_TO_HALL


def test_roomless_is_the_geometry_s_word_or_no_geometry():
    from app.core import rc3_state_v2 as v2

    assert v2._roomless(None) is True and v2._roomless({}) is True
    assert v2._roomless({"roomless": True}) is True and v2._roomless({"roomless": False}) is False
    assert v2._roomless({"zones": {}}) is False


def _with_second_door(doc: dict) -> dict:
    """Scene 3 with a second door from the entryway to a described kitchen (closed), listed first."""
    graph = _scene3(doc)
    geography = graph["scene"]["geography"]
    geography["zones"].append({"zone_id": "zone_kitchen", "description": "Narrow kitchen behind the entryway"})
    geography["openings"].insert(0, {"opening_id": "door_kitchen", "between": ["zone_entry", "zone_kitchen"],
                                     "description": "Sliding kitchen door"})
    geo = graph["stamp"]["reader"]["geo"]
    geo["zones"]["zone_kitchen"] = {"boundary": False, "connection": None, "label": "Narrow kitchen behind the entryway",
                                    "anchors": []}
    geo["openings"]["door_kitchen"] = {"between": ["zone_entry", "zone_kitchen"], "name": "Sliding kitchen door"}
    graph["stamp"]["reader"]["entry"]["openings"]["door_kitchen"] = {"blockedBy": None, "position": "closed"}
    return doc


def test_with_two_doors_the_side_is_told_of_the_door_toward_the_other_person(registered):
    block = lines(keyframe("S03_SH04", _with_second_door(_direction())))
    assert any(x.startswith(f"In frame: Mina at screen left, in the middle ground, {IN_ENTRY}, standing") for x in block)
    alone = lines(keyframe("S03_SH08", _with_second_door(_direction())))
    mina = next(x for x in alone if x.startswith("In frame: Mina"))
    assert f"in the {ENTRY_MID}, across the kitchen door from the narrow kitchen behind the entryway" in mina


def test_a_door_nothing_names_gives_the_zone_alone_and_no_through_line(registered):
    doc = _direction()
    graph = _scene3(doc)
    graph["scene"]["geography"]["openings"][0]["description"] = ""
    graph["stamp"]["reader"]["geo"]["openings"]["door_front"]["name"] = ""
    block = lines(keyframe("S03_SH05", doc))
    assert not any(x.startswith("Through ") for x in block)
    assert block[2].startswith(f"In frame: Mina at screen left, in the foreground, in the {ENTRY_MID}, standing")
    from app.core import rc3_handoff_carry as carry

    facts = carry.facts_for_shot(doc, "S03_SH05")
    assert facts["camera"] is None and facts["farSide"] == [] and facts["sides"] == []


def test_the_camera_looks_across_at_someone_standing_on_the_other_side(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    shot = next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH08")
    shot["camera"]["toward"] = "C_JUN"  # Mina alone in the foreground; the camera is on Jun, beyond the door
    assert carry.facts_for_shot(doc, "S03_SH08")["camera"]["line"] == CAMERA_CLOSED  # SH08's door is shut (R-4)
    shot["camera"]["toward"] = "C_MINA"
    assert carry.facts_for_shot(doc, "S03_SH08")["camera"] is None


def test_the_side_questions_go_before_the_text_question_when_no_place_question_is_left():
    from app.core import rc3_handoff_carry as carry

    items = [{"id": "q1", "kind": "crowd", "question": "?"},
             {"id": "q2", "kind": "place", "question": "This place has these fixed elements: bed. Does …"},
             {"id": "q3", "kind": "text", "question": "lettering?"}]
    facts = {"set": {"camera": True, "door": "the door"},
             "sides": [{"name": "Jun", "clause": "in the hall, on the outside of the door", "other": "the flat"}]}
    out = carry.checklist(items, facts)
    assert [(i["id"], i["kind"]) for i in out] == [("q1", "crowd"), ("q2", "side"), ("q3", "text")]
    assert carry.checklist(items, {"set": {"camera": True}, "sides": []}) == [
        {"id": "q1", "kind": "crowd", "question": "?"}, {"id": "q2", "kind": "text", "question": "lettering?"}]
    door_card = {"id": "q2", "kind": "place", "question": "If a door of this place is visible, does it look like this?"}
    assert carry.checklist([items[0], door_card], {"set": {"camera": True}, "sides": []}) == [items[0], door_card]
    assert carry.checklist(items[:1], {"set": None, "sides": facts["sides"]})[-1]["kind"] == "side"


def test_the_zone_set_names_an_element_without_its_look():
    from app.core import rc3_places

    block = rc3_places.beyond_set_block({"elements": [{"element": "door", "wall": "far"}]}, "front door", camera=False)
    assert "- Its door: door.\n" in block
    camera = rc3_places.beyond_set_block({"elements": [{"element": "door", "wall": "far"}]}, "front door", camera=True)
    assert "- In front of the camera: door.\n" in camera


@pytest.mark.asyncio
async def test_with_the_scene_graph_off_the_carry_sends_the_keyframe_as_before(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    sent = {}
    for on in (False, True):
        state, _asked = keyframe_env(monkeypatch, "S03_SH06")
        _on(monkeypatch, handler.settings, on)
        monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", False)
        assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
        sent[on] = (state.provider.requests[0][0].prompt, state.runs.frame.get("roomSet"),
                    state.runs.frame["envTrace"]["warnings"])
    assert sent[True] == sent[False]


@pytest.mark.asyncio
async def test_without_keyframe_fixes_the_close_up_s_partner_is_asked_about_too(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler

    state, asked = keyframe_env(monkeypatch, "S03_SH02")
    _on(monkeypatch, handler.settings)
    monkeypatch.setattr(handler.settings, "rc3_keyframe_fixes_enabled", False)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    assert [q["question"] for q in asked[0] if q["kind"] == "side"] == [
        f"Is Mina {Q_ENTRY}, not in the {HALL_MID}?", f"Is Jun {Q_HALL}, not in the {ENTRY_MID}?"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_with_the_scene_graph_off_the_carry_sends_the_clip_as_before(monkeypatch, registered):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests import test_rc3_clip_handler as ct

    sent = {}
    for on in (False, True):
        state = clip_env(monkeypatch, "S03_SH07")
        state.runs.frames[0]["roomSet"] = {"faced": None, "source": "roomless:zone", "outside": True}
        _on(monkeypatch, handler.settings, on)
        monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
        monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", False)
        assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
        sent[on] = [s.model_dump() for inst in ct.FakeSeedance.instances for s, _ in inst.submits]
    assert sent[True] == sent[False]


@pytest.mark.parametrize("shot_id", ["S03_SH01", "S03_SH08"])
def test_malformed_events_fail_closed_before_anything_is_read(registered, shot_id):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH04")["events"] = ["push"]
    with pytest.raises(sg.StampedGraphError, match="events of shot 'S03_SH04' are malformed"):
        carry.facts_for_shot(doc, shot_id)


# --- mutation remediation (statev2 campaign on ac4d9e11e) ---------------------------------------------------------------


def test_the_engine_s_defaults_are_the_dispatcher_s(registered):
    from app.core import rc3_state_v2 as v2

    doc = _direction()
    graph = _scene3(doc)
    for shot_id in ("S03_SH02", "S03_SH04", "S03_SH07"):
        assert v2.compile_staging_v2(graph, shot_id, {}) == sg.compile_staging(
            graph, shot_id, {}, continuity=False, sheet_look=False, first_frame=False, split_place=False)
        assert v2.handoff_facts_v2(doc, shot_id) == v2.handoff_facts_v2(doc, shot_id, first_frame=True)
    assert v2.handoff_facts_v2(doc, "S03_SH02")["shown"] == ["zone_hallway"]  # the close-up's subject only
    assert v2.handoff_facts_v2(doc, "S03_SH02", first_frame=False)["shown"] == ["zone_entry", "zone_hallway"]


def test_a_split_shot_named_from_the_corridor_first_is_not_beyond_the_place(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    shot = next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH04")
    shot["in_frame"].reverse()  # Jun (corridor) listed first; both still in frame
    facts = carry.facts_for_shot(doc, "S03_SH04")
    assert facts["shown"] == ["zone_entry", "zone_hallway"] and facts["set"] is None


def test_a_door_away_from_the_foreground_is_not_the_camera_s(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    graph = _scene3(doc)
    geography = graph["scene"]["geography"]
    geography["zones"].append({"zone_id": "zone_stairs", "description": "Stairwell at the end of the corridor"})
    geography["openings"].insert(0, {"opening_id": "door_stairs", "between": ["zone_hallway", "zone_stairs"],
                                     "description": "Stairwell fire door"})
    geo = graph["stamp"]["reader"]["geo"]
    geo["zones"]["zone_stairs"] = {"boundary": False, "connection": None, "label": "Stairwell at the end of the corridor",
                                   "anchors": []}
    geo["openings"]["door_stairs"] = {"between": ["zone_hallway", "zone_stairs"], "name": "Stairwell fire door"}
    graph["stamp"]["reader"]["entry"]["openings"]["door_stairs"] = {"blockedBy": None, "position": "closed"}
    assert carry.facts_for_shot(doc, "S03_SH01")["camera"]["line"] == CAMERA_IN  # the front door, not the fire door


def test_a_malformed_camera_target_is_no_one(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    shot = next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH08")
    shot["camera"]["toward"] = ["C_JUN"]
    assert carry.facts_for_shot(doc, "S03_SH08")["camera"] is None


def test_a_split_shot_through_a_nameless_door_asks_no_side(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    graph = _scene3(doc)
    graph["scene"]["geography"]["openings"][0]["description"] = ""
    graph["stamp"]["reader"]["geo"]["openings"]["door_front"]["name"] = ""
    facts = carry.facts_for_shot(doc, "S03_SH04")
    assert facts["sides"] == [] and facts["beyond"] == ["zone_hallway"]


def test_a_nameless_person_is_not_asked_about(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    _scene3(doc)["stamp"]["reader"]["entry"]["characters"]["C_JUN"]["name"] = ""
    sides = carry.facts_for_shot(doc, "S03_SH04")["sides"]
    assert [s["name"] for s in sides] == ["Mina"]  # review R-7: never an ID in a question


def test_the_reader_names_itself_when_it_fails_closed(registered):
    from app.core import rc3_state_v2 as v2

    with pytest.raises(sg.StampedGraphError, match="^handoff facts: no current scene graph holds shot 'NOPE'"):
        v2.handoff_facts_v2(_direction(), "NOPE")
    doc = _direction()
    next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH04")["in_frame"] = ["Mina"]
    with pytest.raises(sg.StampedGraphError, match="^handoff facts: the in_frame of shot 'S03_SH04' is malformed"):
        v2.handoff_facts_v2(doc, "S03_SH04")
    doc = _direction()
    next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH01")["events"] = "push"
    with pytest.raises(sg.StampedGraphError, match="^handoff facts: the events of shot 'S03_SH01' are malformed"):
        v2.handoff_facts_v2(doc, "S03_SH04")


def test_a_shot_without_events_is_read(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    shots = _scene3(doc)["scene"]["shots"]
    next(s for s in shots if s["shot_id"] == "S03_SH01")["events"] = None
    del next(s for s in shots if s["shot_id"] == "S03_SH02")["events"]
    assert carry.facts_for_shot(doc, "S03_SH04")["sides"]


def test_a_shot_with_nobody_in_frame_shows_the_scene_s_first_zone(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH07")["in_frame"] = []
    facts = carry.facts_for_shot(doc, "S03_SH07")
    assert facts["shown"] == ["zone_entry"] and facts["set"] is None
    assert facts["farSide"] == [{"door": DOOR, "zone": HALL}]  # seen through the gap of the ajar door


def test_with_two_doors_the_outside_set_names_the_shown_zone_s_door(registered):
    from app.core import rc3_handoff_carry as carry

    doc = _with_second_door(_direction())
    assert carry.facts_for_shot(doc, "S03_SH07")["set"] == {"camera": False, "door": DOOR}
    assert carry.facts_for_shot(doc, "S03_SH06")["set"] == {"camera": True, "door": DOOR}


@pytest.mark.parametrize("shot_id,lead", [("S03_SH06", "- In front of the camera: "), ("S03_SH07", "- Its door: ")])
def test_the_outside_set_picks_the_staging_door_s_element(registered, shot_id, lead):
    from app.core import rc3_handoff_carry as carry
    from app.core import rc3_places, rc3_shot_spec

    doc = _direction()
    record = {"elements": [{"element": "bathroom door", "identity": "white painted door", "wall": "left"},
                           *FIX["placeRecord"]["elements"]]}
    block, _how = rc3_places.room_set(record, SHADOWS["no_room"], rc3_shot_spec.build(doc, shot_id, set()),
                                      beyond=carry.facts_for_shot(doc, shot_id)["set"])
    assert f"{lead}{OUTSIDE_DOOR}." in block and "bathroom" not in block


def test_the_dispatcher_s_defaults_are_all_off(registered):
    """Mutation remediation (scenegraph on ac4d9e11e): the signature line CD-105 extended keeps every default off."""
    from app.core import rc3_state_v2 as v2

    doc = _direction()
    graph = _scene3(doc)
    off = dict(continuity=False, sheet_look=False, first_frame=False, split_place=False)
    for shot_id in ("S03_SH02", "S03_SH04", "S03_SH07"):
        expected = v2.compile_staging_v2(graph, shot_id, {}, **off, handoff=False)
        assert sg.compile_staging(graph, shot_id, {}) == expected
        assert sg.staging_for_shot(doc, shot_id, {}) == expected


def test_framing_s_defaults_are_unnamed_and_no_camera(registered):
    """Mutation remediation (shotspec on ac4d9e11e): the signature line CD-105 extended keeps ``named`` off."""
    from app.core import rc3_shot_spec

    spec = rc3_shot_spec.build(_direction(), "S03_SH07", set())
    spec = {**spec, "framing": {**spec["framing"], "toward": "zone_hallway"}}
    assert rc3_shot_spec.framing_line(spec) == rc3_shot_spec.framing_line(spec, named=False, camera=None)
    assert "on zone_hallway." in rc3_shot_spec.framing_line(spec)
    assert f"on the {HALL}." in rc3_shot_spec.framing_line(spec, named=True)


def test_the_door_element_is_matched_on_its_name_and_its_look_together():
    """Mutation remediation (places on ac4d9e11e): the words of the element's name and of its look both count."""
    from app.core import rc3_places

    by_name = {"elements": [{"element": "back door", "identity": "wooden", "wall": "left"},
                            {"element": "front door", "identity": "wooden", "wall": "right"}]}
    assert "- Its door: front door (wooden)." in rc3_places.beyond_set_block(by_name, "the front door", camera=False)
    by_look = {"elements": [{"element": "door", "identity": "back", "wall": "left"},
                            {"element": "door", "identity": "front", "wall": "right"}]}
    assert "- Its door: door (front)." in rc3_places.beyond_set_block(by_look, "the front door", camera=False)
    assert rc3_places.beyond_set_block(None, "the front door", camera=True) == (
        "SET (the camera is outside this place, facing its door; keep how it looks):\n"
        "- Of the room itself, only what the open doorway shows may appear; draw no other part of it.")


def test_the_warning_code_is_the_one_the_page_maps():
    """The page's RoomWarningsLine maps this exact code to its plain words (rc3_room_warning_far_side)."""
    from pathlib import Path

    from app.core import rc3_env_trace

    assert rc3_env_trace.FAR_SIDE_HAS_NO_PICTURE == "FAR_SIDE_HAS_NO_PICTURE"
    page = Path(__file__).parents[2] / "src/components/Mithril/Rc3Script/components/RoomWarningsLine.tsx"
    if page.exists():  # the archive copies of the mutation tool hold the backend only
        assert 'FAR_SIDE_HAS_NO_PICTURE: "rc3_room_warning_far_side"' in page.read_text()


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_with_the_carry_off_a_clip_never_rebuilds_an_outside_set(monkeypatch, registered):
    """Mutation remediation (clip on ac4d9e11e): a keyframe drawn with the outside SET, its clip drawn with the switch
    off: the clip reads no hand-off facts and takes the plain block, as today's rule for a changed SET."""
    from app.workers.handlers import rc3_clip_generation as handler

    state = clip_env(monkeypatch, "S03_SH07")
    state.runs.frames[0]["roomSet"] = {"faced": None, "source": "roomless:zone", "outside": True}
    _on(monkeypatch, handler.settings, False)
    monkeypatch.setattr(handler.settings, "rc3_visual_qa_enabled", False)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"
    clip = state.runs.clips["S03_SH07"]
    assert clip["roomSet"]["set"] == "plain" and clip["roomSet"]["reason"] == "keyframe_set_changed"
    assert ZONE_SET not in clip["sentPrompt"] and WINS not in clip["sentPrompt"]


def test_someone_staging_names_but_the_state_does_not_know_is_left_out_of_the_camera_side(registered):
    """Mutation remediation (statev2 on 43720ace7): an ``in_frame`` entry for an entity the walked state does not hold
    is skipped before its state is read."""
    from app.core import rc3_handoff_carry as carry

    doc = _direction()
    shot = next(s for s in _scene3(doc)["scene"]["shots"] if s["shot_id"] == "S03_SH01")
    shot["in_frame"].append({"entity_id": "C_NOBODY", "depth": "fore", "screen": "center"})
    assert carry.facts_for_shot(doc, "S03_SH01")["camera"]["line"] == CAMERA_IN
