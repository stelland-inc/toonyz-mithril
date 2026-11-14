"""QA Q2 finding (intent rc3-keyframe-does-not-name-the-look): the text never said who has which hair.

The sheets went to the image model as pictures, but no line of the keyframe prompt named a
character's hair, so SH010 drew Baek Eunho's silver hair black and SH012 drew Narin's long black
hair short and brown; the vision check asked nothing about hair either. With RC3_SHEET_LOOK_ENABLED
a keyframe carries the identity phrases of each sheet's description, and the check asks about the
hair against the sheet. The descriptions below are the sheets' own, from the Q2 project.
"""

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa as qa
from tests.test_rc3_staging import staging_reply

EUNHO = "성인, 은발에 가까운 회색 머리, 흑주 같은 새까만 눈동자, 큰 키와 넓은 어깨, 로코물 남주 재질"
NARIN = ("20대 초반, 평범한 여대생의 모습. Long straight black hair, dark brown eyes. Present-day 20-year-old "
         "university student in modern Seoul. Modern casual outfit: ivory knit cardigan over a white T-shirt.")
CHILD = "어린 시절의 남자아이, 얼굴이 보이지 않음, 행복한 미소"


def doc(appearance=None):
    """Eunho (P1) at the door; Narin (P2) arrives during SH1 and is there from SH2."""
    enter = {"verb": "enter", "actor": "P2", "target": None, "to": "alley", "outfit": None, "source_refs": []}
    events = [enter]
    if appearance:
        events.append({"verb": "change_hair", "actor": "P1", "target": None, "to": None, "outfit": None,
                       "detail": appearance, "source_refs": ["P0001"]})
    g = staging_reply("SC1", ("SH1", "SH2"), events={"SH1": events},
                      in_frame=[{"entity_id": "P1", "screen": "left", "depth": "mid"},
                                {"entity_id": "P2", "screen": "right", "depth": "mid"}])
    g["scene"]["entry"]["characters"][0]["name"] = "Baek Eunho"
    g["scene"]["entry"]["characters"].append(
        {"entity_id": "P2", "name": "Narin", "present": False, "zone": None, "posture": "standing", "facing": "",
         "holding": [], "outfit": "", "condition": ""})
    return {"directionDigest": "dd", "sceneGraphDigest": "dd",
            "assets": [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": EUNHO},
                       {"asset_id": "CHAR:P2", "kind": "character", "entity_ref": "P2", "description": NARIN},
                       {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1", "description": "an alley"}],
            "sceneGraphs": {"SC1": {"graph": g, "violations": [], "error": None}}}


def test_the_identity_phrases_of_a_sheet():
    assert sg.identity_text(EUNHO) == "은발에 가까운 회색 머리; 흑주 같은 새까만 눈동자"
    assert sg.identity_text(NARIN) == "Long straight black hair; dark brown eyes"
    assert sg.identity_text(CHILD) == "얼굴이 보이지 않음"  # the dream boy's face is never seen
    assert sg.identity_text("8세, 귀여운 모습, 원피스가 엉망진창") == ""
    assert sg.identity_text(EUNHO, only=sg.HAIR) == "은발에 가까운 회색 머리"
    assert sg.identity_text(NARIN, only=sg.HAIR) == "Long straight black hair"


def test_a_keyframe_names_the_look_of_who_is_in_it():
    first = sg.look_for_shot(doc(), "SH1", first_frame=True)
    assert first == ("LOOK (keep exactly, as on each character's sheet):\n"
                     "Baek Eunho: 은발에 가까운 회색 머리; 흑주 같은 새까만 눈동자.")
    both = sg.look_for_shot(doc(), "SH2", first_frame=True)
    assert "Narin: Long straight black hair; dark brown eyes." in both and "cardigan" not in both
    # a look a sourced event changed is STAGING's to print ("hair: …"), not the sheet's
    changed = doc(appearance="cut short")
    assert "Baek Eunho" in sg.look_for_shot(changed, "SH1", first_frame=True)  # the cut happens in SH1
    later = sg.look_for_shot(changed, "SH2", first_frame=True)
    assert "Baek Eunho" not in later and "Narin" in later
    assert "hair: cut short" in sg.compile_staging(changed["sceneGraphs"]["SC1"]["graph"], "SH2", {})
    assert not [i for i in qa.keyframe_checklist(changed, "SH2", sheet_look=True, sheet_ids={"P1"})
                if i["kind"] == "identity"]


def test_the_keyframe_check_asks_about_the_hair_against_the_sheet():
    items = qa.keyframe_checklist(doc(), "SH2", sheet_look=True, sheet_ids={"P1", "P2"})
    hair = [i for i in items if i["kind"] == "identity"]
    assert [i["question"] for i in hair] == [
        "Is Baek Eunho's hair the same colour and style as on Baek Eunho's sheet (the sheet: 은발에 가까운 회색 머리)?",
        "Is Narin's hair the same colour and style as on Narin's sheet (the sheet: Long straight black hair)?",
    ]
    assert hair[0]["correction"] == "redraw with Baek Eunho's hair exactly as on the sheet: 은발에 가까운 회색 머리"
    # only a sheet the check can see is asked about, and nothing without the gate
    only = qa.keyframe_checklist(doc(), "SH2", sheet_look=True, sheet_ids={"P2"})
    assert [i["question"].split("'")[0] for i in only if i["kind"] == "identity"] == ["Is Narin"]
    assert not [i for i in qa.keyframe_checklist(doc(), "SH2", sheet_ids={"P1", "P2"}) if i["kind"] == "identity"]


def test_a_yes_about_hair_is_held_to_what_the_model_saw():
    # QA Q2, SH010 after the look fix, word for word: both answered "yes"
    assert qa.hair_contradicts("Long straight black hair",
                               "Narin has short, wavy, black hair, which matches the style on the sheet")
    assert not qa.hair_contradicts("은발에 가까운 회색 머리",
                                   "Baek Eunho has short, light gray hair, which matches the style on the sheet")
    assert qa.hair_contradicts("은발에 가까운 회색 머리", "He has black hair")
    assert qa.hair_contradicts("Long straight black hair", "short brown bob")
    assert not qa.hair_contradicts("Long straight black hair", "long black hair falling past her shoulders")
    assert not qa.hair_contradicts("Long straight black hair", "her hair matches the sheet")  # nothing to compare
    items = qa.keyframe_checklist(doc(), "SH2", sheet_look=True, sheet_ids={"P1", "P2"})
    narin = next(i for i in items if i["kind"] == "identity" and i["question"].startswith("Is Narin"))
    assert narin["hair"] == "Long straight black hair"
    reply = {"answers": [{"id": i["id"], "answer": i["expect"], "seen": ""} for i in items]}
    for a in reply["answers"]:
        if a["id"] == narin["id"]:
            a["seen"] = "Narin has short, wavy, black hair, which matches the style on the sheet"
    verdict = qa.judge(items, reply)
    assert [(f["kind"], f["id"]) for f in verdict["findings"]] == [("identity", narin["id"])]
