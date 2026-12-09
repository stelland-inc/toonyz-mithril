"""Audit P1.2 (VIS-09/10/11/17/18/20; intent rc3-two-authors-write-one-keyframe): the ShotSpec.

Staging and the storyboard each described the shot and neither saw the other; references came from
the storyboard's words, so listeners had no sheet (blocker 7) and items leaked into other scenes. The
fixture: Mira (P1) holds a bag at screen left; Eunho (P2) is in the alley but out of frame.
"""

import pytest

from app.core import rc3_shot_spec as spec_mod
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_visual_qa import doc, graph

IMG = {"imageRef": "https://cdn/x.png"}
SOURCES = {"CHAR:P1": IMG, "CHAR:P2": IMG, "BG:L1": IMG, "ITEM:bag": IMG}


def with_camera(**camera):
    g = graph()
    g["scene"]["shots"][0]["camera"].update(camera)
    return g


def test_the_spec_takes_each_fact_from_one_owner():
    spec = spec_mod.build(doc(), "SH1")
    assert spec["framing"] == {"size": "MS", "angle": "eye", "move": "static", "toward": "Mira"}
    assert [(c["entityId"], c["name"], c["side"], c["depth"], c["posture"], c["zone"]) for c in spec["visibleCast"]] == [
        ("P1", "Mira", "left", "mid", "standing", "alley")]
    assert spec["props"] == [{"entityId": "bag", "heldBy": "P1", "description": "a school bag"}]
    assert spec["knownCharacters"] == ["P1", "P2"] and spec["place"]["zone"] == "alley"


def test_no_current_graph_no_spec():
    assert spec_mod.build({}, "SH1") is None
    assert spec_mod.build(doc(), "SH9") is None
    assert spec_mod.framing_line(None) is None


def test_framing_leads_and_says_who_is_in_frame():
    line = spec_mod.framing_line(spec_mod.build(doc(), "SH1"))
    assert line.startswith("FRAMING (this shot's camera; it wins over how the background picture is framed): ")
    assert "medium shot, eye level on Mira. In frame: Mira (left, middle ground). Nobody else." in line


def test_the_subject_of_a_point_of_view_is_seen():
    spec = spec_mod.build(doc(with_camera(angle="pov", toward="P2")), "SH1")
    assert [c["entityId"] for c in spec["visibleCast"]] == ["P1", "P2"]
    assert spec["visibleCast"][1]["subjectOnly"] is True


def test_a_close_up_shows_only_its_subject():
    g = with_camera(size="CU", toward="P1")
    g["scene"]["shots"][0]["in_frame"].append({"entity_id": "P2", "screen": "right", "depth": "back"})
    assert [c["entityId"] for c in spec_mod.build(doc(g), "SH1")["visibleCast"]] == ["P1"]


def test_validation_adds_the_listener_sheet_and_drops_the_off_screen_character():
    """VIS-T13 (in code): the storyboard named Eunho, who is off screen, and not Mira, who is seen."""
    spec = spec_mod.build(doc(), "SH1")
    check = spec_mod.validate(spec, ["CHAR:P2", "BG:L1", "ITEM:bag", "CHAR:STRANGER"], SOURCES)
    assert check == {"assetIds": ["BG:L1", "ITEM:bag", "CHAR:STRANGER", "CHAR:P1"], "missing": [],
                     "added": ["CHAR:P1"], "dropped": ["CHAR:P2"]}


def test_an_item_held_off_screen_is_dropped():
    g = graph()
    g["scene"]["entry"]["props"][0]["holder"] = "P2"
    check = spec_mod.validate(spec_mod.build(doc(g), "SH1"), ["CHAR:P1", "ITEM:bag", "ITEM:phone"], SOURCES)
    assert check["dropped"] == ["ITEM:bag"] and "ITEM:phone" in check["assetIds"]  # unknown to staging: kept


def test_a_visible_character_without_a_drawn_sheet_is_missing():
    sources = {**SOURCES, "CHAR:P1": {"imageRef": None}}
    assert spec_mod.validate(spec_mod.build(doc(), "SH1"), ["BG:L1"], sources)["missing"] == ["P1"]


def test_without_a_spec_references_pass_through():
    assert spec_mod.validate(None, ["CHAR:P2"], SOURCES)["assetIds"] == ["CHAR:P2"]


# --- the keyframe handler ----------------------------------------------------------------------

@pytest.fixture
def spec_on(env, monkeypatch):  # noqa: F811
    env.runs.direction.update(doc())
    monkeypatch.setattr(frame_handler.settings, "rc3_shot_spec_enabled", True)
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
    return env


@pytest.mark.asyncio
async def test_a_keyframe_leads_with_its_framing_and_records_the_spec(spec_on):
    await frame_handler.process_rc3_frame("frame-1")
    request = spec_on.provider.requests[-1][0]
    assert request.prompt.startswith("FRAMING (this shot's camera")
    frame = spec_on.runs.frame
    assert frame["shotSpec"]["visibleCast"][0]["name"] == "Mira"
    assert set(frame["specCheck"]) == {"added", "dropped"}


@pytest.mark.asyncio
async def test_a_visible_character_with_no_sheet_blocks_the_draw_before_any_cost(spec_on):
    sources = spec_on.runs.direction["assetSources"]
    for key in [k for k in sources if k.startswith("CHAR:")]:
        sources.pop(key)
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "failed" and "VISIBLE_WITHOUT_SHEET" in result["error"] and "Mira" in result["error"]
    assert spec_on.provider.requests == []


def test_only_an_approved_or_passing_frame_anchors_the_next_shot():
    """VIS-T32 (in code): a frame that failed a hard check does not carry its drift forward."""
    assert frame_handler._anchorable({"imageKey": "k", "visualQa": {"level": "soft"}})
    assert not frame_handler._anchorable({"imageKey": "k", "visualQa": {"level": "hard"}})
    assert frame_handler._anchorable({"imageKey": "k", "visualQa": {"level": "hard"}, "approval": {"imageKey": "k"}})


def test_cd105_framing_ends_with_the_camera_side_only_when_given():
    """CD-105 F-4a (rc3_handoff_carry_enabled): the camera's side of a door is added at the end of FRAMING; without it
    (None or empty) the line is as before."""
    line = spec_mod.framing_line(spec_mod.build(doc(), "SH1"))
    camera = "Camera: in the hall, on that side of the door, looking toward the kitchen."
    assert spec_mod.framing_line(spec_mod.build(doc(), "SH1"), camera=camera) == f"{line} {camera}"
    assert spec_mod.framing_line(spec_mod.build(doc(), "SH1"), camera="") == line
    assert spec_mod.framing_line(None, camera=camera) is None
