"""QA Q2 finding (intent rc3-staging-text-overrides-the-sheets): the STAGING text overrode the sheets.

In the 2026-11-14 keyframes of 사방신 ep.1, staging had written an outfit for every character with no
source ("a stylish black turtleneck, black trousers, and a long grey coat"); the STAGING block printed
it and the image model drew the character in it (and with black hair) instead of the sheet's silver
hair and hanbok-style coat. The block also printed "normal" for every character and prop, "moves to
.", and "looking at o_door". With RC3_SHEET_LOOK_ENABLED the sheet sets the look; the text bugs are
fixed regardless.
"""

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa as qa
from tests.test_rc3_staging import staging_reply

COAT = "a stylish black turtleneck, black trousers, and a long grey coat"
CARDIGAN = "ivory knit cardigan over a white T-shirt, light-blue jeans"


def graph(change_refs=("P0042",)):
    """Eunho (P1) waits with a staging-chosen outfit; Narin (P2) changes clothes in SH2 (sourced or not)."""
    change = {"verb": "change_outfit", "actor": "P2", "target": None, "to": None, "outfit": CARDIGAN,
              "source_refs": list(change_refs)}
    move = {"verb": "move", "actor": "P1", "target": None, "to": None, "outfit": None, "source_refs": []}
    to_door = {"verb": "move", "actor": "P2", "target": None, "to": "o_front_door", "outfit": None, "source_refs": []}
    g = staging_reply("SC1", ("SH1", "SH2", "SH3"), events={"SH1": [move], "SH2": [change], "SH3": [to_door]},
                      in_frame=[{"entity_id": "P1", "screen": "left", "depth": "mid"},
                                {"entity_id": "P2", "screen": "right", "depth": "mid"}])
    g["scene"]["geography"]["openings"] = [{"opening_id": "o_front_door", "between": ["alley", "alley"],
                                            "description": "the front door of the flat"}]
    g["scene"]["entry"]["openings"] = [{"opening_id": "o_front_door", "state": "closed"}]
    g["scene"]["entry"]["characters"][0].update(name="Eunho", outfit=COAT, condition="normal")
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Narin", "present": True, "zone": "alley", "posture": "standing", "facing": "",
         "holding": ["phone"], "outfit": "white t-shirt and shorts", "condition": "normal"})
    g["scene"]["entry"]["props"] = [{"prop_id": "phone", "description": "Narin's smartphone", "holder": "P2",
                                     "zone": None, "condition": "normal"}]
    g["scene"]["shots"][0]["performances"] = [
        {"entity_id": "P1", "nuance": "neutral.calm", "start_nuance": "neutral.calm", "end_nuance": "neutral.calm",
         "intensity": 2, "gaze": "o_front_door"},
        {"entity_id": "P2", "nuance": "neutral.calm", "start_nuance": "neutral.calm", "end_nuance": "neutral.calm",
         "intensity": 2, "gaze": "o_door"}]
    return g


def doc(g):
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "sceneGraphs": {"SC1": {"graph": g, "violations": [], "error": None}}}


def test_the_sheet_sets_the_look_with_the_gate():
    g = graph()
    old = sg.compile_staging(g, "SH1", {}, continuity=True)
    assert f"wearing {COAT}" in old and ", normal" in old and "(normal)" in old  # gate off: as before
    new = sg.compile_staging(g, "SH1", {}, continuity=True, sheet_look=True)
    assert "wearing" not in new and "normal" not in new
    assert "In frame: Narin at screen right, in the middle ground, standing, holding Narin's smartphone." in new
    # after a sourced change, the new outfit is printed: the source said it
    later = sg.compile_staging(g, "SH3", {}, continuity=True, sheet_look=True)
    assert f"wearing {CARDIGAN}" in later and COAT not in later
    # an unsourced change is not the source's word either
    unsourced = sg.compile_staging(graph(change_refs=()), "SH3", {}, continuity=True, sheet_look=True)
    assert "wearing" not in unsourced


def test_a_move_without_a_place_and_a_door_are_written_in_words():
    g = graph()
    first = sg.compile_staging(g, "SH1", {})
    assert "Eunho moves." in first and "moves to ." not in first
    third = sg.compile_staging(g, "SH3", {})
    assert "Narin moves to the front door of the flat." in third and "o_front_door" not in third
    block = sg.compile_performance(g, "SH1", {})
    assert "looking at the front door of the flat" in block  # a door id is named by its description
    assert "o_door" not in block  # an id nothing names is left out rather than drawn


def test_the_vision_checks_follow_the_same_rule():
    g = graph()
    old = [i["question"] for i in qa.keyframe_checklist(doc(g), "SH1", conditions=True)]
    assert any(COAT in q for q in old) and any("condition: normal" in q for q in old)
    new = [i["question"] for i in qa.keyframe_checklist(doc(g), "SH1", conditions=True, sheet_look=True)]
    assert not any("wearing" in q for q in new) and not any("normal" in q for q in new)
    later = [i["question"] for i in qa.keyframe_checklist(doc(g), "SH3", conditions=True, sheet_look=True)]
    assert any(CARDIGAN in q for q in later)
    clip = [i["question"] for i in qa.clip_checklist(doc(g), "SH1", conditions=True, sheet_look=True)]
    assert not any("wear" in q for q in clip) and not any("normal" in q for q in clip)
    changed = [i["question"] for i in qa.clip_checklist(doc(g), "SH2", conditions=True, sheet_look=True)]
    assert any(f"At the end of the clip, is Narin wearing {CARDIGAN}?" == q for q in changed)
