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
