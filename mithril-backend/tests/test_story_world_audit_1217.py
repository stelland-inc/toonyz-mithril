"""Story-world audit (2026-12-17): one story, one world, every shot of it.

Three real keyframes of one corridor scene went wrong in ways the old checks did not stop. Each test below rebuilds
that failure with invented data and checks the rule that now prevents it, through the real modules and, where it
matters, through the real keyframe job up to the provider's own ``build_parts`` (nothing leaves the process):

- The room behind an open front door is the same from every camera of the place: a corridor camera never sees the bed
  of the room behind it (one keyframe copied it from that room's picture, taken from inside it), and the bathroom door
  on that room's side wall is a narrow sliver at the side of the doorway, never a second door straight ahead.
- Camera moves never change the layout: two cameras of one place get the same room behind the same door, and the
  record is never changed by planning a shot.
- The fact check asks about both, as hard questions; a picture that draws the bed or a door ahead fails it.
- Who someone is: approved hair written in Korean only reaches the image model in English too, beside the name in LOOK
  and on each of the person's pictures, where the image is.
- What happens in the shot: the Direction's purpose, first moment, acting, focus and composition reach the request, and
  two people facing each other across a doorway are told how far apart they stand (neither deep inside a room).
- A shot with people and no stated intent is a note.

Generic: the rules use only the record (rooms, doors, walls, categories) and the Direction's fields, never a story's
words. Invented data only (P6): a corridor, a flat behind its front door, Mina and Abe.
"""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_visual_qa as vq
from app.core import rc3_world_model as wm
from app.core import rc4_approved_look as look
from app.core import rc4_render_contract as rc
from app.core import rc4_visual_facts as vf
from tests.test_rc3_keyframe_information import BOTH, CORRIDOR, SIDES, THROUGH, THROUGH_SIDES
from tests.test_rc4_fact_gate import registered  # noqa: F401
from tests.test_rc4_slice4_render_contract_jobs import _draw, _payload

# The flat behind Mina's front door: a bathroom door on its south wall, a bed and a desk against its west wall, a
# ceiling light. The corridor and the door are CORRIDOR's (the geometry of the three real keyframes, invented names).
FLAT = [
    {"objectId": "room_flat.obj_bath", "label": "bathroom door", "room": "room_flat", "box": [0.3, 0.0, 1.1, 0.05],
     "z": [0, 2.0], "category": "structural"},
    {"objectId": "room_flat.obj_bed", "label": "bed", "room": "room_flat", "box": [0.05, 1.5, 2.05, 2.9],
     "corners": [[0.05, 1.5], [2.05, 1.5], [2.05, 2.9], [0.05, 2.9]], "z": [0, 0.5], "category": "furniture"},
    {"objectId": "room_flat.obj_desk", "label": "desk", "room": "room_flat", "box": [0.05, 3.6, 1.25, 4.2],
     "corners": [[0.05, 3.6], [1.25, 3.6], [1.25, 4.2], [0.05, 4.2]], "z": [0, 0.75], "category": "furniture"},
    {"objectId": "room_flat.obj_light", "label": "ceiling light", "room": "room_flat", "box": [1.2, 2.2, 1.6, 2.6],
     "z": [2.3, 2.4], "category": "fixture"},
]


def _record(objects=FLAT):
    record = copy.deepcopy(CORRIDOR)
    record["openings"][0]["sized"] = True  # an approved door: a world builder record
    record["objects"] += copy.deepcopy(objects)
    return record


RECORD = _record()
TOWARD_ABE = {"shotId": "SH03", "camera": {"size": "MS", "angle": "eye", "toward": "C_ABE"}, "inFrame": SIDES,
              "people": BOTH, "doors": {"door_front": "open"}}
TOWARD_MINA = {**TOWARD_ABE, "shotId": "SH06", "camera": {"size": "MS", "angle": "eye", "toward": "C_MINA"}}
AT_THE_DOOR = {"shotId": "SH12", "camera": {"size": "MS", "angle": "eye", "toward": "door_front"},
               "inFrame": THROUGH_SIDES, "people": THROUGH, "doors": {"door_front": "ajar"}, "cameraZone": "zone_hall"}


def _plan(shot, record=RECORD):
    plan = wm.shot_plan(copy.deepcopy(record), copy.deepcopy(shot))
    assert plan["ok"], plan
    return plan


def _beyond_lines(text):
    return [line for line in text.splitlines() if line.startswith(("- Through the", "- Hidden from this camera"))]


# --- the room behind the door ----------------------------------------------------------------------------------------


def test_two_cameras_of_one_place_see_the_same_room_behind_the_same_door():
    """Shots 3 and 6: two cameras of one corridor, both looking at the open front door. Before, one drew the far room's
    bed and the other a second door straight ahead; now both are told the same room behind the same door."""
    a, b = _plan(TOWARD_ABE), _plan(TOWARD_MINA)
    assert (a["camera"]["x"], a["camera"]["yaw"]) != (b["camera"]["x"], b["camera"]["yaw"])  # two cameras
    seen_a, seen_b = wm.beyond(RECORD, a), wm.beyond(RECORD, b)
    strip = [{**x, "seen": [{k: v for k, v in t.items() if k != "id"} for t in x["seen"]]} for x in seen_a]
    assert strip == [{**x, "seen": [{k: v for k, v in t.items() if k != "id"} for t in x["seen"]]} for x in seen_b]
    (door,) = seen_a
    assert door["openingId"] == "door_front" and door["room"] == "room_flat"
    # the bathroom door stands on the flat's south wall: from the corridor that is a side wall seen from its edge
    assert door["seen"] == [{"id": "room_flat.obj_bath", "label": "bathroom door", "wall": "left", "edgeOn": True,
                             "where": "left"}]
    # the bed and the desk stand where no corridor camera sees them; the ceiling light is not a key thing
    assert door["hidden"] == ["bed", "desk"]
    text_a, text_b = wm.world_block(RECORD, a), wm.world_block(RECORD, b)
    assert _beyond_lines(text_a) == _beyond_lines(text_b) and len(_beyond_lines(text_a)) == 2
    assert "bathroom door on its left-hand wall, seen almost from its edge" in text_a
    assert "whatever a picture of the flat shows: the bed, the desk." in text_a


def test_a_thing_seen_through_a_doorway_is_placed_in_the_doorway_not_in_the_frame():
    """Before: "bathroom door: in the bottom of the frame" (drawn as a door straight ahead, inside the front door)."""
    lines = wm.frame_lines(RECORD, _plan(TOWARD_ABE))
    assert "bathroom door: inside the Mina's front door's doorway, at its left side" in lines
    assert not any(line.startswith("bathroom door: in the") for line in lines)


def test_planning_shots_never_changes_the_record():
    record = _record()
    before = copy.deepcopy(record)
    for shot in (TOWARD_ABE, TOWARD_MINA, AT_THE_DOOR):
        plan = wm.shot_plan(record, copy.deepcopy(shot))
        wm.world_block(record, plan), wm.beyond(record, plan), wm.blocking_block(record, plan)
    assert record == before


def test_a_door_facing_the_camera_on_the_far_wall_is_said_so_and_not_asked_about_as_a_door_ahead():
    """The rule is the record's, not one story's: move the bathroom door to the far (west) wall and it is a door straight
    ahead, so it is said so, and the fact check does not call it wrong."""
    moved = [{**FLAT[0], "box": [0.0, 0.6, 0.05, 1.2]}, *FLAT[1:]]
    record = _record(moved)
    plan = _plan(TOWARD_ABE, record)
    (door,) = wm.beyond(record, plan)
    assert [(t["label"], t["wall"], t["edgeOn"]) for t in door["seen"]] == [("bathroom door", "far", False)]
    assert "the bathroom door on its far wall, facing the camera" in wm.world_block(record, plan)
    items = vf.checklist(_contract(record, plan))
    assert not [it for it in items if it["kind"] == vf.DOOR_AHEAD]


def test_only_what_is_clearly_hidden_is_named_hidden():
    """A thing the camera's view leaves out by a few centimetres is not named hidden (a picture showing its edge must
    never fail for it): the bed moved to the doorway's line of sight is in view, not hidden."""
    in_sight = [*FLAT[:1], {**FLAT[1], "box": [0.6, 0.4, 2.0, 1.4],
                            "corners": [[0.6, 0.4], [2.0, 0.4], [2.0, 1.4], [0.6, 1.4]]}, *FLAT[2:]]
    record = _record(in_sight)
    (door,) = wm.beyond(record, _plan(TOWARD_ABE, record))
    assert "bed" not in door["hidden"] and "bed" in [t["label"] for t in door["seen"]]
    # Just past the edge of the doorway's sight: out of the view, yet within 15 cm of it, so not named hidden either.
    chest = {"objectId": "room_flat.obj_chest", "label": "chest", "room": "room_flat", "box": [0.0, 0.9, 0.5, 1.4],
             "corners": [[0.0, 0.9], [0.5, 0.9], [0.5, 1.4], [0.0, 1.4]], "z": [0, 0.8], "category": "furniture"}
    record = _record([*FLAT, chest])
    plan = _plan(TOWARD_ABE, record)
    assert "room_flat.obj_chest" not in {it["id"] for it in plan["view"]["items"]}
    (door,) = wm.beyond(record, plan)
    assert "chest" not in door["hidden"] and door["hidden"] == ["bed", "desk"]


def test_a_closed_door_or_a_prototype_record_says_nothing_new():
    closed = {**TOWARD_ABE, "doors": {"door_front": "closed"}}
    assert wm.beyond(RECORD, _plan(closed)) == []
    prototype = copy.deepcopy(CORRIDOR)  # no approved sizes, no turned corners: its words stay as they were
    plan = wm.shot_plan(copy.deepcopy(prototype), copy.deepcopy(TOWARD_ABE))
    assert wm.beyond(prototype, plan) == [] and wm.blocking_block(prototype, plan) is None
    assert _beyond_lines(wm.world_block(prototype, plan)) == []


# --- the fact check ----------------------------------------------------------------------------------------------------


def _contract(record, plan):
    text = wm.world_block(record, plan)
    return {"facts": rc.facts(record, plan, {}, world_text=text), "qa": {}}


def test_the_fact_check_fails_a_picture_that_draws_the_hidden_bed_or_a_door_ahead():
    plan = _plan(TOWARD_MINA)
    contract = _contract(RECORD, plan)
    assert contract["facts"]["beyond"] == wm.beyond(RECORD, plan)
    items = vf.checklist(contract)
    hidden = [it for it in items if it["kind"] == vf.BEYOND_HIDDEN]
    ahead = [it for it in items if it["kind"] == vf.DOOR_AHEAD]
    assert [it["question"] for it in hidden] == [
        "Look through the open Mina's front door into the flat. Can you see the bed through it?",
        "Look through the open Mina's front door into the flat. Can you see the desk through it?"]
    assert len(ahead) == 1 and all(it["expect"] == ["no"] for it in hidden + ahead)
    assert "bathroom door on its left-hand wall" in ahead[0]["correction"]

    def reply(bed, door):
        answers = {hidden[0]["id"]: bed, hidden[1]["id"]: "no", ahead[0]["id"]: door}
        return {"answers": [{"id": it["id"], "choice": answers.get(it["id"], it["expect"][0]) if it.get("report")
                             != "counts" else None, "seen": "x", **({"doors": 1, "windows": 0, "archways": 0}
                                                                    if it.get("report") == "counts" else {})}
                            for it in items]}

    ok = vf.judge(items, reply("no", "no"))
    assert ok["findings"] == []
    bad = vf.judge(items, reply("yes", "yes"))
    assert sorted(f["kind"] for f in bad["findings"]) == [vf.BEYOND_HIDDEN, vf.DOOR_AHEAD]
    assert all(f["severity"] == vq.HARD for f in bad["findings"])
    assert vf.decide(bad["findings"], error=None, acting=set(), attempt=0, max_redraws=1) == vf.OWNER_REVIEW


def test_the_plan_check_asks_the_same_softly():
    questions = wm.qa_questions(RECORD, _plan(TOWARD_ABE))
    hidden = [q for q in questions if q["kind"] == "place" and q["expect"] == "no"]
    assert [q["question"] for q in hidden] == [
        "Can the bed of the flat be seen through the Mina's front door?",
        "Can the desk of the flat be seen through the Mina's front door?"]
    assert all(q["severity"] == "soft" for q in hidden)


# --- the people and what happens -------------------------------------------------------------------------------------


def test_two_people_facing_each_other_across_a_doorway_are_told_how_far_apart_they_stand():
    """Shot 12: one held the door from the corridor, the other was drawn far inside the room. The plan puts them 1.3 m
    apart, 0.6 m either side of the door; the request now says so, in SHOT (never WORLD)."""
    plan = _plan(AT_THE_DOOR)
    block = wm.blocking_block(RECORD, plan)
    assert block == (f"{wm.BLOCKING_HEAD}\n- Mina and Abe stand about 1.3 m apart, within talking distance, on either "
                     "side of the Mina's front door: Mina about 0.6 m from it in the flat, Abe about 0.6 m from it in "
                     "the corridor; neither stands deep in a room.")
    assert "stand about" not in wm.world_block(RECORD, plan)  # a shot's staging never changes the place's WORLD
    story = [q for q in wm.qa_questions(RECORD, plan) if q["kind"] == "story"]
    assert len(story) == 1 and "about 1.3 m apart, on either side of the Mina's front door" in story[0]["question"]
    # through the ajar door only bare walls: everything of the flat is hidden from here, the bathroom door too
    (door,) = wm.beyond(RECORD, plan)
    assert door["seen"] == [] and door["hidden"] == ["bed", "desk", "bathroom door"]


def test_people_far_apart_get_no_distance_line():
    far = [{**BOTH[0], "zone": "zone_hall"}, {**BOTH[1], "zone": "zone_entry"}]
    plan = wm.shot_plan(copy.deepcopy(RECORD), {**copy.deepcopy(TOWARD_ABE), "people": far,
                                                "inFrame": [SIDES[1]]})
    pairs = wm.people_apart(RECORD, plan) if plan.get("ok") else []
    assert all(p["distance"] <= wm.TALK_RANGE for p in pairs)


SHOT_DOC = {"shot_id": "SH12", "purpose": "Show that she is shaken and he closes the door politely.",
            "entry_state": "His foot is wedged in the gap of the door.",
            "acting": [{"actor_ref": "C_ABE", "instruction": "slides his foot out and closes the door slowly"},
                       {"actor_ref": "C_MINA", "instruction": "stands frozen, phone in hand"}],
            "focus": "his hand on the door edge", "composition": "Mina left, the closing door right",
            "exit_state": "The door is shut.", "camera_move": "slow push"}
NAMES = {"C_ABE": "Abe", "C_MINA": "Mina"}


def test_the_direction_s_story_reaches_the_shot_and_the_end_state_does_not():
    block = rc.story_block(SHOT_DOC, NAMES)
    assert block.startswith(rc.STORY_HEAD)
    for words in ("Show that she is shaken", "His foot is wedged in the gap", "Abe, over the shot (this frame is its "
                  "start): slides his foot out", "Mina, over the shot (this frame is its start): stands frozen",
                  "his hand on the door edge", "Mina left, the closing door right"):
        assert words in block
    assert "The door is shut." not in block and "slow push" not in block  # the last moment is not the first frame
    assert "C_ABE" not in block  # names, never IDs
    assert rc.story_block({"shot_id": "SH"}, NAMES) is None


def test_the_story_comes_before_the_storyboard_prose_in_shot():
    text = rc.keyframe_text(constraints=None, look=None, world="WORLD (x):\n- y", extras=None, staging=None,
                            lasting=None, moment="the first moment", framing="FRAMING: z", prose="the prose",
                            performance="PERFORMANCE: p", abilities=None, rules=[],
                            story=rc.story_block(SHOT_DOC, NAMES), blocking="BLOCKING: b")
    assert text.index(rc.SHOT_HEAD) < text.index(rc.STORY_HEAD) < text.index("BLOCKING: b") < text.index("the prose")


def test_people_in_frame_with_no_stated_intent_is_a_note():
    notes = rc.story_findings({"shot_id": "SH"}, "PERFORMANCE: Mina: calm.", ["C_MINA"], "SH")
    assert [n["code"] for n in notes] == [rc.NO_STORY]
    assert rc.story_findings(SHOT_DOC, None, ["C_MINA"], "SH") == []  # the Direction says what happens
    assert rc.story_findings({"shot_id": "SH"}, "Mina: calm. Over the shot: she turns.", ["C_MINA"], "SH") == []
    assert rc.story_findings({"shot_id": "SH"}, None, [], "SH") == []  # nobody in frame: nothing to act


# --- who someone is ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("korean, english", [
    ("검은색", "black"), ("어깨 길이", "shoulder-length"), ("은발에 가까운 아름다운 회색", "silver grey"),
    ("짙은 갈색", "dark brown"), ("black", ""), ("바람에 휘날리는 머리", ""),
])
def test_korean_hair_words_get_english(korean, english):
    assert look.english_hair(korean) == english


def test_every_hair_colour_and_length_the_checks_know_in_korean_has_english():
    """The checks read Korean hair words (``rc3_visual_qa``, ``rc4_visual_facts``); each word they know must also reach
    the image model in English, or one shot draws it right and the next does not."""
    words = set()
    for table in (vq._HAIR_COLOURS, vq._HAIR_LENGTHS, vf._LENGTHS):
        for marks in (table.values() if isinstance(table, dict) else []):
            words.update(m for m in marks if any("가" <= ch <= "힣" for ch in m))
    assert words, "the Korean hair words of the checks were not found"
    missing = sorted(w for w in words if not look.english_hair(w))
    assert missing == []


def test_a_person_s_pictures_say_the_approved_hair_beside_the_name():
    approved = {"parts": {"hairColour": "검은색", "hairStyle": "어깨 길이"}, "faceHidden": False}
    assert look.label_with_hair("Mina's face", approved) == \
        "Mina's face (approved hair: 검은색 (black), 어깨 길이 (shoulder-length))"
    assert look.label_with_hair("Mina's face", None) == "Mina's face"
    assert look.label_with_hair("Mina's face", {"parts": {}, "faceHidden": False}) == "Mina's face"


@pytest.mark.asyncio
async def test_the_approved_hair_and_the_story_reach_the_image_model(monkeypatch, registered):  # noqa: F811
    """End to end, through the real keyframe job to the provider's own ``build_parts``: the person's approved hair, in
    Korean with English, in LOOK and on the person's picture next to the image; the Direction's story in SHOT."""
    from app.config import get_settings
    from app.workers.handlers import rc3_frame_generation as handler

    for name in ("rc3_sheet_look_enabled", "rc4_approved_look_text_enabled", "rc4_rc3_reference_roles_enabled"):
        monkeypatch.setattr(get_settings(), name, True)

    async def looks_for_shot(*_a, job_id, **_k):
        return ({"C_MINA": {"parts": {"hairColour": "검은색", "hairStyle": "어깨 길이"}, "faceHidden": False}},
                look.record(job_id=job_id))

    monkeypatch.setattr(handler.rc4_approved_look, "looks_for_shot", looks_for_shot)

    def story(state):
        shot = state.runs.direction["direction"]["shots"][0]
        shot.update(purpose="Show that Mina wakes up worried.", entry_state="Mina lies still under the blanket.",
                    acting=[{"actor_ref": "C_MINA", "instruction": "sits up slowly"}])

    state, _asked, result, _reads, paid = await _draw(monkeypatch, story)
    assert result["status"] == "completed", state.queue.failures
    (request, _key), = state.provider.requests
    assert "Mina: hair 검은색 (black), 어깨 길이 (shoulder-length)." in request.prompt
    assert request.prompt.index(rc.SHOT_HEAD) < request.prompt.index(rc.STORY_HEAD)
    assert "- What this shot is for: Show that Mina wakes up worried." in request.prompt
    assert "- Mina, over the shot (this frame is its start): sits up slowly" in request.prompt
    mina = [i for i, label in enumerate(request.reference_labels) if label.startswith("Mina")]
    assert mina and all("(approved hair: 검은색 (black), 어깨 길이 (shoulder-length))" in request.reference_labels[i]
                        for i in mina)
    payload = _payload(request)
    texts = [t for kind, t in payload if kind == "text"]
    assert any("approved hair: 검은색 (black)" in t for t in texts)  # the label is sent beside its picture
    assert sum(1 for kind, _ in payload if kind == "image") == len(request.reference_images)
    contract = state.runs.frame["renderContract"]
    assert contract["shot"]["story"].startswith(rc.STORY_HEAD)
    assert paid == []


# --- the same pair stands the same way across consecutive shots (review C-7) -------------------------------------------

CHAIN = [{"shotId": "S1", "camera": {"size": "MS", "angle": "eye", "toward": "C_ABE"}},
         {"shotId": "S2", "camera": {"size": "MCU", "angle": "eye", "toward": "C_MINA"}},
         {"shotId": "S3", "camera": {"size": "MS", "angle": "eye", "toward": "door_front"}}]


def _chain(chained):
    plans, previous = [], None
    for camera in CHAIN:
        shot = {**copy.deepcopy(camera), "inFrame": SIDES, "people": BOTH, "doors": {"door_front": "open"}}
        plan = wm.shot_plan(copy.deepcopy(CORRIDOR), shot, 16 / 9, previous if chained else None)
        assert plan["ok"], plan
        plans.append(plan)
        previous = plan
    return plans


def _spots(plan):
    return {e: (round(p["x"], 2), round(p["y"], 2)) for e, p in plan["placed"].items()}


def test_a_pair_keeps_where_it_stands_across_chained_shots():
    """Three chained shots of Abe and Mina in one zone used to give three layouts. Chained, they keep the first one, and
    no shot gets a finding the unchained plan did not have."""
    alone, chained = _chain(False), _chain(True)
    assert len({tuple(sorted(_spots(p).items())) for p in alone}) > 1  # the failure: each shot its own layout
    assert len({tuple(sorted(_spots(p).items())) for p in chained}) == 1
    for a, c in zip(alone, chained, strict=True):
        assert [f["code"] for f in c["findings"]] == [f["code"] for f in a["findings"]]
        assert c["side"] == a["side"]


def test_a_previous_layout_is_not_carried_from_another_place_or_another_zone():
    first = _chain(True)[0]
    other_place = {**first, "record": {**first["record"], "placeKey": "BG:ELSEWHERE"}}
    placed, _ = wm.place_people(CORRIDOR, BOTH)
    assert wm.carried(CORRIDOR, placed, other_place, {"door_front": "open"}) is None
    moved = {**first, "placed": {e: {**p, "zoneId": "zone_entry"} for e, p in first["placed"].items()}}
    assert wm.carried(CORRIDOR, placed, moved, {"door_front": "open"}) is None
    assert wm.carried(CORRIDOR, placed, None, {}) is None
    assert wm.carried(CORRIDOR, placed, first, {"door_front": "open"})["C_ABE"]["x"] == first["placed"]["C_ABE"]["x"]


def test_when_staging_swaps_the_screen_sides_the_people_stay_and_the_camera_moves():
    """Unchained, a shot whose staging puts the pair the other way round on screen swaps the two people (they would
    jump places between two cuts). Chained, they stay where they stood and the camera takes the other side, with no
    finding the swapped plan did not have."""
    first = _chain(True)[0]
    swapped = [{"entity_id": "C_MINA", "screen": "right", "depth": "mid"},
               {"entity_id": "C_ABE", "screen": "left", "depth": "mid"}]
    shot = {"shotId": "S2", "camera": {"size": "MS", "angle": "eye", "toward": "C_ABE"}, "inFrame": swapped,
            "people": BOTH, "doors": {"door_front": "open"}}
    alone = wm.shot_plan(copy.deepcopy(CORRIDOR), copy.deepcopy(shot))
    chained = wm.shot_plan(copy.deepcopy(CORRIDOR), copy.deepcopy(shot), 16 / 9, first)
    assert _spots(alone) != _spots(first)  # the failure: the people swap places
    assert _spots(chained) == _spots(first)
    assert [f["code"] for f in chained["findings"]] == [f["code"] for f in alone["findings"]]
    assert wm.SCREEN_UNSOLVED not in [f["code"] for f in chained["findings"]]


def test_someone_the_plan_must_move_since_the_previous_shot_is_a_note_never_a_hold():
    first = _chain(True)[0]
    placed = copy.deepcopy(first["placed"])
    assert wm.moved_since(placed, first, CORRIDOR) == []
    placed["C_MINA"]["y"] += 0.5
    assert wm.moved_since(placed, first, CORRIDOR) == ["C_MINA"]
    placed["C_MINA"]["zoneId"] = "zone_entry"  # another zone: the story moved her, not the plan
    assert wm.moved_since(placed, first, CORRIDOR) == []
    assert wm.moved_since(placed, None, CORRIDOR) == []
    from app.services import rc4_fact_gate as service

    assert wm.MOVED not in service._PLAN_HOLDS  # the gate holds nothing for it
    # the chained shots above move nobody, so they carry no such note
    assert all(wm.MOVED not in [f["code"] for f in p["findings"]] for p in _chain(True))


@pytest.mark.parametrize("label, door", [("the inside door", True), ("inside door", True), ("the bathroom door", True),
                                         ("the light inside the door frame", False),
                                         ("the intercom by the front door", False)])
def test_a_door_named_the_inside_door_is_a_door(label, door):
    """Mutation triage (2026-12-17): "the inside door" was no door, so a far-wall door of that name would be asked about
    as "a door straight ahead" and fail a correct picture."""
    assert vf.is_door(label, None) is door
