"""Where the Direction's words and staging differ (``app/core/rc4_intent_mismatch.py``): a report nothing reads. Invented
stories in Korean and English; the false alarms are of the kinds found on stored Directions. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_intent_mismatch as im
from tests.rc4_e1_support import ev, graph, scene_input, shot
from tests.test_rc4_shot_agreement import BOTH, JUN, KO, MINA, named, told

ENTRY, HALL, STREET = "z_entry", "z_hall", "z_street"
WHERE = {ENTRY: "Inside the flat, by the shoe rack", HALL: "Corridor outside the flat", STREET: "Quiet street"}


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # registered for these tests only
    rc3_state_v2.register_readers()


def scene(entry="미나와 준호가 있다.", composition="투샷.", exit_state="", *, in_frame=BOTH, door="closed", events=(), postures=None,
          absent=(), acting=((MINA, "듣는다."), (JUN, "말한다.")), timed=False, second=(), door_name="Front door", zone_of=None):
    """One shot: Mina inside the flat, Jun in the corridor, a front door between them. ``timed``: staged with the fields that say
    when each action happens and who is in a doorway (``rc3_first_picture``)."""
    postures = postures or {}
    cast = [{**named(c, z), "posture": postures.get(c, "standing"), "present": c not in absent} for c, z in {MINA: ENTRY, JUN: HALL, **(zone_of or {})}.items()]
    g = graph("S1", cast, [shot("SH1", list(events), in_frame=in_frame), shot("SH2", list(second), in_frame=in_frame)],
              zones=WHERE,
              openings=[{"opening_id": "front_door", "state": door}])
    g["scene"]["geography"]["openings"] = [{"opening_id": "front_door", "description": door_name, "between": [ENTRY, HALL]}]
    if timed:
        g["scene"]["entry"]["burning"] = []
    walked = rc3_state_v2.evaluate_episode([scene_input(g, "S1", release="all", with_room=False, with_beats=False)])
    return {"direction": {"shots": [told("SH1", entry=entry, composition=composition, exit_state=exit_state, acting=acting), told("SH2")]},
            "sceneGraphs": {"S1": rc3_state_v2.scene_record(g, walked["scenes"][0])}, "assets": [], "sceneGraphDigest": "d",
            "directionDigest": "d"}


def found(doc, *kinds, status=im.DIFFER):
    return {(f["what"], f["when"], f["who"], f["direction"], f["staging"]) for f in im.of_shot(doc, "SH1", KO)
            if f["status"] == status and (not kinds or f["what"] in kinds)}


# --- a real difference is reported, with both sides ------------------------------------------------------------------------


@pytest.mark.parametrize("composition", ["화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.", "Mina stands on the right, and Jun stands on the left."])
def test_people_on_each_others_side(composition):
    assert found(scene(composition=composition)) == {(im.SIDE, im.START, MINA, "right", "left"), (im.SIDE, im.START, JUN, "left", "right")}
    assert not found(scene(composition="화면 왼쪽에 미나가 서고, 오른쪽에 준호가 선다."))


def test_somebody_the_words_show_is_left_out_of_the_picture_or_comes_in_later():
    words = {"entry": "미나와 준호가 마주 서 있다.", "composition": "미나와 준호의 투샷."}
    assert found(scene(**words, in_frame=BOTH[:1])) == {(im.IN_PICTURE, im.START, JUN, "in the picture", "left out of the picture")}
    later = scene(**words, absent=(JUN,), events=[ev("enter", JUN, to=HALL)])
    assert found(later) == {(im.IN_PICTURE, im.START, JUN, "in the picture", "comes in during the shot")}


@pytest.mark.parametrize("entry,staged,said", [
    ("미나가 활짝 열린 현관문 앞에 있다.", "closed", "open"), ("The front door is wide open.", "closed", "open"),
    ("미나가 굳게 닫힌 현관문을 본다.", "open", "closed"), ("The front door is shut.", "open", "closed")])
def test_a_door_in_the_other_state(entry, staged, said):
    assert found(scene(entry, door=staged), im.DOOR) == {(im.DOOR, im.START, "front_door", said, staged)}
    assert not found(scene(entry, door="open" if staged == "closed" else "closed"), im.DOOR)


@pytest.mark.parametrize("entry,said", [("현관문 문턱에 미나가 서 있다.", "on the threshold"), ("Mina stands on the threshold.", "on the threshold"),
                                        ("미나가 복도에 서 있다.", "outside")])
def test_somebody_at_another_place(entry, said):
    assert found(scene(entry), im.PLACE) == {(im.PLACE, im.START, MINA, said, WHERE[ENTRY])}


def test_a_posture_of_the_one_it_is_said_of():
    entry = "미나와 준호가 나란히 서 있다. 의자에 앉은 준호를 미나가 본다."
    assert not found(scene(entry), im.POSTURE), "standing and sitting are both said of him: not read for sure"
    assert found(scene("의자에 앉은 준호를 미나가 본다."), im.POSTURE) == {(im.POSTURE, im.START, JUN, "sitting", "standing")}
    assert found(scene("미나와 준호가 나란히 서 있다.", postures={MINA: "sitting"}), im.POSTURE) == {(im.POSTURE, im.START, MINA, "upright", "sitting")}


def test_the_end_is_the_shots_own_end():
    opened = scene("닫힌 현관문.", exit_state="현관문이 열려 있다.", events=[ev("open", MINA, target="front_door", to="open")])
    assert not found(opened, im.DOOR)
    still = scene("닫힌 현관문.", exit_state="현관문이 열려 있다.")
    assert found(still, im.DOOR) == {(im.DOOR, im.END, "front_door", "open", "closed")}


# --- what is not read for sure is said to be so, never a difference and never agreement --------------------------------------


@pytest.mark.parametrize("words", [
    {"entry": "미나가 현관문을 밀어 열며 문턱을 넘는 순간."},                      # the door is on its way
    {"entry": "Mina is pushing the front door open."},
    {"entry": "미나가 있는 힘껏 문을 닫으려 한다.", "door": "open"},
    {"entry": "닫히던 낡고 무거운 초록색 현관문이 우뚝 선다.", "door": "ajar"},
    {"entry": "미나가 준호의 얼굴을 올려다본다.", "composition": "미나의 얼굴.", "in_frame": BOTH[:1]},  # looked at, not shown
    {"entry": "미나가 한숨을 쉬며 복도 쪽으로 천천히 몸을 돌린다."},               # turned that way, not there
    {"entry": "침대 밖으로 미나가 몸을 일으킨다."},                               # out of a bed, not out of the flat
    {"entry": "미나의 얼굴이 멈춰 서 있다.", "postures": {MINA: "sitting"}},       # stops, sitting or not
    {"entry": "준호가 있다.", "composition": "화면 오른쪽에서 왼쪽 하늘을 향해 손을 뻗는 준호의 상반신.", "in_frame": BOTH[1:]},
])
def test_no_false_alarm(words):
    assert not found(scene(**words))


def test_somebody_the_words_do_not_name_is_unknown():
    doc = scene("미나가 서 있다.", "미나의 얼굴.", acting=((MINA, "듣는다."),))
    assert not found(doc)
    assert (im.IN_PICTURE, im.START, JUN, "not named", "in the picture") in found(doc, status=im.UNKNOWN)


def test_a_posture_staging_has_no_word_for_is_unknown_and_named():
    doc = scene("미나가 벽에 기대어 지켜본다.", postures={MINA: "sitting"})
    assert not found(doc)
    assert (im.POSTURE, im.START, MINA, "leaning", "sitting") in found(doc, im.POSTURE, status=im.UNKNOWN)


def test_words_that_say_nothing_agree_with_nothing():
    facts = im.of_shot(scene("바람이 분다.", "정적."), "SH1", KO)
    assert facts and {f["status"] for f in facts} == {im.UNKNOWN}


# --- a report only -----------------------------------------------------------------------------------------------------------


def test_the_report_counts_and_changes_nothing():
    doc = scene(composition="화면 오른쪽에 미나가 서고, 왼쪽에 준호가 선다.")
    before = copy.deepcopy(doc)
    made = im.report(doc, KO)
    assert doc == before
    assert (made["counts"]["shots"], made["counts"]["shotsThatDiffer"], made["counts"][im.DIFFER]) == (1, 1, 2)
    assert made["unread"] == ["SH2"], "a shot without words is listed, not passed over"
