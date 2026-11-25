"""QA Q2 review findings (intent rc3-keyframe-strays-from-the-plan).

After the PD's redraws of 사방신 ep.1: Narin sat on the floor in SH007 and SH009 although the source
keeps her standing (staging had written the collision as ``fall``); SH011, an extreme close-up of
the visitor's eye through the door crack, was drawn as a medium shot of both; and the flat's door
changed from shot to shot, with SH012 drawing a second door beside the background's one.
"""

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa as qa
from app.prompts.rc3_shot_rules import KEEP_THE_PLACE
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_staging import staging_reply


def collision(detail):
    return {"verb": "fall", "actor": "P1", "target": "P2", "to": None, "outfit": None, "detail": detail,
            "source_refs": ["P0038"]}


def graph(events=None, camera=None):
    """Mira (P1) and Jun (P2) in the alley; SH1 has the events, SH2 the camera."""
    g = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": events or []},
                      in_frame=[{"entity_id": "P1", "screen": "left", "depth": "mid"},
                                {"entity_id": "P2", "screen": "right", "depth": "fore"}])
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Jun", "present": True, "zone": "alley", "posture": "standing", "facing": "P1",
         "holding": [], "outfit": "", "condition": ""})
    if camera:
        g["scene"]["shots"][1]["camera"] = camera
    calm = {"nuance": "neutral.calm", "start_nuance": "neutral.calm", "end_nuance": "neutral.calm", "intensity": 2}
    g["scene"]["shots"][1]["performances"] = [{"entity_id": "P1", **calm}, {"entity_id": "P2", **calm}]
    return g


def doc(g):
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "sceneGraphs": {"SC1": {"graph": g, "violations": [], "error": None}}}


def test_a_collision_written_as_fall_keeps_her_standing():
    assert not sg.is_fall("Collides face-first into his chest.")  # QA Q2, SH006, word for word
    for detail in (None, "", "Trips over the doorstep.", "falls to the floor", "Stumbles back", "넘어진다"):
        assert sg.is_fall(detail), detail
    bumped = graph([collision("Collides face-first into his chest.")])
    states, _ = sg.walk(bumped)
    assert states[1]["characters"]["P1"]["posture"] == "standing"
    assert "Mira bumps into Jun, staying on their feet." in sg.compile_staging(bumped, "SH1", {})
    assert "fallen" not in sg.compile_staging(bumped, "SH2", {})
    fell = graph([collision("Slips and falls to the floor.")])
    assert sg.walk(fell)[0][1]["characters"]["P1"]["posture"] == "fallen"
    assert "Mira falls." in sg.compile_staging(fell, "SH1", {})


def test_a_close_up_shows_only_its_subject_in_the_first_frame():
    g = graph(camera={"size": "CU", "angle": "eye", "move": "static", "toward": "P1"})
    old = sg.compile_staging(g, "SH2", {})
    assert "In frame: Jun" in old  # without the first frame rules, as staging wrote it
    first = sg.compile_staging(g, "SH2", {}, first_frame=True)
    assert "In frame: Mira at screen left" in first and "In frame: Jun" not in first
    assert "Not in frame: Jun" in first
    performance = sg.compile_performance(g, "SH2", {}, first_frame=True)
    assert "Mira:" in performance and "Jun:" not in performance
    items = qa.keyframe_checklist(doc(g), "SH2", keyframe_fixes=True)
    assert items[0]["count"] == 1
    assert any(i["question"] == "Is Jun visible?" and i["expect"] == "no" for i in items)
    # a close-up of a door, or a wider shot, keeps everyone
    door = graph(camera={"size": "CU", "angle": "low", "move": "static", "toward": "back_door"})
    assert "In frame: Jun" in sg.compile_staging(door, "SH2", {}, first_frame=True)
    wide = graph(camera={"size": "MS", "angle": "eye", "move": "static", "toward": "P1"})
    assert "In frame: Jun" in sg.compile_staging(wide, "SH2", {}, first_frame=True)


@pytest.mark.asyncio
async def test_a_keyframe_is_told_to_keep_the_place_as_the_background_shows_it(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_fixes_enabled", True)
    await frame_handler.process_rc3_frame("frame-1")
    assert KEEP_THE_PLACE in env.provider.requests[-1][0].prompt  # BG:L1 is a background reference
    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_fixes_enabled", False)
    await frame_handler.process_rc3_frame("frame-1")
    assert KEEP_THE_PLACE not in env.provider.requests[-1][0].prompt
