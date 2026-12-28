"""The questions a person is asked where Direction and the staging place somebody differently (spatial ownership, stage 4A).
Invented stories. Offline and $0."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as routes
from app.config import get_settings
from app.core import rc3_first_picture, rc3_workflow
from app.core import rc3_scene_graph as sg
from app.core import rc4_direction_positions as pos
from app.core import rc4_position_review as pr
from app.core import rc4_staging_versions as versions
from tests.test_rc4_direction_positions import PLAN, SCRIPT_OF, person, said
from tests.test_rc4_intent_mismatch import ENTRY, HALL, scene
from tests.test_rc4_shot_agreement import BOTH, JUN, MINA

SWITCH = "rc4_position_review_enabled"
RUN = {"storyPack": {"entities": [{"entity_id": MINA, "display_name": "미나"}, {"entity_id": JUN, "display_name": "준호"}]},
       "script": {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B1", "text": "미나가 문을 연다.", "actor_refs": [MINA]},
                                                          {"beat_id": "B2", "text": "비가 온다.", "actor_refs": []}]}]}}


@pytest.fixture(autouse=True)
def as_the_api(monkeypatch):
    """The API process registers no reader for a stamped scene."""
    monkeypatch.setattr(sg, "_V2_READERS", {})


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, True)


def made(first, second=None, plan=None, **staged):
    """A ready Direction of two shots with its positions as data."""
    doc = scene(entry="미나가 거실에 서 있다. 준호는 복도에 있다. 현관문은 닫혀 있다.", exit_state="미나가 그대로 서 있다.", **staged)
    for shot in doc["direction"]["shots"]:
        shot |= {"scene_id": "S1", "primary_beat_ids": ["B1", "B2"], "entry_state": shot.get("entry_state") or "미나와 준호가 있다."}
    doc[pos.KEY] = pos.record(doc["direction"], [first, second or said()], SCRIPT_OF, plan)
    return {**doc, "status": "ready", "checkErrors": []}


def only(doc, run=RUN):
    (question,) = pr.review(doc, run)["questions"]
    return question


def answer(doc, question, choice="value", **more):
    more = {"supersedes": (question.get("decision") or {}).get("decisionId"), "decision_id": "d1", "basis": question["basis"], **more}
    return pr.decided(doc, item=question["id"], direction_digest="d", choice=choice, by={"uid": "u"}, at="2026-12-24T00:00:00Z",
                      run=RUN, **more)


def answered(doc, question, choice="value", **more):
    return {**doc, **answer(doc, question, choice, **more)[1]}


# --- the questions ----------------------------------------------------------------------------------------------------------


def test_what_agrees_or_is_not_told_asks_nothing():
    doc = made(said([person(MINA, side="left", posture="standing"), person(JUN)], doors=[("front_door", "closed")]))
    got = pr.review(doc, RUN)
    assert got["questions"] == [] and got["holding"] == 0 and got["compared"] == ["SH1", "SH2"] and got["notCompared"] == []


def test_a_direction_without_data_is_not_compared_by_its_sentences():
    doc = scene(entry="미나가 바닥에 누워 있다. 현관문은 활짝 열려 있다.")
    got = pr.review(doc, RUN)
    assert got["questions"] == [] and got["notCompared"] == ["SH1", "SH2"]


def test_a_question_says_who_told_what_and_shows_the_script():
    q = only(made(said([person(MINA, posture="sitting")])))
    assert (q["shotId"], q["when"], q["what"], q["who"], q["category"]) == ("SH1", "start", pr.POSTURE, MINA, "conflict")
    assert q["direction"] == {"value": "sitting", "words": ["미나가 거실에 서 있다."]} and q["staging"] == {"value": "standing"}
    assert [(o["value"], o["from"]) for o in q["options"]] == [("sitting", ["direction"]), ("standing", ["staging", "after"])]
    assert [o["targets"] for o in q["options"]] == [[pr.STAGING, pr.DIRECTION], [pr.DIRECTION]] and q["label"] == ""
    assert [(line["beatId"], line["names"]) for line in q["script"]] == [("B1", True), ("B2", False)]
    assert (q["state"], q["holds"], q["decision"]) == (pr.OPEN, True, None) and "lying" in q["choices"]


@pytest.mark.parametrize("told,what,value,staged", [
    ({"side": "right"}, pr.SIDE, "right", "left"), ({"seen": "no"}, pr.IN_PICTURE, "no", "yes"),
    ({"seen": "later"}, None, None, None), ({"here": False, "seen": None}, pr.PRESENT, "no", "yes")])
def test_each_kind_is_told_in_the_same_words_on_both_sides(told, what, value, staged):
    doc = made(said([person(MINA, **told)]))
    if what is None:
        assert pr.review(doc)["questions"] == []
        return
    q = only(doc)
    assert (q["what"], q["direction"]["value"], q["staging"]["value"]) == (what, value, staged)
    assert {value, staged} <= set(q["choices"])


def test_a_place_is_a_spot_or_a_doorway():
    q = only(made(said([person(MINA, doorway="front_door")]), timed=True))
    assert q["direction"]["value"] == {"zone": None, "doorway": "front_door", "label": "Front door"}
    assert q["staging"]["value"] == {"zone": ENTRY, "doorway": None, "label": "Inside the flat, by the shoe rack"}
    assert [(c["zone"], c["doorway"]) for c in q["choices"]][-1] == (None, "front_door") and {ENTRY, HALL} <= {c["zone"] for c in q["choices"]}
    named = {"L1": {**PLAN["L1"], "rooms": [{"roomId": "flat", "label": "Flat"}, {"roomId": "hall", "label": "Corridor"}]}}
    room = only(made(said([person(MINA, place="hall")]), plan=named))
    assert room["direction"]["value"] == {"zone": HALL, "doorway": None, "label": "Corridor outside the flat"}, "the room has this one spot"
    unnamed = {"L1": {**PLAN["L1"], "rooms": [{"roomId": "flat"}, {"roomId": "back_hall"}], "zones": [{"zoneId": ENTRY, "room": "flat"}]}}
    assert only(made(said([person(MINA, place="back_hall")]), plan=unnamed))["direction"]["value"]["label"] == "back hall"


def test_a_door_on_its_way_is_never_an_answer():
    q = only(made(said(doors=[("front_door", "open")])))
    assert (q["what"], q["who"], q["direction"]["value"], q["staging"]["value"]) == (pr.DOOR, "front_door", "open", "closed")
    assert q["label"] == "Front door" and q["direction"]["words"] == ["현관문은 닫혀 있다."] and q["choices"] == ["open", "ajar", "closed"]


@pytest.mark.parametrize("states,asked", [(("open", "open"), 1), (("open", "closed"), 0), (("closed", "open"), 0)])
def test_two_names_of_one_door_are_one_door(states, asked):
    """Told twice alike it is one question, that one answer settles; told differently it says nothing."""
    doc = made(said(doors=[("front_door", states[0]), ("현관문", states[1])]))
    got = pr.review(doc)["questions"]
    assert len(got) == asked
    if got:
        assert pr.review(answered(doc, got[0], "both_fit"))["holding"] == 0


def test_a_window_is_no_door():
    openings = [*PLAN["L1"]["openings"], {"openingId": "w1", "label": "Bedroom window"}]
    planned = made(said(doors=[("w1", "open")]), plan={"L1": {**PLAN["L1"], "openings": openings}})
    window = {"opening_id": "w1", "name": "Bedroom window", "from_zone": ENTRY, "to_zone": HALL}
    graph = planned["sceneGraphs"]["S1"]["graph"]
    graph["scene"]["geography"]["openings"].append(window)
    graph["scene"]["entry"]["openings"].append({"opening_id": "w1", "state": "closed"})
    assert pr.review(planned)["questions"] == [] and pr.review(planned)["notCompared"] == []
    for name in ("창문", "the window"):
        assert pr.review(made(said(doors=[(name, "open")])))["questions"] == []


def test_a_person_in_the_doorway_of_a_moving_door_by_another_name():
    doc = made(said([person(MINA, doorway="현관문")], doors=[("front_door", "moving")]))
    assert pr.review(doc)["questions"] == []


def test_one_difference_in_pictures_in_a_row_is_one_question():
    lying = said([person(MINA, posture="lying")], [person(MINA, first=False, posture="lying")])
    q = only(made(lying, lying))
    assert [(m["shotId"], m["when"]) for m in q["moments"]] == [("SH1", "start"), ("SH1", "end"), ("SH2", "start"), ("SH2", "end")]
    apart = made(lying, said([person(MINA, posture="sitting")]))
    assert [(x["shotId"], len(x["moments"])) for x in pr.questions(apart)["questions"]] == [("SH1", 2), ("SH2", 1)]


def test_how_a_picture_is_framed_is_asked_picture_by_picture():
    right = said([person(MINA, side="right")])
    got = pr.questions(made(right, right))["questions"]
    assert [q["shotId"] for q in got] == ["SH1", "SH2"] and [n["shotId"] for n in got[0]["nearby"]] == ["SH2"]


def test_what_staging_could_not_record_is_a_note_and_holds_nothing():
    doc = made(said([person(MINA)]))
    shots = sg._scene(doc["sceneGraphs"]["S1"]["graph"])["shots"]
    shots[0][rc3_first_picture.NOT_STAGED] = [{"entity_id": MINA, "what": "기대어 있다", "why": "x"}]
    got = pr.review(doc)
    assert got["notes"] == [{"shotId": "SH1", "who": MINA, "text": "기대어 있다"}] and got["holding"] == 0


def test_a_scene_nobody_can_read_asks_nothing_and_holds(on, monkeypatch):
    doc = made(said([person(MINA, posture="lying")]))
    monkeypatch.setattr(pr, "_Scene", lambda graph: (_ for _ in ()).throw(ValueError("broken")))
    got = pr.review(doc)
    assert got["questions"] == [] and got["notCompared"] == got["unsure"] == ["SH1", "SH2"]
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        approve(doc, reason="fine")
    assert (refused.value.code, refused.value.errors) == (pr.UNSURE, ["SH1", "SH2"])


# --- the answers ------------------------------------------------------------------------------------------------------------


def test_which_part_may_be_corrected_follows_from_the_answer():
    q = only(made(said([person(MINA, posture="sitting")])))
    assert pr.targets(q, "value", "sitting") == [pr.STAGING, pr.DIRECTION]
    assert pr.targets(q, "value", "standing") == [pr.DIRECTION], "the staging has it already"
    assert pr.targets(q, "value", "lying") == [pr.DIRECTION], "the words come first, the staging follows them"
    assert pr.targets(q, "words") == [pr.STAGING, pr.DIRECTION] and pr.targets(q, "both_fit") == [] == pr.targets(q, "later")


def test_a_chosen_value_waits_for_its_correction_and_still_holds():
    doc = made(said([person(MINA, posture="sitting")]))
    kept, fields = answer(doc, only(doc), value="sitting", target="staging", words="  앉아 있어야 한다 ")
    assert (kept["choice"], kept["value"], kept["target"], kept["words"]) == ("value", "sitting", "staging", "앉아 있어야 한다")
    assert kept["question"]["direction"]["value"] == "sitting" and kept["supersedes"] is None and set(fields) == {pr.FIELD}
    q = only({**doc, **fields})
    assert q["state"] == pr.WAITING and q["holds"] and q["decision"]["decisionId"] == "d1"
    json.dumps([kept, fields])


@pytest.mark.parametrize("choice,more,state,holds", [
    ("later", {}, pr.POSTPONED, True), ("both_fit", {}, pr.SETTLED, False), ("words", {"words": "앉으려는 참", "target": "staging"}, pr.WAITING, True)])
def test_the_other_answers(choice, more, state, holds):
    doc = made(said([person(MINA, posture="sitting")]))
    q = only(answered(doc, only(doc), choice, **more))
    assert (q["state"], q["holds"]) == (state, holds)


@pytest.mark.parametrize("choice,more,code", [
    ("value", {"value": "flying", "target": "staging"}, "no_such_value"), ("value", {"value": "standing", "target": "staging"}, "no_such_target"),
    ("value", {"value": "sitting"}, "no_such_target"), ("words", {"target": "staging", "words": "  "}, "words_needed"),
    ("words", {"target": "staging", "words": "가" * 501}, "words_too_long"), ("both_fit", {"target": "staging"}, "no_such_target"),
    ("later", {"supersedes": "other"}, "decision_changed"), ("later", {"basis": "old"}, "question_changed"), ("sure", {}, "no_such_choice")])
def test_an_answer_that_cannot_be_meant_is_refused(choice, more, code):
    doc = made(said([person(MINA, posture="sitting")]))
    with pytest.raises(pr.PositionDecisionError) as refused:
        answer(doc, only(doc), choice, **more)
    assert refused.value.code == code
    with pytest.raises(pr.PositionDecisionError) as refused:
        pr.decided(doc, item=only(doc)["id"], basis=only(doc)["basis"], direction_digest="other", choice="later", decision_id="d", by={}, at="")
    assert refused.value.code == "direction_changed"


def test_a_place_is_taken_only_as_the_question_writes_it():
    doc = made(said([person(MINA, doorway="front_door")]), timed=True)
    q = only(doc)
    for value in ("front_door", {"zone": "nowhere", "doorway": None, "label": "x"}, {}, {"zone": ENTRY}):
        with pytest.raises(pr.PositionDecisionError):
            answer(doc, q, value=value, target="staging")
    assert answer(doc, q, value=dict(q["direction"]["value"]), target="staging")[0]["value"] == q["direction"]["value"]


def test_an_answer_stands_only_for_the_question_it_was_given_for():
    doc = made(said([person(MINA, posture="sitting")]))
    doc = answered(doc, only(doc), "both_fit")
    moved = copy.deepcopy(doc)
    moved[pos.KEY]["shots"]["SH1"]["start"]["people"][0]["posture"] = "lying"
    q = only(moved)
    assert (q["state"], q["holds"], q["decision"]["choice"]) == (pr.OUTDATED, True, "both_fit")
    again = answered(moved, q, "both_fit", decision_id="d2")
    assert only(again)["state"] == pr.SETTLED and again[pr.FIELD]["decisions"][q["id"]]["decisionId"] == "d2"


def test_a_question_that_is_gone_holds_nothing_and_its_answer_is_kept():
    doc = made(said([person(MINA, posture="sitting")]))
    q = only(doc)
    doc = answered(doc, q, value="sitting", target="staging")
    doc[pos.KEY]["shots"]["SH1"]["start"]["people"][0]["posture"] = "standing"
    got = pr.review(doc)
    assert got["questions"] == [] and got["holding"] == 0 and [c["id"] for c in got["closed"]] == [q["id"]]


# --- the approval -----------------------------------------------------------------------------------------------------------


def approve(doc, reason=None):
    return rc3_workflow.approve_direction(doc, "d", {"id": "u"}, strict=True, script_current=True, reason=reason)


def test_off_nothing_is_held_read_or_written(monkeypatch):
    doc = made(said([person(MINA, posture="lying")]))
    monkeypatch.setattr(pr, "questions", lambda *_a, **_k: pytest.fail("read while off"))
    record = approve(doc)
    assert pr.APPROVED not in record and versions.approval_stands({**doc, "approval": record})
    decided = {**doc, "approval": record, pr.FIELD: {"schema": pr.SCHEMA, "decisions": {}, "digest": "x"}}
    assert not versions.approval_stands(decided), "decided while it was on: the switch does not bring the approval back"
    assert versions.approval_stands({**decided, "approval": approve(decided)})


def test_an_open_question_holds_the_approval_whatever_the_reason(on):
    doc = made(said([person(MINA, posture="sitting")]))
    for d in (doc, answered(doc, only(doc), "later"), answered(doc, only(doc), value="sitting", target="staging")):
        with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
            approve(d, reason="I have looked at it and it is fine")
        assert refused.value.code == pr.REFUSED and refused.value.errors == [only(doc)["id"]]


def test_an_edit_does_not_lift_the_hold(on):
    doc = made(said([person(MINA, posture="sitting")]))
    edited = copy.deepcopy(doc)
    edited["direction"]["shots"][1]["purpose"] = "x"
    edited |= {"directionDigest": "d2", "checkErrors": ["STAGING_STALE"]}  # its staging is of the words before
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        rc3_workflow.approve_direction(edited, "d2", {"id": "u"}, strict=True, script_current=True, reason="I have looked at it")
    assert refused.value.code == pr.UNSURE and pr.review(edited)["unsure"] == ["SH1", "SH2"]
    words = copy.deepcopy(doc)
    words["direction"]["shots"][0]["entry_state"] += " 끝."
    assert pr.review(words)["unsure"] == ["SH1"], "only its words changed: its data no longer counts"


def test_what_was_never_told_or_never_staged_holds_nothing(on):
    doc = made(said([person(MINA, posture="sitting")]))
    for without in ({pos.KEY: None}, {"sceneGraphs": {}}, {"sceneGraphs": {"S1": {**doc["sceneGraphs"]["S1"], "error": "x"}}}):
        assert pr.refusal({**doc, **without}) is None


def test_a_settled_question_lets_it_through_and_a_later_answer_ends_it(on):
    doc = made(said([person(MINA, posture="sitting")]))
    doc = answered(doc, only(doc), "both_fit")
    doc["approval"] = approve(doc)
    assert doc["approval"][pr.APPROVED] == doc[pr.FIELD]["digest"] and versions.approval_stands(doc)
    changed = answered(doc, only(doc), value="sitting", target="staging", decision_id="d2")
    assert not versions.approval_stands(changed)
    back = answered(changed, only(changed), "both_fit", decision_id="d3")
    assert not versions.approval_stands(back), "decided after the approval, whatever it says"


def test_an_approval_from_before_the_switch_stands_until_something_is_decided(on):
    doc = made(said([person(MINA, posture="sitting")]))
    doc["approval"] = {"directionDigest": "d"}
    assert versions.approval_stands(doc) and versions.approval_stands(answered(doc, only(doc), "later"))
    assert not versions.approval_stands(answered(doc, only(doc), value="sitting", target="staging"))


@pytest.mark.parametrize("case", json.loads((Path(__file__).parent / "fixtures" / "rc4_position_approval_cases.json").read_text()),
                         ids=lambda c: c["name"])
def test_the_approval_cases_the_page_shares(case):
    """The page reads the same file (``rc3Runs.test.ts``)."""
    doc = {pr.FIELD: case["review"], "approval": {"directionDigest": "d", pr.APPROVED: case["positionsDigest"]}}
    assert versions.approval_stands(doc) is case["stands"]


# --- the routes ------------------------------------------------------------------------------------------------------------------


class Store:
    def __init__(self, doc):
        self.doc, self.kept = doc, []

    async def get_run(self, *_ids):
        return RUN

    async def get_direction(self, *_ids):
        return copy.deepcopy(self.doc)

    async def decide_position(self, _p, _r, _d, decide):
        decision, fields = decide(copy.deepcopy(self.doc))
        self.kept.append(decision)
        self.doc.update(fields)
        return decision


@pytest.fixture
def store(monkeypatch):
    kept = Store(made(said([person(MINA, posture="sitting")])))
    monkeypatch.setattr(routes, "get_rc3_run_service", lambda: kept)
    asked = []

    async def allowed(project_id, user):
        asked.append((project_id, user.uid))

    monkeypatch.setattr(routes, "require_project_access", allowed)
    monkeypatch.setattr(routes, "require_project_decider", allowed)
    kept.asked = asked
    return kept


IDS = {"project_id": "p", "run_id": "r", "direction_id": "x"}
USER = SimpleNamespace(uid="owner")


@pytest.mark.asyncio
async def test_off_the_routes_are_not_there(store):
    for call, body in ((routes.read_rc4_position_review, routes.Rc4PositionReviewRequest(**IDS)),
                       (routes.decide_rc4_position, routes.Rc4PositionDecisionRequest(
                           **IDS, direction_digest="d", question_id="q", basis="b", choice="later"))):
        with pytest.raises(HTTPException) as refused:
            await call(body, USER)
        assert refused.value.status_code == 404 and store.asked == []


@pytest.mark.asyncio
async def test_the_page_reads_answers_and_gets_the_review_after_it(store, on):
    first = await routes.read_rc4_position_review(routes.Rc4PositionReviewRequest(**IDS), USER)
    (q,) = first["questions"]
    body = {**IDS, "direction_digest": "d", "question_id": q["id"], "basis": q["basis"]}
    after = await routes.decide_rc4_position(routes.Rc4PositionDecisionRequest(**body, choice="both_fit"), USER)
    assert after["holding"] == 0 and after["questions"][0]["state"] == pr.SETTLED
    assert store.kept[0]["by"] == {"uid": "owner"} and store.kept[0]["at"] and store.asked == [("p", "owner")] * 2
    with pytest.raises(HTTPException) as refused:
        await routes.decide_rc4_position(routes.Rc4PositionDecisionRequest(**body, choice="later"), USER)
    assert refused.value.status_code == 409 and refused.value.detail["code"] == "decision_changed" and len(store.kept) == 1


def test_two_people_in_one_picture_are_two_questions():
    doc = made(said([person(MINA, posture="sitting"), person(JUN, posture="lying")]), in_frame=BOTH)
    assert [q["who"] for q in pr.questions(doc)["questions"]] == [MINA, JUN]
