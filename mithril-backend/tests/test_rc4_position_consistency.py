"""When two values that differ are one moment and when they are not (the fixes of the consistency audit, 2026-12-24): an action under
way, what "fallen" says, who passes a door, what an older staging could not record; and that a real contradiction stays one. Invented
stories. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2
from app.core import rc4_direction_positions as pos
from app.core import rc4_direction_rewrite as rewrite
from app.core import rc4_intent_mismatch as im
from app.core import rc4_position_names as names
from app.core import rc4_position_review as pr
from app.core import rc4_scene_restage as restage
from tests.rc4_e1_support import ev
from tests.test_rc4_direction_positions import PLAN, SCRIPT_OF, compared, person, said
from tests.test_rc4_intent_mismatch import ENTRY, HALL, STREET, scene
from tests.test_rc4_position_names import room
from tests.test_rc4_position_review import RUN, answer, made
from tests.test_rc4_shot_agreement import BOTH, JUN, MINA

NOW = {"timing": "under_way"}


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def start(told, what, who=MINA, *, doors=(), timed=True, **staged):
    return compared(said([person(who, **told)] if told else [], doors=doors), timed=timed, **staged)[(what, im.START, who)]


# --- an action under way ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("verb,staged,fits,not_that", [("sit", "standing", ("standing", "sitting"), "lying"), ("stand", "lying", ("lying", "standing"), "kneeling"),
                                                       ("kneel", "standing", ("standing", "kneeling"), "lying")])
def test_a_posture_on_its_way_is_the_one_before_and_the_one_after_and_no_other(verb, staged, fits, not_that):
    scene = {"postures": {MINA: staged}, "events": [ev(verb, MINA, **NOW)]}
    assert {start({"posture": p}, im.POSTURE, **scene) for p in fits} == {im.AGREE}
    assert start({"posture": not_that}, im.POSTURE, **scene) == im.DIFFER


@pytest.mark.parametrize("event", [ev("sit", MINA), ev("sit", MINA, timing="unclear"), ev("sit", JUN, **NOW)])
def test_later_in_the_shot_unclear_or_somebody_else_excuses_nothing(event):
    assert start({"posture": "sitting"}, im.POSTURE, events=[event]) == im.DIFFER


def test_an_older_staging_has_no_time_for_an_action_so_it_excuses_nothing():
    assert start({"posture": "sitting"}, im.POSTURE, timed=False, events=[ev("sit", MINA, **NOW)]) == im.DIFFER


def test_an_action_the_engine_did_not_apply_excuses_nothing():
    doc = made(said([person(MINA, posture="sitting")]), timed=True, events=[ev("sit", MINA, **NOW)])
    assert pr.review(doc, RUN)["questions"] == []
    entry = doc["sceneGraphs"]["S1"]
    entry["stateValidation"] = {"reviewItems": [{"kind": "event", "shot": "SH1", "eventIndex": 0, "open": True}]}
    assert [q["what"] for q in pr.review(doc, RUN)["questions"]] == [pr.POSTURE]


def test_an_action_under_way_says_nothing_of_the_end():
    got = compared(said([person(MINA)], [person(MINA, first=False, posture="standing")]), timed=True, events=[ev("sit", MINA, **NOW)])
    assert got[(im.POSTURE, im.END, MINA)] == im.DIFFER


@pytest.mark.parametrize("told", ["closed", "ajar", "open", "moving"])
def test_a_door_being_opened_is_still_shut_and_already_open(told):
    opening = [ev("open", MINA, target="front_door", **NOW)]
    assert start(None, im.DOOR, "front_door", doors=[("front_door", told)], events=opening) == im.AGREE
    if told in ("ajar", "open"):
        assert start(None, im.DOOR, "front_door", doors=[("front_door", told)], events=[ev("open", MINA, target="front_door")]) == im.DIFFER


def test_who_is_just_coming_in_is_seen_and_who_comes_in_later_is_not():
    coming = {"absent": (JUN,), "door": "open"}
    now = compared(said([person(JUN)]), timed=True, events=[ev("enter", JUN, to=HALL, **NOW)], **coming)
    assert (now[(im.IN_PICTURE, im.START, JUN)], now[(im.PRESENT, im.START, JUN)]) == (im.AGREE, im.AGREE)
    late = compared(said([person(JUN)]), timed=True, events=[ev("enter", JUN, to=HALL)], **coming)
    assert late[(im.IN_PICTURE, im.START, JUN)] == im.DIFFER
    nowhere = compared(said([person(JUN)]), timed=True, in_frame=BOTH[:1], events=[ev("enter", JUN, to=HALL, **NOW)], **coming)
    assert nowhere[(im.IN_PICTURE, im.START, JUN)] == im.DIFFER, "the picture leaves him out altogether"


def test_who_steps_through_a_door_is_in_its_doorway_and_in_both_rooms():
    crossing = {"door": "open", "events": [ev("cross", MINA, target="front_door", to=HALL, **NOW)]}
    assert start({"doorway": "front_door"}, im.PLACE, **crossing) == im.AGREE
    assert start({"place": "복도"}, im.PLACE, **crossing) == im.DIFFER, "by its words alone nothing says that is where they go"
    planned = compared(said([person(MINA, place="hall")]), PLAN, timed=True, **crossing)
    assert planned[(im.PLACE, im.START, MINA)] == im.AGREE
    later = {"door": "open", "events": [ev("cross", MINA, target="front_door", to=HALL)]}
    assert start({"doorway": "front_door"}, im.PLACE, **later) == im.DIFFER
    assert start({"place": "복도"}, im.PLACE, **later) == im.DIFFER


# --- what a word says and does not say ------------------------------------------------------------------------------------------------


def test_fallen_says_how_somebody_got_down_and_never_that_they_stand():
    down = {"postures": {MINA: "fallen"}}
    assert {start({"posture": p}, im.POSTURE, **down) for p in ("sitting", "kneeling", "lying")} == {im.AGREE}
    assert start({"posture": "standing"}, im.POSTURE, **down) == im.DIFFER
    assert start({"posture": "sitting"}, im.POSTURE, postures={MINA: "lying"}) == im.DIFFER, "lying is a posture of its own"


def test_the_doorway_an_older_staging_could_not_record_is_not_known_and_elsewhere_is_a_difference():
    assert start({"doorway": "front_door"}, im.PLACE, timed=False) == im.UNKNOWN
    assert start({"doorway": "front_door"}, im.PLACE) == im.DIFFER, "this one was asked for doorways and has her beside it"


@pytest.mark.parametrize("timed", [True, False])
def test_who_walks_about_in_the_room_is_there(timed):
    """The exception for somebody passing hid whoever took a step."""
    got = compared(said([person(MINA, here=False, seen=None)], [person(MINA, first=False)]), timed=timed, events=[ev("move", MINA, to=ENTRY)])
    assert got[(im.PRESENT, im.START, MINA)] == im.DIFFER
    through = compared(said([person(MINA, here=False, seen=None)], [person(MINA, first=False)]), timed=timed, door="open",
                       events=[ev("cross", MINA, target="front_door", to=HALL)])
    assert through[(im.PRESENT, im.START, MINA)] == im.UNKNOWN, "told as somebody who comes in, staged as somebody who walks through"


def test_outside_is_no_way_out_where_the_scene_is_played_outside():
    """Everybody staged in the street was "perhaps on the way in" there, so nobody missing in the street was ever noticed."""
    gone = said([person(MINA)], [person(JUN, first=False, here=False)])
    assert compared(gone, timed=True)[(im.PRESENT, im.END, JUN)] == im.UNKNOWN, "he waits out in the corridor"
    just = compared(said([person(JUN)], [person(JUN, first=False, here=False)]), timed=True)
    assert just[(im.PRESENT, im.END, JUN)] == im.DIFFER, "he was there before, and stands where he stood"
    with_her = compared(said([person(MINA), person(JUN, here=False, seen=None)]), timed=True, events=(), zone_of={MINA: HALL})
    assert with_her[(im.PRESENT, im.START, JUN)] == im.DIFFER, "she is there, and he beside her"


def test_every_fact_that_is_not_decided_says_why():
    positions = said([person(MINA, side="center", place="다락", posture="기댐"), person(JUN, seen="later")], doors=[("욕실 문", "open"), ("front_door", "moving")])
    doc = made(positions, timed=True)
    facts = im.of_shot(doc, "SH1")
    assert all(f.get("why") for f in facts if f["status"] == im.UNKNOWN)
    whys = {(f["what"], f["who"]): f["why"] for f in facts if f["status"] == im.UNKNOWN and f["when"] == im.START}
    assert whys[(im.SIDE, MINA)] == im.NEAR and whys[(im.PLACE, MINA)] == im.NAME and whys[(im.IN_PICTURE, JUN)] == im.WHEN_SEEN
    assert whys[(im.DOOR, "front_door")] == im.MOVING and whys[(im.POSTURE, MINA)] == im.OWN_WORDS


# --- one cause, one question ----------------------------------------------------------------------------------------------------------


SWAPPED = [person(MINA, side="right"), person(JUN, side="left")]


def groups(doc):
    out = {}
    for q in pr.review(doc, RUN)["questions"]:
        out.setdefault(q["group"], []).append((q["shotId"], q["what"], q["who"]))
    return list(out.values())


def test_two_people_on_each_others_side_are_one_cause_also_in_a_later_shot():
    doc = made(said(SWAPPED), said(SWAPPED))
    assert [len(g) for g in groups(doc)] == [4]
    assert pr.review(doc, RUN)["holding"] == 1 and pr.refusal(doc)[1].startswith("1 question") and len(pr.refusal(doc)[2]) == 1


def test_two_rules_that_share_a_question_do_not_join_what_has_nothing_to_do_with_each_other():
    """Found in review: Jun missing from one picture and Mina's distance in another were one question."""
    doc = made(said([person(MINA, side="right"), person(JUN, seen="no")]), said([person(MINA, side="right", depth="back"), person(JUN, side="left")]))
    found = groups(doc)
    assert sorted(map(len, found)) == [1, 1, 2]
    for group in found:
        assert len({who for _, _, who in group}) == 1 or {what for _, what, _ in group} == {pr.SIDE}


def test_a_door_and_who_stands_in_it_are_one_cause_and_another_thing_is_not():
    doc = made(said([person(MINA, doorway="front_door"), person(JUN, posture="sitting")], doors=[("front_door", "open")]), timed=True)
    assert sorted(len(g) for g in groups(doc)) == [1, 2]
    assert pr.review(doc, RUN)["holding"] == 2


def test_each_question_of_a_group_still_holds_until_it_is_answered():
    doc = made(said(SWAPPED))
    first, second = pr.review(doc, RUN)["questions"]
    after = {**doc, **answer(doc, first, "both_fit")[1]}
    assert pr.review(after, RUN)["holding"] == 1 and pr.refusal(after)[2] == [second["id"]]
    done = {**after, **answer(after, second, "both_fit", decision_id="d2")[1]}
    assert pr.refusal(done) is None


def test_the_side_that_stands_alone_is_named_only_when_both_say_so_beside_it():
    def alone(before, after):
        nearby = [{"at": at, "said": s, "value": v} for at, two in (("before", before), ("after", after)) if two for s, v in [two]]
        return pr._out_of_line({"what": pr.SIDE, "direction": {"value": "right"}, "staging": {"value": "left"}, "nearby": nearby})
    here, there = ("left", "left"), ("right", "right")
    assert (alone(here, here), alone(there, there)) == (pr.DIRECTION, pr.STAGING)
    for two in ((None, here), (here, None), (here, there), (here, ("center", "left")), (here, (None, "left")), (None, None)):
        assert alone(*two) is None, "it is not so on both sides of it"
    q = pr.review(made(said([person(MINA, side="right")]), said([person(MINA, side="left")])), RUN)["questions"][0]
    assert q["outOfLine"] is None and [(n["said"], n["value"]) for n in q["nearby"]] == [("left", "left")]
    silent = made(said([person(MINA, side="right")]))
    assert pr.review(silent, RUN)["questions"][0]["outOfLine"] is None
    picture = made(said([person(MINA, seen="no")]), said([person(MINA)]))
    assert pr.review(picture, RUN)["questions"][0]["outOfLine"] is None, "who is in the picture is chosen for each picture"


# --- out of the picture, not gone -------------------------------------------------------------------------------------------------


GONE = {"first": False, "here": False}


def off(own=None, then=None, events=(), second=(), kind=None, timed=True, door="closed"):
    """Mina told gone at the end of the first shot, and there again (``then``) in the first picture of the second."""
    told = said([person(MINA, **(own or {}))], [person(MINA, **GONE), person(JUN, first=False)]), said([person(MINA, **(then or {}))])
    doc = made(*told, timed=timed, events=list(events), door=door)
    if second:
        doc["sceneGraphs"] = scene(timed=timed, events=list(events), second=list(second))["sceneGraphs"]
    if kind:
        doc["sceneGraphs"]["S1"]["graph"]["scene"]["shots"][1]["transition_in"] = {"kind": kind, "reason": "x"}
    return doc


def of_the_end(doc):
    got = pr.review(doc, RUN)
    return ([q["what"] for q in got["questions"] if q["who"] == MINA and {"shotId": "SH1", "when": "end"} in q["moments"]],
            [x["why"] for x in got["unchecked"] if x["who"] == [MINA] and x["shots"] == ["SH1"]])


@pytest.mark.parametrize("kind", [None, "cut_in", "match_on_action", "continuous"])
def test_who_is_there_again_in_the_next_picture_is_asked_where_and_not_whether(kind):
    doc = off(kind=kind)
    (q,) = pr.review(doc, RUN)["questions"]
    assert (q["what"], q["when"], q["shotId"], q["who"], q["outOfSight"]) == (pr.PLACE, "end", "SH1", MINA, True)
    assert q["direction"]["value"] is None and q["staging"]["value"]["zone"] == ENTRY
    assert {o["value"]["zone"]: o["targets"] for o in q["options"]} == {ENTRY: [pr.DIRECTION]}
    assert pr.targets(q, pr.VALUE, next(c for c in q["choices"] if c["zone"] == HALL)) == [pr.STAGING, pr.DIRECTION]
    assert pr.refusal(doc)[0] == pr.REFUSED, "it holds the approval as before"


@pytest.mark.parametrize("more", [
    {"kind": "time_skip"}, {"kind": "scene_change"}, {"kind": "dream_enter"}, {"kind": "dream_exit"}, {"then": {"here": False, "seen": "no"}}, {"then": {"here": None}},
    {"then": {"doorway": "front_door"}}, {"then": {"seen": "later"}}, {"own": {"here": False, "seen": "no"}}, {"own": {"here": None}}])
def test_who_may_have_left_and_come_back_is_still_asked_whether_they_are_there(more):
    assert of_the_end(off(**more))[0] == [pr.PRESENT]


def test_the_last_shot_and_a_next_shot_without_data_or_without_them_leave_it_as_it_was():
    alone = off()
    del alone["directionPositions"]["shots"]["SH2"]
    assert of_the_end(alone)[0] == [pr.PRESENT]
    assert of_the_end(made(said([person(MINA)], [person(MINA, **GONE)]), said([person(JUN)]), timed=True))[0] == [pr.PRESENT]
    last = made(said(), said([person(MINA)], [person(MINA, **GONE)]), timed=True)
    assert [(q["shotId"], q["what"]) for q in pr.review(last, RUN)["questions"]] == [("SH2", pr.PRESENT)]


def test_who_staging_has_walk_off_too_is_listed_and_not_asked():
    walks = ev("move", MINA, to=HALL)
    assert of_the_end(off(events=[walks])) == ([], [im.OUT_OF_SIGHT])
    assert of_the_end(off(second=[{**walks, **NOW}])) == ([], [im.OUT_OF_SIGHT]), "on their way as the next picture begins"
    for second in ([walks], [{**walks, "timing": "before"}], [{**ev("move", JUN, to=ENTRY), **NOW}], [ev("turn", MINA, target=JUN, **NOW)]):
        assert of_the_end(off(second=second))[0] == [pr.PLACE], second
    assert of_the_end(off(second=[{**walks, **NOW}], timed=False))[0] == [pr.PLACE], "an older staging has no time for an action"


@pytest.mark.parametrize("told", [
    said([person(MINA, doorway="front_door")], doors=[("front_door", "closed")]),
    said([person(MINA, doorway="front_door"), person(MINA, doorway="back_door")])])
def test_who_is_told_in_a_doorway_next_that_was_set_aside_may_be_coming_back(told):
    doc = off()
    doc[pos.KEY] = pos.rewritten(doc[pos.KEY], doc["direction"], {"SH2": told}, SCRIPT_OF)
    assert doc[pos.KEY]["dropped"] and of_the_end(doc)[0] == [pr.PRESENT]


def test_a_doorway_the_place_plan_does_not_know_is_one_too():
    doc = made(said([person(MINA, place="flat")], [person(MINA, **GONE)]), said([person(MINA, place="flat", doorway="back_door")]), PLAN, timed=True)
    assert doc[pos.KEY]["dropped"] and of_the_end(doc)[0] == [pr.PRESENT]
    assert of_the_end(made(said([person(MINA, place="flat")], [person(MINA, **GONE)]), said([person(MINA, place="flat")]), PLAN, timed=True))[0] == [pr.PLACE]


def test_a_step_on_the_spot_or_a_walk_to_a_seat_is_no_walking_off():
    assert of_the_end(off(second=[ev("move", MINA, to=ENTRY, **NOW)]))[0] == [pr.PLACE]
    seated = [ev("move", MINA, to=HALL), ev("sit", MINA)]
    assert of_the_end(off(events=seated))[0] == [pr.PLACE]


def test_a_walk_the_engine_did_not_apply_is_no_walk():
    doc = off(second=[ev("move", MINA, to=HALL, **NOW)])
    doc["sceneGraphs"]["S1"]["stateValidation"] = {"reviewItems": [{"kind": "event", "shot": "SH2", "eventIndex": 0, "open": True}]}
    assert of_the_end(doc)[0] == [pr.PLACE]


def test_who_staging_has_gone_too_agrees_as_before():
    assert of_the_end(off(events=[ev("disappear", MINA)])) == ([], [])


def test_the_place_somebody_picks_is_looked_up_in_the_staging_made_again():
    doc = off()
    (q,) = pr.review(doc, RUN)["questions"]
    spot = next(c for c in q["choices"] if c["zone"] == HALL)
    kept, fields = answer(doc, q, value=spot, target=pr.STAGING)
    (c,) = restage.corrections({**doc, **fields}, RUN, "S1")
    assert kept["question"]["outOfSight"] and c["value"] == spot

    def held(after):
        return restage._held(after, c, pr._Scene(after["sceneGraphs"]["S1"]["graph"]))[0]
    assert held(off(events=[ev("move", MINA, to=HALL)])) == restage.MET
    assert held(doc) == restage.NOT_MET


def test_a_question_is_settled_once_the_staging_has_the_place_that_was_picked():
    """Also where the staging has them get there without a walk in the shot: a doorway beside where they are."""
    doc = off(door="open")
    (q,) = pr.review(doc, RUN)["questions"]
    spot = next(c for c in q["choices"] if c["doorway"] == "front_door")
    tips = answer(doc, q, value=spot, target=pr.STAGING)[1]
    (c,) = restage.corrections({**doc, **tips}, RUN, "S1")
    after = off(door="open", events=[ev("move", MINA, to=ENTRY, target="front_door", doorway="front_door")])
    assert restage._held(after, c, pr._Scene(after["sceneGraphs"]["S1"]["graph"]))[0] == restage.MET
    (now,) = pr.review({**after, **tips}, RUN)["questions"]
    assert (now["outOfSight"], now["state"], now["holds"]) == (True, pr.SETTLED, False) and pr.refusal({**after, **tips}) is None
    other = next(c for c in q["choices"] if c["zone"] == HALL)
    tips = answer(doc, q, value=other, target=pr.STAGING)[1]
    assert pr.review({**after, **tips}, RUN)["questions"][0]["state"] == pr.OUTDATED, "not where it was picked"


@pytest.mark.parametrize("place,result", [("", rewrite.NOT_MET), ("hall", rewrite.NOT_MET), ("flat", rewrite.MET)])
def test_the_staged_place_can_be_told_by_directions_words_instead(place, result):
    doc = off()
    (q,) = pr.review(doc, RUN)["questions"]
    tips = answer(doc, q, value=q["staging"]["value"], target=pr.DIRECTION)[1]
    (c,) = rewrite.corrections({**doc, **tips}, RUN, "S1")
    told = said([person(MINA)], [person(MINA, first=False, place=place or None, here=bool(place))])
    data = pos.rewritten(doc[pos.KEY], doc["direction"], {"SH1": told}, SCRIPT_OF)["shots"]["SH1"]
    assert rewrite._held_at(c, {**data, "plan": {"rooms": {ENTRY: "flat", HALL: "hall"}, "names": {}, "doors": {}}}, pr._Scene(doc["sceneGraphs"]["S1"]["graph"]), "end") == result


# --- what was not checked -----------------------------------------------------------------------------------------------------------------


def test_what_could_not_be_decided_is_listed_once_and_holds_nothing():
    positions = said([person(MINA, place="다락"), person(JUN, place="다락")], [person(MINA, first=False, place="다락")], doors=[("욕실 문", "open")])
    doc = made(positions, positions, timed=True)
    got = pr.review(doc, RUN)
    names = {(x["what"], x["name"]): x for x in got["unchecked"] if x["why"] == im.NAME}
    assert names[(im.PLACE, "다락")]["shots"] == ["SH1", "SH2"] and names[(im.PLACE, "다락")]["who"] == [MINA, JUN]
    assert len(names) == len([x for x in got["unchecked"] if x["why"] == im.NAME]), "each name once"
    assert got["questions"] == [] and pr.refusal(doc) is None


@pytest.mark.parametrize("told,events,status", [
    ({}, [ev("exit", MINA, target="front_door", to=HALL)], im.UNKNOWN), ({"posture": "sitting"}, [ev("exit", MINA, target="front_door", to=HALL)], im.DIFFER),
    ({}, [ev("disappear", MINA)], im.DIFFER), ({"doorway": "front_door"}, [ev("exit", MINA, target="front_door", to=HALL)], im.UNKNOWN),
    ({"place": "복도"}, [ev("exit", MINA, target="front_door", to=HALL)], im.UNKNOWN)])
def test_told_there_at_the_end_and_staged_gone_is_passing_only_on_their_feet_through_a_door(told, events, status):
    facts = compared(said([person(MINA)], [person(MINA, first=False, **told)]), timed=True, events=events)
    assert facts[(im.PRESENT, im.END, MINA)] == status


def test_an_exit_that_names_no_door_is_in_no_doorway_for_sure_where_there_are_two():
    begun = im._begun({"events": [ev("exit", MINA, **NOW)]}, {MINA: {"zone": ENTRY}},
                      {k: {"opening_id": k, "description": d, "between": [ENTRY, HALL]} for k, d in (("front_door", "Front door"), ("bath_door", "Bathroom door"))},
                      frozenset())
    assert begun[(im._ONE_OF, MINA)] == {"front_door", "bath_door"}
    assert (im.rc3_first_picture.DOORWAY, MINA) not in begun


def test_a_posture_in_other_words_and_a_door_told_two_ways_are_listed_and_never_guessed():
    doc = made(said([person(MINA, posture="쪼그려 앉음")], doors=[("front_door", "open"), ("현관문", "closed")]), timed=True)
    got = pr.review(doc, RUN)
    assert got["questions"] == [] and [(x["what"], x["why"], x["said"], x["staging"]) for x in got["unchecked"]] == [
        (im.POSTURE, im.OWN_WORDS, "쪼그려 앉음", "standing"), (im.DOOR, im.TWICE, None, "closed")]
    assert got["unchecked"][0]["who"] == [MINA] and got["unchecked"][1]["label"] == "Front door"


def test_a_step_apart_and_seen_from_when_on_are_listed_too():
    got = pr.review(made(said([person(MINA, side="center"), person(JUN, seen="later")]), timed=True), RUN)
    assert got["questions"] == [] and {(x["what"], x["why"], x["said"], x["staging"]) for x in got["unchecked"]} == {
        (im.SIDE, im.NEAR, "center", "left"), (im.IN_PICTURE, im.WHEN_SEEN, "later", "yes")}


def test_where_somebody_is_without_whether_they_are_there_is_listed():
    got = pr.review(made(said([person(MINA, here=None, seen=None, posture="lying")]), timed=True), RUN)
    assert got["questions"] == [] and [(x["why"], x["who"]) for x in got["unchecked"]] == [(im.HALF_TOLD, [MINA])]


@pytest.mark.parametrize("told,of", [
    (said([person(MINA, here=False)]), [MINA]), (said([person(MINA, posture="sitting"), person(MINA, posture="lying")]), [MINA]),
    (said([person(MINA, doorway="현관문")], doors=[("현관문", "closed")]), [MINA]), (said([person(MINA)], doors=[("현관문", "closed"), ("현관문", "open")]), [])])
def test_what_was_set_aside_of_directions_own_data_is_listed(told, of):
    got = [x for x in pr.review(made(told, timed=True), RUN)["unchecked"] if x["why"] == pr.SET_ASIDE]
    assert [(x["who"], x["label"]) for x in got] == [(of, "" if of else "현관문")]


def test_a_doorway_nobody_can_tie_to_a_door_is_listed_with_the_room_it_is_told_from():
    got = pr.review(made(said([person(MINA, doorway="욕실 문", place="복도")]), timed=True), RUN)
    assert [x["name"] for x in got["unchecked"] if x["why"] == im.NAME] == ["욕실 문, 복도"]


def test_a_door_of_the_plan_the_staging_does_not_list_is_listed_by_its_name():
    plan = {"L1": {**PLAN["L1"], "openings": [*PLAN["L1"]["openings"], {"openingId": "bath_door", "label": "Bathroom door"}]}}
    got = pr.review(made(said([person(MINA)], doors=[("bath_door", "open")]), plan=plan, timed=True), RUN)
    assert [x["name"] for x in got["unchecked"] if x["what"] == im.DOOR] == ["Bathroom door"]


def test_what_nobody_told_is_not_listed():
    assert pr.review(made(said([person(MINA)]), timed=True), RUN)["unchecked"] == []


def test_the_comparison_changes_nothing_it_reads():
    doc = made(said(SWAPPED), said(SWAPPED), timed=True)
    before = copy.deepcopy(doc)
    pr.review(doc, RUN)
    assert doc == before


# --- one place, one name (the page trial of 2026-12-28) -----------------------------------------------------------------------------


def _where(doc):
    return next(q for q in pr.review(doc, RUN)["questions"] if (q["what"], q["who"]) == (pr.PLACE, MINA))


def _linked(*answers, zones=None):
    """Mina told in the attic at the end, staged inside the flat; ``answers``: what staging said the names are."""
    doc = made(said([person(MINA, place="거실")], [person(MINA, first=False, place="다락")]), said([person(MINA, place="다락")]), timed=True)
    doc["sceneGraphs"] = scene(timed=True, second=[ev("move", MINA, to=HALL, timing="before")])["sceneGraphs"]
    entry = doc["sceneGraphs"]["S1"]
    for z in entry["graph"]["scene"]["geography"]["zones"]:
        z["description"] = (zones or {}).get(z["zone_id"], z["description"])
    entry[names.KEY] = names.links(list(answers), names.asked(doc[pos.KEY], doc["direction"])["S1"], entry["graph"])
    return doc


def test_a_name_that_is_one_spot_is_that_spot_and_offered_once():
    q = _where(_linked(room("다락", HALL), room("거실", ENTRY)))
    assert (q["when"], q["direction"]["value"]["zone"], q["staging"]["value"]["zone"]) == ("end", HALL, ENTRY)
    assert [(o["value"]["zone"], o["from"], o["targets"]) for o in q["options"]] == [
        (HALL, ["direction", "after"], [pr.STAGING, pr.DIRECTION]), (ENTRY, ["staging", "before"], [pr.DIRECTION])]
    assert len(q["choices"]) == len({(c["zone"], c["doorway"]) for c in q["choices"]}), "and in the list it is that same place"


@pytest.mark.parametrize("answers", [(), (room("다락", HALL, STREET),)])
def test_a_name_of_several_spots_or_of_none_stays_a_name(answers):
    doc = _linked(*answers)
    found = [q for q in pr.review(doc, RUN)["questions"] if q["what"] == pr.PLACE]
    assert all(q["direction"]["value"] == {"zone": None, "doorway": None, "label": "다락"} for q in found) and (found or not answers)
    assert not [x for x in pr._called_here(doc, doc["sceneGraphs"]["S1"]["graph"]).values() if x[0] == "다락"]


LONG = "The dim, low attic under the roof with old trunks, a broken cot and a round window over the yard"


def test_the_page_calls_a_spot_by_the_storys_name_or_by_the_first_words():
    doc = _linked(room("다락", HALL), zones={HALL: LONG, STREET: LONG.replace("attic", "cellar")})
    review = pr.review(doc, RUN)
    seen = pr.in_short(review, doc)
    q = next(q for q in seen["questions"] if (q["what"], q["who"]) == (pr.PLACE, MINA))
    assert q["direction"]["value"] == {"zone": HALL, "doorway": None, "label": LONG, "shown": "다락", "named": True}
    street = next(c for c in q["choices"] if c["zone"] == STREET)
    assert (street["shown"], street["named"], street["label"]) == ("The dim, low cellar under the roof", False, LONG.replace("attic", "cellar"))
    assert "shown" not in q["staging"]["value"], "a short description is shown as it is"
    assert "shown" not in str(review), "what is compared, kept and sent to a model is not touched"
    kept, fields = answer(doc, q, value=q["direction"]["value"], target=pr.STAGING)
    assert kept["value"] == {"zone": HALL, "doorway": None, "label": LONG}
    assert pr.in_short(pr.review({**doc, **fields}, RUN), doc)["questions"][0]["decision"]["value"]["shown"] == "다락"


def test_two_spots_are_never_called_the_same():
    doc = _linked(zones={HALL: LONG, STREET: LONG.replace("a round window over the yard", "a hatch")})
    assert pr._called_here(doc, doc["sceneGraphs"]["S1"]["graph"]) == {}


def test_a_scene_nobody_can_read_is_shown_as_it_was_written():
    doc = _linked(room("다락", HALL))
    review = pr.review(doc, RUN)
    assert pr.in_short(review, {**doc, "sceneGraphs": {"S1": {"graph": {"scene": {"shots": [{}]}}}}}) == review


def _twice(doc, links):
    """The same scene once more as S2, where staging said ``links`` of the names."""
    doc = copy.deepcopy(doc)
    again = copy.deepcopy(doc["sceneGraphs"]["S1"])
    again["graph"]["scene"]["scene_id"] = "S2"
    for s in again["graph"]["scene"]["shots"]:
        s["shot_id"] += "b"
    again[names.KEY] = {**again[names.KEY], names.ROOMS: links}
    doc["sceneGraphs"]["S2"] = again
    doc["direction"]["shots"] += [{**copy.deepcopy(s), "shot_id": s["shot_id"] + "b", "scene_id": "S2"} for s in doc["direction"]["shots"]]
    kept = doc[pos.KEY]["shots"]
    kept.update({f"{k}b": copy.deepcopy(v) for k, v in list(kept.items())})
    return doc


def test_a_name_holds_in_its_own_scene_only():
    doc = _twice(_linked(room("다락", HALL), room("거실", ENTRY)), {"다락": [HALL, STREET]})
    shown = {}
    for q in pr.in_short(pr.review(doc, RUN), doc)["questions"]:
        if q["what"] == pr.PLACE:
            shown.setdefault(q["sceneId"], {}).update({c["zone"]: c.get("shown") or c["label"] for c in [q["staging"]["value"], q["direction"]["value"], *q["choices"]]})
    assert shown["S1"][HALL] == "다락"
    assert "다락" not in [v for zone, v in shown["S2"].items() if zone], "there it is one of two spots, and no spot is called so"


def test_a_place_nobody_could_compare_keeps_the_word_direction_has_for_it():
    plan = {"L1": {**PLAN["L1"], "rooms": [{"roomId": "flat", "label": "Flat"}, {"roomId": "hall", "label": "Corridor"}], "zones": [{"zoneId": HALL, "room": "hall"}]}}
    doc = made(said([person(MINA, place="hall")]), plan=plan)
    assert [x["name"] for x in pr.in_short(pr.review(doc, RUN), doc)["unchecked"] if x["why"] == im.NAME] == ["Corridor"]
    plan["L1"]["rooms"], plan["L1"]["zones"] = [{"roomId": "flat", "label": "Flat"}, {"roomId": "back_hall"}], [{"zoneId": HALL, "room": "back_hall"}]
    doc = made(said([person(MINA, place="back_hall")]), plan=plan)
    assert [x["name"] for x in pr.review(doc, RUN)["unchecked"] if x["why"] == im.NAME] == ["back hall"], "and never an ID"


def test_the_model_is_told_the_closest_name_of_a_spot():
    doc = _linked(room("다락", HALL), room("거실", ENTRY))
    doc["sceneGraphs"]["S1"][names.KEY][names.ROOMS] = {"거실": [ENTRY, HALL], "다락": [HALL]}
    here = pr._Scene(doc["sceneGraphs"]["S1"]["graph"], names.of_graph(doc, doc["sceneGraphs"]["S1"]["graph"]))
    assert rewrite._called(here.place(HALL), here, None).startswith("in the room 다락")


def test_the_route_takes_a_place_as_it_is_kept_and_not_as_the_page_shows_it():
    from pydantic import ValidationError

    from app.api.routes.rc3_approvals import Rc4PositionDecisionRequest as Request

    doc = _linked(room("다락", HALL))
    fields = {k: (1 if f.annotation is int else "x") for k, f in Request.model_fields.items() if f.is_required()} | {"choice": "value"}
    value = next(q for q in pr.in_short(pr.review(doc, RUN), doc)["questions"] if q["what"] == pr.PLACE)["direction"]["value"]
    assert Request(**fields, value={k: value[k] for k in ("zone", "doorway", "label")}).value["zone"] == HALL
    with pytest.raises(ValidationError):
        Request(**fields, value=value)
