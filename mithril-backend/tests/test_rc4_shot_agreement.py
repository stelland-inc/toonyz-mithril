"""One truth per shot (``app/core/rc4_shot_agreement.py``, ``rc4_frame_words.py``, ``rc4_unseen_face.py``, ``rc4_card_needed.py``):
the six causes found in the story check of 2026-12-19, held on invented stories in Korean and English. Offline and $0.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from app.core import rc3_scene_graph as sg
from app.core import (
    rc3_state_v2,
    rc3_visual_qa,
    rc3_workflow,
    rc4_card_needed,
    rc4_frame_words,
    rc4_unseen_face,
)
from app.core import rc3_world_model as wm
from app.core import rc4_shot_agreement as ag
from app.services import rc4_shot_agreement as service
from tests.rc4_e1_support import char, ev, graph, scene_input, shot

MINA, JUN, YOUNG, OLD = "C_MINA", "C_JUN", "C_SORA_CHILD", "C_SORA"
NAMES = {OLD: "Sora", YOUNG: "Young Sora"}
KO = {MINA: "미나", JUN: "준호", YOUNG: "소라", OLD: "소라"}


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def told(shot_id, scene="S1", *, entry="", composition="", focus="", acting=(), assets=(), **extra):
    return {"shot_id": shot_id, "scene_id": scene, "entry_state": entry, "composition": composition, "focus": focus,
            "acting": [{"actor_ref": a, "instruction": i} for a, i in acting], "asset_ids": list(assets), **extra}


def document(shots, graphs, assets=()):
    """A Direction whose scenes are stamped by the engine, as a stored one's are."""
    walked = rc3_state_v2.evaluate_episode([scene_input(g, k, release="all", with_beats=False) for k, g in graphs.items()]) \
        if graphs else {"scenes": []}
    graphs = {k: rc3_state_v2.scene_record(g, r) for (k, g), r in zip(graphs.items(), walked["scenes"], strict=True)}
    return {"direction": {"shots": shots}, "sceneGraphs": graphs, "assets": list(assets),
            "sceneGraphDigest": "d", "directionDigest": "d"}


def named(cid, zone="z_door", name=None, **extra):
    return {**char(cid, zone, **extra), "name": name or cid[2:].title()}


def two(shot_words, in_frame, *, door="closed", events=(), cast=(MINA, JUN)):
    """One shot of two people and one door."""
    g = graph("S1", [named(c, "z_door" if i == 0 else "ext_z_door", NAMES.get(c)) for i, c in enumerate(cast)],
              [shot("SH1", list(events), in_frame=in_frame), shot("SH2", [], in_frame=in_frame)],
              openings=[{"opening_id": "obj_door", "state": door}])
    return document([shot_words, told("SH2", entry="문이 열려 있다.")], {"S1": g})


def framed(doc):
    return {i["entity_id"]: (i.get("screen"), i.get("depth")) for i in sg._scene(doc["sceneGraphs"]["S1"]["graph"])["shots"][0]["in_frame"]}


BOTH = [{"entity_id": MINA, "screen": "left", "depth": "mid"}, {"entity_id": JUN, "screen": "right", "depth": "mid"}]


# --- 1. the words, the scene and the picture tell one shot ---------------------------------------------------------------


@pytest.mark.parametrize("composition,sides", [
    ("화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.", {MINA: "right", JUN: "left"}),
    ("미나는 화면 오른쪽, 준호는 화면 왼쪽.", {MINA: "right", JUN: "left"}),
    ("Mina stands on the right, and Jun stands on the left.", {MINA: "right", JUN: "left"}),
    ("화면 왼쪽에 미나가 서고, 오른쪽에 준호가 선다.", {MINA: "left", JUN: "right"}),
    ("오른쪽 전경에 미나의 굳은 머리 윤곽이 걸치고, 왼쪽 중경에 준호의 또렷한 이목구비가 채워지는 구도.", {MINA: "right", JUN: "left"}),
    ("우측에 멍하니 굳은 미나와 좌측에 문간을 꽉 채우고 선 준호의 단단한 체구가 대비된다.", {MINA: "right", JUN: "left"}),
    # a side of a thing, a direction of a look, somebody's hand: not where anybody is
    ("미나의 오른쪽 어깨 너머로 준호가 보인다.", {MINA: "left", JUN: "right"}),
    ("미나가 오른쪽으로 고개를 돌리고 준호가 듣는다.", {MINA: "left", JUN: "right"}),
    ("Mina holds the cup in her right hand and looks at Jun.", {MINA: "left", JUN: "right"}),
    ("가슴 중앙에 메달을 단 미나와 준호.", {MINA: "left", JUN: "right"}),
])
def test_everybody_is_on_the_side_the_words_put_them(composition, sides):
    words = told("SH1", entry="미나와 준호가 마주 서 있다.", composition=composition, acting=[(MINA, "듣는다."), (JUN, "말한다.")])
    got = framed(ag.agreed(two(words, BOTH), KO))
    assert {k: v[0] for k, v in got.items()} == sides


@pytest.mark.parametrize("staged,composition", [
    ("right", "화면 오른쪽에서 왼쪽 하늘을 향해 손을 뻗는 미나의 상반신."),
    ("left", "화면 왼쪽에서 오른쪽으로 상체를 기울이며 손을 뻗는 미나의 상반신."),
    ("right", "화면 우측에서 좌측 창문을 향해 손을 뻗는 미나의 상반신."),
    ("right", "오른쪽 끝에서 화면 왼쪽으로 달려가는 미나의 전신."),
    ("right", "오른쪽에서 몸을 던지며 왼쪽 하늘을 향해 손을 뻗는 미나의 상반신."),
    ("right", "오른쪽에서 문을 열며 왼쪽으로 달려가는 미나의 전신."),
    ("right", "오른쪽에서 몸을 던지며 왼쪽으로 두 팔을 뻗는 미나의 상반신."),
    ("right", "화면 오른쪽에서, 왼쪽 하늘을 향해 손을 뻗는 미나의 상반신."),
    ("right", "오른쪽에서 왼쪽에 있는 문을 향해 손을 뻗는 미나의 상반신."),
    ("left", "왼쪽에서 오른쪽에 앉은 준호를 바라보는 미나의 얼굴."),
    ("right", "미나가 화면 오른쪽에서 왼쪽으로 달린다."),
    ("left", "화면 왼쪽에서 중앙으로 걸어 들어오는 미나의 전신."),
    ("right", "Mina leans from the right to the left of the frame."),
    ("right", "Upper body of Mina, turned from the right to screen left."),
    ("right", "From screen right Mina leans to the left of the frame."),
    ("left", "Mina leans across from the left side of the frame to screen right, reaching for the sky."),
])
def test_the_far_end_of_a_way_across_the_picture_places_nobody(staged, composition):
    doc = two(told("SH1", entry="미나가 멈춰 있다.", composition=composition, acting=[(MINA, "손을 뻗는다.")]),
              [{"entity_id": MINA, "screen": staged, "depth": "mid"}])
    assert framed(ag.agreed(doc, KO)) == {MINA: (staged, "mid")}


@pytest.mark.parametrize("composition,side", [
    ("화면 오른쪽에 선 미나가 왼쪽 하늘을 향해 손을 뻗는다.", "right"),
    ("미나가 화면 우측에서 좌측으로 달린다.", "right"),
    ("왼쪽에서 들어온 빛이 오른쪽 미나의 얼굴을 비춘다.", "right"),
    ("빛이 왼쪽에서 오른쪽에 선 미나의 얼굴을 비춘다.", "right"),  # the far end is said to be her own place
    ("빛이 왼쪽에서 오른쪽 미나의 얼굴로 흐른다.", "right"),
    ("오른쪽에 하늘을 향해 선 미나의 상반신.", "right"),
    ("화면 오른쪽 미나가 하늘을 향해 손을 뻗는다.", "right"),
    ("Mina leaning from screen right to screen left.", "right"),
    ("The light from the left falls on Mina standing to the right of the frame.", "right"),
    ("Mina stands on the right, leaning to the left of the frame.", "right"),
])
def test_a_person_beside_a_way_across_is_still_where_the_words_put_them(composition, side):
    doc = two(told("SH1", entry="미나가 멈춰 있다.", composition=composition, acting=[(MINA, "손을 뻗는다.")]),
              [{"entity_id": MINA, "screen": "left", "depth": "mid"}])
    assert framed(ag.agreed(doc, KO)) == {MINA: (side, "mid")}


@pytest.mark.parametrize("entry,composition,expected", [
    ("미나가 전경에 크게 서 있고 준호가 뒤에 있다.", "투샷.", {MINA, JUN}),
    ("Mina and Jun stand in the hall.", "Two shot.", {MINA, JUN}),
    ("미나가 문을 바라본다.", "미나 단독 클로즈업. 준호는 화면 밖에 있다.", {MINA}),
    ("Mina listens. Jun is off-screen.", "Single close-up of Mina.", {MINA}),
    ("미나가 준호를 바라본다.", "미나의 클로즈업.", {MINA}),  # looked at is not shown
])
def test_who_is_in_the_picture_is_whom_the_words_show(entry, composition, expected):
    words = told("SH1", entry=entry, composition=composition, acting=[(MINA, "듣는다."), (JUN, "말한다.")])
    assert set(framed(ag.agreed(two(words, BOTH[:1]), KO))) == expected


def test_a_shared_name_needs_its_age():
    frame = [{"entity_id": YOUNG, "screen": "center", "depth": "mid"}]
    words = told("SH1", entry="현재의 소라가 왼쪽 전경에 서서 어린 소라를 바라본다.", composition="어린 소라는 화면 오른쪽에 있다.",
                 acting=[(OLD, "손을 뻗는다."), (YOUNG, "웃는다.")])
    doc = two(words, frame, cast=(OLD, YOUNG))
    assert set(framed(ag.agreed(doc, KO))) == {OLD, YOUNG}
    unsure = two(told("SH1", entry="소라가 서 있다.", composition="소라의 얼굴.", acting=[(OLD, "."), (YOUNG, ".")]), frame, cast=(OLD, YOUNG))
    assert ag.agreed(unsure, KO) is unsure


@pytest.mark.parametrize("entry,staged,first", [
    ("문이 활짝 열려 있고 미나가 서 있다.", "closed", "open"), ("The door stands wide open; Mina waits.", "closed", "open"),
    ("문이 반쯤 열린 틈으로 미나가 보인다.", "closed", "ajar"), ("The door is slightly open and Mina waits.", "closed", "ajar"),
    ("문이 닫혀 있고 미나가 서 있다.", "closed", "closed"), ("미나가 서 있다.", "closed", "closed"),
])
def test_the_door_opens_the_shot_as_the_words_have_it_and_the_next_shot_goes_on_as_staged(entry, staged, first):
    doc = two(told("SH1", entry=entry, composition="미나."), BOTH, door=staged, events=[ev("open", MINA, target="obj_door", to="open")])
    before = copy.deepcopy(doc)
    read = ag.agreed(doc, KO)
    states = sg.walk(read["sceneGraphs"]["S1"]["graph"])[0]
    assert [s["openings"]["obj_door"] for s in states[:2]] == [first, "open"] and doc == before


def going_into(kind, entry, *, first=False):
    """A shut door that Mina opens in a shot of this kind: the second of its scene, or the first."""
    opens = {**shot("SH2", [ev("open", MINA, target="obj_door", to="open")], in_frame=BOTH), "transition_in": {"kind": kind}}
    before = {**shot("SH1", in_frame=BOTH), "transition_in": {"kind": "scene_change"}}
    g = graph("S1", [named(MINA), named(JUN, "ext_z_door")], [opens] if first else [before, opens],
              openings=[{"opening_id": "obj_door", "state": "closed"}])
    words = [told("SH1", entry="미나가 서 있다.", composition="미나."), told("SH2", entry=entry, composition="미나.")]
    return document(words[1:] if first else words, {"S1": g})


def doors_through(doc, shot_id):
    """The door at the start and at the end of a shot, as the clip's words read it."""
    g = ag.agreed(doc, KO)["sceneGraphs"]["S1"]["graph"]
    index = [s["shot_id"] for s in sg._scene(g)["shots"]].index(shot_id)
    return [s["openings"]["obj_door"] for s in sg.walk(sg.up_to_shot(g, index))[0][index:]]


@pytest.mark.parametrize("entry,at_a_cut", [
    ("문이 활짝 열려 있고 미나가 서 있다.", "open"), ("The door stands wide open; Mina waits.", "open"),
    ("문이 반쯤 열린 틈으로 미나가 보인다.", "ajar"), ("The door is slightly open and Mina waits.", "ajar"),
])
def test_no_door_opens_between_two_shots_nothing_is_cut_between(entry, at_a_cut):
    """A continuous shot begins as the one before it ends: the door is opened in it, as staged, and a person is asked."""
    goes_on, cut = going_into("continuous", entry), going_into("cut_in", entry)
    assert doors_through(goes_on, "SH1") == doors_through(cut, "SH1") == ["closed", "closed"]
    assert doors_through(goes_on, "SH2") == ["closed", "open"] and doors_through(cut, "SH2") == [at_a_cut, "open"]
    assert ag.codes(ag.findings(goes_on, KO)) == ["AGREE:DOOR_STATE:SH2"] and ag.findings(cut, KO) == []
    opened = [[c["what"] for c in ag.agreed(d, KO)["shotAgreement"]["SH2"]].count("door_open") for d in (goes_on, cut)]
    assert opened == [0, 1]


def test_the_first_shot_of_a_scene_goes_on_from_nothing():
    doc = going_into("continuous", "문이 활짝 열려 있고 미나가 서 있다.", first=True)
    assert doors_through(doc, "SH2") == ["open", "open"] and ag.findings(doc, KO) == []


def test_what_cannot_be_settled_is_found_and_needs_a_reason():
    away = graph("S1", [named(MINA), named(JUN, None, present=False)], [shot("SH1", in_frame=BOTH[:1])],
                 openings=[{"opening_id": "obj_door", "state": "closed"}])
    doc = document([told("SH1", entry="미나와 준호가 마주 서 있고 문이 열려 있다.", composition="투샷.", acting=[(MINA, "."), (JUN, ".")])], {"S1": away})
    codes = ag.codes(ag.summary(doc, KO)["open"])
    assert codes == ["AGREE:PERSON_NOT_THERE:SH1", "AGREE:DOOR_STATE:SH1"]
    assert all(rc3_workflow.overridable(c) for c in codes)
    ready = {**doc, "status": "ready", "checkErrors": codes}
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        rc3_workflow.approve_direction(ready, "d", {"id": "u"}, strict=True, script_current=True)
    assert refused.value.code == "override_reason_required"
    given = rc3_workflow.approve_direction(ready, "d", {"id": "u"}, strict=True, script_current=True, reason="The door is meant to be the next room's.")
    assert rc3_workflow.approval_is_clean({**ready, "approval": given})


def test_staging_of_another_direction_and_shots_without_words_are_left_alone():
    doc = two(told("SH1", entry="미나.", composition="화면 오른쪽에 미나."), BOTH)
    old = {**doc, "sceneGraphDigest": "other"}
    assert ag.agreed(old, KO) is old and ag.findings(old, KO) == [] and ag.agreed(None) is None
    silent = two({"shot_id": "SH1", "scene_id": "S1"}, BOTH)
    assert ag.agreed(silent, KO) is silent
    once = ag.agreed(two(told("SH1", entry="미나와 준호.", composition="화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."), BOTH), KO)
    assert ag.agreed(once, KO) is once


# --- 2. what the page shows is what is sent ------------------------------------------------------------------------------


WORDS = told("SH1", entry="미나가  문 앞에 서 있다.", composition="허리 위, 눈높이.", focus="미나의 손.")
BOARD = {"frames": [{"shot_id": "SH1", "start_state": "Mina laughs outside.", "visual_instruction": "Wide.", "asset_ids": ["CHAR:C_MINA"]}]}


def test_the_frames_show_the_approved_words_and_keep_the_retelling_beside_them():
    board, retold = rc4_frame_words.as_approved(BOARD, document([WORDS], {}))
    assert board["frames"][0] == {"shot_id": "SH1", "start_state": "미나가 문 앞에 서 있다.",
                                  "visual_instruction": "허리 위, 눈높이.\n\n미나의 손.", "asset_ids": ["CHAR:C_MINA"]}
    assert retold == {"SH1": {"start_state": "Mina laughs outside.", "visual_instruction": "Wide."}}
    assert BOARD["frames"][0]["visual_instruction"] == "Wide."
    assert rc4_frame_words.as_approved(BOARD, document([{"shot_id": "SH1", "scene_id": "S1"}], {}))[1] == {}


def test_an_edit_on_the_page_is_the_shot_from_then_on_once():
    doc = document([WORDS], {})
    board, _ = rc4_frame_words.as_approved(BOARD, doc)
    stored = {"storyboard": board, rc4_frame_words.MARK: rc4_frame_words.DIRECTION}
    assert rc4_frame_words.with_edits(doc, stored) is doc
    changed = copy.deepcopy(stored)
    changed["storyboard"]["frames"][0]["visual_instruction"] = "복도 쪽에서 본 전신."
    read = rc4_frame_words.with_edits(doc, changed)["direction"]["shots"][0]
    assert (read["entry_state"], read["composition"], read["focus"]) == (WORDS["entry_state"], "복도 쪽에서 본 전신.", "")
    assert doc["direction"]["shots"][0] == WORDS
    changed["storyboard"]["frames"][0]["start_state"] = "문이 열려 있다."
    assert rc4_frame_words.with_edits(doc, changed)["direction"]["shots"][0]["entry_state"] == "문이 열려 있다."
    # a storyboard made before carries a retelling, which is never put in the Direction's place
    assert rc4_frame_words.with_edits(doc, {"storyboard": BOARD}) is doc


# what happens during the shot is edited on the same card (owner, 2026-12-20)

MOVING = told("SH1", entry="미나가 문 앞에 서 있다.", composition="허리 위.", focus="손.", acting=[(MINA, "손잡이를  쥔다."), (JUN, "고개를 돌린다.")],
              exit_state="문이 열려 있다.", camera_movement="고정.")


def card(doc, **extra):
    return {"storyboard": rc4_frame_words.as_approved(BOARD, doc)[0], rc4_frame_words.MARK: rc4_frame_words.DIRECTION, **extra}


def edited(doc, stored, **fields):
    moves, records = rc4_frame_words.edit_movement(stored, doc, "SH1", fields)
    return {**stored, rc4_frame_words.MOVEMENT: moves}, records


@pytest.mark.parametrize("acting,exit_state", [
    (["빈손으로 문을 민다.", "고개를 돌린다."], "문이 반쯤 열려 있다."),
    (["Pushes the door with an empty hand.", "Turns away."], "The door stands half open."),
])
def test_what_happens_is_the_persons_words_in_the_clip_and_nothing_else_moves(acting, exit_state):
    from app.core import rc4_clip_story

    doc = document([MOVING], {})
    stored, records = edited(doc, card(doc), acting=acting, exit_state=exit_state)
    read = ag.loaded(doc, stored, KO)["direction"]["shots"][0]
    assert [a["instruction"] for a in read["acting"]] == acting and read["exit_state"] == exit_state
    assert [a["actor_ref"] for a in read["acting"]] == [MINA, JUN]
    assert {k: v for k, v in read.items() if k not in ("acting", "exit_state")} == {k: v for k, v in MOVING.items() if k not in ("acting", "exit_state")}
    assert doc["direction"]["shots"][0] == MOVING  # the approved Direction itself is never written
    said = rc4_clip_story.block(ag.loaded(doc, stored, KO), "SH1", KO, {MINA: "Mina", JUN: "Jun"})
    assert acting[0] in said and exit_state in said and "손잡이" not in said and "고정." in said
    assert [(r["field"], r["before"]) for r in records] == [("acting", "손잡이를 쥔다.\n고개를 돌린다."), ("exit_state", "문이 열려 있다.")]


def test_an_edit_of_what_happens_is_never_put_over_a_newer_direction():
    doc = document([MOVING], {})
    stored, _ = edited(doc, card(doc), acting=["뛴다.", "웃는다."], camera_movement="천천히 다가간다.")
    newer = document([{**MOVING, "acting": [{"actor_ref": MINA, "instruction": "앉는다."}]}], {})
    read = rc4_frame_words.with_edits(newer, {**card(newer), rc4_frame_words.MOVEMENT: stored[rc4_frame_words.MOVEMENT]})["direction"]["shots"][0]
    assert [a["instruction"] for a in read["acting"]] == ["앉는다."] and read["camera_movement"] == "천천히 다가간다."


def test_put_back_as_the_direction_has_it_is_no_edit_any_more():
    doc = document([MOVING], {})
    stored, _ = edited(doc, card(doc), exit_state="다르다.")
    back, records = edited(doc, stored, exit_state="문이 열려 있다.")
    assert back[rc4_frame_words.MOVEMENT] == {} and len(records) == 1 and rc4_frame_words.with_edits(doc, back) is doc
    assert edited(doc, stored, exit_state=" 다르다. ")[1] == []  # nothing changed


@pytest.mark.parametrize("fields,code", [
    ({"acting": ["하나."]}, "empty_text"), ({"acting": ["하나.", "  "]}, "empty_text"), ({"acting": "하나."}, "empty_text"),
    ({"exit_state": ""}, "empty_text"), ({"purpose": "x"}, "unknown_field"),
])
def test_words_that_cannot_be_the_shot_are_refused(fields, code):
    doc = document([MOVING], {})
    with pytest.raises(rc4_frame_words.rc3_storyboard.Rc3StoryboardEditError) as refused:
        rc4_frame_words.edit_movement(card(doc), doc, "SH1", fields)
    assert refused.value.code == code


def test_a_card_without_the_directions_own_words_has_no_movement_to_edit():
    doc = document([MOVING], {})
    with pytest.raises(rc4_frame_words.rc3_storyboard.Rc3StoryboardEditError) as refused:
        rc4_frame_words.edit_movement({"storyboard": BOARD}, doc, "SH1", {"exit_state": "x"})
    assert refused.value.code == "unknown_field"


def test_a_request_written_before_the_edit_is_known_to_be_older():
    from app.core import rc3_video

    doc = document([MOVING], {})
    before = card(doc)
    plan = {"framePrompts": rc3_video.plan_frame_prompts(before)}
    stored, _ = edited(doc, before, acting=["뛴다.", "웃는다."], exit_state="끝.")
    assert rc3_video.frame_text_changed(plan, before) == [] and rc3_video.frame_text_changed(plan, stored) == ["SH1"]
    assert rc3_video.plan_frame_prompts(stored)["SH1"].endswith("\n\n뛴다.\n웃는다.\n끝.")  # as the page builds it


# --- 4. a face the story hides -------------------------------------------------------------------------------------------


PEOPLE = {MINA: {"names": ["미나", "Mina"], "cast": True, "young": False, "shared": []},
          JUN: {"names": ["준호", "Jun"], "cast": True, "young": False, "shared": []}}


@pytest.mark.parametrize("entry,who,how", [
    ("준호의 얼굴은 역광에 묻혀 보이지 않는다.", JUN, "covered"),
    ("미나 앞에 선 준호의 얼굴은 그림자에 가려져 있다.", JUN, "covered"),
    ("얼굴이 어둠에 가려진 준호가 미나를 본다.", JUN, "covered"),
    ("Jun's face is lost in the light behind him while Mina smiles.", JUN, "covered"),
    ("Mina smiles; the backlight hides Jun's face.", JUN, "covered"),
    ("준호의 얼굴은 화면 위로 잘려 보이지 않는다.", JUN, None),  # cropped or hidden, either way unseen
    ("준호의 얼굴은 화면 상단 밖에 있다.", JUN, "frame"),
    ("Jun's face is out of the frame.", JUN, "frame"),
])
def test_a_hidden_face_is_read_from_the_words_and_is_the_right_persons(entry, who, how):
    read = rc4_unseen_face.said(told("SH1", entry=entry), PEOPLE)
    assert set(k for k, v in read.items() if v["how"] != "shown") == {who} and (how is None or read[who]["how"] == how)


@pytest.mark.parametrize("entry", [
    "준호가 검은 마스크로 얼굴을 가리고 있다.", "Jun's face is covered by a black mask.",  # what he wears: his picture shows it
    "미나가 준호의 얼굴을 가리킨다.", "준호의 얼굴이 또렷하게 보인다.", "Jun's face is clearly visible.",
    "창문이 커튼에 가려져 있고 준호가 서 있다.", "준호가 문에 가려 어깨만 보인다.", "",
])
def test_a_face_that_is_shown_or_worn_over_is_not_hidden(entry):
    assert not [v for v in rc4_unseen_face.said(told("SH1", entry=entry), PEOPLE).values() if v["how"] != "shown"]


@pytest.mark.parametrize("entry,expected", [
    # somebody without a name beside somebody with one (sentences as other stories' Directions have them, 2026-12-19)
    ("미나는 웃고 있고, 맞은편 남자아이는 역광으로 얼굴이 가려진 채 서 있다.", {JUN}),
    ("풀밭에서 어린 미나와 강한 역광으로 얼굴이 가려진 소년이 마주 보며 서 있다.", {JUN}),
    ("역광으로 얼굴이 가려진 소년과 해맑게 웃는 어린 미나가 마주 보고 있다.", {JUN}),
    ("A boy whose face is lost in the light stands before Mina.", {JUN}),
    # somebody who is named after a word for them
    ("어린 미나와 역광에 얼굴이 가려진 소년 준호가 마주 보고 서 있다.", {JUN}),
    ("어린 미나와 등 뒤로 햇살을 받아 얼굴이 그림자에 가려진 어린 준호가 앉아 있다.", {JUN}),
    ("어린 미나와 등 뒤로 햇살을 받아 얼굴이 어둠에 잠긴 어린 준호가 앉아 있다.", {JUN}),
    ("어린 미나와 역광에 얼굴이 감춰진 어린 준호가 앉아 있다.", {JUN}),
    ("화면 왼쪽에 미나의 상반신이 보이고 오른쪽에 역광을 받아 얼굴이 하얗게 가려진 준호가 서 있다.", {JUN}),
    # only an outline against the light
    ("준호는 강한 역광으로 인해 얼굴이 실루엣처럼 어둡게 보인다.", {JUN}),
    ("왼쪽에 역광 실루엣의 준호, 오른쪽에 미나의 얼굴.", {JUN}),
    ("오른쪽에 역광으로 실루엣 처리된 어린 준호가 있고 왼쪽에 미나가 웃는다.", {JUN}),
    ("역광을 받아 실루엣만 드러난 준호와 미나가 마주 서 있다.", {JUN}),
    ("왼쪽에 역광으로 얼굴 윤곽만 희미하게 드러난 준호, 오른쪽에 미나의 얼굴.", {JUN}),
    ("Jun stands silhouetted against the sun; Mina's face is bright.", {JUN}),
    ("어린 미나와 얼굴이 살짝 보이는 미나, 오른쪽에 역광 실루엣의 준호가 배치된 투샷.", {JUN}),
    ("눈부신 역광 아래에 어린 미나와 얼굴에 짙은 그림자가 진 남자아이가 마주 서 있다.", {JUN}),
    ("미나의 어깨 너머로 연기 속에 실루엣만 남긴 채 걸어 들어가는 준호를 포착한 샷.", {JUN}),
    # a part of it, a shoulder in front, a light on it: it can be read
    ("준호의 그림자가 미나의 얼굴 절반을 덮고 있다.", set()),
    ("문틈 사이로 준호의 얼굴 반쪽이 보인다.", set()),
    ("왼쪽 전경에 준호의 어깨 실루엣을 걸치고 미나의 얼굴을 배치한다.", set()),
    ("손전등의 역광 불빛이 미나의 얼굴 윤곽을 서늘하게 비춘다.", set()),
    ("Half of Jun's face is hidden behind the door.", set()),
])
def test_somebody_without_a_name_is_not_taken_for_the_one_named_beside_them(entry, expected):
    assert {k for k, v in rc4_unseen_face.said(told("SH1", entry=entry), PEOPLE).items() if v["how"] != "shown"} == expected


def test_somebody_nobody_can_name_hides_nobodys_face():
    only = {MINA: PEOPLE[MINA]}
    entry = "미나와 역광으로 얼굴이 가려진 소년이 마주 서 있다."
    assert rc4_unseen_face.said(told("SH1", entry=entry), only) == {}


def faces(*shots, assets=()):
    g = graph("S1", [named(MINA), named(JUN)], [shot(s["shot_id"], in_frame=BOTH) for s in shots])
    return document(list(shots), {"S1": g}, assets)


def test_light_hides_a_face_through_the_scene_until_the_words_show_it_and_the_frames_edge_only_once():
    doc = faces(told("A", entry="준호의 얼굴은 역광에 묻혀 있다."), told("B", entry="미나와 준호가 손을 잡는다."),
                told("C", entry="준호의 얼굴이 또렷하게 보인다."), told("D", entry="준호가 웃는다."))
    assert [list(rc4_unseen_face.hidden(doc, s, KO)) for s in "ABCD"] == [[JUN], [JUN], [], []]
    once = faces(told("A", entry="준호의 얼굴은 화면 상단 밖에 있다."), told("B", entry="준호가 고개를 숙인다."))
    assert [list(rc4_unseen_face.hidden(once, s, KO)) for s in "AB"] == [[JUN], []]


def test_a_hidden_face_stays_hidden_through_the_clip_unless_its_own_words_show_it():
    """2026-12-20, shot 1-4: the clip was told of the boy's eyes, and in it the light moved off his face."""
    still = faces(told("A", entry="준호의 얼굴은 역광에 묻혀 있다.", exit_state="준호가 멀어진다."))
    assert list(rc4_unseen_face.in_a_clip(still, "A", KO)) == [JUN]
    comes = faces(told("A", entry="Jun's face is lost in the light.", exit_state="Jun's face is clearly visible."))
    assert rc4_unseen_face.in_a_clip(comes, "A", KO) == {} and list(rc4_unseen_face.hidden(comes, "A", KO)) == [JUN]
    said = rc4_unseen_face.clip_block(rc4_unseen_face.in_a_clip(still, "A", KO))
    assert "at any moment of this clip" in said and "this picture, however" not in said
    assert rc4_unseen_face.clip_block({}) is None


def test_the_look_of_whom_the_clip_hides_tells_no_face():
    look = ("LOOK (keep exactly):\nJun: male; hair colour black; eyes large, with brown irises; face slender; age about 9 years old; hairstyle "
            "short\nwearing a white shirt.\nMina: female; eyes green")
    told_now = rc4_unseen_face.look_without_faces(look, {"Jun"})
    assert "Jun: male; hair colour black; age about 9 years old; hairstyle short\nwearing a white shirt.\nMina: female; eyes green" in told_now
    assert rc4_unseen_face.look_without_faces(look, set()) == look and rc4_unseen_face.look_without_faces(None, {"Jun"}) is None


def test_an_outline_in_the_distance_is_hidden_only_there():
    doc = faces(told("A", entry="연기 속으로 실루엣만 남긴 준호가 멀어진다."), told("B", entry="준호가 돌아선다."))
    assert [list(rc4_unseen_face.hidden(doc, s, KO)) for s in "AB"] == [[JUN], []]


def test_a_card_that_never_shows_the_face_holds_in_every_shot_the_words_do_not_show_it():
    card = [{"kind": "character", "entity_ref": JUN, "asset_id": f"CHAR:{JUN}", "description": "꿈속의 소년. 얼굴은 늘 역광에 가려 알아볼 수 없다."}]
    doc = faces(told("A", entry="준호가 손을 흔든다."), told("B", entry="준호의 얼굴이 분명하게 드러난다."), assets=card)
    assert [list(rc4_unseen_face.hidden(doc, s, KO)) for s in "AB"] == [[JUN], []]


def test_it_is_said_in_the_request_and_asked_so_that_a_failure_is_critical():
    found = rc4_unseen_face.hidden(faces(told("A", entry="준호의 얼굴은 역광에 묻혀 있지만 입가는 또렷하다.")), "A", KO)
    said = rc4_unseen_face.block(found)
    assert "Jun" in said and "역광에 묻혀" in said and "only the mouth shows" in said
    asked = rc4_unseen_face.questions(found, {JUN, MINA})
    assert len(asked) == 1 and asked[0]["kind"] == wm.PLAN_CHECK and asked[0]["severity"] == "hard" and asked[0]["expect"] == "no"
    assert rc4_unseen_face.questions(found, {MINA}) == [] and rc4_unseen_face.block({}) is None
    assert rc3_visual_qa.story_broken({"findings": [{**asked[0]}]}) == asked[0]["question"]


@pytest.mark.parametrize("finding,stops", [
    ({"kind": "opening", "severity": "hard"}, True), ({"kind": "side", "severity": "hard"}, True), ({"kind": "cast", "severity": "hard"}, True),
    ({"kind": "place_plan", "severity": "hard"}, True),
    ({"kind": "side", "severity": "hard", "unsure": True}, False), ({"kind": "side", "severity": "soft"}, False),
    ({"kind": "expression", "severity": "hard"}, False), ({"kind": "text", "severity": "hard"}, False),
])
def test_only_a_sure_failure_of_the_story_stops_the_shots_after_it(finding, stops):
    assert bool(rc3_visual_qa.story_broken({"findings": [{"question": "?", **finding}]})) is stops
    assert rc3_visual_qa.story_broken(None) is None


# --- 5. what is carried and worn needs a card ----------------------------------------------------------------------------


def carried(carry="worn", shots=3, scenes=1, what="a brown leather satchel", card="", items=(), posture="standing", entry="미나가 서 있다."):
    words, graphs = [], {}
    for n in range(scenes):
        sid = f"S{n + 1}"
        ids = [f"{sid}_{i}" for i in range(shots)]
        graphs[sid] = graph(sid, [named(MINA, posture=posture if n == 0 else "standing")], [shot(i, in_frame=BOTH[:1]) for i in ids],
                            props=[{"prop_id": "satchel", "holder": MINA, "carry": carry, "description": what, "state": "intact"}])
        words += [told(i, sid, entry=entry if n == 0 else "미나가 거리를 걷는다.", composition="전신.") for i in ids]
    return document(words, graphs, [{"kind": "character", "entity_ref": MINA, "asset_id": f"CHAR:{MINA}", "description": card},
                                    *({"kind": "prop", "entity_ref": i, "asset_id": f"ITEM:{i}"} for i in items)])


def codes(doc, outfits=None):
    return [f["code"] for f in rc4_card_needed.findings(doc, outfits)]


@pytest.mark.parametrize("doc,found", [
    (carried(), ["ITEM_NO_CARD"]),
    (carried(shots=1), []),  # in one picture only: nothing to agree with
    (carried("hand"), []),  # held within one scene: the picture before shows it
    (carried("hand", scenes=2), ["ITEM_NO_CARD"]),
    (carried("pocket", scenes=2), []),  # not seen
    (carried(items=("satchel",)), []),
    (carried(card="Always with her leather satchel."), []),
    (carried(card="A student."), ["ITEM_NO_CARD"]),
])
def test_a_thing_that_goes_with_a_person_through_the_pictures_needs_a_card(doc, found):
    assert codes(doc) == found


def test_the_approved_outfit_counts_as_its_card():
    assert codes(carried(), {"S1": {MINA: "a grey coat; carries a brown satchel"}}) == []


ABED = "미나가 침대에 누워 눈을 뜬다."


@pytest.mark.parametrize("entry,posture,outfits,found", [
    (ABED, "lying", None, ["OUTFIT_UNFIT"]), ("Mina lies in bed, asleep.", "lying", None, ["OUTFIT_UNFIT"]),
    (ABED, "lying", {"S1": {MINA: "a grey coat and boots"}, "S2": {MINA: "a grey coat and boots"}}, ["OUTFIT_UNFIT"]),
    (ABED, "lying", {"S1": {MINA: "blue cotton pajamas"}, "S2": {MINA: "a grey coat and boots"}}, []),
    (ABED, "lying", {"S1": {MINA: "하늘색 잠옷"}, "S2": {MINA: "회색 코트"}}, []),
    ("미나가 쓰러져 바닥에 누워 있다.", "lying", None, []), ("미나가 침대 옆에 서 있다.", "standing", None, []),
])
def test_nobody_sleeps_in_the_clothes_they_go_out_in_unnoticed(entry, posture, outfits, found):
    doc = carried(scenes=2, posture=posture, entry=entry, items=("satchel",))
    assert codes(doc, outfits) == found


# --- the check around an approval ----------------------------------------------------------------------------------------


class Runs:
    def __init__(self, doc):
        self.doc = doc

    async def get_run(self, *ids):
        return {"storyPack": {}}

    async def get_direction(self, *ids):
        return self.doc

    async def transact_direction(self, project, run, direction, decide):
        self.doc = {**self.doc, **(decide(self.doc) or {})}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(service, "get_settings", lambda: SimpleNamespace(rc4_shot_agreement_enabled=True, rc3_place_plan_enabled=True))
    worn: dict = {}

    async def outfits(*a):
        return worn
    monkeypatch.setattr(service, "outfits_of", outfits)
    return worn


@pytest.mark.asyncio
async def test_the_approval_decides_on_the_check_made_now(on):
    runs = Runs({**carried(), "checkErrors": ["SHOT_BUDGET", "AGREE:DOOR_STATE:OLD"]})
    await service.before_approval(runs, "p", "r", "d", runs.doc, {"storyPack": {}})
    assert runs.doc["checkErrors"] == ["SHOT_BUDGET", "AGREE:ITEM_NO_CARD:S1_0"]
    assert runs.doc["shotAgreement"]["open"][0]["who"] == "Mina"
    on["S1"] = {MINA: "a coat and a satchel"}  # its card made at Step 3: gone without making the Direction again
    await service.before_approval(runs, "p", "r", "d", runs.doc, {"storyPack": {}})
    assert runs.doc["checkErrors"] == ["SHOT_BUDGET"]


@pytest.mark.asyncio
async def test_after_a_direction_its_findings_are_stored_and_a_failure_keeps_the_paid_direction(on):
    kept = {}

    async def update(fields):
        kept.update(fields)
    assert await service.after_direction(Runs(carried()), "p", "r", "d", ["X"], update) == ["X", "AGREE:ITEM_NO_CARD:S1_0"]
    assert kept["checkErrors"] == ["X", "AGREE:ITEM_NO_CARD:S1_0"]

    async def broken(fields):
        raise RuntimeError("down")
    assert "X" in await service.after_direction(Runs(carried()), "p", "r", "d", ["X"], broken)


@pytest.mark.asyncio
async def test_off_reads_nothing(monkeypatch):
    for off in ({"rc4_shot_agreement_enabled": False, "rc3_place_plan_enabled": True}, {"rc4_shot_agreement_enabled": True, "rc3_place_plan_enabled": False}):
        monkeypatch.setattr(service, "get_settings", lambda off=off: SimpleNamespace(**off))
        assert await service.after_direction(None, "p", "r", "d", ["X"], None) == ["X"]
        await service.before_approval(None, "p", "r", "d", {"direction": {}}, {})


# --- what the words lay down is not in a hand (owner, 2026-12-20) ----------------------------------------------------------

LAMP = {"prop_id": "I_LAMP", "description": "a brass lantern", "zone": None, "holder": MINA, "carry": "hand", "contained_in": None, "condition": ""}
LAMP_CARD = {"asset_id": "ITEM:I_LAMP", "kind": "item", "entity_ref": "I_LAMP", "description": "미나의 놋쇠 랜턴"}


def holding(entry, events=(), later=()):
    """One person with a thing in their hand in both staged shots."""
    g = graph("S1", [{**named(MINA), "holding": ["I_LAMP"]}], [shot("SH1", list(events), in_frame=BOTH[:1]), shot("SH2", list(later), in_frame=BOTH[:1])], props=[dict(LAMP)])
    return document([told("SH1", entry=entry, acting=[(MINA, "듣는다.")]), told("SH2", entry="미나가 서 있다.")], {"S1": g}, [LAMP_CARD])


def in_hand(doc):
    return [s["props"]["I_LAMP"]["holder"] for s in sg.walk(doc["sceneGraphs"]["S1"]["graph"])[0]]


@pytest.mark.parametrize("entry,laid", [
    ("미나가 자고 있다. 베개 옆에는 랜턴이 놓여 있다.", True),
    ("미나가 탁자 위에 놓인 랜턴을 바라본다.", True),
    ("Mina sleeps. Her lantern rests on the table.", True),
    ("Mina sleeps, and the lantern is lying beside the bed.", True),
    ("미나의 손 위에 랜턴이 놓여 있다.", False),
    ("랜턴을 든 미나가 침대에 누워 있다.", False),
    ("The lantern rests in her hand.", False),
    ("Mina, holding her lantern, lies on the bed.", False),
    ("Mina with her lantern lies on the bed.", False),
    ("미나가 서 있다.", False),
])
def test_a_thing_the_first_words_lay_down_is_not_in_a_hand_then(entry, laid):
    before = holding(entry)
    doc = ag.agreed(copy.deepcopy(before), KO)
    assert in_hand(before) == [MINA] * 3
    assert in_hand(doc) == [None if laid else MINA, MINA, MINA]  # what is staged after the first picture stays as it was
    assert (doc.get("shotAgreement") or {}).get("SH1", []) == ([{"what": "laid_down", "item": "I_LAMP", "from": MINA}] if laid else [])


def test_nothing_staged_after_the_first_picture_moves():
    put = [ev("put_down", MINA, target="I_LAMP")]
    doc = ag.agreed(holding("랜턴이 탁자 위에 놓여 있다.", events=put), KO)
    first = sg._scene(doc["sceneGraphs"]["S1"]["graph"])["shots"][0]
    assert in_hand(doc) == [None, None, None] and [e["verb"] for e in first["events"]] == ["put_down"]
    assert sg.walk(doc["sceneGraphs"]["S1"]["graph"])[0][0]["props"]["I_LAMP"]["zone"] == "z_door"  # beside the person


def test_other_words_for_the_same_thing_are_known():
    names = ["나린의 핸드폰", "a smartphone, ringing"]
    assert ag.laid_down("베개 옆에 휴대폰이 놓여 있다.", names) and ag.laid_down("Her phone buzzes on the nightstand.", names)
    assert not ag.laid_down("베개 옆에 편지가 놓여 있다.", names) and not ag.laid_down("휴대폰이 놓여 있다.", [])


# --- a request that said two things (five shots of 2026-12-20) -----------------------------------------------------------


@pytest.mark.parametrize("field,words,who", [
    # over somebody's shoulder, where the camera's own place is told
    ("composition", "준호의 어깨 너머 미디엄 클로즈업. 미나가 문을 바라본다.", JUN),
    ("camera_movement", "문밖 준호의 왼쪽 어깨 너머 약간 높은 위치에 카메라를 고정한다.", JUN),
    ("camera_movement", "준호의 오른쪽 어깨 너머로 미나를 잡았다가 천천히 다가간다.", JUN),
    ("composition", "Medium close-up over Jun's shoulder, with Mina facing us.", JUN),
    ("composition", "Over Jun's left shoulder, Mina stands in the doorway.", JUN),
    ("camera_movement", "The camera holds over the shoulder of Jun.", JUN),
    ("camera_movement", "Locked off, shooting past the door over Jun's right shoulder.", JUN),
    # their back is in the picture
    ("composition", "화면 왼쪽 앞에 준호의 어깨와 뒷머리가 걸리고, 중앙에 미나의 얼굴이 놓인다.", JUN),
    ("entry_state", "복도 끝으로 멀어지는 준호의 뒷모습이 보인다.", JUN),
    ("entry_state", "미나가 카메라를 등지고 창밖을 보고 있다.", MINA),
    ("entry_state", "카메라를 등진 미나가 창가에 서 있다.", MINA),
    ("focus", "미나의 눈동자에 초점을 맞추고, 전경의 준호 어깨와 뒷머리는 부드럽게 흐린다.", JUN),
    ("camera_movement", "미나의 등 뒤에서 천천히 따라간다.", MINA),
    ("composition", "The back of Jun's head fills the left foreground; Mina's face is in the centre.", JUN),
    ("composition", "Jun's broad back is in the left foreground, out of focus.", JUN),
    ("entry_state", "Mina stands at the window with her back to the camera.", MINA),
    ("composition", "Wide shot of Mina from behind as she faces the sea.", MINA),
    ("entry_state", "Jun, seen from behind, waits at the door.", JUN),
    ("camera_movement", "The camera follows Mina from behind.", MINA),
    # ... and nobody is, where the words only look or sound like it
    ("composition", "준호가 앞으로 다가와 미나를 끌어안자 준호의 어깨 너머로 미나의 굳은 얼굴이 드러난다.", None),
    ("camera_movement", "미나의 얼굴에서 시작해 뒤로 이동하며 준호의 어깨 너머로 옮겨 간다.", None),
    ("entry_state", "미나가 준호의 뒷모습을 바라보고 있다.", None),
    ("entry_state", "미나가 준호의 어깨 너머로 문을 바라본다.", None),
    ("entry_state", "준호가 미나의 뒷머리를 쓰다듬는다.", None),
    ("composition", "화면 앞쪽에서 미나가 준호의 등을 힘껏 밀어낸다.", None),
    ("entry_state", "햇살을 등지고 미나가 서 있다.", None),
    ("entry_state", "창문을 등진 준호가 웃고 있다.", None),
    ("composition", "준호의 어깨와 뒷머리가 화면 앞에 걸리고, 거울에 준호의 얼굴이 또렷하게 비친다.", None),
    ("entry_state", "Mina looks over Jun's shoulder at the door.", None),
    ("entry_state", "Jun hugs Mina from behind.", None),
    ("entry_state", "Mina strokes the back of Jun's head.", None),
    ("entry_state", "Mina steps back from Jun's back door.", None),
    ("composition", "Mina and Jun face each other, and then the camera moves over Jun's shoulder.", None),
    ("composition", "Over Jun's shoulder we see the door; Jun's face is turned to us.", None),
    ("entry_state", "Mina's back aches as she sits down.", None),
])
def test_whom_the_first_picture_sees_from_behind(field, words, who):
    said = {"entry_state": "", **{field: words}}
    doc = two({**told("SH1", entry="미나와 준호가 서 있다."), **said}, BOTH)
    people = ag.people_of(doc, "SH1", KO)
    assert list(rc4_unseen_face.from_behind(doc["direction"]["shots"][0], people)) == ([who] if who else [])


def test_somebody_seen_from_behind_gets_no_face_in_the_request_and_the_check_asks():
    doc = two(told("SH1", entry="미나가 문 앞에 서 있다.", composition="준호의 어깨 너머 미디엄 클로즈업. 화면 왼쪽에 준호의 뒷머리가 걸린다."), BOTH)
    found = rc4_unseen_face.hidden(doc, "SH1", KO)
    assert found[JUN]["behind"] and MINA not in found
    assert "SEEN FROM BEHIND" in rc4_unseen_face.block(found) and "MUST STAY UNSEEN" not in rc4_unseen_face.block(found)
    spec = {"visibleCast": [{"entityId": MINA}, {"entityId": JUN}]}
    turned = rc4_unseen_face.turned_away(spec, found)["visibleCast"]
    assert turned == [{"entityId": MINA}, {"entityId": JUN, "fromBehind": True, "faceHidden": True}]
    assert rc4_unseen_face.turned_away(spec, {}) is spec
    asked = rc4_unseen_face.questions(found, {MINA, JUN})
    assert len(asked) == 1 and "from behind" in asked[0]["correction"]
    both = rc4_unseen_face.block({**found, MINA: {"name": "Mina", "words": "역광"}})
    assert "MUST STAY UNSEEN" in both and "SEEN FROM BEHIND" in both


@pytest.mark.parametrize("acted", ["준호가 몸을 돌려 환하게 웃는다.", "Jun turns around.", "준호의 얼굴이 굳는다."])
def test_in_a_clip_somebody_who_turns_round_has_a_face_again(acted):
    doc = two(told("SH1", entry="미나가 서 있다.", composition="준호의 어깨 너머 미디엄 샷.", acting=[(JUN, acted)]), BOTH)
    assert JUN in rc4_unseen_face.hidden(doc, "SH1", KO)
    assert JUN not in rc4_unseen_face.hidden(doc, "SH1", KO, whole=True)


def test_from_behind_is_this_picture_s_only():
    doc = two(told("SH1", entry="미나가 서 있다.", composition="준호의 어깨 너머 미디엄 샷."), BOTH)
    assert JUN not in rc4_unseen_face.hidden(doc, "SH2", KO)


@pytest.mark.parametrize("said,name", [
    ("Mina's phone kept in her pocket", "Mina's phone"),
    ("a brass key tucked inside his coat", "a brass key"),
    ("Mina's letter, hidden under the pillow", "Mina's letter"),
    ("a phone in her bag", "a phone"),
    ("the old lantern lying on the floor", "the old lantern"),
    ("미나의 주머니에 넣어 둔 휴대폰", "휴대폰"),
    ("베개 옆에 놓인 미나의 휴대폰", "미나의 휴대폰"),
    ("가방 속 편지", "편지"),
    ("Mina's school bag worn on her shoulder", "Mina's school bag worn on her shoulder"),
    ("a lantern with a light inside it", "a lantern with a light inside it"),
    ("a letter in blue ink", "a letter in blue ink"),
    ("a photo of a man in a hat", "a photo of a man in a hat"),
    ("a left glove", "a left glove"),
    ("손잡이가 달린 랜턴", "손잡이가 달린 랜턴"),
    ("손전등", "손전등"),
])
def test_a_thing_is_not_called_by_where_it_was_kept(said, name):
    assert ag.plain_name(said) == name


def kept(events=()):
    phone = {"prop_id": "I_PHONE", "description": "Mina's phone kept in her pocket", "holder": MINA, "carry": "pocket", "zone": None,
             "contained_in": None, "condition": ""}
    bag = {**phone, "prop_id": "P_BAG", "description": "Mina's bag worn on her shoulder", "carry": "worn"}
    g = graph("S1", [named(MINA)], [shot("SH1", list(events), in_frame=BOTH[:1]), shot("SH2", [], in_frame=BOTH[:1])], props=[phone, bag])
    return document([told("SH1", entry="미나가 서 있다."), told("SH2", entry="미나가 휴대폰을 들고 있다.")], {"S1": g})


def test_once_taken_out_a_thing_is_not_kept_in_the_pocket_any_more():
    doc = kept([ev("pick_up", MINA, target="I_PHONE", carry="hand")])
    before = copy.deepcopy(doc)
    made = ag.agreed(doc, KO)
    props = sg.walk(made["sceneGraphs"]["S1"]["graph"])[0][1]["props"]
    assert props["I_PHONE"]["carry"] == "hand" and props["I_PHONE"]["description"] == "Mina's phone"
    assert props["P_BAG"]["description"] == "Mina's bag worn on her shoulder"
    assert doc == before  # what is stored never changes
    spec = rc3_state_v2.shot_spec_v2(made, "SH2")
    assert {p["description"] for p in spec["props"]} == {"Mina's phone", "Mina's bag worn on her shoulder"}


def test_a_thing_that_stays_in_the_pocket_keeps_its_words():
    doc = kept()
    assert ag.agreed(doc, KO) is doc


def test_a_scene_with_findings_of_its_own_is_read_as_well():
    """The walk's findings were taken for one more state: every clip of such a scene failed (the switch matrix, 2026-12-20)."""
    from tests.contracts.switch_matrix import episode

    doc = episode.direction_doc()
    graphs = [e["graph"] for e in doc["sceneGraphs"].values()]
    assert any(sg.walk(g)[1] for g in graphs)
    assert ag.agreed(doc, KO)["sceneGraphs"].keys() == doc["sceneGraphs"].keys()


def closeup(size="CU", toward="obj_door", **words):
    g = graph("S1", [named(MINA)], [shot("SH1", [], in_frame=BOTH[:1]), shot("SH2", [], in_frame=BOTH[:1])],
              openings=[{"opening_id": "obj_door", "state": "open"}])
    first = g["scene"]["shots"][0] if "scene" in g else g["shots"][0]
    first["camera"] = {**(first.get("camera") or {}), "size": size, "toward": toward}
    return document([told("SH1", **words), told("SH2", entry="미나가 서 있다.")], {"S1": g})


@pytest.mark.parametrize("extra,words,detail", [
    ({}, {"entry": "바닥 높이에서 본 문 하단과 문턱. 미나의 운동화가 뒤로 물러난다."}, True),
    ({}, {"entry": "Floor-level view of the threshold; Mina's sneakers slide back."}, True),
    ({}, {"entry": "Mina's hand rests on the door handle."}, True),
    ({}, {"entry": "미나의 손이 문손잡이를 쥔다.", "acting": [(MINA, "손가락에 힘을 준다.")]}, True),
    ({}, {"entry": "미나의 손이 문손잡이를 쥔다.", "focus": "긴장한 미나의 눈빛"}, False),
    ({}, {"entry": "Mina grips the handle, her eyes wide."}, False),
    ({}, {"entry": "미나가 문 앞에 서 있다."}, False),  # nothing says what the close-up is of
    ({"toward": MINA}, {"entry": "미나의 손이 문손잡이를 쥔다."}, False),
    ({"size": "MCU"}, {"entry": "미나의 손이 문손잡이를 쥔다."}, False),
])
def test_a_close_up_of_a_part_or_a_thing_asks_for_no_face(extra, words, detail):
    from app.core import rc3_frame_prompt

    doc = ag.agreed(closeup(**extra, **words), KO)
    spec = rc3_state_v2.shot_spec_v2(doc, "SH1")
    assert spec["framing"].get("detail", False) is detail and rc3_frame_prompt.on_a_detail(spec) is detail


def test_the_check_stored_on_a_direction_does_not_switch_the_agreement_off():
    doc = two(told("SH1", entry="미나와 준호가 서 있다.", composition="화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다."), BOTH)
    fresh = ag.agreed(doc, KO)
    stored = {**doc, "shotAgreement": ag.summary(doc, KO)}
    assert framed(ag.agreed(stored, KO)) == framed(fresh) == {MINA: ("right", "mid"), JUN: ("left", "mid")}
    assert ag.agreed(fresh, KO) is fresh  # made once


# --- where the words have somebody stand -----------------------------------------------------------------------------

PLACE = {"objects": [{"objectId": "tree", "label": "Old Oak Tree", "labelKo": "늙은 참나무"},
                     {"objectId": "fence", "label": "Low Wooden Fence", "labelKo": "낮은 나무 울타리"},
                     {"objectId": "desk", "label": "Desk", "labelKo": "책상"}],
         "openings": [{"openingId": "gate", "kind": "door", "label": "Front Door", "labelKo": "현관문"}]}


@pytest.mark.parametrize("words,stands", [
    ("낮은 나무 울타리 옆에 미나가 서 있다.", {MINA: "fence"}),
    ("미나가 낮은 나무 울타리 옆에 서 있다.", {MINA: "fence"}),
    ("참나무 앞 역광 속에서 준호의 실루엣이 흔들린다.", {JUN: "tree"}),
    ("미나가 책상 앞에 앉아 있고, 참나무 아래 준호가 기대어 있다.", {MINA: "desk", JUN: "tree"}),
    ("책상 옆에 놓인 랜턴을 미나가 바라본다.", {}),
    ("미나가 책상 앞의 준호를 바라본다.", {JUN: "desk"}),
    ("미나가 책상을 바라본다.", {}),
    ("현관문 앞에 미나가 서 있다.", {}),  # a door has two sides: staging says which
    ("Mina stands beside the low wooden fence.", {MINA: "fence"}),
    ("In front of the old oak tree, Jun waits.", {JUN: "tree"}),
    ("Jun's silhouette shimmers in front of the old oak tree.", {JUN: "tree"}),
    ("Mina sits at her desk.", {}),
    ("Mina looks at the lantern beside the desk.", {}),
    ("Mina runs past and Jun leans against the old oak tree.", {JUN: "tree"}),
    ("Mina stands by the front door.", {}),
])
def test_beside_what_the_words_have_somebody_stand(words, stands):
    people = ag.people_of(two(told("SH1", entry="미나와 준호가 서 있다."), BOTH), "SH1", KO)
    assert ag.stands_by({"entry_state": words}, PLACE, people) == stands
    assert ag.stands_by({"entry_state": "", "composition": words}, PLACE, people) == stands


def test_the_first_words_win_over_the_framing():
    people = ag.people_of(two(told("SH1", entry="미나와 준호가 서 있다."), BOTH), "SH1", KO)
    assert ag.stands_by({"entry_state": "미나가 책상 옆에 서 있다.", "composition": "참나무 앞에 미나가 서 있다."}, PLACE, people) == {MINA: "desk"}
    assert ag.stands_by(None, PLACE, people) == {}


def test_the_loaded_direction_carries_the_names_its_words_use_and_stores_nothing():
    doc = two(told("SH1", entry="미나와 준호가 서 있다."), BOTH)
    before = copy.deepcopy(doc)
    assert ag.loaded(doc, None, KO)[ag.SAID_NAMES] == KO and doc == before
    assert ag.SAID_NAMES not in (ag.loaded(doc, None, {}) or {})


@pytest.mark.parametrize("words,who", [
    ("미나의 얼굴에 초점을 맞춘다.", {MINA}),
    ("휴대폰을 든 미나의 얼굴과 팔을 또렷이 담는다.", {MINA}),
    ("Focus on Mina's eyes.", {MINA}),
    ("Jun and the door behind Mina stay sharp.", set()),
    ("미나의 어깨 너머로 준호의 얼굴이 보인다.", {JUN}),
    ("미나의 손에 초점을 맞춘다.", set()),
])
def test_whose_face_the_words_show(words, who):
    people = ag.people_of(two(told("SH1", entry="미나와 준호가 서 있다."), BOTH), "SH1", KO)
    assert rc4_unseen_face.face_named({"focus": words}, people) == who


def test_whose_face_the_words_show_is_never_turned_away():
    from app.core import rc3_frame_prompt as fp

    spec = {"visibleCast": [{"entityId": MINA}, {"entityId": JUN}]}
    made = rc4_unseen_face.turned_away(spec, {JUN: {"words": "역광", "name": "준호"}}, {MINA, JUN})["visibleCast"]
    assert made == [{"entityId": MINA, "faceShown": True}, {"entityId": JUN}]  # a face that must stay unseen stays so
    assert "faceShown" in open(fp.__file__, encoding="utf-8").read()


@pytest.mark.parametrize("texts,seen", [
    (["화면에 나오지 않고 카메라 자리에서 지켜본다.", "얼굴과 몸은 나오지 않고 오른손과 팔뚝만 화면 아래쪽에서 들어온다."], False),
    (["She watches off screen.", "Only her right hand comes in from the lower edge of the frame."], False),
    (["화면에 나오지 않고 지켜본다.", "앞으로 달려 나온다."], True),
    (["She steps forward and closes her hand."], True),
    (["휴대폰 화면이 보이지 않게 쥔다."], True), (["전화기 화면은 보이지 않는다."], True), (["He turns the phone so that its screen is not shown."], True)])
def test_whoever_is_only_heard_or_only_reaches_in_is_not_an_actor_in_the_picture(texts, seen):
    from app.core import rc4_shot_agreement as ag

    shot = {"acting": [{"actor_ref": "P1", "instruction": t} for t in texts]}
    assert ag._seen_acting(shot) == ({"P1"} if seen else set())


@pytest.mark.parametrize("said,names,opens,acts", [
    ({"N": "나린", "Y": "어린 나린", "B": "남자아이"}, "ko", "두 아이가 아직 끌어안고 서 있다.", "얼굴과 몸은 나오지 않고 오른손만 화면 아래쪽에서 들어온다."),
    ({"N": "Narin", "Y": "Young Narin", "B": "the boy"}, "en", "Two children hold each other.", "Only her right hand comes into the frame.")])
def test_the_eyes_of_a_dream_leave_the_picture_even_where_the_words_say_two_of_them(said, names, opens, acts):
    from app.core import rc4_shot_agreement as ag

    people = {k: {"names": [n], "cast": k != "Y", "young": k == "Y", "shared": []} for k, n in said.items()}
    staged = {"in_frame": [{"entity_id": k, "depth": "mid", "screen": s} for k, s in (("N", "left"), ("B", "right"))]}
    state = {"characters": {k: {"zone": "Z", "present": True} for k in said}}
    shot = {"entry_state": opens, "composition": opens, "focus": "", "exit_state": "", "acting": [
        {"actor_ref": "N", "instruction": acts}]}
    out, changed, _ = ag._frame_of(shot, staged, state, people)
    assert [i["entity_id"] for i in out] == ["B"] and {"what": "left_out", "who": "N"} in changed
    out, _, _ = ag._frame_of({**shot, "acting": [{"actor_ref": "N", "instruction": "..."}]}, staged, state, people)
    assert "N" in [i["entity_id"] for i in out]


def test_the_camera_turns_to_those_who_are_left():
    from app.core import rc4_shot_agreement as ag

    staged = {"camera": {"toward": "N"}, "in_frame": [{"entity_id": "Y"}, {"entity_id": "B"}]}
    out = [{"what": "left_out", "who": "N"}]
    same, apart = ({"characters": {"Y": {"zone": "Z1"}, "B": {"zone": z}}} for z in ("Z1", "Z2"))
    assert ag._looks_at_those_left(staged, out, same) == "Z1" and ag._looks_at_those_left(staged, out, apart) == "Y"
    assert ag._looks_at_those_left(staged, [], same) is None
    assert ag._looks_at_those_left({**staged, "camera": {"toward": "B"}}, out, same) is None


def test_those_left_at_one_spot_are_side_by_side():
    from app.core import rc4_shot_agreement as ag

    frame = [{"entity_id": "Y", "depth": "back"}, {"entity_id": "B", "depth": "mid"}]
    together, apart = ({"characters": {"Y": {"zone": "Z1"}, "B": {"zone": z}}} for z in ("Z1", "Z2"))
    assert [i["depth"] for i in ag._side_by_side(frame, together)] == ["mid", "mid"]
    assert ag._side_by_side(frame, apart) is frame
