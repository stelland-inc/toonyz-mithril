"""The owner's review of clips 3-3, 3-4 and 3-5, 2026-12-20 (``rc4_clip_review_words_enabled``): doors by their look and
size, one swing, a door pushed shut from the side it is pulled shut from, a camera in a doorway, and the listener's lips.
Offline, $0."""

from __future__ import annotations

import pytest

from app.core import rc3_world_model as wm
from app.core import rc4_clip_review_words as rw
from app.core import rc4_clip_story
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc4_clip_story as story_tests
from tests import test_rc4_video_voices as voice_tests

STEEL = {"name": "Studio Front Door", "look": "Heavy dark grey steel door with a keypad lock", "width": 0.9, "height": 2.05,
         "edge": "right", "opens": "toward the camera", "way": None, "gap": False, "only": True, "slides": False}


def test_a_door_is_told_by_its_size_in_metres_and_against_people():
    assert rw.size_words(0.9, 2.05) == ("about 0.9 m wide and 2.05 m tall (as wide as 2 adults standing shoulder to shoulder, "
                                        "a little taller than a tall adult)")
    assert rw.size_words(0.5, 2.0) == "about 0.5 m wide and 2 m tall (as wide as one adult's shoulders, a little taller than a tall adult)"
    assert rw.size_words(1.8, 1.8) == ("about 1.8 m wide and 1.8 m tall (as wide as 4 adults standing shoulder to shoulder, "
                                       "about as tall as an adult)")
    assert rw.size_words(1.0, 2.5).endswith("much taller than an adult)") and rw.size_words(1.0, None) == (
        "about 1.0 m wide (as wide as 2 adults standing shoulder to shoulder)")
    assert rw.size_words(None, 2.0) == ""


def test_a_door_line_says_its_look_size_hinges_and_that_it_is_the_only_door():
    """3-3 and 3-4: the opening was drawn four times as wide as its leaf, and two wooden doors no plan has."""
    line = rw.door_line(STEEL)
    assert line.startswith("- Studio Front Door: a single heavy dark grey steel door with a keypad lock, about 0.9 m wide")
    assert "hinged on its right edge as seen here, opening toward the camera" in line
    assert "Its doorway is exactly as wide as its one leaf." in line and line.endswith("It is the only door here.")
    assert "swing" not in line and "gap" not in line
    bare = rw.door_line({**STEEL, "width": None, "edge": None, "only": False, "look": ""})
    assert bare == "- Studio Front Door: a single door."


def test_a_door_that_moves_swings_once_one_way_and_keeps_its_gap():
    """3-5: the door swung to and fro before the foot stopped it."""
    line = rw.door_line({**STEEL, "way": "closes", "gap": True})
    assert "It closes once, in one smooth, steady swing in one direction, and then rests: it never swings back or to and fro." in line
    assert line.endswith("A narrow gap stays open to the end.")


def _room_record():
    return {"rooms": [{"roomId": "STUDIO", "label": "Narin's Studio"}, {"roomId": "HALL", "label": "Outside Narin's Front Door"}],
            "zones": [{"zoneId": "Z_IN", "room": "STUDIO"}, {"zoneId": "Z_OUT", "room": "HALL"}],
            "openings": [{"openingId": "D", "kind": "door", "label": "Studio Front Door", "rooms": ["STUDIO", "HALL"],
                          "swingInto": "HALL"}]}


def _shut(monkeypatch, zone, instruction="현관문을 힘껏 밀어 닫으려 한다."):
    monkeypatch.setattr(wm, "shot_inputs", lambda *a: {"people": [{"entityId": "CN", "name": "Narin", "zone": zone}]})
    direction = {"direction": {"shots": [{"shot_id": "SH1", "acting": [{"actor_ref": "CN", "instruction": instruction}]}]}}
    return rw.pull_lines(direction, "SH1", _room_record(), [{**STEEL, "way": "closes"}])


def test_who_pushes_a_door_shut_from_the_side_it_is_pulled_shut_from_pulls_it(monkeypatch):
    """3-5: the words have Narin push it shut from the studio, the door opens into the corridor, and the text said both."""
    assert _shut(monkeypatch, "Z_IN") == [
        "- Narin is in Narin's Studio, the side the Studio Front Door is pulled shut from: Narin shuts it by pulling it toward "
        "Narin by its handle, in one pull. Where the words say Narin pushes it, they mean this one pull."]
    assert _shut(monkeypatch, "Z_IN", "She pushes the door shut.")[0].startswith("- Narin is in")


def test_a_push_from_the_side_it_opens_into_or_no_push_at_all_is_not_touched(monkeypatch):
    assert _shut(monkeypatch, "Z_OUT") == []
    assert _shut(monkeypatch, "Z_IN", "문을 잡아당겨 닫는다.") == []
    monkeypatch.setattr(wm, "shot_inputs", lambda *a: None)
    assert rw.pull_lines({}, "SH1", _room_record(), [{**STEEL, "way": "closes"}]) == []


@pytest.mark.parametrize("door", [{"way": None}, {"slides": True}, {"name": "Back Door"}])
def test_only_a_hinged_door_of_the_place_that_closes_is_pulled(monkeypatch, door):
    monkeypatch.setattr(wm, "shot_inputs", lambda *a: {"people": [{"entityId": "CN", "name": "Narin", "zone": "Z_IN"}]})
    direction = {"direction": {"shots": [{"shot_id": "SH1", "acting": [{"actor_ref": "CN", "instruction": "밀어 닫는다"}]}]}}
    assert rw.pull_lines(direction, "SH1", _room_record(), [{**STEEL, "way": "closes", **door}]) == []


CAMERA = {"room": "HALL", "x": 1.0, "y": -0.3, "yaw": 90.0, "hfov": 50.0}


def test_a_camera_in_a_doorway_has_that_doorway_around_it(monkeypatch):
    """3-3 and 3-4: the first picture from the doorway showed no door, and the video model built a wide one."""
    asked = []

    def in_doorway(record, plan):
        asked.append(plan)
        return "STUDIO" if plan["camera"] is CAMERA else None

    monkeypatch.setattr(wm, "in_doorway", in_doorway)
    (line,) = rw.camera_in_doorway(_room_record(), CAMERA, [{**STEEL, "state": "ajar"}])
    assert asked[0]["doors"] == {"D": "ajar"} and asked[0]["placed"]["far"]["room"] == "STUDIO" and asked[0]["lookingAt"] == "far"
    assert line.startswith("- The camera stands in the doorway of the Studio Front Door") and "0.9 m opening, never a wider one" in line
    assert rw.camera_in_doorway(_room_record(), {**CAMERA}, [STEEL]) == []  # not in the doorway
    assert rw.camera_in_doorway(_room_record(), CAMERA, [STEEL, {**STEEL, "name": "Back Door"}]) == []  # which one is unknown
    assert rw.camera_in_doorway(_room_record(), CAMERA, [{**STEEL, "width": None}]) == []
    assert rw.camera_in_doorway(_room_record(), {"room": "HALL"}, [STEEL]) == []
    assert rw.camera_in_doorway(_room_record(), None, [STEEL]) == []
    monkeypatch.setattr(wm, "in_doorway", lambda *a: "STUDIO")
    assert rw.camera_in_doorway(_room_record(), {**CAMERA, "room": "YARD"}, [STEEL]) == []  # not one of its rooms
    assert rw.camera_in_doorway(_room_record(), CAMERA, [{**STEEL, "name": "Back Door"}]) == []  # not a door of the place


def test_the_block_holds_every_door_then_the_doorway_then_the_pull(monkeypatch):
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [STEEL])
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: ["- doorway"])
    monkeypatch.setattr(rw, "pull_lines", lambda *a: ["- pull"])
    assert rw.block({}, "SH1", _room_record(), CAMERA) == "\n".join([rw.HEAD, rw.door_line(STEEL), "- doorway", "- pull"])
    assert rw.block({}, "SH1", None, CAMERA) is None
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [])
    assert rw.block({}, "SH1", _room_record(), CAMERA) is None


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_clip_is_told_its_doors_only_with_the_switch(monkeypatch, on):
    state = story_tests._clip_env(monkeypatch, True, worldModel={"ok": True, "camera": story_tests.INSIDE,
                                                                 "record": {"placeKey": "BG:L1", "version": 3}})
    monkeypatch.setattr(handler.settings, "rc4_clip_review_words_enabled", on)
    scene = next(iter(state.runs.direction["sceneGraphs"].values()))["graph"]["scene"]
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["entry"]["openings"][0]["state"] = "open"
    for s in scene["shots"]:
        s["events"] = [story_tests._does("close", target=oid)] if s["shot_id"] == "SH2" else []

    async def get_world_record(project_id, key):
        record = story_tests._place()
        record["openings"][0]["openingId"] = oid
        return {**record, "placeKey": key, "version": 3}

    state.runs.get_world_record = get_world_record
    lengths, block = [], rw.block
    monkeypatch.setattr(rw, "block", lambda *a, clip_sec=None, **k: lengths.append(clip_sec) or block(*a, **k))
    await handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert lengths == ([8.0] if on else [])  # a held door's timing is told in this clip's seconds
    assert (rw.HEAD in sent) is on
    assert ("- Ward Door: a single steel door, about 1.0 m wide and 2.1 m tall" in sent) is on
    assert ("It closes once, in one smooth, steady swing" in sent) is on
    assert rw.LIPS not in sent  # nobody speaks in this clip


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [True, False])
async def test_only_the_speakers_lips_move_with_the_switch(monkeypatch, on):
    """A listener laughed open-mouthed over the other's line (2026-12-20)."""
    state = await voice_tests._clip(monkeypatch, voice_tests.SEEN, voice_tests.BOTH_SEEN)
    monkeypatch.setattr(handler.settings, "rc4_clip_review_words_enabled", on)
    prompt = await voice_tests._prompt(state)
    assert (rw.LIPS in prompt) is on and "'s mouth moves" in prompt


def test_people_across_a_door_are_rounded_to_the_nearest_and_a_hinge_needs_its_swing(monkeypatch):
    assert "as wide as 2 adults" in rw.size_words(0.7, None)
    assert "hinged" not in rw.door_line({**STEEL, "opens": None}) and "hinged" not in rw.door_line({**STEEL, "edge": None})
    monkeypatch.setattr(wm, "in_doorway", lambda *a: "STUDIO")  # a camera with no place in the room is placed nowhere
    assert rw.camera_in_doorway(_room_record(), {"room": "HALL", "x": 1.0, "y": 0.0}, [STEEL]) == []
    assert rw.camera_in_doorway(_room_record(), CAMERA, [STEEL]) != []


# --- after the first paid remake (2026-12-20): the held door's timing and the one take ---------------------------------


def _held(monkeypatch, stops=None):
    monkeypatch.setattr(rc4_clip_story, "who_stops", lambda *a: {"D": "CE"} if stops is None else stops)
    monkeypatch.setattr(wm, "shot_inputs", lambda *a: {"people": [{"entityId": "CE", "name": "Baek Eunho"}]})
    return [{**STEEL, "key": "D", "held": True, "way": "closes", "gap": True}]


def test_a_door_somebody_stops_is_told_when_the_foot_is_in_the_gap(monkeypatch):
    """3-5 shut, opened again and only then met the shoe: the foot is in the gap by half the clip."""
    (line,) = rw.held_lines({}, "SH1", _held(monkeypatch), 4.0)
    assert line.startswith("- Timing of the Studio Front Door over the clip's 4 s: it swings only for the first 2 s,")
    assert "Baek Eunho's foot or hand is in that gap by 2 s, before the Studio Front Door gets there" in line
    assert "never touches its frame, never shuts and never opens again" in line and "that moment is at 2 s." in line
    (line,) = rw.held_lines({}, "SH1", _held(monkeypatch), 5.0)
    assert "the first 2.5 s" in line and "clip's 5 s" in line


def test_no_timing_without_the_clips_length_a_stopper_or_the_stopped_door(monkeypatch):
    doors = _held(monkeypatch)
    assert rw.held_lines({}, "SH1", doors, None) == [] and rw.held_lines({}, "SH1", doors, 0.0) == []
    assert rw.held_lines({}, "SH1", [{**doors[0], "held": False}], 4.0) == []
    assert rw.held_lines({}, "SH1", [{**doors[0], "key": "OTHER"}], 4.0) == []
    assert rw.held_lines({}, "SH1", _held(monkeypatch, {"D": "SOMEONE"}), 4.0) == []  # nobody of the shot by that id
    assert rw.held_lines({}, "SH1", _held(monkeypatch, {}), 4.0) == []


def test_the_block_ends_with_the_held_doors_timing_given_the_clips_length(monkeypatch):
    monkeypatch.setattr(rc4_clip_story, "door_facts", lambda *a: [STEEL])
    monkeypatch.setattr(rw, "camera_in_doorway", lambda *a: [])
    monkeypatch.setattr(rw, "pull_lines", lambda *a: ["- pull"])
    seen = []
    monkeypatch.setattr(rw, "held_lines", lambda d, s, doors, sec: seen.append(sec) or (["- held"] if sec else []))
    assert rw.block({}, "SH1", _room_record(), CAMERA, clip_sec=4.0).endswith("- pull\n- held")
    assert rw.block({}, "SH1", _room_record(), CAMERA).endswith("- pull") and seen == [4.0, None]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_clip_text_opens_with_the_one_take_only_with_the_switch(monkeypatch, on):
    """3-3 and 3-4 cut to another angle and drew a door, a wall and clothes of no approved picture there."""
    story_tests._clip_env(monkeypatch, True, worldModel={"ok": True, "camera": story_tests.INSIDE,
                                                         "record": {"placeKey": "BG:L1", "version": 3}})
    monkeypatch.setattr(handler.settings, "rc4_clip_review_words_enabled", on)
    await handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert sent.startswith(rw.TAKE) is on
    assert sent.count("ONE UNBROKEN TAKE") == (1 if on else 0)
    # 3-7: three seconds after the line looked like a still picture in dead silence.
    assert sent.rstrip().endswith(rw.QUIET) is on
    assert sent.count("never dead silence") == (1 if on else 0)
