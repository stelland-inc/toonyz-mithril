"""QA Q2 findings (intent rc3-keyframe-draws-every-step): a keyframe was given the whole shot.

SH001 of 사방신 ep.1: the boy's PERFORMANCE path ("eyes on the speaker…, then eyebrows up…, then a
wide smile") was drawn as three boys, one per step. SH006: the visitor who arrives when Narin opens
the door was listed "In frame … arriving during the shot", so he was drawn behind the closed door,
through a window. And the vision check wrote "there are four people visible" yet answered "yes" to
"exactly 2 people?". With RC3_KEYFRAME_FIXES_ENABLED the keyframe gets the shot's first moment only,
and the head count is held to what the model wrote it saw.
"""

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa as qa
from tests.test_rc3_staging import open_door, staging_reply

PATH = [{"nuance": "neutral.attentive", "at": 0.0}, {"nuance": "surprise.shock", "at": 0.4, "cue": "hears it"},
        {"nuance": "smile.joyful", "at": 0.8, "cue": "means it"}]


def graph():
    """Mira (P1) waits; Jun (P2) arrives at the back door in SH1 and has a three-step path in SH2."""
    enter = {"verb": "enter", "actor": "P2", "target": None, "to": "alley", "outfit": None, "source_refs": []}
    g = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": [open_door(), enter]},
                      in_frame=[{"entity_id": "P1", "screen": "left", "depth": "mid"},
                                {"entity_id": "P2", "screen": "right", "depth": "mid"}])
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Jun", "present": False, "zone": None, "posture": "standing", "facing": "",
         "holding": [], "outfit": "", "condition": ""})
    calm = {"nuance": "neutral.calm", "start_nuance": "neutral.calm", "end_nuance": "neutral.calm", "intensity": 2}
    g["scene"]["shots"][0]["performances"] = [
        {"entity_id": "P1", **calm, "end_nuance": "fear.startle"},
        {"entity_id": "P2", **calm},
    ]
    g["scene"]["shots"][1]["performances"] = [
        {"entity_id": "P2", "nuance": "neutral.attentive", "start_nuance": "neutral.attentive",
         "end_nuance": "smile.joyful", "intensity": 3, "nuance_path": PATH},
    ]
    return g


def doc(g):
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "sceneGraphs": {"SC1": {"graph": g, "violations": [], "error": None}}}


def test_a_keyframe_gets_only_the_start_of_a_path():
    g = graph()
    clip = sg.compile_performance(g, "SH2", {})
    assert clip.count("then ") == 2  # the clip keeps the whole path
    first = sg.compile_performance(g, "SH2", {}, first_frame=True)
    assert "then " not in first and "shifting to" not in first
    assert first.startswith("PERFORMANCE (keep exactly):\nJun: ")
    shift = sg.compile_performance(g, "SH1", {})
    assert "shifting to" in shift
    assert "shifting to" not in sg.compile_performance(g, "SH1", {}, first_frame=True)


def test_someone_who_arrives_during_the_shot_is_not_in_its_first_frame():
    g = graph()
    old = sg.compile_staging(g, "SH1", {})
    assert "Jun at screen right" in old and "arriving during the shot" in old and "In this shot:" in old
    first = sg.compile_staging(g, "SH1", {}, first_frame=True)
    assert "Jun" not in first and "In this shot:" not in first
    assert "In frame: Mira at screen left" in first and first.endswith("Nobody else is in the frame.")
    assert "Jun" not in sg.compile_performance(g, "SH1", {}, first_frame=True)
    # a gaze at a place written as a sentence keeps one full stop ("…the door.." in QA Q2)
    g["scene"]["shots"][0]["performances"][0]["gaze"] = "back_door"
    g["scene"]["geography"]["openings"][0]["description"] = "a rusted back door."
    assert "looking at a rusted back door." in sg.compile_performance(g, "SH1", {})
    assert ".." not in sg.compile_performance(g, "SH1", {})
    # in the next shot he is there from the start
    assert "In frame: Jun" in sg.compile_staging(g, "SH2", {}, first_frame=True)


def test_the_keyframe_check_follows_the_first_frame():
    g = graph()
    old = qa.keyframe_checklist(doc(g), "SH1")
    assert old[0]["question"].endswith("Are there exactly 2 people?") and "count" not in old[0]
    assert any(i["question"] == "Is Jun visible?" and i["expect"] == "yes" for i in old)
    new = qa.keyframe_checklist(doc(g), "SH1", keyframe_fixes=True)
    assert new[0]["question"].endswith("Are there exactly 1 person?") and new[0]["count"] == 1
    later = [i for i in new if i["question"] == "Is Jun visible?"]
    assert len(later) == 1 and later[0]["expect"] == "no" and "arrive later" in later[0]["correction"]


def test_the_count_the_model_wrote_wins_over_its_yes():
    items = qa.keyframe_checklist(doc(graph()), "SH2", keyframe_fixes=True)
    crowd = items[0]
    assert crowd["count"] == 2

    def verdict(seen, answer="yes"):
        reply = {"answers": [{"id": i["id"], "answer": i["expect"], "seen": ""} for i in items]}
        reply["answers"][0] = {"id": crowd["id"], "answer": answer, "seen": seen}
        return qa.judge(items, reply)

    caught = verdict("there are four people visible in the image")  # QA Q2, SH001, word for word
    assert caught["level"] == "hard" and caught["findings"][0]["kind"] == "crowd"
    assert caught["findings"][0]["seen"] == "there are four people visible in the image"
    assert verdict("exactly two people: Mira and Jun")["level"] == "ok"
    assert verdict("Mira and Jun stand by the door")["level"] == "ok"  # no number: the answer stands
    # without the gate the item has no count and the answer is taken as given
    plain = qa.keyframe_checklist(doc(graph()), "SH2")
    reply = {"answers": [{"id": i["id"], "answer": i["expect"], "seen": "four people"} for i in plain]}
    assert qa.judge(plain, reply)["level"] == "ok"


def test_reading_a_head_count():
    cases = {
        "there are four people visible in the image": 4,
        "2 people are visible": 2,
        "exactly two people: a boy and a girl": 2,
        "one girl and two boys": 3,
        "two children and no other people": 2,
        "no people are visible": 0,
        "4": 4,
        "three young boys and a girl": 3,
        "a girl and a boy": None,
        "one of the boys is blurry": None,
        "Baek Eunho is shown in four different poses": None,
        "": None,
    }
    for text, want in cases.items():
        assert qa.seen_people(text) == want, text
