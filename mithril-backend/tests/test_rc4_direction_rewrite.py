"""The words of a shot of Direction written again as a person decided (spatial ownership, stage 4C). The same whole Direction, store and
provider as stage 4B's tests: a provider that answers what the test gives it, right, wrong, late or too much. Offline and $0."""

from __future__ import annotations

import copy
import json

import pytest
from google.cloud.firestore import DELETE_FIELD

from app.api.routes import rc3_approvals as route
from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc4_direction_positions as pos
from app.core import rc4_direction_rewrite as core
from app.core import rc4_position_review as pr
from app.core import rc4_scene_restage as restage
from app.prompts import rc4_direction_rewrite as prompt
from app.prompts.rc4_direction_positions import RC4_DIRECTION_POSITIONS_RULES
from app.workers import tasks
from tests import test_rc4_scene_restage as four_b
from tests.rc4_e1_support import ev
from tests.test_rc3_state_review_accept import HOST
from tests.test_rc3_state_review_answers import OWNER, app_env  # noqa: F401 - a fixture
from tests.test_rc3_state_review_route_accept import DIRECTION, registry  # noqa: F401 - a fixture
from tests.test_rc4_direction_positions import person, said
from tests.test_rc4_scene_restage import (  # noqa: F401 - a fixture
    ASK,
    SCENE,
    go,
    made,
    now,
    refused,
    review,
    settle,
)

SHOT, BEFORE = "SH009", "SH008"
OTHER = "C_VISITOR"


@pytest.fixture
def words(made, monkeypatch):  # noqa: F811
    monkeypatch.setattr(route.get_settings(), "rc4_direction_rewrite_enabled", True)
    return made


def shot(st, shot_id=SHOT):
    return next(s for s in now(st)["direction"]["shots"] if s["shot_id"] == shot_id)


def question(st, state=pr.OPEN):
    return next(q for q in review(st)["questions"] if q["state"] == state)


def decide(st, value="standing", choice="value", **more):
    q = question(st)
    return go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
        **ASK, direction_digest=now(st)["directionDigest"], question_id=q["id"], basis=q["basis"], choice=choice, target="direction",
        **({"value": value} if choice == "value" else {}), **more), OWNER))


def preview(scene=SCENE):
    return go(route.preview_rc4_scene_restage(route.Rc4SceneRestageRequest(**ASK, scene_id=scene, part="direction"), OWNER))


def start(shown, **more):
    return go(route.start_rc4_scene_restage(route.Rc4SceneRestageStartRequest(
        **ASK, scene_id=SCENE, part="direction", **{"basis": shown["basis"], "max_usd": shown["maxUsd"], **more}), OWNER))


def work(st):
    return go(tasks.process_rc4_scene_restage(*st.queue[-1]))


def reply(st, posture="standing", change=None, **texts):
    """The shot as it is, told as ``posture`` at its end; ``change`` makes the rest of it other than it should be."""
    old, data = shot(st), pos.of_shot(now(st), SHOT)
    out = {"shot_id": SHOT, "can_be_told": "yes", **{k: str(old.get(k) or "") for k in prompt.TEXTS},
           "acting": [{"actor_ref": a["actor_ref"], "instruction": a.get("instruction") or ""} for a in old.get("acting") or []],
           "positions": pos.as_told(data), "exit_state": f"The host is {posture}.", **texts}
    out["positions"]["end"]["people"][0]["posture"] = posture
    if change:
        change(out)
    return {"shots": [out]}


def written_again(st, value="standing", change=None, **texts):
    decide(st, value)
    st.provider.reply = lambda: reply(st, value, change, **texts)
    start(preview())
    work(st)
    return review(st)["restage"]["latest"]


# --- from the decision to the approval ----------------------------------------------------------------------------------------


def test_a_right_result_is_shown_then_approved_and_undone_exactly(words):
    decide(words)
    before = copy.deepcopy(now(words))
    words.provider.reply = lambda: reply(words)
    start(preview())
    work(words)
    latest = review(words)["restage"]["latest"]
    result = latest["result"]
    assert (latest["status"], latest["part"], result["corrections"][0]["result"]) == (restage.READY, "direction", restage.READ), latest
    assert result["corrections"][0]["sentences"] == [{"shotId": SHOT, "field": "exit_state", "who": None, "text": "The host is standing."}]
    assert result["corrections"][0]["before"] == "sitting" and result["corrections"][0]["now"] == "standing" and result["corrections"][0]["stagingNext"] is False
    assert result["texts"] == [{"shotId": SHOT, "field": "exit_state", "who": None, "before": "The host is there.", "after": "The host is standing."}]
    assert (result["othersIn"], result["alsoChanged"], result["newQuestions"], result["newItems"]) == ([], [], [], [])
    assert {k: v for k, v in now(words).items() if k != restage.FIELD} == {k: v for k, v in before.items() if k != restage.FIELD}, "nothing is used before it is approved"

    after = settle("approve", latest["id"])
    doc = now(words)
    changed = [a["shot_id"] for a, b in zip(before["direction"]["shots"], doc["direction"]["shots"], strict=True) if a != b]
    assert changed == [SHOT] and shot(words)["exit_state"] == "The host is standing."
    assert {k: v for k, v in shot(words).items() if k != "exit_state"} == {k: v for k, v in before["direction"]["shots"][[s["shot_id"] for s in before["direction"]["shots"]].index(SHOT)].items() if k != "exit_state"}
    assert doc["directionDigest"] == doc["sceneGraphDigest"] != before["directionDigest"] and sg.graph_is_current(doc)
    assert doc["sceneGraphs"] == before["sceneGraphs"], "the staging is not touched"
    assert after["questions"] == [] and after["restage"]["waitingWords"] == {} and after["restage"]["latest"]["undo"] is True
    assert not after["unsure"]

    back = settle("undo", latest["id"])
    kept = {k: v for k, v in now(words).items() if k != restage.FIELD and v is not DELETE_FIELD}
    assert kept == {k: v for k, v in before.items() if k != restage.FIELD}, "exactly as it was"
    assert back["restage"]["latest"]["status"] == restage.UNDONE and back["restage"]["waitingWords"] == {SCENE: 1}


def test_the_request_has_only_these_shots_and_their_neighbours(words):
    written_again(words)
    (asked,) = words.provider.asked
    sent = json.loads(asked["text"][asked["text"].index("{"):]) if not asked["text"].startswith("{") else json.loads(asked["text"])
    ids = [s["shot_id"] for s in now(words)["direction"]["shots"] if s["scene_id"] == SCENE]
    at = ids.index(SHOT)
    assert [s["shot_id"] for s in sent["shots"]] == ids[max(at - 1, 0):at + 2] and sent["shots_to_rewrite"] == [SHOT]
    (row,) = sent["corrections"]
    assert row == {"about": f"{HOST} (Host)", "at": [f"at the end of {SHOT}"], "kind": "posture", "now": "sitting", "must_be": "standing"}
    assert (asked["max_retries"], asked["once"]) == (1, True) and asked["system_instruction"].endswith(RC4_DIRECTION_POSITIONS_RULES)
    assert asked["system_instruction"].startswith("CORRECTING THE WORDS OF A FEW SHOTS")
    assert "sceneGraphs" not in asked["text"] and "zone_id" not in asked["text"]


def test_a_task_delivered_twice_calls_once(words):
    written_again(words)
    assert work(words) == {"status": "skipped"} and len(words.provider.asked) == 1


def test_what_stands_on_the_direction_stands_afterwards(words):
    settle("approve", written_again(words)["id"])
    doc = now(words)
    assert doc[rs.EARLIER_DIGESTS] and doc["directionDigest"] not in doc[rs.EARLIER_DIGESTS]
    for name in rc3_derived.DERIVED_FIELDS:
        assert (name in doc) == (name in words.doc)
    old = {"answerId": "a", "itemId": "i", "supersedes": None, "sceneId": SCENE, "directionDigest": doc[rs.EARLIER_DIGESTS][0]}
    assert rs.latest_answers([old], rs.digests_of(doc)) == ({"i": old}, [])
    assert rs.latest_answers([{**old, "directionDigest": "x"}], rs.digests_of(doc))[0] == {}


# --- the staging follows ----------------------------------------------------------------------------------------------------------


def test_a_value_neither_side_had_goes_on_to_the_staging_without_being_asked_again(words):
    latest = written_again(words, "lying")
    assert latest["status"] == restage.READY and latest["result"]["corrections"][0]["stagingNext"] is True and latest["result"]["newQuestions"] == []
    after = settle("approve", latest["id"])
    (q,) = after["questions"]
    assert (q["state"], q["decision"]["target"], q["decision"]["value"]) == (pr.WAITING, "staging", "lying")
    assert after["restage"]["waiting"] == {SCENE: 1} and after["restage"]["waitingWords"] == {}

    # and stage 4B does it, with the words as they are now
    asked = words.files[four_b.S3_KEY.format(SCENE)]["request"]
    for s in asked["user"]["shots"]:
        s.update({k: v for k, v in shot(words, s["shot_id"]).items() if k in ("entry_state", "exit_state")})
        if s["shot_id"] == SHOT:
            s["exit_state"] = "The host is there."

    def lies_down(scene):
        scene["shots"][-1]["events"].append(ev("lie", HOST, refs=[]))
    words.provider.reply = lambda: four_b.reply(words, lies_down)
    four_b.start(four_b.preview())
    four_b.work(words)
    assert '"exit_state": "The host is lying."' in _sent(words)
    latest = review(words)["restage"]["latest"]
    assert "part" not in latest and latest["result"] and latest["result"]["corrections"][0]["result"] == restage.MET, latest


def _sent(st):
    return st.provider.asked[-1]["text"]


def test_a_decision_the_new_words_do_not_touch_still_counts(words):
    doc = now(words)
    data = doc[pos.KEY]["shots"][SHOT]
    data["start"]["people"] = [{**person(HOST), "here": True, "seen": None, "side": None, "depth": None, "place": None, "doorway": None, "posture": "lying"}]
    first, last = (q for q in review(words)["questions"])
    assert (first["when"], last["when"]) == ("start", "end")
    for q, value, target in ((first, "lying", "staging"), (last, "standing", "direction")):
        go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
            **ASK, direction_digest=now(words)["directionDigest"], question_id=q["id"], basis=q["basis"], choice="value", value=value, target=target), OWNER))
    words.provider.reply = lambda: reply(words)
    start(preview())
    work(words)
    latest = review(words)["restage"]["latest"]
    assert latest["status"] == restage.READY and latest["result"]["newQuestions"] == []
    (q,) = settle("approve", latest["id"])["questions"]
    assert (q["id"], q["state"], q["decision"]["value"]) == (first["id"], pr.WAITING, "lying")


# --- wrong, too much, late --------------------------------------------------------------------------------------------------------------


def test_not_as_chosen_is_never_offered(words):
    decide(words)
    words.provider.reply = lambda: reply(words, "sitting")
    start(preview())
    work(words)
    latest = review(words)["restage"]["latest"]
    assert (latest["status"], latest["why"]) == (restage.UNMET, restage.NOT_AS_CHOSEN)
    assert refused(settle, "approve", latest["id"]) == (409, "changed") and review(words)["restage"]["waitingWords"] == {SCENE: 1}


def test_data_that_says_it_beside_the_old_words_is_not_enough(words):
    latest = written_again(words, exit_state="The host is there.")
    assert (latest["status"], latest["why"]) == (restage.UNMET, restage.NOT_AS_CHOSEN) and latest["result"]["texts"] == []


def _extra(out):
    out.update(shot_id=SHOT, primary_beat_ids=["B999"], duration_seconds=99, purpose="another")


def _another_shot(out):
    out["shot_id"] = BEFORE


def _cannot(out):
    out["can_be_told"] = "No."


def _maybe(out):
    out["can_be_told"] = "perhaps"


def _empty(out):
    out["entry_state"] = " "


def _nowhere(out):
    out["positions"] = {"start": {}, "end": None}


@pytest.mark.parametrize("change,why", [(_another_shot, "not_usable"), (_cannot, core.NEEDS_SPLIT), (_maybe, "not_usable"), (_empty, "not_usable"),
                                         (_extra, "no_reply"), (_nowhere, "no_reply")])
def test_what_is_no_answer_to_it_changes_nothing(words, change, why):
    decide(words)
    before = copy.deepcopy(now(words))
    words.provider.reply = lambda: reply(words, change=change)
    start(preview())
    assert work(words) == {"status": restage.FAILED, "error": why} and len(words.provider.asked) == 1
    assert {k: v for k, v in now(words).items() if k != restage.FIELD} == {k: v for k, v in before.items() if k != restage.FIELD}


def test_other_people_acting_is_no_answer():
    direction = {"shots": [{"shot_id": "A", "acting": [{"actor_ref": "C_A", "instruction": "x"}]}]}
    out = {"shots": [{"shot_id": "A", "can_be_told": "yes", "acting": [{"actor_ref": "C_B", "instruction": "x"}], "positions": {}}]}
    with pytest.raises(restage.SceneRestageError) as raised:
        core.taken(direction, out, ["A"])
    assert raised.value.code == "not_usable"


def test_only_the_words_and_positions_of_a_reply_are_ever_taken():
    direction = {"shots": [{"shot_id": "A", "entry_state": "a", "acting": []}]}
    out = {"shots": [{"shot_id": "A", "can_be_told": "yes", "entry_state": "b", "acting": [], "positions": {}, "primary_beat_ids": ["B9"], "purpose": "p"}]}
    assert set(core.taken(direction, out, ["A"])["A"]) == {*prompt.TEXTS, prompt.ACTING, prompt.POSITIONS}


def _with_another(st):
    """Somebody else in the shot, whom nobody asked about."""
    now(st)[pos.KEY]["shots"][SHOT]["end"]["people"].append({"who": OTHER, "here": True, "place": None, "doorway": None, "posture": "standing"})
    st.db.docs[four_b.RUN]["storyPack"]["entities"].append({"entity_id": OTHER, "display_name": "Visitor"})
    st.run["storyPack"] = st.db.docs[four_b.RUN]["storyPack"]


def test_somebody_else_told_otherwise_is_refused(words):
    _with_another(words)
    q = next(q for q in review(words)["questions"] if q["who"] == HOST)
    go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
        **ASK, direction_digest=now(words)["directionDigest"], question_id=q["id"], basis=q["basis"], choice="value", value="standing", target="direction"), OWNER))

    def sits_down(out):
        next(p for p in out["positions"]["end"]["people"] if p["who"] == OTHER)["posture"] = "sitting"
    words.provider.reply = lambda: reply(words, change=sits_down)
    start(preview())
    work(words)
    latest = review(words)["restage"]["latest"]
    assert (latest["status"], latest["why"], latest["result"]["othersIn"]) == (restage.UNMET, restage.OTHERS_CHANGED, [SHOT])
    assert [(a["who"], a["before"], a["after"]) for a in latest["result"]["alsoChanged"]] == [(OTHER, "standing", "sitting")]


def _two_there(st):
    """The host decided about, and somebody else in the shot."""
    _with_another(st)
    q = next(q for q in review(st)["questions"] if q["who"] == HOST)
    go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
        **ASK, direction_digest=now(st)["directionDigest"], question_id=q["id"], basis=q["basis"], choice="value", value="standing", target="direction"), OWNER))


def _result(st, change=None, **texts):
    st.provider.reply = lambda: reply(st, change=change, **texts)
    start(preview())
    work(st)
    return review(st)["restage"]["latest"]


def _other(out):
    return next(p for p in out["positions"]["end"]["people"] if p["who"] == OTHER)


def _lies(out):
    _other(out)["posture"] = "lying"


def _gone(out):
    out["positions"]["end"]["people"].remove(_other(out))


def _elsewhere(out):
    _other(out)["place"] = "royal kitchen"


def _door(out):
    out["positions"]["end"]["doors"] = [{"door": "the front door", "state": "open"}]


@pytest.mark.parametrize(("before", "change", "sentence"), [
    (None, _lies, " The visitor lies on the floor."), ("standing", _gone, " The visitor has left."), ("standing", _elsewhere, ""), ("standing", _door, " The front door is open.")])
def test_somebody_else_or_a_door_told_anew_is_refused(words, before, change, sentence):
    _two_there(words)
    entry = now(words)[pos.KEY]["shots"][SHOT]["end"]["people"][-1]
    entry.update(posture=before, place="garden pavilion" if change is _elsewhere else None)
    latest = _result(words, change, exit_state=f"The host is standing.{sentence}")
    assert (latest["status"], latest["why"], latest["result"]["othersIn"]) == (restage.UNMET, restage.OTHERS_CHANGED, [SHOT]), latest["result"]
    assert latest["result"]["alsoChanged"]


@pytest.mark.parametrize("change", [_gone, _lies])
def test_data_about_somebody_no_new_sentence_names_is_kept_as_it_was(words, change):
    _two_there(words)
    entry = now(words)[pos.KEY]["shots"][SHOT]["end"]["people"][-1]
    entry["posture"] = None if change is _lies else "standing"
    kept = copy.deepcopy(entry)
    latest = _result(words, change)
    assert latest["status"] == restage.READY and latest["result"]["alsoChanged"] == []
    settle("approve", latest["id"])
    assert now(words)[pos.KEY]["shots"][SHOT]["end"]["people"][-1] == kept


@pytest.mark.parametrize("sentence", ["The host is sitting on the chair.", "Host는 의자에 앉아 있다."])
def test_a_sentence_that_says_the_opposite_is_refused_whatever_the_data_says(words, sentence):
    latest = written_again(words, exit_state=sentence)
    assert (latest["status"], latest["why"], latest["result"]["corrections"][0]["result"]) == (restage.UNMET, restage.NOT_AS_CHOSEN, restage.NOT_MET)


def test_another_text_than_the_one_of_that_moment_is_not_it(words):
    latest = written_again(words, exit_state="The host is there.", audio_intent="A quiet room, a clock.")
    assert (latest["status"], latest["result"]["corrections"][0]["result"]) == (restage.UNMET, restage.NOT_MET)


def test_a_sentence_code_cannot_read_is_given_to_the_person(words):
    row = written_again(words, exit_state="The host is up again.")["result"]["corrections"][0]
    assert (row["result"], [x["text"] for x in row["sentences"]]) == (restage.READ, ["The host is up again."])


def test_one_told_of_two_is_not_both(words):
    data = now(words)[pos.KEY]["shots"][SHOT]
    data["start"]["people"] = [{**person(HOST), "here": True, "seen": None, "side": None, "depth": None, "place": None, "doorway": None, "posture": "lying"}]
    for q in review(words)["questions"]:
        go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
            **ASK, direction_digest=now(words)["directionDigest"], question_id=q["id"], basis=q["basis"], choice="value", value="standing", target="direction"), OWNER))

    def both(out):
        out["positions"]["start"]["people"][0]["posture"] = "standing"
    latest = _result(words, both)
    assert latest["status"] == restage.UNMET
    assert {c["when"]: c["result"] for c in latest["result"]["corrections"]} == {"start": restage.NOT_MET, "end": restage.READ}


def test_what_the_data_had_already_is_not_done_without_a_new_word(words):
    latest = written_again(words, "sitting", exit_state="The host is there.")
    assert (latest["status"], latest["result"]["corrections"][0]["result"], latest["result"]["texts"]) == (restage.UNMET, restage.NOT_MET, [])


@pytest.mark.parametrize("line", ["Stands.", 'Host says "Welcome."', 'Says "Welcome home." "Sit."'])
def test_what_is_said_aloud_stays_word_for_word(words, line):
    shot(words)["acting"] = [{"actor_ref": HOST, "instruction": 'Host says "Welcome home."'}]
    data = now(words)[pos.KEY]
    data["shots"][SHOT]["words"] = pos.words_digest(shot(words))
    decide(words)
    latest = _result(words, lambda out: out["acting"][0].update(instruction=line))
    assert (latest["status"], latest["why"]) == (restage.FAILED, "not_usable")


def test_quotation_marks_of_any_kind_hold_what_is_said():
    assert core.aloud('그가 말한다. “어서 와.” 문을 연다.', "「잠깐」", 'It\'s "one  two"') == ["어서 와", "잠깐", "one two"]


@pytest.mark.parametrize("meanwhile", ["direction", "decision", "staging", "newer"])
def test_a_late_result_is_never_used(words, meanwhile):
    decide(words)

    def changed():
        out, doc = reply(words), now(words)
        if meanwhile == "direction":
            doc["directionDigest"] = "another"
        elif meanwhile == "staging":
            sg._scene(doc["sceneGraphs"][four_b.NEXT]["graph"])["shots"][0]["camera"]["size"] = "LS"
        elif meanwhile == "newer":
            words.db.docs[(*four_b.RUN, "directions", "d2")] = {"createdAt": doc["createdAt"].replace(year=2027)}
        else:
            (tip,) = doc[pr.FIELD]["decisions"].values()
            tip["decisionId"] = "another"
        words.before = copy.deepcopy(doc)
        return out
    words.provider.reply = changed
    start(preview())
    assert work(words)["status"] == restage.OUTDATED
    assert {k: v for k, v in now(words).items() if k != restage.FIELD} == {k: v for k, v in words.before.items() if k != restage.FIELD}
    assert refused(settle, "approve", now(words)[restage.FIELD]["id"])[0] == 409


def test_an_undo_is_refused_once_something_else_changed(words):
    latest = written_again(words, "lying")
    settle("approve", latest["id"])
    (tip,) = now(words)[pr.FIELD]["decisions"].values()
    tip["decisionId"] = "another"
    assert review(words)["restage"]["latest"]["undo"] is False and refused(settle, "undo", latest["id"]) == (409, "changed")


@pytest.mark.parametrize("since", [{"viewpointsDigest": "v"}, {"checkErrors": ["FACT:X:SH009"]}])
def test_an_undo_never_takes_a_later_check_with_it(words, since):
    latest = written_again(words)
    settle("approve", latest["id"])
    now(words).update(since)
    assert review(words)["restage"]["latest"]["undo"] is False
    assert refused(settle, "undo", latest["id"]) == (409, "changed") and all(now(words)[k] == v for k, v in since.items())


def test_turned_off_a_finished_result_is_not_used_but_an_undo_still_is(words, monkeypatch):
    latest = written_again(words)
    monkeypatch.setattr(route.get_settings(), "rc4_direction_rewrite_enabled", False)
    assert refused(settle, "approve", latest["id"]) == (404, "switched_off")
    monkeypatch.setattr(route.get_settings(), "rc4_direction_rewrite_enabled", True)
    settle("approve", latest["id"])
    monkeypatch.setattr(route.get_settings(), "rc4_direction_rewrite_enabled", False)
    settle("undo", latest["id"])
    assert shot(words)["exit_state"] == "The host is there."


def test_a_staging_attempt_is_kept_as_before_this_stage(words, monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc4_direction_rewrite_enabled", False)
    assert "part" not in four_b.staged_again(words)
    (kept,) = (d for p, d in words.db.docs.items() if restage.COLLECTION in p)
    assert "part" not in kept


def test_earlier_digests_count_only_while_the_staging_is_of_this_direction():
    doc = {"directionDigest": "c", "sceneGraphDigest": "c", rs.EARLIER_DIGESTS: ["a"]}
    assert rs.digests_of(doc) == {"a", "c"} and rs.digests_of({**doc, "sceneGraphDigest": "b"}) == "c"


def test_new_words_that_fail_a_check_are_refused(words, monkeypatch):
    real = core.rc3_direction.run_check_direction
    monkeypatch.setattr(core.rc3_direction, "run_check_direction", lambda d, *a, **k: [
        *real(d, *a, **k), *(["SHOT_TEXT_POLICY:SH009"] if any(s["exit_state"] == "The host is standing." for s in d["shots"]) else [])])
    latest = written_again(words)
    assert (latest["status"], latest["why"]) == (restage.FAILED, core.CHECK_FAILED)


# --- before anything is paid ------------------------------------------------------------------------------------------------------------


def test_the_preview_is_free_and_writes_nothing(words):
    decide(words)
    before = copy.deepcopy(words.db.docs)
    shown = preview()
    assert words.db.docs == before and words.provider.asked == [] and words.queue == []
    assert 0 < shown["estimateUsd"] < shown["maxUsd"] < 1 and (shown["shots"], shown["decisions"], shown["scenesAfter"]) == ([SHOT], 1, [])


def test_a_start_needs_a_yes_to_this_price_and_is_the_only_one(words):
    decide(words)
    shown = preview()
    assert refused(start, shown, max_usd=shown["maxUsd"] / 2) == (409, "price_changed")
    assert refused(start, shown, basis={**shown["basis"], "stagingDigest": "x"}) == (409, "changed")
    start(shown)
    assert refused(start, shown) == (409, "already_running") and len(words.queue) == 1


def test_a_decision_for_the_staging_is_not_done_here(words):
    four_b.decide(words)
    assert refused(preview) == (409, "nothing_to_correct")
    decided = review(words)["restage"]
    assert (decided["waiting"], decided["waitingWords"]) == ({SCENE: 1}, {})


def test_off_nothing_is_there(words, monkeypatch):
    decide(words)
    monkeypatch.setattr(route.get_settings(), "rc4_direction_rewrite_enabled", False)
    assert refused(preview) == (404, "switched_off") and "waitingWords" not in review(words)["restage"]


# --- own words ----------------------------------------------------------------------------------------------------------------------------


def test_own_words_are_done_and_never_called_right(words):
    decide(words, choice="words", words="The host stays on their feet.")
    words.provider.reply = lambda: reply(words)
    start(preview())
    work(words)
    assert '"words": "The host stays on their feet."' in _sent(words)
    latest = review(words)["restage"]["latest"]
    assert latest["status"] == restage.READY and latest["result"]["corrections"][0]["result"] == restage.OWN_WORDS


# --- the parts by themselves -----------------------------------------------------------------------------------------------------------------


def test_positions_of_one_shot_are_renewed_and_the_others_kept():
    direction = {"shots": [{"shot_id": "A", "entry_state": "a"}, {"shot_id": "B", "entry_state": "b"}]}
    script = {"scenes": []}
    pack = {"entities": [{"entity_id": "C_A"}]}
    kept = pos.record(direction, [said([person("C_A", posture="sitting")]), said([person("C_NOBODY")])], script, None, pack)
    after = copy.deepcopy(direction)
    after["shots"][1]["entry_state"] = "c"
    out = pos.rewritten(kept, after, {"B": said([person("C_A", posture="lying")])}, script, pack)
    assert out["shots"]["A"] == kept["shots"]["A"] and out["shots"]["B"]["start"]["people"][0]["posture"] == "lying"
    assert kept["dropped"] and not out["dropped"] and out["shots"]["B"]["words"] == pos.words_digest(after["shots"][1])
    whole = pos.record(after, [said([person("C_A", posture="sitting")]), said([person("C_A", posture="lying")])], script, None, pack)
    assert out == whole, "the same as Direction writing them together"
    assert pos.rewritten(kept, direction, {i: pos.as_told(d) for i, d in kept["shots"].items()}, script, pack)["shots"] == kept["shots"], "told as it was, it is as it was"


def test_whoever_comes_into_the_picture_has_their_card_sent():
    direction = {"shots": [{"shot_id": "A", "asset_ids": ["CHAR:C_B", "BG:L"], "acting": []}]}
    script, pack = {"scenes": []}, {"entities": [{"entity_id": "C_A"}, {"entity_id": "C_B"}]}
    doc = {"direction": direction, "directionDigest": "x", pos.KEY: pos.record(direction, [said()], script, None, pack),
           "assets": [{"asset_id": "CHAR:C_A", "kind": "character", "entity_ref": "C_A"}]}
    new = {"A": {**dict.fromkeys(prompt.TEXTS, ""), "acting": [], "positions": said([person("C_A", seen="yes")])}}

    def own(who):
        return [{"who": who, "choice": pr.WORDS, "moments": [{"shotId": "A", "when": "start"}]}]
    out = core.rewritten(doc, {"script": script, "storyPack": pack}, new, own("C_A"))
    assert out["direction"]["shots"][0]["asset_ids"] == ["CHAR:C_B", "CHAR:C_A", "BG:L"]
    assert core.rewritten(doc, {"script": script, "storyPack": pack}, new, own("C_B"))["direction"] == direction, "nobody else is added, and an absent text stays absent"


def test_state_codes_and_later_codes_may_stand_in_any_order():
    assert rs._same_errors(["STATE_REVIEW:a", "FACT:b"], ["FACT:b", "STATE_REVIEW:a"]) and not rs._same_errors(["a"], ["a", "a"])


def test_the_switch_needs_all_of_stage_four():
    class S:
        rc4_direction_rewrite_enabled = True
    assert core.on(S()) is False
    assert DIRECTION


# --- the second independent review (2026-12-28) ---------------------------------------------------------------------------------------------


def _told_before(st, **texts):
    """The words the shot had, its positions made from them."""
    s = shot(st)
    s.update(texts)
    now(st)[pos.KEY]["shots"][SHOT]["words"] = pos.words_digest(s)


@pytest.mark.parametrize("sentence", [
    "The host is standing.", "The host has stopped standing.", "The host was standing a moment ago.", "The host is beside a standing lamp.", "Host는 서 있을 수 없다.", "In the photograph, the host is standing.",
    "거울 속의 Host는 서 있다.", "The host's standing lamp glows.", "The host is standing. She sinks into the armchair.", "The host is standing. The visitor pulls her down onto the sofa."])
def test_no_sentence_is_ever_called_done(words, sentence):
    row = written_again(words, exit_state=sentence)["result"]["corrections"][0]
    assert row["result"] not in (restage.MET, restage.UNSURE) and row["sentences"][0]["text"] == sentence


def test_what_somebody_does_against_it_is_never_called_done(words):
    _told_before(words, acting=[{"actor_ref": HOST, "instruction": "Waits."}])
    latest = written_again(words, change=lambda o: o["acting"][0].update(instruction="Sinks into the armchair."))
    assert latest["result"]["corrections"][0]["result"] == restage.READ and "Sinks into the armchair." in [t["after"] for t in latest["result"]["texts"]]


@pytest.mark.parametrize("sentence", ["The visitor lies on the floor.", "The visitor has left the room."])
def test_a_new_sentence_against_the_data_of_somebody_else_is_refused(words, sentence):
    _two_there(words)
    latest = _result(words, exit_state=f"The host is standing. {sentence}")
    assert (latest["status"], latest["why"], latest["result"]["othersIn"]) == (restage.UNMET, restage.OTHERS_CHANGED, [SHOT])


@pytest.mark.parametrize("sentence", ["The other guest has left.", "Everybody else has gone out.", "She lies on the floor beside him.", "다른 한 사람은 바닥에 누워 있다.", "The door is wide open.", "The visitor smiles."])
def test_a_new_sentence_that_may_be_about_somebody_else_is_named(words, sentence):
    _two_there(words)
    result = _result(words, exit_state=f"The host is standing. {sentence}")["result"]
    assert {"shotId": SHOT, "field": "exit_state", "sentence": sentence, "gone": False} in result["alsoSaid"]


def test_a_sentence_about_somebody_else_that_went_is_named(words):
    _told_before(words, exit_state="The host is there. The visitor stands by the window.")
    _two_there(words)
    latest = _result(words)
    assert latest["result"]["alsoSaid"] == [{"shotId": SHOT, "field": "exit_state", "sentence": "The visitor stands by the window.", "gone": True}]


def test_only_what_was_decided_names_nothing(words):
    _two_there(words)
    assert _result(words)["result"]["alsoSaid"] == []


def test_data_alone_is_never_enough_even_beside_a_plain_sentence(words):
    """The words name what is approved: with no new word an approval given before an undo would go on standing after it."""
    _told_before(words, exit_state="The host is standing.")
    decide(words)
    latest = _result(words)
    assert (latest["status"], latest["result"]["corrections"][0]["result"], latest["result"]["texts"]) == (restage.UNMET, restage.NOT_MET, [])


def test_the_same_check_errors_in_another_order_do_not_stop_an_undo(words):
    now(words)["checkErrors"] = [*(now(words).get("checkErrors") or []), "Z:1", "A:1"]
    latest = written_again(words)
    settle("approve", latest["id"])
    now(words)["checkErrors"] = now(words)["checkErrors"][::-1]
    assert review(words)["restage"]["latest"]["undo"] is True
    now(words)["checkErrors"] = [*now(words)["checkErrors"], "B:2"]
    assert review(words)["restage"]["latest"]["undo"] is False


@pytest.mark.parametrize(("before", "after", "kept"), [
    ("He says ‘Go.’", "He sits.", False), ("He says 'I don't know.'", "He sits.", False), ("Il dit «Va».", "Il attend.", False), ('He says "Go."', 'He says "Go".', True),
    ("The hosts' cups and the guests' coats.", "The cups of the hosts.", True)])
def test_what_is_said_aloud_in_any_quotation_marks_stays(before, after, kept):
    assert (core.aloud(before) == core.aloud(after)) is kept


def test_a_line_said_twice_is_not_said_once(words):
    _told_before(words, audio_intent='Host: "Yes." Visitor: "No." Host: "Yes."')
    decide(words)
    words.provider.reply = lambda: reply(words, audio_intent='Host: "Yes." Visitor: "No."')
    start(preview())
    assert work(words) == {"status": restage.FAILED, "error": "not_usable"}


@pytest.mark.parametrize("told", ["crouching", "", None])
def test_data_that_leaves_the_choice_out_or_has_another_word_is_not_it(words, told):
    def change(out):
        people = out["positions"]["end"]["people"]
        if told is None:
            del people[0]
        else:
            people[0]["posture"] = told
    latest = written_again(words, change=change)
    assert (latest["status"], latest["result"]["corrections"][0]["result"]) == (restage.UNMET, restage.NOT_MET)


def test_what_did_not_change_and_may_say_otherwise_is_shown(words):
    _told_before(words, acting=[{"actor_ref": HOST, "instruction": "Sits down and stays seated."}])
    row = written_again(words)["result"]["corrections"][0]
    assert {"shotId": SHOT, "field": "acting", "who": HOST, "text": "Sits down and stays seated."} in row["sentences"]
    after = {"direction": {"shots": [{"shot_id": "S", "entry_state": "The host is standing.", "composition": "Medium shot of the host lying on the bed.", "exit_state": "", "acting": []}]}}
    assert [x["text"] for x in core._sentences(after, {"choice": "value", "moments": [{"shotId": "S", "when": "start"}]})] == ["The host is standing.", "Medium shot of the host lying on the bed."]


def test_a_space_more_is_no_new_word(words):
    assert written_again(words, exit_state="The host is there. ")["status"] == restage.UNMET
