"""One scene divided into shots again as a person decided (spatial ownership, stage 4D). The same whole Direction, store and provider as
stage 4B's tests, its shots with script lines and words as a Direction writes them; a provider that answers what the test gives it, right,
wrong, late or too much. Offline and $0."""

from __future__ import annotations

import copy
import json
import random
from dataclasses import replace

import pytest
from google.cloud.firestore import DELETE_FIELD

from app.api.routes import rc3_approvals as route
from app.core import rc3_direction, rc3_script
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc4_direction_positions as pos
from app.core import rc4_position_review as pr
from app.core import rc4_scene_restage as restage
from app.core import rc4_scene_split as core
from app.core import rc4_staging_versions as versions
from app.prompts import rc4_direction_positions as positions_prompt
from app.prompts import rc4_direction_rewrite as words_prompt
from app.prompts import rc4_scene_split as prompt
from app.prompts.rc3_direction_reading import extend_direction_schema
from app.services import rc4_scene_restage as service
from app.workers import tasks
from tests.rc4_e1_support import ev
from tests.test_rc3_state_review_accept import HOST
from tests.test_rc3_state_review_answers import OWNER, app_env  # noqa: F401 - a fixture
from tests.test_rc3_state_review_route_accept import (  # noqa: F401 - a fixture
    DIRECTION,
    RUN,
    registry,
)
from tests.test_rc4_direction_positions import person, said
from tests.test_rc4_scene_restage import (  # noqa: F401 - a fixture
    ASK,
    IDS,
    MODEL,
    NEXT,
    S3_KEY,
    SCENE,
    TOOK,
    go,
    made,
    now,
    refused,
    review,
    settle,
)

LAST = "SH009"  # the shot the decision is about
KEY = "rc3/p/r/direction/d/03_direction.json"
BEATS = {"SH004": 1, "SH005": 2, "SH006": 2, "SH007": 1, "SH008": 1, "SH009": 2, "SH010": 2, "SH011": 3, "SH012": 2}


def _written_out(st):
    """The Direction's shots with everything a Direction writes of one, each script line in one of them."""
    doc, script = now(st), st.db.docs[RUN]["script"]
    left = {s["scene_id"]: [b["beat_id"] for b in s["beats"]] for s in script["scenes"]}
    for shot in doc["direction"]["shots"]:
        mine = [left[shot["scene_id"]].pop(0) for _ in range(BEATS[shot["shot_id"]])]
        words = {k: f"{k} of {shot['shot_id']}." for k in ("purpose", "camera_movement", "focus", "composition", "audio_intent")}
        for k in ("camera", "events", "in_frame", "transition_in"):
            shot.pop(k, None)
        shot.update({**words, "primary_beat_ids": mine, "acting": []})
    assert not any(left.values())


@pytest.fixture
def split(made, monkeypatch):  # noqa: F811
    for name in ("rc4_direction_rewrite_enabled", "rc4_scene_split_enabled"):
        monkeypatch.setattr(route.get_settings(), name, True)
    st, doc = made, now(made)
    _written_out(st)
    ends = {LAST: said([], [person(HOST, first=False, posture="sitting")])}
    run = st.db.docs[RUN]
    doc[pos.KEY] = pos.record(doc["direction"], [ends.get(s["shot_id"], said()) for s in doc["direction"]["shots"]], run["script"], None, run["storyPack"])
    doc["directionDigest"] = doc["sceneGraphDigest"] = rc3_direction.direction_digest(doc["direction"])
    doc["reading"] = {"version": 3, "viewer_question": "q", "last_image": "l", "must_land": [], "scenes": [],
                      "shots": [{"shot_id": s["shot_id"], "take": {"path": "static", "reason": "r", "faces_seen": []}} for s in doc["direction"]["shots"]]}
    doc["directionAdvice"] = [{"code": "TEXT_CUT_OFF", "ref": LAST}, {"code": "TEXT_CUT_OFF", "ref": "SH011"}]
    doc["shotBeats"] = rc3_direction.shot_beats(doc["direction"], run["script"])
    doc["viewpoints"] = {LAST: {"stand": "left"}, "SH011": {"stand": "right"}}
    fresh, _ = go(service._inputs(IDS)), None
    at = service.Moment(doc, run, [], False, None, None)
    doc.update(service._derived(fresh, at).recompute(doc["sceneGraphs"])[0])
    schema = positions_prompt.with_field(extend_direction_schema(rc3_script.request_schema("direction", "gemini")))
    st.files[KEY] = {"request": {"provider": "gemini", "model": MODEL, "system": "DIRECTION RULES", "schema": schema,
                                 "user": {"brief": {}, "script": copy.deepcopy(run["script"]), "story_view": "all of it", "StoryPack": run["storyPack"]}}}
    doc["calls"].append({"s3Key": KEY, "usage": dict(TOOK)})
    for call in st.files.values():  # the first staging was sent the shots' scene as the script has it
        if "scene" in call["request"]["user"]:
            call["request"]["user"]["scene"]["beats"] = []
    return st


def decide(st, value="standing", choice="value", **more):
    q = next(q for q in review(st)["questions"] if q["state"] == pr.OPEN)
    return go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
        **ASK, direction_digest=now(st)["directionDigest"], question_id=q["id"], basis=q["basis"], choice=choice, target="direction",
        **({"value": value} if choice == "value" else {}), **more), OWNER))


def preview(part="split", scene=SCENE):
    return go(route.preview_rc4_scene_restage(route.Rc4SceneRestageRequest(**ASK, scene_id=scene, part=part), OWNER))


def start(shown, part="split", **more):
    return go(route.start_rc4_scene_restage(route.Rc4SceneRestageStartRequest(
        **ASK, scene_id=SCENE, part=part, **{"basis": shown["basis"], "max_usd": shown["maxUsd"], **more}), OWNER))


def work(st):
    return go(tasks.process_rc4_scene_restage(*st.queue[-1]))


def latest(st):
    return review(st)["restage"]["latest"]


def shots(st, scene=SCENE):
    return [s for s in now(st)["direction"]["shots"] if s["scene_id"] == scene]


def reply(st, change=None):
    """The scene with its last shot in two, the host standing at the end of the new last one; the rest word for word."""
    data = {s["shot_id"]: pos.as_told(pos.of_shot(now(st), s["shot_id"])) for s in shots(st)}
    out = []
    for s in shots(st):
        whole = {**copy.deepcopy(s), "asset_ids": [], "take": {"path": "static", "reason": "r", "faces_seen": []}, "positions": data[s["shot_id"]]}
        if s["shot_id"] != LAST:
            out.append(whole)
            continue
        one, two = copy.deepcopy(whole), copy.deepcopy(whole)
        one["primary_beat_ids"], two["primary_beat_ids"] = s["primary_beat_ids"][:1], s["primary_beat_ids"][1:]
        one["positions"] = two["positions"] = said()
        two.update(exit_state="The host is standing.", positions=said([], [person(HOST, first=False, posture="standing")]))
        out += [one, two]
    for n, s in enumerate(out, start=1):
        s["shot_id"] = f"NEW_{n:02d}"
    whole = {"can_be_told": "yes", "shots": out, "told_in": [{"correction": 1, "shot_id": out[-1]["shot_id"], "when": "end"}]}
    if change:
        change(whole)
    return whole


NEW = [f"S01_SH{n:02d}" for n in range(7, 14)]  # the scene is the script's first here; no number it had before


def divided(st, change=None, value="standing"):
    decide(st, value)
    st.provider.reply = lambda: reply(st, change)
    start(preview())
    work(st)
    return latest(st)


def staging(st, change=None):
    """The new shots staged: the earlier staging, its last shot in two."""
    out = restage.body(copy.deepcopy(now(st)["sceneGraphs"][SCENE]))
    last = out["scene"]["shots"][-1]
    out["scene"]["shots"].append({**copy.deepcopy(last), "events": [last["events"].pop()], "transition_in": {"kind": "cut_out"}})
    for shot, name in zip(out["scene"]["shots"], NEW, strict=True):
        shot["shot_id"] = name
    if change:
        change(out["scene"])
    return out


def staged(st, change=None):
    st.provider.reply = lambda: staging(st, change)
    start(preview("split_staging"), "split_staging")
    work(st)
    return latest(st)


def untouched(doc):
    return {k: v for k, v in doc.items() if k != restage.FIELD and v is not DELETE_FIELD}


# --- both steps, the approval, and back ---------------------------------------------------------------------------------------


def test_new_shots_are_shown_staged_approved_together_and_undone_exactly(split):
    decide(split)
    before = copy.deepcopy(now(split))
    split.provider.reply = lambda: reply(split)
    shown = preview()
    assert shown["next"]["maxUsd"] > 0 and shown["scenesAfter"] == [] and shown["shots"] == [s["shot_id"] for s in shots(split)]
    start(shown)
    work(split)
    first = latest(split)
    assert (first["status"], first["part"], first["stage"], first["undo"]) == (restage.READY, "split", True, False), first
    result = first["result"]
    assert [s["shotId"] for s in result["shotsNow"]] == NEW and [s["sameAs"] for s in result["shotsNow"]] == ["SH004", "SH005", "SH006", "SH007", "SH008", None, None]
    assert result["corrections"][0]["result"] == restage.READ and result["corrections"][0]["sentences"][0]["text"] and result["corrections"][0]["toldIn"] == [{"shotId": NEW[-1], "when": "end"}]
    assert untouched(now(split)) == untouched(before), "nothing is used before it is approved"
    assert refused(settle, "approve", first["id"]) == (409, "not_yet")

    second = staged(split)
    assert (second["status"], second["part"], second["why"]) == (restage.READY, "split_staging", None), second
    assert second["result"]["corrections"][0]["stagingNext"] is False and untouched(now(split)) == untouched(before)
    assert len(split.provider.asked) == 2 and len(split.booked) == 2, "one call for each step"

    after = settle("approve", second["id"])
    doc = now(split)
    assert [s["shot_id"] for s in shots(split)] == NEW
    others = [[s for s in d["direction"]["shots"] if s["scene_id"] != SCENE] for d in (before, doc)]
    assert others[0] == others[1], "every other scene's shots are the ones that were there"
    assert [b for s in shots(split) for b in s["primary_beat_ids"]] == [b for s in before["direction"]["shots"] if s["scene_id"] == SCENE for b in s["primary_beat_ids"]]
    assert doc["directionDigest"] == doc["sceneGraphDigest"] == rc3_direction.direction_digest(doc["direction"]) and sg.graph_is_current(doc)
    assert [s["shot_id"] for s in sg._scene(doc["sceneGraphs"][SCENE]["graph"])["shots"]] == NEW
    record = doc[versions.FIELD]
    assert set(NEW) <= set(record["shots"]) and not {"SH004", LAST} & set(record["shots"]) and set(NEW) <= set(record["changed"])
    assert set(doc["shotBeats"]) == {*NEW, "SH010", "SH011", "SH012"} and doc["viewpoints"] == {"SH011": {"stand": "right"}}
    assert [n["shot_id"] for n in doc["reading"]["shots"]] == [*NEW, "SH010", "SH011", "SH012"]
    assert {"code": "TEXT_CUT_OFF", "ref": "SH011"} in doc["directionAdvice"] and not [a for a in doc["directionAdvice"] if a.get("ref") == LAST]
    assert after["restage"]["waitingWords"] == {} and after["restage"]["latest"]["undo"] is True and not after["unsure"]

    back = settle("undo", second["id"])
    kept = untouched(now(split))
    assert kept.pop(rs.SPLITS) == {SCENE: {"since": None, "last": 13}}, "its numbers are never given again"
    record, _ = kept.pop(versions.FIELD), before.pop(versions.FIELD, None)
    assert kept == untouched(before), "exactly as it was"
    assert record["scenes"] == versions.record_for(before["sceneGraphs"], before["direction"])["scenes"]
    assert back["restage"]["latest"]["status"] == restage.UNDONE and back["restage"]["waitingWords"] == {SCENE: 1}
    assert core.new_ids(now(split), split.db.docs[RUN], SCENE, 2) == ["S01_SH14", "S01_SH15"]


def test_the_request_has_this_scene_only_and_the_rules_its_shots_were_written_by(split):
    divided(split)
    (asked,) = split.provider.asked
    sent = json.loads(asked["text"][asked["text"].index("{"):])
    assert [s["scene_id"] for s in sent["script"]["scenes"]] == [SCENE] and sent["story_view"] != "all of it"
    assert sent["shot_before"] is None and sent["shot_after"]["shot_id"] == "SH010" and set(sent["shot_after"]) == {"shot_id", "composition", "entry_state"}
    assert [s["shot_id"] for s in sent["current_shots"]] == ["SH004", "SH005", "SH006", "SH007", "SH008", LAST]
    assert sent["corrections"] == [{"correction": 1, "about": f"{HOST} (Host)" if "(" in sent["corrections"][0]["about"] else HOST, "at": [f"at the end of {LAST}"],
                                    "kind": "posture", "now": "sitting", "must_be": "standing"}]
    assert asked["system_instruction"] == f"DIRECTION RULES\n\n{prompt.RC4_SCENE_SPLIT_TEXT}" and (asked["max_retries"], asked["once"]) == (1, True)
    assert "reading" not in json.dumps(asked["schema"]["properties"])


def test_the_staging_is_asked_as_a_first_staging_with_the_new_shots(split):
    divided(split)
    staged(split)
    asked = split.provider.asked[-1]
    sent = json.loads(asked["text"][asked["text"].index("{"):])
    assert asked["system_instruction"] == "STORED RULES" and [s["shot_id"] for s in sent["shots"]] == NEW
    assert not {"previous_reply", "corrections", "violations"} & set(sent) and sent["shots"][-1]["exit_state"] == "The host is standing."
    assert set(sent["shots"][0]) == set(core.rc3_staging._SHOT_FIELDS)


@pytest.mark.parametrize("rules", [True, False])
def test_the_faces_of_the_new_shots_go_with_the_stored_rules_about_them(split, rules):
    from app.prompts.rc3_staging import RC3_BLOCKING_TEXT

    if rules:
        split.files[S3_KEY.format(SCENE)]["request"]["system"] += "\n\n" + RC3_BLOCKING_TEXT
    divided(split, lambda r: r["shots"][-1]["take"].update(faces_seen=[HOST]))
    staged(split)
    asked = split.provider.asked[-1]
    sent = json.loads(asked["text"][asked["text"].index("{"):])
    assert sent["shots"][-1].get("faces_seen") == ([HOST] if rules else None) and "faces_seen" not in sent["shots"][0]


# --- what is refused ----------------------------------------------------------------------------------------------------------


def _drop(r):
    r["shots"][0]["primary_beat_ids"] = []


def _swap(r):
    r["shots"][0]["primary_beat_ids"], r["shots"][3]["primary_beat_ids"] = r["shots"][3]["primary_beat_ids"], r["shots"][0]["primary_beat_ids"]


def _other_scene(r):
    r["shots"][-1]["primary_beat_ids"] = [*r["shots"][-1]["primary_beat_ids"], "S03_B01"]


def _twice(r):
    r["shots"][1]["shot_id"] = r["shots"][0]["shot_id"]


def _no_positions(r):
    r["shots"][-1]["positions"] = {}


@pytest.mark.parametrize(("change", "why"), [
    (_drop, "check_failed"), (_swap, "check_failed"), (_other_scene, "check_failed"), (_twice, "not_usable"),
    (lambda r: r.update(shots=[]), "not_usable"), (lambda r: r.update(can_be_told="no"), "needs_script"),
    (lambda r: r.update(can_be_told=""), "not_usable"),
])
def test_a_reply_that_is_no_division_of_this_scene_changes_nothing(split, change, why):
    decide(split)
    before = copy.deepcopy(now(split))
    split.provider.reply = lambda: reply(split, change)
    start(preview())
    work(split)
    a = latest(split)
    assert (a["status"], a["why"], a.get("stage")) == (restage.FAILED, why, None) and untouched(now(split)) == untouched(before)
    assert refused(preview, "split_staging") == (409, "no_split") and len(split.provider.asked) == 1


def test_the_scene_as_it_was_is_no_answer(split):
    def same(r):
        r["shots"] = [{**copy.deepcopy(s), "shot_id": f"N{n}", "take": {"path": "static", "reason": "r", "faces_seen": []}, "asset_ids": [],
                       "positions": pos.as_told(pos.of_shot(now(split), s["shot_id"]))} for n, s in enumerate(shots(split))]
        r["told_in"] = [{"correction": 1, "shot_id": "N5", "when": "end"}]
    a = divided(split, same)
    assert (a["status"], a["why"]) == (restage.FAILED, "not_usable")


@pytest.mark.parametrize("change", [
    lambda r: r["shots"][-1]["positions"]["end"]["people"][0].update(posture="lying"),  # the data says otherwise
    lambda r: r["shots"][-1].update(positions=said()),  # the data says nothing of it, nor does the half before
])
def test_shots_that_do_not_tell_the_decision_are_never_staged(split, change):
    a = divided(split, change)
    assert (a["status"], a["why"], a["result"]["corrections"][0]["result"]) == (restage.UNMET, restage.NOT_AS_CHOSEN, restage.NOT_MET)
    assert refused(preview, "split_staging") == (409, "no_split")


@pytest.mark.parametrize("told_in", [[], [{"correction": 7, "shot_id": "NEW_07", "when": "end"}], [{"correction": 1, "shot_id": "NEW_01", "when": "start"}]])
def test_where_a_value_is_told_is_found_whatever_the_model_names(split, told_in):
    a = divided(split, lambda r: r.update(told_in=told_in))
    assert a["status"] == restage.READY and a["result"]["corrections"][0]["toldIn"] == [{"shotId": NEW[-1], "when": "end"}]


def _sat(r):
    r["shots"][-1]["exit_state"] = "The host is sitting."


def _vague(r):
    r["shots"][-1]["exit_state"] = "The host is up again."


@pytest.mark.parametrize(("change", "status", "result"), [(_sat, restage.UNMET, restage.NOT_MET), (_vague, restage.READY, restage.READ)])
def test_the_sentence_counts_and_not_only_the_data_beside_it(split, change, status, result):
    a = divided(split, change)
    assert (a["status"], a["result"]["corrections"][0]["result"]) == (status, result)


@pytest.mark.parametrize(("shot", "status", "result"), [(-1, restage.READY, restage.OWN_WORDS), (0, restage.UNMET, restage.NOT_MET), (None, restage.UNMET, restage.NOT_MET)])
def test_own_words_are_for_a_person_to_read_but_not_where_nothing_was_written(split, shot, status, result):
    decide(split, choice="words", words="Show the host alone first.")

    def tells(r):
        r["told_in"] = [] if shot is None else [{"correction": 1, "shot_id": r["shots"][shot]["shot_id"], "when": "end"}]
    split.provider.reply = lambda: reply(split, tells)
    start(preview())
    work(split)
    a = latest(split)
    assert (a["status"], a["result"]["corrections"][0]["result"]) == (status, result)


def test_data_that_says_it_beside_an_unchanged_shot_is_not_enough(split):
    def elsewhere(r):
        r["shots"][4]["positions"] = said([], [person(HOST, first=False, posture="standing")])
        r["shots"][-1].update(exit_state="The host is sitting.", positions=said([], [person(HOST, first=False, posture="sitting")]))
        r["told_in"] = [{"correction": 1, "shot_id": r["shots"][4]["shot_id"], "when": "end"}]
    a = divided(split, elsewhere)
    assert (a["status"], a["result"]["corrections"][0]["result"]) == (restage.UNMET, restage.NOT_MET)


@pytest.mark.parametrize(("line", "status"), [('Host says "Welcome home." "Sit down."', restage.READY), ("Sits.", restage.FAILED), ('Says "Welcome home." "Sit."', restage.FAILED)])
def test_what_is_said_aloud_is_never_lost(split, line, status):
    last = next(s for s in now(split)["direction"]["shots"] if s["shot_id"] == LAST)
    def acts(words):
        return [{"actor_ref": HOST, "beat_id": "S02_B09", "instruction": words}]
    last["acting"] = acts('Host says "Welcome home." "Sit down."')
    now(split)["directionDigest"] = now(split)["sceneGraphDigest"] = rc3_direction.direction_digest(now(split)["direction"])
    now(split)[pos.KEY]["shots"][LAST]["words"] = pos.words_digest(last)

    def says(r):
        r["shots"][-2]["acting"], r["shots"][-1]["acting"] = [], acts(line)
    assert divided(split, says)["status"] == status


def test_a_line_may_be_cut_in_two():
    def shot(*lines):
        return {"acting": [{"actor_ref": who, "instruction": line} for who, line in lines]}
    whole = [shot(("A", 'Says "Come in, sit down."'), ("B", "“네.”"))]
    assert core._aloud(whole) == core._aloud([shot(("A", 'Says "Come in,"')), shot(("B", '"네"'), ("A", 'Goes on: "sit down."'))])
    assert core._aloud(whole) != core._aloud([shot(("B", 'Says "Come in, sit down."'), ("A", "“네.”"))])


def test_the_code_names_the_shots_and_their_scene_whatever_the_reply_calls_them(split):
    def called(r):
        for n, s in enumerate(r["shots"]):
            s.update(shot_id=f"SH00{n + 4}", scene_id=NEXT)
        r["told_in"][0]["shot_id"] = "SH0010"
    a = divided(split, called)
    assert a["status"] == restage.READY and [s["shotId"] for s in a["result"]["shotsNow"]] == NEW


def test_a_staging_of_other_shots_is_refused_and_can_be_asked_for_again(split):
    divided(split)
    a = staged(split, lambda s: s["shots"].pop())
    assert (a["status"], a["why"], a["stage"]) == (restage.FAILED, "not_usable", True)
    b = staged(split)
    assert b["status"] == restage.READY and len(split.provider.asked) == 3


def test_where_the_staging_differs_from_the_new_words_it_is_asked_and_holds_the_approval(split):
    divided(split)
    a = staged(split, lambda s: s["shots"][-1]["events"].append(ev("sit", HOST, refs=[])))
    assert a["status"] == restage.READY and a["result"]["corrections"][0]["stagingNext"] is True
    (q,) = (q for q in a["result"]["newQuestions"] if q["shotId"] == NEW[-1])
    assert (q["direction"], q["staging"]) == ("standing", "sitting")
    after = settle("approve", a["id"])
    assert after["holding"] >= 1 and pr.refusal(now(split)) is not None


def test_dividing_is_offered_where_one_shot_could_not_tell_it_and_while_the_decision_stands(split):
    decide(split)
    assert not review(split)["restage"].get("splitScenes")
    split.provider.reply = lambda: {"shots": [{"shot_id": LAST, "can_be_told": "no", **{k: "x" for k in words_prompt.TEXTS}, "acting": [], "positions": pos.as_told(pos.of_shot(now(split), LAST))}]}
    shown = go(route.preview_rc4_scene_restage(route.Rc4SceneRestageRequest(**ASK, scene_id=SCENE, part="direction"), OWNER))
    start(shown, "direction")
    work(split)
    assert latest(split)["why"] == "needs_split" and review(split)["restage"]["splitScenes"] == [SCENE]
    settle("reject", latest(split)["id"])
    assert review(split)["restage"]["splitScenes"] == [SCENE], "closing the message does not take the way out away"
    split.provider.reply = lambda: reply(split, lambda r: r.update(can_be_told="no"))
    start(preview())
    work(split)
    assert latest(split)["why"] == "needs_script" and review(split)["restage"]["splitScenes"] == [], "only another script helps"


def test_a_failed_or_undone_division_can_be_asked_for_again(split):
    divided(split, _drop)
    assert review(split)["restage"]["splitScenes"] == [SCENE]
    split.provider.reply = lambda: reply(split)
    start(preview())
    work(split)
    assert review(split)["restage"]["splitScenes"] == [] and latest(split)["stage"] is True
    a = staged(split)
    settle("approve", a["id"])
    assert review(split)["restage"]["splitScenes"] == []
    settle("undo", a["id"])
    assert review(split)["restage"]["splitScenes"] == [SCENE]


# --- late, twice, too dear ------------------------------------------------------------------------------------------------------


def _touch(st):
    now(st)["direction"]["shots"][-1]["purpose"] = "Something else."
    now(st)["directionDigest"] = now(st)["sceneGraphDigest"] = rc3_direction.direction_digest(now(st)["direction"])


def test_a_late_answer_is_never_used(split):
    decide(split)

    def late():
        _touch(split)
        return reply(split)
    split.provider.reply = late
    start(preview())
    work(split)
    assert (latest(split)["status"], latest(split)["why"]) == (restage.OUTDATED, "changed")
    assert refused(preview, "split_staging") == (409, "no_split")


def test_new_shots_cannot_be_staged_once_the_direction_changed(split):
    divided(split)
    shown = preview("split_staging")
    _touch(split)
    assert latest(split)["status"] == restage.OUTDATED and latest(split)["stage"] is False
    assert refused(start, shown, "split_staging") == (409, "changed") and len(split.provider.asked) == 1


def test_a_staging_that_comes_late_or_is_approved_late_is_never_used(split):
    divided(split)
    a = staged(split)
    _touch(split)
    before = copy.deepcopy(now(split))
    assert refused(settle, "approve", a["id"]) == (409, "changed") and untouched(now(split)) == untouched(before)


def test_a_task_delivered_twice_pays_once_in_both_steps(split):
    divided(split)
    work(split)
    staged(split)
    work(split)
    assert len(split.provider.asked) == 2


def test_the_price_that_was_agreed_to_holds(split):
    decide(split)
    shown = preview()
    assert refused(start, shown, max_usd=shown["maxUsd"] - 0.01) == (409, "price_changed")
    split.provider.reply = lambda: reply(split)
    start(shown)
    work(split)
    (asked,) = split.provider.asked
    from app.services import credits
    assert shown["maxUsd"] >= credits.get_text_cost(MODEL, len(asked["text"]) + len(asked["system_instruction"]), asked["max_output_tokens"]) and shown["maxUsd"] < 1.5


def test_the_second_step_is_of_the_shots_that_were_shown(split):
    divided(split)
    shown = preview("split_staging")
    settle("reject", latest(split)["id"])
    assert refused(start, shown, "split_staging") == (409, "no_split")
    split.provider.reply = lambda: reply(split)
    start(preview())
    work(split)
    assert refused(start, shown, "split_staging") == (409, "changed"), "another division than the one that was agreed to"


def test_the_undo_is_gone_once_something_else_changed(split):
    divided(split)
    a = staged(split)
    settle("approve", a["id"])
    _touch(split)
    assert latest(split)["undo"] is False and refused(settle, "undo", a["id"]) == (409, "changed")


# --- what was answered about shots that are gone ------------------------------------------------------------------------------------


def test_answers_about_the_earlier_shots_do_not_count_for_the_new_and_others_do():
    doc = {"directionDigest": "c", "sceneGraphDigest": "c", rs.EARLIER_DIGESTS: ["a", "b"], rs.SPLITS: {SCENE: {"since": "b", "last": 3}, NEXT: {"since": None, "last": 9}}}
    digests = rs.digests_of(doc)
    answer = lambda i, scene, digest: {"answerId": i, "itemId": i, "sceneId": scene, "directionDigest": digest}  # noqa: E731
    applied, stale = rs.latest_answers([answer("1", SCENE, "a"), answer("2", SCENE, "b"), answer("3", NEXT, "a"), answer("4", SCENE, "z")], digests)
    assert set(applied) == {"2", "3"} and len(stale) == 2
    assert rs.digests_of({"directionDigest": "c"}) == "c"


def test_an_episode_with_one_shot_more_than_its_length_wants_is_an_error_and_no_refusal(split, monkeypatch):
    monkeypatch.setattr(core.rc3_direction, "run_check_direction", lambda d, *a, **k: ["SHOT_BUDGET"] if len(d["shots"]) > 9 else [])
    monkeypatch.setattr(core.rc3_script, "validate", lambda *a: [])
    a = divided(split)
    assert a["status"] == restage.READY
    settle("approve", staged(split)["id"])
    assert "SHOT_BUDGET" in now(split)["checkErrors"]


def test_a_fault_that_was_there_is_the_same_fault_under_another_number():
    assert core._kinds(["SHOT_TEXT_POLICY:SH004", "SHOT_TEXT_POLICY:SH010"], {"SH004"}) == core._kinds(["SHOT_TEXT_POLICY:S01_SH10", "SHOT_TEXT_POLICY:SH010"], {"S01_SH10"})


# --- the switch -----------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("off", ["rc4_scene_split_enabled", "rc4_direction_rewrite_enabled"])
def test_off_nothing_can_be_asked_for_and_the_page_is_not_told(split, monkeypatch, off):
    decide(split)
    monkeypatch.setattr(route.get_settings(), off, False)
    assert refused(preview) == (404, "switched_off") and refused(preview, "split_staging") == (404, "switched_off")


def test_turned_off_nothing_finished_is_used_but_an_undo_still_is(split, monkeypatch):
    divided(split)
    a = staged(split)
    monkeypatch.setattr(route.get_settings(), "rc4_scene_split_enabled", False)
    assert latest(split)["stage"] is False if "stage" in latest(split) else True
    assert refused(settle, "approve", a["id"]) == (404, "switched_off")
    monkeypatch.setattr(route.get_settings(), "rc4_scene_split_enabled", True)
    settle("approve", a["id"])
    monkeypatch.setattr(route.get_settings(), "rc4_scene_split_enabled", False)
    settle("undo", a["id"])
    assert shots(split)[-1]["shot_id"] == LAST


@pytest.mark.parametrize("since", [{"viewpointsDigest": "v"}, {"viewpoints": {}}])
def test_an_undo_never_takes_a_later_choice_with_it(split, since):
    divided(split)
    a = staged(split)
    settle("approve", a["id"])
    now(split).update(since)
    assert refused(settle, "undo", a["id"]) == (409, "changed")


def test_the_restored_document_is_what_the_engine_gives_again(split):
    divided(split)
    a = staged(split)
    settle("approve", a["id"])
    doc = now(split)
    at = service.Moment(doc, split.db.docs[RUN], [], False, None, None)
    assert service._evaluated(replace(at), go(service._inputs(IDS)), {})["sceneGraphs"] == doc["sceneGraphs"]
    assert S3_KEY.format(SCENE) in split.files


def test_of_the_story_only_this_scene_is_sent():
    """``source_paragraphs`` as ``_story_paragraphs`` of the Direction's own job makes it: two dicts."""
    scene = {"scene_id": "A", "beats": [{"beat_id": "B1", "kind": "action", "text": "x", "actor_refs": [], "source_refs": ["P2"]}]}
    user = {"script": {"title": "t", "logline": "l", "scenes": [scene, {"scene_id": "B", "beats": []}]}, "brief": {},
            "source_paragraphs": {"paragraphs": {"P1": "one", "P2": "two", "P3": "three"}, "scenes": {"A": ["P1"], "B": ["P3"]}}}
    out = core._only(user, scene)
    assert out["source_paragraphs"] == {"paragraphs": {"P1": "one", "P2": "two"}, "scenes": {"A": ["P1"]}}
    assert [s["scene_id"] for s in out["script"]["scenes"]] == ["A"] and len(user["script"]["scenes"]) == 2


def test_what_nobody_could_accept_before_is_not_new_under_another_number():
    def record(shot, entity="C_A", rule="NOTE_WITHOUT_FIELD"):
        return {"S": {"stateValidation": {"findings": [{"rule": rule, "entity": entity, "attribute": "place", "shot": shot}], "violations": [{"code": rule, "shot_id": shot}],
                                          "reviewItems": [{"rules": [rule], "entity": entity, "attribute": f"{rule}:place:{shot}:0"}]}}}
    old, new = record("SH1"), record("SH7")
    assert rs.impossible(old, new, {"S"}) == ["S:NOTE_WITHOUT_FIELD"] and rs.impossible(old, new, {"S"}, {"S"}) == []
    for other in (record("SH7", entity="C_B"), record("SH7", rule="NOT_BURNING")):
        assert rs.impossible(old, other, {"S"}, {"S"})


# --- what the independent review of 2026-12-28 got past the checks ------------------------------------------------------------


def _reseal(st, said_of=None, **texts):
    """The stored Direction with other words in its last shot, or other data, as if it had been made so."""
    doc, run = now(st), st.db.docs[RUN]
    next(s for s in doc["direction"]["shots"] if s["shot_id"] == LAST).update(texts)
    doc["directionDigest"] = doc["sceneGraphDigest"] = rc3_direction.direction_digest(doc["direction"])
    ends = {LAST: said([], [person(HOST, first=False, posture="sitting")]), **(said_of or {})}
    doc[pos.KEY] = pos.record(doc["direction"], [ends.get(s["shot_id"], said()) for s in doc["direction"]["shots"]], run["script"], None, run["storyPack"])


@pytest.mark.parametrize("named", ["NEW_05", "NEW_06", "NEW_07"])
def test_told_in_another_shot_or_otherwise_at_the_decided_moment_it_is_not_told(split, named):
    """The new last shot still has the host sitting; the model points at an earlier shot where the host stood all along, at the first half,
    or at the very shot."""
    _reseal(split, {"SH008": said([], [person(HOST, first=False, posture="standing")])})

    def still_sits(r):
        r["shots"][-2]["positions"] = said([], [person(HOST, first=False, posture="standing")])
        r["shots"][-1].update(exit_state="The host is sitting.", positions=said([], [person(HOST, first=False, posture="sitting")]))
        r["told_in"] = [{"correction": 1, "shot_id": named, "when": "end"}]
    a = divided(split, still_sits)
    assert (a["status"], a["result"]["corrections"][0]["result"]) == (restage.UNMET, restage.NOT_MET)


def _placed(was, now_, shot, when=pos.END, one_picture=False):
    """``was``, ``now_``: ``(shot, script lines)``; a name in both is a shot that stayed."""
    def made_of(shots):
        return [{"shot_id": i if shots is was else f"n{i}", "primary_beat_ids": list(b), "composition": i} for i, b in shots]
    exact, others = core._place({"shotId": shot, "when": when}, made_of(was), made_of(now_), one_picture)
    return exact and (exact["shotId"][1:], exact["when"]), [(o["shotId"][1:], o["when"]) for o in others]


A, B, C, X = ("A", (1,)), ("B", (2, 3)), ("C", (4,)), ("X", ())  # X has no script line, as a supporting shot


@pytest.mark.parametrize(("was", "now_", "shot", "when", "one_picture", "found"), [
    ([A, B, C], [A, ("P", (2,)), ("Q", (3,)), C], "B", pos.END, False, (("Q", "end"), [])),
    ([A, B, C], [A, ("P", (2,)), ("Q", (3,)), C], "B", pos.START, False, (("P", "start"), [])),
    ([A, B, C], [A, ("P", (2,)), ("Q", (3,)), C], "B", pos.START, True, (("P", "start"), [("Q", "start")])),
    ([A, B], [A, ("P", (2, 3)), ("Q", ())], "B", pos.END, False, (("Q", "end"), [("P", "end")])),  # cut into one with the lines and one without
    ([A, B, X, C], [A, ("P", (2,)), ("Q", (3,)), X, C], "B", pos.END, False, (("Q", "end"), [])),  # the line-less shot that was there is not its end
    ([A, X, B], [A, X, ("P", (2,)), ("Q", (3,))], "B", pos.START, False, (("P", "start"), [])),
    ([A, X, C], [A, ("P", ()), ("Q", ()), C], "X", pos.END, False, (("Q", "end"), [("P", "end")])),  # the decided shot has no line itself
    ([A, B, C], [A, B, ("P", (4,)), ("Q", ())], "B", pos.END, False, (("B", "end"), [])),  # it stayed as it was
    ([A, B, C], [A, ("P", (2, 3, 4))], "B", pos.END, False, (None, [("P", "start"), ("P", "end")])),  # one shot runs over the place
    ([A, B, C], [A, ("P", (2,)), ("Q", (3,)), ("R", (4,))], "B", pos.END, False, (("Q", "end"), [])),  # both changed: by the lines
    ([A, B, C], [A, ("P", (2, 3)), ("Q", ()), ("R", (4,))], "B", pos.END, False, (None, [("P", "end"), ("Q", "end")])),  # whose is Q?
    ([A, X, C], [("P", (1,)), ("Q", ()), ("R", (4,))], "X", pos.START, False, (None, [("P", "start"), ("Q", "start"), ("R", "start")])),
    ([A, X, C], [A, C], "X", pos.END, False, (None, [])),
    ([A, B, X, C], [A, ("P", (2,)), X, ("Q", (3,)), C], "B", pos.END, False, (("Q", "end"), [])),  # the shot that stayed stands between the halves now
    ([A, X, B, C], [A, ("P", (2,)), X, ("Q", (3,)), C], "B", pos.START, False, (("P", "start"), [])),
    ([A, X, B, C], [A, ("P", (2,)), ("Q", (3,)), X, C], "B", pos.START, False, (("P", "start"), [])),  # or on their other side
    ([A, B, X, C], [X, A, ("P", (2,)), ("Q", (3,)), C], "B", pos.END, False, (None, [("Q", "end")])),  # it came to stand elsewhere: nobody knows what it was put into
    ([A, B, X], [A, ("P", (2, 3))], "B", pos.END, False, (None, [("P", "end")])),  # the line-less shot after it was merged into it
    ([A, X, B], [A, ("P", (2, 3))], "B", pos.START, False, (None, [("P", "start")])),
    ([B, X, C], [("P", (2, 3)), C, X], "B", pos.END, False, (None, [("P", "end")])),  # the shot without a line was moved: C is never B's end
    ([B, X, C], [("P", (2, 3)), ("Q", (4,)), X], "B", pos.END, False, (("P", "end"), [])),
    ([X, A, C, B], [A, C, ("P", (2,)), ("Q", (3,)), X], "B", pos.END, False, (None, [("Q", "end")])),
    ([B, X], [("P", (2, 3)), X, ("T", ())], "B", pos.END, False, (None, [("P", "end"), ("T", "end")])),  # whose is T, beyond the one that stayed?
    ([X, B], [("T", ()), X, ("P", (2, 3))], "B", pos.START, False, (None, [("P", "start"), ("T", "start")])),
    ([X, B], [B, ("P", ())], "X", pos.END, False, (None, [("P", "end")])),
    ([B, C, X], [("P", ()), ("Q", (2, 3)), C], "B", pos.START, False, (None, [("Q", "start"), ("P", "start")])),  # P may be X, rewritten and moved
    ([A, B, C], [A, B, ("T", ()), C], "B", pos.END, False, (None, [("T", "end"), ("B", "end")])),  # it stayed, and may go on in T
    ([A, B, C], [A, B, ("T", ()), C], "B", pos.START, False, (("B", "start"), [])),
    ([A, B, C], [A, B, ("T", ()), C], "B", pos.START, True, (("B", "start"), [("T", "start")])),
    ([A, B, C], [A, ("P", (2, 3)), ("Q", ()), C], "B", pos.START, True, (("P", "start"), [("Q", "start")])),  # a half without a line is a picture of it too
    ([A, B, X], [X, ("P", (1,)), B], "A", pos.START, False, (None, [("P", "start")])),
])
def test_the_place_of_a_decision_is_found_between_the_shots_that_stayed(was, now_, shot, when, one_picture, found):
    assert _placed(was, now_, shot, when, one_picture) == found


def test_of_shots_that_read_alike_none_is_taken_for_another():
    def alike(was, now_):
        return core._alike([{"shot_id": f"o{k}", "composition": c} for k, c in enumerate(was)], [{"shot_id": f"n{k}", "composition": c} for k, c in enumerate(now_)])
    assert alike("AXX", "APXX") == {"n0": "o0", "n2": "o1", "n3": "o2"} and alike("AXX", "APX") == {"n0": "o0"} == alike("AX", "AXX")


def test_in_no_division_is_a_certain_moment_one_of_another_shot():
    """Random divisions, with the shots kept, cut, joined, moved, dropped and added: a certain moment is flush with the decided shot's own
    line or at a shot without one, never at a copy of another shot, and never where a shot that stayed was moved."""
    rnd, certain = random.Random(7), 0
    for _ in range(4000):
        n, was = 0, []
        for k in range(rnd.randint(2, 5)):
            has = rnd.choice((0, 1, 1, 2, 3))
            was.append((f"O{k}", tuple(range(n, n + has))))
            n += has
        now_ = []
        for name, has in was:
            if (how := rnd.random()) < 0.4:
                now_.append((name, has))
            elif how < 0.9 or has:
                cut = rnd.randint(0, len(has))
                now_ += [(f"{name}a", has[:cut]), (f"{name}b", has[cut:])] if rnd.random() < 0.6 else [(f"{name}c", has)]
        for i in [i for i, x in enumerate(now_) if not x[1] and rnd.random() < 0.3]:
            now_.insert(rnd.randint(0, len(now_) - 1), now_.pop(i))
        shot, has = rnd.choice(was)
        for when in (pos.START, pos.END):
            exact, _ = _placed(was, now_, shot, when, rnd.random() < 0.3)
            if exact is None or exact[0] == shot:
                continue
            certain += 1
            of, names = dict(now_)[exact[0]], [i for i, _ in was]
            assert exact[0] not in names and (not of or of[0 if when == pos.START else -1] == has[0 if when == pos.START else -1]), (was, now_, shot, when, exact)
            kept = [names.index(i) for i, _ in now_ if i in names]
            assert kept == sorted(kept), (was, now_, shot, when, exact)
    assert certain > 1500


def _relined(st, beats, ends):
    """The stored Direction with its scene's lines on other shots, and ``ends`` as where the host is at the end of some."""
    doc, run = now(st), st.db.docs[RUN]
    left = [b["beat_id"] for s in run["script"]["scenes"] if s["scene_id"] == SCENE for b in s["beats"]]
    for shot, n in zip(shots(st), beats, strict=True):
        shot["primary_beat_ids"] = [left.pop(0) for _ in range(n)]
    assert not left
    doc["shotBeats"] = rc3_direction.shot_beats(doc["direction"], run["script"])
    _reseal(st, {LAST: said(), **{s: _ends(p) for s, p in ends.items()}})


def _ends(posture):
    return said([], [person(HOST, first=False, posture=posture)]) if posture else said()


def _decided(st, shot, change):
    q = next(q for q in review(st)["questions"] if (q["shotId"], q["what"]) == (shot, "posture"))
    go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(**ASK, direction_digest=now(st)["directionDigest"], question_id=q["id"], basis=q["basis"],
                                                                  choice="value", value="standing", target="direction"), OWNER))
    st.provider.reply = lambda: reply(st, change)
    start(preview())
    work(st)
    a = latest(st)
    return a["status"], a["result"]["corrections"][0]["result"]


def _last_cut(first, second, lines=None):
    """The last shot's halves: what the host is said to do at the end of each, with all its lines in the first."""
    def change(r):
        one, two = r["shots"][-2:]
        one["primary_beat_ids"], two["primary_beat_ids"] = [*one["primary_beat_ids"], *two["primary_beat_ids"]], []
        for half, posture in ((one, first), (two, second)):
            half.update(exit_state=f"The host is {posture}." if posture else "The visitor stares.", positions=_ends(posture))
    return change


@pytest.mark.parametrize(("lines", "first", "second", "told"), [
    (1, "sitting", "standing", (restage.READY, restage.READ)),  # one line, two shots: only the second can show it
    (1, "standing", "sitting", (restage.UNMET, restage.NOT_MET)),
    (2, "standing", None, (restage.READY, restage.UNSURE)),  # a picture of somebody else after it: a person is to look
    (2, "sitting", None, (restage.UNMET, restage.NOT_MET)),
    (0, "sitting", "standing", (restage.READY, restage.READ)),  # the decided shot has no line at all
    (0, "standing", "sitting", (restage.UNMET, restage.NOT_MET)),
])
def test_a_half_without_a_script_line_is_a_part_of_its_shot(split, lines, first, second, told):
    _relined(split, {0: (1, 2, 2, 2, 2, 0), 1: (2, 2, 2, 1, 1, 1), 2: BEATS_OF_THE_SCENE}[lines], {LAST: "sitting"})
    assert _decided(split, LAST, _last_cut(first, second)) == told


BEATS_OF_THE_SCENE = tuple(BEATS[f"SH{n:03d}"] for n in range(4, 10))


@pytest.mark.parametrize(("says", "after", "told"), [("sitting", "standing", (restage.UNMET, restage.NOT_MET)), ("standing", "lying", (restage.READY, restage.READ))])
def test_a_shot_without_a_line_that_was_there_already_tells_nothing_of_the_one_before(split, says, after, told):
    _relined(split, (1, 2, 2, 2, 2, 0), {"SH008": "sitting", LAST: after})

    def cut_before_last(r):
        old = {s["shot_id"]: s for s in shots(split)}
        eight = r["shots"][4]
        one, two = copy.deepcopy(eight), copy.deepcopy(eight)
        one.update(primary_beat_ids=eight["primary_beat_ids"][:1], positions=said(), exit_state="Halfway.")
        two.update(primary_beat_ids=eight["primary_beat_ids"][1:], positions=_ends(says), exit_state=f"The host is {says}.")
        last = {**eight, **copy.deepcopy(old[LAST]), "asset_ids": [], "positions": _ends(after)}
        r["shots"] = [*r["shots"][:4], one, two, last]
        for n, s in enumerate(r["shots"], start=1):
            s["shot_id"] = f"NEW_{n:02d}"
        r["told_in"] = [{"correction": 1, "shot_id": "NEW_07", "when": "end"}]
    assert _decided(split, "SH008", cut_before_last) == told


@pytest.mark.parametrize(("first", "last", "told"), [("standing", "sitting", (restage.UNMET, restage.NOT_MET)), ("sitting", "standing", (restage.READY, restage.READ))])
def test_a_shot_that_stayed_may_stand_between_the_halves(split, first, last, told):
    _relined(split, (1, 2, 2, 2, 2, 0), {"SH008": "sitting"})

    def around(r):
        one, two = copy.deepcopy(r["shots"][4]), copy.deepcopy(r["shots"][4])
        for half, lines, posture in ((one, one["primary_beat_ids"][:1], first), (two, two["primary_beat_ids"][1:], last)):
            half.update(primary_beat_ids=lines, positions=_ends(posture), exit_state=f"The host is {posture}.")
        stayed = {**two, **copy.deepcopy(shots(split)[-1]), "asset_ids": [], "positions": said()}
        r["shots"] = [*r["shots"][:4], one, stayed, two]
        for n, s in enumerate(r["shots"], start=1):
            s["shot_id"] = f"NEW_{n:02d}"
    assert _decided(split, "SH008", around) == told
    assert latest(split)["result"]["shotsNow"][5]["sameAs"] == LAST


def test_a_shot_that_stayed_may_go_on_in_a_new_one(split):
    _relined(split, BEATS_OF_THE_SCENE, {LAST: "sitting"})

    def goes_on(r):
        rise = r["shots"][-1]
        rise.update(primary_beat_ids=[], exit_state="The host is standing.", positions=_ends("standing"))
        r["shots"][-2] = {**rise, **copy.deepcopy(shots(split)[-1]), "shot_id": r["shots"][-2]["shot_id"], "asset_ids": [], "positions": _ends("sitting")}
    assert _decided(split, LAST, goes_on) == (restage.READY, restage.UNSURE)
    assert latest(split)["result"]["shotsNow"][-2]["sameAs"] == LAST


def test_a_staging_that_follows_words_that_are_otherwise_is_said(split):
    """Nobody can be sure whose the new shot beyond the one that stayed is: the first says standing, the last sitting, and so is it staged."""
    _relined(split, (1, 2, 2, 2, 2, 0), {"SH008": "sitting"})

    def beyond(r):
        one, two = copy.deepcopy(r["shots"][4]), copy.deepcopy(r["shots"][4])
        one.update(positions=_ends("standing"), exit_state="The host is standing.")
        two.update(primary_beat_ids=[], positions=_ends("sitting"), exit_state="The host is sitting.")
        r["shots"] = [*r["shots"][:4], one, {**two, **copy.deepcopy(shots(split)[-1]), "asset_ids": [], "positions": said()}, two]
        for n, s in enumerate(r["shots"], start=1):
            s["shot_id"] = f"NEW_{n:02d}"
    assert _decided(split, "SH008", beyond) == (restage.READY, restage.UNSURE)
    second = staged(split, lambda s: s["shots"][-1]["events"].append(ev("sit", HOST, refs=[])))
    (c,) = second["result"]["corrections"]
    assert (c["result"], c["stagingNext"]) == (restage.UNSURE, True)


def test_a_staging_that_is_otherwise_where_the_words_are_silent_is_said(split):
    _relined(split, BEATS_OF_THE_SCENE, {LAST: "sitting"})
    assert _decided(split, LAST, _last_cut("standing", None)) == (restage.READY, restage.UNSURE)
    second = staged(split, lambda s: s["shots"][-1]["events"].append(ev("sit", HOST, refs=[])))
    (c,) = second["result"]["corrections"]
    assert (second["status"], c["result"], c["stagingNext"]) == (restage.READY, restage.UNSURE, True)


@pytest.mark.parametrize(("begins", "ends", "told"), [("standing", "sitting", (restage.READY, restage.UNSURE)), ("sitting", "lying", (restage.UNMET, restage.NOT_MET))])
def test_where_a_new_shot_runs_over_the_moment_a_person_has_to_look(split, begins, ends, told):
    _relined(split, BEATS_OF_THE_SCENE, {"SH008": "sitting"})

    def joined(r):
        eight, *halves = r["shots"][4:]
        eight.update(primary_beat_ids=[b for s in (eight, *halves) for b in s["primary_beat_ids"]], entry_state=f"The host is {begins}.", exit_state=f"The host is {ends}.",
                     positions=said([person(HOST, posture=begins)], [person(HOST, first=False, posture=ends)]))
        r["shots"] = [*r["shots"][:4], eight]
    assert _decided(split, "SH008", joined) == told


def test_what_else_was_answered_about_the_scene_is_said_before_it_is_left_behind(split):
    _reseal(split, {"SH004": said([person(HOST, posture="lying")], [])})
    for q in [q for q in review(split)["questions"] if q["state"] == pr.OPEN]:
        answer = {"choice": "words", "words": "The host lies on the left bed.", "target": "staging"} if q["shotId"] == "SH004" else {"choice": "value", "value": "standing", "target": "direction"}
        go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(**ASK, direction_digest=now(split)["directionDigest"], question_id=q["id"], basis=q["basis"], **answer), OWNER))
    split.provider.reply = lambda: reply(split, lambda r: r.update(can_be_told=""))
    start(preview())
    work(split)
    (told,) = review(split)["restage"]["leftBehind"][SCENE]
    assert (told["shotId"], told["what"], told["words"]) == ("SH004", "in_picture", "The host lies on the left bed."), "before it is paid for"
    split.provider.reply = lambda: reply(split)
    start(preview())
    work(split)
    first, second = latest(split), staged(split)
    assert first["result"]["leftBehind"] == second["result"]["leftBehind"] == [told]
    settle("approve", second["id"])
    assert not pr._tips(now(split)), "they are gone, as was said"


@pytest.mark.parametrize(("was", "now_", "status"), [
    ("Rain.", 'The host whispers "I killed him."', restage.FAILED),  # said for the first time
    ('Narration: "He never came back."', "Quiet room tone.", restage.FAILED),  # said no more
    ('Narration: "He never came back."', 'Narration: "He never came back."', restage.FAILED),  # in both halves: said twice
    ('Narration: "He never came back."', None, restage.READY),
])
def test_a_voice_nobody_acts_is_never_added_lost_or_doubled(split, was, now_, status):
    _reseal(split, audio_intent=was)

    def sounds(r):
        r["shots"][-2]["audio_intent"], r["shots"][-1]["audio_intent"] = (now_, now_) if now_ else ('Narration: "He never"', 'Narration goes on: "came back."')
    a = divided(split, sounds)
    assert (a["status"], a["why"]) == (status, None if status == restage.READY else "not_usable")


def _shot(audio="", acting=(), **texts):
    return {"audio_intent": audio, "acting": [{"actor_ref": HOST, "instruction": a} for a in acting], **texts}


@pytest.mark.parametrize(("was", "now_", "otherwise"), [
    ([_shot('She: "Welcome home."', ['Says "Welcome home."'])], [_shot("Room tone."), _shot("Close.", ['Says "Welcome home."'])], False),  # still acted
    ([_shot('"He never came back."')], [_shot('"He never"'), _shot('"came back."')], False),
    ([_shot('"Welcome home. Sit down."', ['Says "Welcome home." "Sit down."'])], [_shot('"Welcome home."', ['Says "Welcome home."']), _shot('"Sit down."', ['Says "Sit down."'])], False),
    ([_shot('A voice: "네."', ['Says "네가 했어?"'])], [_shot("Rain.", ['Says "네가 했어?"'])], True),  # the unseen voice is gone
    ([_shot('A voice: "home"', ['Says "Welcome home."'])], [_shot('A voice: "home"', ['Says "Welcome home."']), _shot('A voice: "home"')], True),  # said twice
    ([_shot('"He never came back."', composition='A sign: "OPEN".')], [_shot('"He never"', composition='A sign: "OPEN".'), _shot('"came back."')], False),
    ([_shot('"네가 왜 여기 있어."')], [_shot('"네가 왜 여기 있어."'), _shot('속삭인다: "네."')], True),  # letters of a line are no line
    ([_shot("Rain.", ['Says "네가 왜 여기 있어."'])], [_shot('속삭인다: "네."', ['Says "네가 왜 여기 있어."'])], True),
    ([_shot('"Who?" then "Me."')], [_shot('"Me."'), _shot('"Who?"')], True),  # in another order
    ([_shot(composition='A sign: "OPEN".')], [_shot(composition="A sign.")], True),
])
def test_what_is_quoted_beside_the_acting_is_what_was_there(was, now_, otherwise):
    assert core._quoted_otherwise(was, now_) is otherwise


def test_a_new_sign_in_the_picture_is_not_the_models_to_write(split):
    assert divided(split, lambda r: r["shots"][-1].update(exit_state='The host is standing. A voice says "Run!"'))["why"] == "not_usable"


def test_a_shot_that_reads_the_same_is_the_same(split):
    was, kept = copy.deepcopy(shots(split)[1]), copy.deepcopy(pos.of_shot(now(split), "SH005"))

    def otherwise(r):
        r["shots"][1].update(purpose="Another purpose.", take={"path": "push_in", "reason": "z", "faces_seen": []}, positions=said([person(HOST, posture="lying")], []))
    a = divided(split, otherwise)
    assert a["result"]["shotsNow"][1]["sameAs"] == "SH005"
    settle("approve", staged(split)["id"])
    doc = now(split)
    assert shots(split)[1] == {**was, "shot_id": NEW[1]} and pos.of_shot(doc, NEW[1]) == kept
    assert next(n for n in doc["reading"]["shots"] if n["shot_id"] == NEW[1])["take"]["path"] == "static"


def test_the_shots_come_with_their_script_lines_and_what_they_are_for(split):
    result = divided(split)["result"]
    script = {b["beat_id"]: b["text"] for s in split.db.docs[RUN]["script"]["scenes"] for b in s["beats"]}
    last = next(s for s in now(split)["direction"]["shots"] if s["shot_id"] == LAST)
    assert [s["lines"] for s in result["shotsNow"][-2:]] == [[script[b]] for b in last["primary_beat_ids"]] and all(script[b] for b in last["primary_beat_ids"])
    assert result["shotsNow"][-1]["purpose"] == f"purpose of {LAST}."


def test_a_later_scene_that_did_not_change_is_not_said_to_but_its_pictures_are(split):
    before = copy.deepcopy(now(split)["sceneGraphs"])
    divided(split)
    second = staged(split)
    settle("approve", second["id"])
    doc, result = now(split), second["result"]
    assert all(doc["sceneGraphs"][s] == g for s, g in before.items() if s != SCENE)
    assert result["othersIn"] == [] and set(result["drawnAfter"]) == set(doc[versions.FIELD]["changed"]) - {*NEW, *(f"SH{n:03d}" for n in range(4, 10))}


def test_nothing_is_offered_while_the_script_has_to_change(split):
    _reseal(split, {"SH004": said([person(HOST, posture="lying")], [])})
    for q in review(split)["questions"]:
        answer = {"value": "standing", "target": "direction"} if q["shotId"] == LAST else {"value": q["direction"]["value"], "target": "staging"}
        go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(**ASK, direction_digest=now(split)["directionDigest"], question_id=q["id"], basis=q["basis"], choice="value", **answer), OWNER))
    assert review(split)["restage"]["waiting"]
    split.provider.reply = lambda: reply(split, lambda r: r.update(can_be_told="no"))
    start(preview())
    work(split)
    shown = review(split)["restage"]
    assert (shown["latest"]["why"], shown["waiting"], shown["waitingWords"], shown["splitScenes"]) == ("needs_script", {}, {}, [])
    shown = settle("reject", shown["latest"]["id"])["restage"]
    assert (shown["waitingWords"], shown["splitScenes"]) == ({SCENE: 1}, [SCENE]), "the words alone were tried already"
