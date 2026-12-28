"""One scene staged again with a person's decisions (spatial ownership, stage 4B). A whole v4 Direction of two scenes that follow each
other, in the in-memory store, and a provider that answers what the test gives it: right, wrong, late, unreadable. Offline and $0."""

from __future__ import annotations

import asyncio
import copy

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as route
from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc4_direction_positions as pos
from app.core import rc4_position_review as pr
from app.core import rc4_scene_restage as core
from app.prompts.rc3_staging import staging_bundle
from app.providers.llm.base import Usage
from app.workers import tasks
from app.workers.handlers import rc3_calls
from tests import test_rc3_derived_golden as golden
from tests import test_rc3_state_review_answers as answers_
from tests.rc4_e1_support import ev
from tests.test_rc3_state_review_accept import HOST
from tests.test_rc3_state_review_answers import OWNER, app_env  # noqa: F401 - a fixture
from tests.test_rc3_state_review_route_accept import (  # noqa: F401 - a fixture
    DIRECTION,
    RUN,
    _staged,
    registry,
)
from tests.test_rc4_direction_positions import person, said

SCENE, NEXT = "S02_MEETING", "S03_WARNING"
IDS = (golden.PROJECT, "r", "d")
SWITCHES = ("rc4_scene_restage_enabled", "rc4_position_review_enabled", "rc4_staging_versions_enabled")
MODEL = "gemini-4-neon"
TOOK = {"inputTokens": 12000, "outputTokens": 6000, "thinkingTokens": 9000}
S3_KEY = "rc3/p/r/direction/d/03s_staging_{}_a1.json"


class _Txn(answers_._Txn):
    def set(self, ref, data):
        self.writes.append(("set", ref.path, copy.deepcopy(data)))

    def commit(self):
        for kind, path, data in self.writes:
            if kind == "set":
                self.db.docs[path] = data
        self.writes, kept = [w for w in self.writes if w[0] != "set"], self.writes
        super().commit()
        self.writes = kept


class Provider:
    """Gives ``reply`` (a function of what is asked), once."""

    def __init__(self):
        self.reply, self.asked = None, []

    async def generate_structured(self, model, text, schema, **kwargs):
        self.asked.append({"model": model, "text": text, "schema": schema, **kwargs})
        out = self.reply()
        if asyncio.iscoroutine(out):
            out = await out
        if isinstance(out, Exception):
            raise out
        return out, Usage(input_tokens=13000, output_tokens=7000, total_tokens=30000, thinking_tokens=10000)


def _loose(schema):
    """The staging schema as far as these older scenes fill it in."""
    if isinstance(schema, list):
        return [_loose(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    return {k: {} if k == "actor" else _loose(v) for k, v in schema.items() if k not in ("required", "additionalProperties", "minItems")}


def _ordinary_schema():
    return _loose(staging_bundle(True, True, True, True, True, True, True, True, constrained_v4=True)[1])


@pytest.fixture
def made(app_env, monkeypatch, registry):  # noqa: F811
    """The Direction with positions as data: at the end of the first scene's last shot the host sits; staged, they stand."""
    st = _staged(app_env, monkeypatch)
    for name in SWITCHES:
        monkeypatch.setattr(route.get_settings(), name, True)
    monkeypatch.setattr(route.get_settings(), "gemini_api_key", "test")
    monkeypatch.setattr(app_env.db, "transaction", lambda: app_env.db.transactions.append(_Txn(app_env.db)) or app_env.db.transactions[-1])
    doc = st.db.docs[DIRECTION]
    shots = doc["direction"]["shots"]
    for shot in shots:
        shot.setdefault("entry_state", "The host is there.")
        shot.setdefault("exit_state", "The host is there.")
    ends = {"SH009": said([], [person(HOST, first=False, posture="sitting")])}
    pack = {"entities": [{"entity_id": HOST, "display_name": "Host"}]}
    run = st.db.docs[RUN]
    run["storyPack"] = {**(run.get("storyPack") or {}), "entities": (run.get("storyPack") or {}).get("entities") or pack["entities"]}
    doc[pos.KEY] = pos.record(doc["direction"], [ends.get(s["shot_id"], said()) for s in shots], run["script"], None, pack)
    doc["calls"] = [{"s3Key": S3_KEY.format(s), "usage": dict(TOOK)} for s in (SCENE, NEXT)]
    st.schema = _ordinary_schema()
    st.files = {S3_KEY.format(s): {"request": {
        "provider": "gemini", "model": MODEL, "system": "STORED RULES", "schema": st.schema,
        "user": {"scene": {"scene_id": s}, "shots": [{"shot_id": x["shot_id"]} for x in sg._scene(doc["sceneGraphs"][s]["graph"])["shots"]],
                 "assets": [], "initial_state": rs.initial_state(doc["sceneGraphs"], doc["stateChain"], s) or {"source": "episode_start"}}}}
        for s in (SCENE, NEXT)}

    async def stored(key):
        return copy.deepcopy(st.files[key])

    st.provider, st.queue = Provider(), []
    monkeypatch.setattr("app.services.s3.download_json_object", stored)
    monkeypatch.setattr("app.providers.llm.get_llm_provider", lambda _id: st.provider)
    st.saved = {}

    async def save(key, data):
        st.saved[key] = data
    monkeypatch.setattr(rc3_calls, "upload_json_object", save)
    st.booked = []

    async def book(job, **more):
        st.booked.append((job, more))
    monkeypatch.setattr(rc3_calls, "book_rc3_call", book)

    async def kiq(*args):
        st.queue.append(args)
    monkeypatch.setattr(route.process_rc4_scene_restage, "kiq", kiq)
    monkeypatch.setattr(route, "require_series_of_project_access", _yes)
    monkeypatch.setattr(route, "require_project_access", _yes)
    monkeypatch.setattr(route, "require_project_decider", _yes)
    monkeypatch.setattr(route, "enforce_spend", _yes)
    monkeypatch.setattr("app.api.video_key_access.has_project_access", _yes)
    monkeypatch.setattr("app.api.rc3_access.require_series_of_project_access", _yes)
    monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: app_env.service)
    return st


async def _yes(*args, **kwargs):
    return True


ASK = {"project_id": golden.PROJECT, "run_id": "r", "direction_id": "d"}


def go(coroutine):
    return asyncio.run(coroutine)


def now(st):
    return st.db.docs[DIRECTION]


def review(st):
    return go(route.read_rc4_position_review(route.Rc4PositionReviewRequest(**ASK), OWNER))


def decide(st, choice="value", **more):
    (q,) = (q for q in review(st)["questions"] if q["state"] == pr.OPEN)
    return go(route.decide_rc4_position(route.Rc4PositionDecisionRequest(
        **ASK, direction_digest=now(st)["directionDigest"], question_id=q["id"], basis=q["basis"], choice=choice,
        **({"value": q["direction"]["value"], "target": "staging"} if choice == "value" else {}), **more), OWNER))


def preview(scene=SCENE):
    return go(route.preview_rc4_scene_restage(route.Rc4SceneRestageRequest(**ASK, scene_id=scene), OWNER))


def start(shown, **more):
    return go(route.start_rc4_scene_restage(route.Rc4SceneRestageStartRequest(
        **ASK, scene_id=SCENE, **{"basis": shown["basis"], "max_usd": shown["maxUsd"], **more}), OWNER))


def work(st):
    return go(tasks.process_rc4_scene_restage(*st.queue[-1]))


def settle(action, attempt_id):
    return go(route.decide_rc4_scene_restage(route.Rc4SceneRestageDecisionRequest(**ASK, restaging_id=attempt_id, action=action), OWNER))


def reply(st, change=None, scene=SCENE):
    """The scene as it is staged, with ``change`` made to it, as the model writes it."""
    out = core.body(copy.deepcopy(now(st)["sceneGraphs"][scene]))
    if change:
        change(out["scene"])
    return out


def sits(scene):
    scene["shots"][-1]["events"].append(ev("sit", HOST, refs=[]))


def staged_again(st, change=sits):
    decide(st)
    st.provider.reply = lambda: reply(st, change)
    start(preview())
    work(st)
    return review(st)["restage"]["latest"]


def refused(call, *args, **kwargs):
    with pytest.raises(HTTPException) as raised:
        call(*args, **kwargs)
    return raised.value.status_code, raised.value.detail["code"]


# --- from the decision to the approval ----------------------------------------------------------------------------------------


def test_a_right_result_is_shown_then_approved_and_can_be_undone(made):
    before = copy.deepcopy(now(made))
    latest = staged_again(made)
    assert (latest["status"], latest["why"], latest["result"]["corrections"][0]["result"]) == (core.READY, None, core.MET), latest
    assert latest["result"]["corrections"][0]["now"] == "sitting" and latest["result"]["othersIn"] == []
    kept = {k: now(made)[k] for k in before if k != pr.FIELD}
    assert kept == {k: v for k, v in before.items() if k != pr.FIELD}, "nothing is used before it is approved"

    after = settle("approve", latest["id"])
    doc = now(made)
    was, is_ = (sg._scene(d["sceneGraphs"][SCENE]["graph"])["shots"] for d in (before, doc))
    assert was[:-1] == is_[:-1] and is_[-1]["events"][-1]["verb"] == "sit"
    assert doc["sceneGraphs"][NEXT] != before["sceneGraphs"][NEXT], "the scene after it follows from the new end"
    assert sg._scene(doc["sceneGraphs"][NEXT]["graph"])["shots"] == sg._scene(before["sceneGraphs"][NEXT]["graph"])["shots"]
    assert not [q for q in after["questions"] if q["shotId"] == "SH009"] and after["restage"]["waiting"] == {}
    assert after["restage"]["latest"]["status"] == core.APPROVED and after["restage"]["latest"]["undo"] is True
    assert rs.changed_scenes(doc["sceneGraphs"], rs.replay(doc["sceneGraphs"], doc["stateChain"], rs.script_beats(made.run["script"]),
                                                            digest=doc["directionDigest"], enforcement=rs.enforcement_of(doc)[1],
                                                            opening=rs.opening_of(doc)[0])["records"]) == []

    back = settle("undo", latest["id"])
    doc = now(made)
    for key in ("sceneGraphs", "checkErrors", "stateValidationSummary", *(f for f in rc3_derived.DERIVED_FIELDS if f in before)):
        assert doc[key] == before[key], key
    assert back["restage"]["latest"]["status"] == core.UNDONE and back["restage"]["waiting"] == {SCENE: 1}


def test_the_one_call_is_the_stored_request_with_the_corrections(made):
    staged_again(made)
    (asked,) = made.provider.asked
    assert (asked["model"], asked["max_retries"], asked["once"]) == (MODEL, 1, True)
    assert asked["schema"]["properties"] == made.schema["properties"]
    assert asked["system_instruction"].startswith("STORED RULES\n\nCORRECTIONS TO THIS SCENE")
    assert f'"about": "{HOST} (Host)"' in asked["text"] and '"must_be": "sitting"' in asked["text"] and '"shots_to_change"' in asked["text"]
    attempt = next(d for p, d in made.db.docs.items() if p[-2] == core.COLLECTION)
    assert asked["max_output_tokens"] == attempt["price"]["mostOutput"] == 32768 and attempt["costUsd"] > 0
    assert attempt["costUsd"] <= attempt["price"]["maxUsd"]


def test_a_task_delivered_twice_calls_once(made):
    staged_again(made)
    assert work(made) == {"status": "skipped"} and len(made.provider.asked) == 1


# --- wrong, late, failed -----------------------------------------------------------------------------------------------------


def test_a_result_that_is_not_as_chosen_is_never_offered(made):
    latest = staged_again(made, change=None)
    assert (latest["status"], latest["why"]) == (core.UNMET, core.NOT_AS_CHOSEN)
    assert refused(settle, "approve", latest["id"]) == (409, "changed")
    assert review(made)["restage"]["waiting"] == {SCENE: 1}, "the decision waits as before"
    assert settle("reject", latest["id"])["restage"]["latest"]["status"] == core.REJECTED


def test_what_nobody_asked_for_is_not_taken(made):
    def much(scene):
        sits(scene)
        scene["shots"][0]["events"].append(ev("stand", HOST, refs=[]))
        scene["shots"][1]["camera"]["size"] = "CU"
        scene["entry"]["characters"][0]["posture"] = "kneeling"
        scene["look"] = {"key_light": "neon"}
        scene["geography"]["zones"].append({"zone_id": "z_new", "description": "a new place"})

    before = copy.deepcopy(now(made))
    latest = staged_again(made, much)
    assert latest["status"] == core.READY, latest
    settle("approve", latest["id"])
    was, is_ = (sg._scene(d["sceneGraphs"][SCENE]["graph"]) for d in (before, now(made)))
    assert {k: v for k, v in was.items() if k != "shots"} == {k: v for k, v in is_.items() if k != "shots"} and was["shots"][:-1] == is_["shots"][:-1]


@pytest.mark.parametrize("meanwhile", ["direction", "decision", "staging", "newer"])
def test_a_late_result_is_never_used(made, meanwhile):
    decide(made)

    def changed():
        out = reply(made, sits)
        doc = now(made)
        if meanwhile == "direction":
            doc["directionDigest"] = "another"
        elif meanwhile == "staging":
            sg._scene(doc["sceneGraphs"][NEXT]["graph"])["shots"][0]["camera"]["size"] = "LS"
        elif meanwhile == "newer":
            made.db.docs[(*RUN, "directions", "d2")] = {"createdAt": doc["createdAt"].replace(year=2027)}
        else:
            (tip,) = doc[pr.FIELD]["decisions"].values()
            tip["decisionId"] = "another"
        made.before = copy.deepcopy(doc)
        return out

    made.provider.reply = changed
    start(preview())
    assert work(made)["status"] == core.OUTDATED
    assert {k: v for k, v in now(made).items() if k != core.FIELD} == {k: v for k, v in made.before.items() if k != core.FIELD}
    latest = now(made)[core.FIELD]
    assert latest["status"] == core.OUTDATED and refused(settle, "approve", latest["id"])[0] == 409


def test_a_ready_result_goes_out_of_date_with_the_staging(made):
    latest = staged_again(made)
    sg._scene(now(made)["sceneGraphs"][NEXT]["graph"])["shots"][0]["camera"]["size"] = "LS"
    seen = review(made)["restage"]["latest"]
    assert (seen["status"], seen["why"]) == (core.OUTDATED, "changed")
    assert refused(settle, "approve", latest["id"]) == (409, "changed")


@pytest.mark.parametrize("fault,why", [(RuntimeError("down"), "no_reply"), ({"scene": "none"}, "no_reply"), ({"scene": {}}, "not_usable"), ("shots", "not_usable")])
def test_a_failed_call_is_made_once_and_said(made, fault, why):
    decide(made)
    made.provider.reply = lambda: reply(made, lambda s: s["shots"].pop()) if fault == "shots" else fault
    start(preview())
    assert work(made) == {"status": core.FAILED, "error": why} and len(made.provider.asked) == 1
    latest = review(made)["restage"]["latest"]
    assert latest["status"] == core.FAILED and (latest["costUsd"] or 0) >= 0
    made.provider.reply = lambda: reply(made, sits)
    assert start(preview())["restage"]["latest"]["status"] == core.RUNNING, "another yes, another try"


def test_a_queue_that_does_not_answer_charges_nothing(made, monkeypatch):
    decide(made)

    async def down(*args):
        raise RuntimeError("queue")
    monkeypatch.setattr(route.process_rc4_scene_restage, "kiq", down)
    assert refused(start, preview()) == (503, "queue_failed") and made.provider.asked == []
    assert review(made)["restage"]["latest"]["why"] == "queue_failed"


# --- before anything is paid ----------------------------------------------------------------------------------------------------


def test_the_preview_is_free_and_writes_nothing(made):
    decide(made)
    before = copy.deepcopy(made.db.docs)
    shown = preview()
    assert made.db.docs == before and made.provider.asked == [] and made.queue == []
    assert 0 < shown["estimateUsd"] < shown["maxUsd"] < 1 and shown["scenesAfter"] == [NEXT]
    assert shown["shots"] == ["SH009"] and shown["decisions"] == 1


def test_a_start_needs_a_yes_to_this_price_and_this_state(made):
    decide(made)
    shown = preview()
    assert refused(start, shown, max_usd=shown["maxUsd"] / 2) == (409, "price_changed")
    assert refused(start, shown, basis={**shown["basis"], "stagingDigest": "x"}) == (409, "changed")
    start(shown)
    assert refused(start, shown) == (409, "already_running")
    assert len(made.queue) == 1


def test_a_result_nobody_has_looked_at_holds_the_next_one(made):
    latest = staged_again(made)
    assert refused(lambda: start(preview())) == (409, "undecided")
    settle("reject", latest["id"])
    start(preview())


@pytest.mark.parametrize("fault,code", [
    ("nothing", "nothing_to_correct"), ("request", "no_request"), ("shots", "no_request"), ("ledger", "inputs_changed"), ("state", "state_mismatch"),
    ("script", "script_changed"), ("rerun", "rerun_required"), ("price", "no_price")])
def test_what_could_never_be_approved_is_refused_for_free(made, monkeypatch, fault, code):
    if fault != "nothing":
        decide(made)
    asked = made.files[S3_KEY.format(SCENE)]["request"]
    if fault == "request":
        now(made)["calls"] = []
    elif fault == "shots":
        asked["user"]["shots"].pop()
    elif fault == "ledger":
        monkeypatch.setattr(golden, "LEDGER", [*golden.LEDGER, golden._fact("ep1", golden.HOST, "condition", "bruised", key="b", scope="arc")])
    elif fault == "state":
        now(made)["stateValidationSummary"] = {**now(made)["stateValidationSummary"], "status": "other"}
    elif fault == "script":
        now(made).pop("shotBeats", None)
        now(made)["scriptDigest"] = "other"
    elif fault == "rerun":
        now(made)["checkErrors"] = [*now(made)["checkErrors"], "STAGING_FAILED:S09"]
    elif fault == "price":
        asked["model"] = "gemini-unknown"
    assert refused(preview)[1] == code
    assert made.provider.asked == []


@pytest.mark.parametrize("switch", [*SWITCHES, "rc3_constrained_staging_v4_enabled", "rc3_state_v2_readers_enabled"])
def test_off_nothing_is_there(made, monkeypatch, switch):
    decide(made)
    monkeypatch.setattr(route.get_settings(), switch, False)
    assert refused(preview) == (404, "not_found")
    if switch != "rc4_position_review_enabled":
        assert "restage" not in review(made)


# --- own words ---------------------------------------------------------------------------------------------------------------------


def test_own_words_open_the_whole_shot_and_are_never_called_right(made):
    decide(made, "words", words="The host ends up sitting on the floor.", target="staging")
    made.provider.reply = lambda: reply(made, sits)
    start(preview())
    work(made)
    latest = review(made)["restage"]["latest"]
    assert latest["status"] == core.READY and latest["result"]["corrections"][0]["result"] == core.OWN_WORDS


# --- which part of a reply is taken, in a scene staged with when each action happens ---------------------------------------------------


def _timed(**more):
    from tests.test_rc4_intent_mismatch import scene

    def at(event, when):
        return {**event, "timing": when, "action": None}
    return scene(timed=True, **more)["sceneGraphs"]["S1"], at


def _wants(what, when, value, shot="SH2", who=None, choice="value"):
    from tests.test_rc4_shot_agreement import MINA

    return {"questionId": "q", "decisionId": "d", "choice": choice, "words": "", "value": value, "what": what, "who": who or MINA, "label": "", "name": "",
            "when": when, "sceneId": "S1", "shotId": shot, "moments": [{"shotId": shot, "when": when}], "now": "standing"}


def test_the_shot_before_is_opened_only_where_a_shot_cannot_say_it_itself():
    record, _ = _timed()
    graph = record["graph"]
    wants = _wants(pr.POSTURE, "start", "sitting")
    assert list(core.scope([wants], graph, True).shots) == ["SH2"]
    assert list(core.scope([wants], graph, False).shots) == ["SH1", "SH2"]
    first_shot = core.scope([_wants(pr.POSTURE, "start", "sitting", "SH1")], graph, True)
    assert list(first_shot.shots) == ["SH1"] and first_shot.entry == {wants["who"]}
    framing = core.scope([_wants(pr.SIDE, "start", "left")], graph, False)
    assert list(framing.shots) == ["SH2"] and not framing.events and not framing.entry


def test_of_a_framing_decision_only_that_person_s_row_is_taken():
    from tests.test_rc4_shot_agreement import JUN, MINA

    record, at = _timed()
    body = core.body(record)
    reply = core.first.as_asked(copy.deepcopy(body))
    for shot in reply["scene"]["shots"]:
        for row in shot["in_frame"]:
            row["screen"] = "center"
        shot["events"] = [at(ev("sit", MINA, refs=[]), "during")]
    out = core.merged(body, reply, core.scope([_wants(pr.SIDE, "start", "center")], record["graph"], True), True)
    was, is_ = body["scene"]["shots"], out["scene"]["shots"]
    assert is_[0] == was[0] and is_[1]["events"] == was[1]["events"]
    sides = {r["entity_id"]: r["screen"] for r in is_[1]["in_frame"]}
    assert sides[MINA] == "center" and sides[JUN] == {r["entity_id"]: r["screen"] for r in was[1]["in_frame"]}[JUN]


def test_a_reply_with_other_shots_is_not_used():
    record, _ = _timed()
    body = core.body(record)
    may = core.scope([_wants(pr.SIDE, "start", "center")], record["graph"], True)
    for shots in ([], body["scene"]["shots"][:1], [*body["scene"]["shots"], body["scene"]["shots"][0]], body["scene"]["shots"][::-1]):
        with pytest.raises(core.SceneRestageError) as raised:
            core.merged(body, {**body, "scene": {**body["scene"], "shots": copy.deepcopy(shots)}}, may, True)
        assert raised.value.code == "not_usable"


@pytest.mark.parametrize("usage", [TOOK, None, {"inputTokens": 0}])
def test_the_maximum_holds_for_the_largest_reply_the_call_may_write(usage):
    from app.services import credits

    asked = {"model": MODEL, "system": "s" * 30000, "schema": {"x": "y" * 13000}, "user": {"scene": "z" * 5000}}
    price = core.price(asked, {**asked["user"], "previous_reply": "p" * 16000}, usage)
    most = (usage or {}).get("inputTokens") or 48000
    assert price["maxUsd"] >= credits.get_text_cost(MODEL, most, price["mostOutput"]) and price["estimateUsd"] < price["maxUsd"]


def test_a_scene_of_more_shots_is_said_to_cost_more_and_never_more_than_the_maximum():
    """The page trial of 2026-12-28: about $0.29 was shown for the staging of four shots where three had been, $0.31 to $0.40 was paid."""
    asked = {"model": MODEL, "system": "s" * 30000, "schema": {}, "user": {"shots": [1, 2, 3]}}
    same, more, many, fewer = (core.price(asked, {"shots": [1] * n}, TOOK, more=0) for n in (3, 4, 40, 2))
    assert same["estimateUsd"] < more["estimateUsd"] < many["estimateUsd"] <= many["maxUsd"]
    assert {p["mostOutput"] for p in (same, more, many, fewer)} == {same["mostOutput"]} and fewer["estimateUsd"] <= same["estimateUsd"]
    assert more["maxUsd"] == same["maxUsd"]
    huge = core.price(asked, asked["user"], {**TOOK, "outputTokens": 90000}, more=0)
    assert huge["estimateUsd"] <= huge["maxUsd"], "nor where the last reply was longer than one may be now"


# --- independent review, 2026-12-25 ----------------------------------------------------------------------------------------------------

VISITOR = "C_VISITOR_PRESENT"


def _played(doc, change, timed, choice="value"):
    """The first question answered as Direction says, ``change`` made by the reply, and what ``judge`` makes of what is kept."""
    from app.core import rc3_state_v2
    from tests.rc4_e1_support import scene_input
    from tests.test_rc4_position_review import RUN as STORY
    from tests.test_rc4_position_review import answered

    q = pr.review(doc, STORY)["questions"][0]
    doc = answered(doc, q, choice, target="staging", **({"value": q["direction"]["value"]} if choice == "value" else {"words": "she sits"}))
    asked, record = core.corrections(doc, STORY, "S1"), doc["sceneGraphs"]["S1"]
    body, may = core.body(record), core.scope(asked, record["graph"], timed)
    out = copy.deepcopy(core.first.as_asked(body) if timed else body)
    change(out["scene"])
    graph = core.merged(body, out, may, timed)
    walked = rc3_state_v2.evaluate_episode([scene_input(copy.deepcopy(graph), "S1", release="all", with_room=False, with_beats=False)])
    return core.judge(doc, {"sceneGraphs": {"S1": rc3_state_v2.scene_record(graph, walked["scenes"][0])}}, STORY, "S1", asked, may)


@pytest.fixture
def readers(monkeypatch):
    from app.core import rc3_state_v2

    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def test_somebody_who_is_gone_is_never_a_thing_that_cannot_be_told(readers):
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import MINA

    def unframed(scene):
        scene["shots"][0]["in_frame"] = [r for r in scene["shots"][0]["in_frame"] if r["entity_id"] != MINA]

    def absent(scene):
        next(c for c in scene["entry"]["characters"] if c["entity_id"] == MINA)["present"] = False
    for doc, change in ((said([person(MINA, side="right")]), unframed), (said([person(MINA, posture="sitting")]), absent),
                        (said([person(MINA, posture="sitting", seen=None)]), absent)):
        result = _played(scene_of(doc, timed=True), change, True)
        assert (result["status"], result["why"]) == (core.UNMET, core.NOT_AS_CHOSEN), result["corrections"]


@pytest.mark.parametrize("timed", [True, False])
def test_somebody_who_is_to_be_seen_from_the_start_can_be_there(readers, timed):
    from tests.test_rc4_intent_mismatch import HALL
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import JUN, MINA

    def there(scene):
        next(c for c in scene["entry"]["characters"] if c["entity_id"] == JUN)["present"] = True
        for shot in scene["shots"]:
            shot["events"] = [e for e in shot["events"] if e["verb"] != "enter"]
    doc = scene_of(said([person(MINA), person(JUN)]), timed=timed, absent=(JUN,), events=[ev("enter", JUN, to=HALL)])
    result = _played(doc, there, timed)
    assert [(c["what"], c["result"], c["now"]) for c in result["corrections"]] == [(pr.IN_PICTURE, core.MET, "yes")] and result["status"] == core.READY


def test_what_is_just_happening_is_said_to_be(readers):
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import MINA

    def sitting_down(scene):
        scene["shots"][0]["events"].insert(0, {**ev("sit", MINA), "timing": "under_way", "action": None})
    (c,) = _played(scene_of(said([person(MINA, posture="sitting")]), timed=True), sitting_down, True)["corrections"]
    assert (c["result"], c["underWay"], c["now"]) == (core.MET, True, "standing")


def test_own_words_name_the_locked_shots_where_somebody_else_changes(readers):
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import JUN, MINA

    def both(scene):
        scene["shots"][0]["events"] += [{**ev("sit", MINA), "timing": "before", "action": None}, {**ev("lie", JUN), "timing": "during", "action": None}]
    doc = scene_of(said([person(MINA, posture="sitting")]), timed=True)
    words, value = _played(doc, both, True, "words"), _played(doc, both, True)
    assert (words["status"], words["othersIn"]) == (core.READY, ["SH2"])
    assert (value["status"], value["why"], value["othersIn"]) == (core.UNMET, core.OTHERS_CHANGED, ["SH2"])


def test_nobody_else_changes_in_a_later_scene(made):
    def both(scene):
        sits(scene)
        scene["shots"][-1]["events"].append(ev("lie", VISITOR, refs=[]))
    latest = staged_again(made, both)
    later = [str(s["shot_id"]) for s in sg._scene(now(made)["sceneGraphs"][NEXT]["graph"])["shots"]]
    assert (latest["status"], latest["why"]) == (core.UNMET, core.OTHERS_CHANGED) and set(latest["result"]["othersIn"]) == set(later)


def test_what_the_engine_notes_at_an_event_is_no_change_of_its_shot():
    from tests.test_rc4_intent_mismatch import ENTRY, scene
    from tests.test_rc4_shot_agreement import JUN

    record = scene(timed=True, absent=(JUN,), events=[ev("open", JUN, target="front_door", to="open")],
                   second=[ev("enter", JUN, to=ENTRY, refs=["P1"])])["sceneGraphs"]["S1"]
    body = core.first.settled(core.first.as_asked(core.body(record)))
    out = core.first.as_asked(copy.deepcopy(body))
    out["scene"]["shots"][1]["events"] = [{**ev("enter", JUN, to=ENTRY, refs=["P1", "P2"]), "timing": "during", "action": None}]
    kept = core.merged(body, out, core.scope([_wants(pr.POSTURE, "end", "sitting", who=JUN)], record["graph"], True), True)
    assert core.first.as_asked(kept)["scene"]["shots"][0] == core.first.as_asked(body)["scene"]["shots"][0]
    assert kept["scene"]["shots"][1]["events"][0]["source_refs"] == ["P1", "P2"]


def test_a_queue_that_took_it_and_answered_with_an_error_is_told_as_running(made, monkeypatch):
    from app.services import rc4_scene_restage as service

    decide(made)
    made.provider.reply = lambda: reply(made, sits)

    async def kiq(*args):
        assert await service.take(route.get_rc3_run_service(), args[:3], args[3], args[4])
        raise TimeoutError("the broker's answer is lost")
    monkeypatch.setattr(route.process_rc4_scene_restage, "kiq", kiq)
    assert start(preview())["restage"]["latest"]["status"] == core.RUNNING


@pytest.mark.parametrize("fault,free", [("key", True), ("reply", False)])
def test_it_is_known_whether_it_cost_nothing_and_it_can_be_put_away(made, monkeypatch, fault, free):
    decide(made)
    made.provider.reply = lambda: RuntimeError("down")
    if fault == "key":
        monkeypatch.setattr(route.get_settings(), "gemini_api_key", "")
    start(preview())
    work(made)
    latest = review(made)["restage"]["latest"]
    assert (latest["status"], latest["costUsd"], latest["free"], len(made.provider.asked)) == (core.FAILED, None, free, 0 if free else 1)
    assert settle("reject", latest["id"])["restage"]["latest"]["status"] == core.REJECTED


def test_a_run_nobody_took_cost_nothing_and_one_under_way_cannot_be_put_away(made):
    decide(made)
    latest = start(preview())["restage"]["latest"]
    assert refused(settle, "reject", latest["id"]) == (409, "changed")
    attempt = next(d for p, d in made.db.docs.items() if p[-2] == core.COLLECTION)
    attempt["startedAt"] = "2020-01-01T00:00:00+00:00"
    lost = review(made)["restage"]["latest"]
    assert (lost["status"], lost["why"], lost["free"]) == (core.FAILED, "lost", True)
    attempt["takenAt"] = attempt["startedAt"]
    assert review(made)["restage"]["latest"]["free"] is False
    assert settle("reject", latest["id"])["restage"]["latest"]["status"] == core.REJECTED


# --- second round of the review ------------------------------------------------------------------------------------------------------


def _with_a_filled_bag(doc):
    """Mina wears a bag with a letter in it."""
    from app.core import rc3_state_v2
    from tests.rc4_e1_support import scene_input
    from tests.test_rc4_shot_agreement import MINA

    graph = core.body(doc["sceneGraphs"]["S1"])
    graph["scene"]["entry"]["props"] = [
        {"prop_id": "p_bag", "description": "a bag", "zone": None, "holder": MINA, "carry": "worn", "contained_in": None, "condition": ""},
        {"prop_id": "p_letter", "description": "a letter", "zone": None, "holder": None, "carry": None, "contained_in": "p_bag", "condition": ""}]
    walked = rc3_state_v2.evaluate_episode([scene_input(copy.deepcopy(graph), "S1", release="all", with_room=False, with_beats=False)])
    return {**doc, "sceneGraphs": {"S1": rc3_state_v2.scene_record(graph, walked["scenes"][0])}}


@pytest.mark.parametrize("chosen", ["place", "gone"])
def test_what_is_in_a_bag_goes_with_who_wears_it(readers, chosen):
    from tests.test_rc4_intent_mismatch import HALL
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import MINA

    end = person(MINA, first=False, place="복도") if chosen == "place" else person(MINA, first=False, here=False)
    doc = _with_a_filled_bag(scene_of(said([], [end]), timed=True))
    before = core.positions._Scene(doc["sceneGraphs"]["S1"]["graph"]).states["end"][1]

    def goes(scene):
        scene["shots"][0]["events"].append({**(ev("move", MINA, to=HALL) if chosen == "place" else ev("exit", MINA)), "timing": "during", "action": None})
    assert before["props"]["p_letter"]["contained_in"] == "p_bag"
    result = _played(doc, goes, True)
    assert result["othersIn"] == [] and result["why"] != core.OTHERS_CHANGED, result
    # which spot a Korean word for a room means is not settled by its English description (stage 4A): said, never guessed
    assert result["corrections"][0]["result"] == (core.UNSURE if chosen == "place" else core.MET), result["corrections"]


def test_whose_a_thing_is():
    props = {"bag": {"holder": "A"}, "box": {"contained_in": "bag"}, "ring": {"contained_in": "box"}, "cup": {"holder": None, "zone": "z"},
             "x": {"contained_in": "y"}, "y": {"contained_in": "x"}, "lost": {"contained_in": "nowhere"}}
    assert core._carried_by(props) == {"bag": "A", "box": "A", "ring": "A", "cup": None, "x": None, "y": None, "lost": None}


def test_own_words_about_the_picture_may_put_somebody_there(readers):
    from tests.test_rc4_intent_mismatch import HALL
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import JUN, MINA

    def there(scene):
        next(c for c in scene["entry"]["characters"] if c["entity_id"] == JUN)["present"] = True
        for shot in scene["shots"]:
            shot["events"] = [e for e in shot["events"] if e["verb"] != "enter"]
    doc = scene_of(said([person(MINA), person(JUN)]), timed=True, absent=(JUN,), events=[ev("enter", JUN, to=HALL)])
    (c,) = _played(doc, there, True, "words")["corrections"]
    assert (c["result"], c["now"]) == (core.OWN_WORDS, "yes")


def test_a_refused_second_delivery_does_not_end_the_first(made, monkeypatch):
    decide(made)
    made.provider.reply = lambda: reply(made, sits)

    async def second():
        monkeypatch.setattr(route.get_settings(), "rc4_scene_restage_enabled", False)
        assert (await tasks.process_rc4_scene_restage(*made.queue[-1]))["status"] == core.FAILED
        monkeypatch.setattr(route.get_settings(), "rc4_scene_restage_enabled", True)
        return reply(made, sits)
    made.provider.reply = second
    start(preview())
    assert work(made)["status"] == core.READY and review(made)["restage"]["latest"]["costUsd"] > 0


@pytest.mark.parametrize("what", ["lost", "taken_out", "nothing"])
def test_a_change_of_what_the_corrected_person_carries_is_said(readers, what):
    from tests.test_rc4_position_review import made as scene_of
    from tests.test_rc4_shot_agreement import MINA

    def sits_and(scene):
        scene["entry"]["characters"][0]["posture"] = "sitting"
        if what == "lost":
            scene["entry"]["props"] = [p for p in scene["entry"]["props"] if p["prop_id"] != "p_letter"]
        elif what == "taken_out":
            scene["entry"]["props"][1].update(holder=MINA, carry="held", contained_in=None)
    result = _played(_with_a_filled_bag(scene_of(said([person(MINA, posture="sitting")]), timed=True)), sits_and, True)
    assert result["status"] == core.READY and result["corrections"][0]["result"] == core.MET, result
    assert result["things"] == ([] if what == "nothing" else [{"who": MINA, "thing": "a letter", "shots": ["SH1", "SH2"]}])
