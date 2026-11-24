"""RC4 SA-P4 P4-C-7c-4: the direction job opens on the previous episode (owner decisions U-1 to U-12, P-1 to P-4, D1
to D7).

On the v4 path with carry-forward on (U-3), the job reads the previous episode at job start, before any paid call
(P-3, D5): the previous episode as the script job finds it (D6), the direction its cut kept the end state from (U-2),
its verified exit with its own script and the cut worker's W1 rule (D7), this episode's series identity index and the
identity map, checked by the engine. Only with the identity registry ``on`` (U-4). After 03 it derives the opening for
the first main-timeline scene with shots (U-7), stages on it (C-7c-2), self-checks with it and stores ``stateOpening``
and ``summary.opening`` in its one final write (U-1, U-9); an opening that carries nothing stores only a ``released``
summary part (P-4, D2). A failed read (``read_failed``) or an unreadable stamp, index or map (``invalid``) fails the job
before any paid call with ``state_unavailable`` and the ``opening`` stage, nothing else written (D1).

The whole job runs: 03 and every staging call are fakes; ``stage_scenes``, the engine, the identity map and the review
module are real; the run service is an in-memory fake. Offline and $0: no Firestore, no provider, no setting changed
outside the test."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import logging
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals as route
from app.core import rc3_derived, rc3_staging, rc3_workflow, story_position
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.core import story_entities as se
from app.models.job import JobStatus
from app.runtime.errors import STATE_UNAVAILABLE
from app.services import rc3_derived_inputs as inputs_
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from scripts import rc4_continuity_calibrate as cli
from tests import rc4_e1_support as s
from tests import test_rc3_state_review_answers as answers
from tests.rc4_e1_support import HOST, VISITOR
from tests.test_rc3_direction_handler import FakeProvider, FakeQueue, FakeRuns, direction_reply
from tests.test_rc3_staging_v4_chain import Calls, _direction, _script, _stage
from tests.test_rc3_staging_v4_opening import EARLIER, FLASH, SECOND, _reply
from tests.test_rc3_state_review_answers import app_env  # noqa: F401 - a fixture
from tests.test_rc3_state_v2_episode_carry import (
    BAG,
    CORRUPTIONS,
    ELSEWHERE_NOW,
    IDENTITY,
    NO_EVIDENCE,
    PHONE,
    SAME_PLACE_NOW,
    SCRIPT,
    _doc,
    _ref,
)
from tests.test_rc3_state_v2_episode_entry import _host, _visitor
from tests.test_rc3_state_v2_readers import BACKEND

CURRENT, PRED, PRED_RUN, PRED_DIR = "proj-1", "p0", "r0", "d0"
POINTER = {"projectId": PRED, "runId": PRED_RUN, "directionId": PRED_DIR}
ROOMS = s.load("bible_rooms.json")
V4 = ("rc3_scene_graph_enabled", "rc3_constrained_staging_enabled", "rc3_constrained_staging_v4_enabled",
      "rc3_workflow_contract_enabled", "rc3_state_v2_readers_enabled")
READ_AT = "2026-11-17T12:00:00+00:00"
SECRET = "detail-for-the-log-only"
REASON = "the inherited zone is right here"
AT = "2026-11-17T12:30:00+00:00"
REAL_STAGE = rc3_staging.stage_scenes
READ_FAILED = handler.OPENING_MESSAGES[rs.OPENING_READ_FAILED]
INVALID = handler.OPENING_MESSAGES[rs.OPENING_INVALID]
# Every opening read, as the fake run service names it, in the order the job makes them (D6, U-2, D7, U-5).
TIMELINE_OFF_READS = ["get_project:current", "get_project:previous", "get_direction", "get_run", "entity_index"]
TIMELINE_ON_READS = ["previous_episode", *TIMELINE_OFF_READS[1:]]


def ent(name, kind, *ids):
    return {"name": name, "type": kind, "role": "main", "variants": [{"id": i} for i in ids]}


GLOSSARY = [ent("host", "CHARACTER", HOST), ent("visitor", "CHARACTER", VISITOR), ent("bag", "ITEM", BAG),
            ent("phone", "ITEM", PHONE)]
REGISTRIES = {"item": {"names": {"bag": "bag", "phone": "phone"}}}  # the PD confirmed both items (QFC-7)


def index_of(previous=GLOSSARY, current=GLOSSARY):
    """The series identity index of the previous episode (p0) and this one, as ``entity_index`` returns it."""
    return {"seriesId": "series-1", "registries": REGISTRIES,
            **se.series_index({PRED: previous, CURRENT: current}, REGISTRIES)}


def _pred_doc(*scenes):
    """The previous episode's stored direction: REF S02 stamped on the verified chain (its exit is the C-7c-2/C-7c-3
    fixtures' ``_previous()``), or ``scenes``."""
    s02, _s03, _ = _ref()
    return _doc(*(scenes or (("S02_MEETING", s02),)))


class Runs(FakeRuns):
    """The run service: this episode's run and direction (``FakeRuns``), and the previous episode's project, run and
    direction and the series identity index, each opening read recorded in ``reads`` and ``events``; ``fail`` names a
    read that raises."""

    def __init__(self):
        super().__init__()
        self.projects = {CURRENT: {"predecessorId": PRED},
                         PRED: {"rc3EndState": {"characters": [], "props": [], "runId": PRED_RUN, "directionId": PRED_DIR,
                                                "cutJobId": "cut-0"}}}
        self.previous = PRED
        self.pred_doc = _pred_doc()
        self.pred_run = {"script": copy.deepcopy(SCRIPT)}
        self.index = index_of()
        self.reads: list[str] = []
        self.events: list[str] = []
        self.fail: str | None = None

    def _read(self, name, value):
        self.reads.append(name)
        self.events.append(name)
        if self.fail == name:
            raise RuntimeError(f"{name} is down ({SECRET})")
        return copy.deepcopy(value)

    async def previous_episode(self, project_id):
        assert project_id == CURRENT
        return self._read("previous_episode", self.previous)

    async def get_project(self, project_id):
        return self._read("get_project:current" if project_id == CURRENT else "get_project:previous",
                          self.projects.get(project_id))

    async def get_direction(self, project_id, run_id, direction_id):
        if project_id == CURRENT:
            return await super().get_direction(project_id, run_id, direction_id)
        return self._read("get_direction", self.pred_doc if (project_id, run_id, direction_id) == (PRED, PRED_RUN, PRED_DIR)
                          else None)

    async def get_run(self, project_id, run_id):
        if project_id == CURRENT:
            return await super().get_run(project_id, run_id)
        return self._read("get_run", self.pred_run if (project_id, run_id) == (PRED, PRED_RUN) else None)

    async def entity_index(self, project_id):
        assert project_id == CURRENT
        return self._read("entity_index", self.index)

    async def list_series_ledger(self, project_id):
        return []

    async def list_earlier_ledger(self, project_id):
        return []

    async def list_ledger(self, project_id):
        return []


class Queue(FakeQueue):
    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message, retryable))


def _make_env(mp):
    """The job's services, all fakes: the queue, the run service, S3 and the provider (no reply: never asked)."""
    mp.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    job = SimpleNamespace(id="dir-1", project_id=CURRENT, rc3_run_id="run-1", status=JobStatus.PENDING,
                          cancellation_requested=False)
    state = SimpleNamespace(job=job, queue=Queue(job), runs=Runs(), uploads={}, provider=FakeProvider([]))

    async def fake_upload(key, payload, **_):
        state.uploads[key] = payload

    mp.setattr(handler, "get_job_queue_service", lambda: state.queue)
    mp.setattr(handler, "get_rc3_run_service", lambda: state.runs)
    mp.setattr(rc3_calls, "upload_json_object", fake_upload)
    mp.setattr(handler, "bind_job_context", lambda job: None)
    mp.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    mp.setattr(handler, "_read_time", lambda: READ_AT)
    return state


@pytest.fixture
def env(monkeypatch):
    return _make_env(monkeypatch)


def _settings(mp, **changes):
    """The v4 path, carry-forward on and the identity registry ``on`` (U-3, U-4); every other derived gate off."""
    values = {**dict.fromkeys(rc3_derived.FLAGS, False), **dict.fromkeys(V4, True), "rc3_carry_forward_enabled": True,
              "rc3_entity_registry_mode": "on", "rc3_scene_state_enabled": False, "rc3_progress_enabled": False,
              "rc3_one_framing_enabled": False, "rc3_shot_budget_enabled": False, "gemini_api_key": "key", **changes}
    for name, value in values.items():
        mp.setattr(handler.settings, name, value)


async def _run(env, mp, *, scenes=(SAME_PLACE_NOW,), replies=None, overrides=None, arrange=None, **flags):
    """One whole direction job on this episode's ``scenes`` (03 and staging fakes, ``replies[scene] = [attempt 1,
    attempt 2]``), on a fresh run service that ``arrange`` may change first."""
    _settings(mp, **flags)
    env.runs, env.queue = Runs(), Queue(env.job)
    if arrange is not None:
        arrange(env.runs)
    script = {"scenes": [copy.deepcopy(x) for x in scenes]}
    replies = replies or {x["scene_id"]: [_reply(x["scene_id"]), _reply(x["scene_id"])] for x in scenes}
    graphs = {sid: next(r for r in options if not isinstance(r, Exception)) for sid, options in replies.items()}
    direction = {"shots": [{**x, "scene_id": sc["scene_id"]} for sc in scenes
                           for x in sg._scene(graphs[sc["scene_id"]])["shots"]]}
    env.runs.run["script"] = script
    if overrides is not None:
        env.runs.run["sceneTimelineOverrides"] = overrides
    staged: list[dict] = []
    runs = env.runs

    async def call_stage(recorder, **kwargs):
        if kwargs["stage"] == "rc3_direction":
            runs.events.append("03")
            return direction_reply()
        scene_id, attempt = kwargs["file_name"][len("03s_staging_"):-len(".json")].rsplit("_a", 1)
        runs.events.append(f"staging:{scene_id}")
        value = replies[scene_id][int(attempt) - 1]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)

    async def stage_scenes(**kwargs):
        staged.append(kwargs)
        return await REAL_STAGE(**kwargs)

    async def bible(project_id):
        return copy.deepcopy(ROOMS), False

    async def v1_opening(project_id):
        return None

    mp.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
    mp.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
    mp.setattr(handler.rc3_direction, "direction_payload", lambda run: {})
    mp.setattr(handler, "_bible_room_read", bible)
    mp.setattr(handler, "_opening_state", v1_opening)
    mp.setattr(handler, "call_stage", call_stage)
    mp.setattr(handler.rc3_staging, "stage_scenes", stage_scenes)
    result = await handler.process_rc3_direction("dir-1")
    timelines = (story_position.scene_timelines(script, None, overrides, {})
                 if handler.settings.rc3_story_timeline_enabled and handler.settings.rc3_timeline_state_enabled else None)
    return SimpleNamespace(result=result, doc=runs.doc, runs=runs, queue=env.queue, staged=staged, script=script,
                           direction=direction, timelines=timelines)


def _expected(first=SAME_PLACE_NOW, pred=None, script=SCRIPT, skip=frozenset(), id_map=None):
    """The record the job must derive, recomputed here by the engine (U-1, U-7)."""
    exit_v2 = v2.episode_exit_v2(pred or _pred_doc(), script, skip)
    return {"exit": exit_v2, "release": v2.episode_release(exit_v2, first), "idMap": dict(IDENTITY if id_map is None
                                                                                            else id_map)}


def _part(record, dropped=None, predecessor=POINTER):
    """``summary.opening`` of a stored opening (U-9), as C-7c-3's ``opening_of`` reads it back."""
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    return {"status": "ok", "reason": None, "release": opened["release"], "decision": opened["decision"],
            "predecessor": dict(predecessor), "exitDigest": record["release"]["exitDigest"],
            "dropped": copy.deepcopy(opened["dropped"]) if dropped is None else dropped,
            "releasedCount": len(opened["released"])}


def _release(job, scene_id="S01_NEXT"):
    return job.doc["sceneGraphs"][scene_id]["graph"]["stamp"]["reader"]["release"]


def _opening_of_v4(job):
    return job.staged[0]["v4"].opening


# --- gates: v4 and carry-forward (U-3), the identity registry (U-4) -----------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("gate", ["rc3_constrained_staging_v4_enabled", "rc3_carry_forward_enabled"])
async def test_with_v4_or_carry_forward_off_nothing_is_read_and_nothing_new_is_stored(env, monkeypatch, gate):
    job = await _run(env, monkeypatch, **{gate: False})
    assert job.result["status"] == "completed" and job.runs.reads == []
    assert rs.OPENING_KEY not in job.doc and rs.OPENING_KEY not in json.dumps(job.runs.writes)
    if gate == "rc3_constrained_staging_v4_enabled":
        assert "stateValidationSummary" not in job.doc and "v4" not in job.staged[0]  # the v1 path, untouched
    else:
        assert _opening_of_v4(job) is None
        # exactly the summary the job wrote before P4-C-7c-4: no opening part
        assert job.doc["stateValidationSummary"] == rs.summary(job.doc["sceneGraphs"], [], job.doc[rs.ENFORCEMENT_KEY])
        assert rs.opening_of(job.doc) == (None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["off", "shadow"])
async def test_with_the_registry_not_on_nothing_is_read_and_the_episode_opens_released(env, monkeypatch, mode):
    job = await _run(env, monkeypatch, rc3_entity_registry_mode=mode)
    part = rs.released_opening(f"identity_registry_{mode}")
    assert job.runs.reads == [] and _opening_of_v4(job) is None and rs.OPENING_KEY not in job.doc
    assert job.doc["stateValidationSummary"]["opening"] == part == {
        "status": "released", "reason": f"identity_registry_{mode}", "release": "all", "decision": None,
        "predecessor": None, "exitDigest": None, "dropped": [], "releasedCount": 0}
    assert rs.opening_of(job.doc) == (None, part)
    assert _release(job) == "all"  # staged as an episode with no opening


# --- released outcomes (U-5, U-6, D2, D6) ----------------------------------------------------------------------------


def test_the_released_reasons_are_exactly_the_eleven_approved_and_no_other():
    assert rs.OPENING_REASONS == ("identity_registry_off", "identity_registry_shadow", "no_predecessor", "no_end_state",
                                  "predecessor_missing", "predecessor_not_current", "predecessor_unstamped", "no_series",
                                  "predecessor_not_in_series", "no_opening_scene", "no_verified_continuity")
    for reason in ("identity_registry_on", "invalid", "read_failed", "ok"):
        with pytest.raises(ValueError):
            rs.released_opening(reason)
    assert (rs.OPENING_OK, rs.OPENING_RELEASED, rs.OPENING_INVALID, rs.OPENING_READ_FAILED) == \
        ("ok", "released", "invalid", "read_failed")


def _unstamped(r):
    r.pred_doc = _doc(("S02_MEETING", s.ref_s02()))


def _stale(r):
    r.pred_doc["directionDigest"] = "edited after staging"


RELEASED = {
    "no predecessor (story timeline off: predecessorId)": (
        lambda r: r.projects.__setitem__(CURRENT, {}), {}, "no_predecessor", None, ["get_project:current"]),
    "no predecessor (story timeline on: the series order)": (
        lambda r: setattr(r, "previous", None), {"rc3_story_timeline_enabled": True}, "no_predecessor", None,
        ["previous_episode"]),
    "no end state": (lambda r: r.projects[PRED].pop("rc3EndState"), {}, "no_end_state",
                     {"projectId": PRED, "runId": None, "directionId": None}, TIMELINE_OFF_READS[:2]),
    "an incomplete end-state pointer": (lambda r: r.projects[PRED]["rc3EndState"].pop("directionId"), {},
                                        "no_end_state", {"projectId": PRED, "runId": PRED_RUN, "directionId": None},
                                        TIMELINE_OFF_READS[:2]),
    "no previous direction": (lambda r: setattr(r, "pred_doc", None), {}, "predecessor_missing", POINTER,
                              TIMELINE_OFF_READS[:3]),
    "no previous run": (lambda r: setattr(r, "pred_run", None), {}, "predecessor_missing", POINTER,
                        TIMELINE_OFF_READS[:4]),
    "a previous direction edited after staging": (_stale, {}, "predecessor_not_current", POINTER,
                                                  TIMELINE_OFF_READS[:4]),
    "an unstamped previous direction": (_unstamped, {}, "predecessor_unstamped", POINTER, TIMELINE_OFF_READS[:4]),
    "no series": (lambda r: setattr(r, "index", None), {}, "no_series", POINTER, TIMELINE_OFF_READS),
    "a previous episode outside the series": (lambda r: setattr(r, "index", {"seriesId": "series-1",
                                                                             **se.series_index({CURRENT: GLOSSARY}, {})}),
                                              {}, "predecessor_not_in_series", POINTER, TIMELINE_OFF_READS),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(RELEASED))
async def test_each_released_reason_carries_nothing_and_stages_as_an_episode_with_no_opening(env, monkeypatch, case):
    arrange, flags, reason, predecessor, reads = RELEASED[case]
    baseline = await _run(env, monkeypatch, rc3_entity_registry_mode="off", **flags)
    job = await _run(env, monkeypatch, arrange=arrange, **flags)
    part = rs.released_opening(reason, predecessor=predecessor)
    assert job.result["status"] == "completed" and job.runs.reads == reads
    assert job.doc["stateValidationSummary"]["opening"] == part and rs.opening_of(job.doc) == (None, part)
    assert part["release"] == "all" and part["dropped"] == [] and part["status"] == "released"
    assert rs.OPENING_KEY not in job.doc and _opening_of_v4(job) is None
    assert job.staged[0]["v4"] == baseline.staged[0]["v4"]
    assert job.doc["sceneGraphs"] == baseline.doc["sceneGraphs"]  # nothing partial is carried


@pytest.mark.asyncio
async def test_no_main_timeline_scene_with_shots_releases_as_no_opening_scene(env, monkeypatch):
    flags = {"rc3_story_timeline_enabled": True, "rc3_timeline_state_enabled": True}
    job = await _run(env, monkeypatch, scenes=(FLASH,), overrides={"F01_FLASH": "flashback"}, **flags)
    part = rs.released_opening("no_opening_scene", predecessor=POINTER)
    assert job.runs.reads == TIMELINE_ON_READS and job.doc["stateValidationSummary"]["opening"] == part
    assert rs.OPENING_KEY not in job.doc and _opening_of_v4(job) is None
    assert _release(job, "F01_FLASH") not in v2.EPISODE_MODES


@pytest.mark.asyncio
async def test_an_all_release_stores_only_its_summary_part_and_stages_as_before(env, monkeypatch):
    baseline = await _run(env, monkeypatch, scenes=(NO_EVIDENCE,), rc3_entity_registry_mode="off")
    job = await _run(env, monkeypatch, scenes=(NO_EVIDENCE,))
    record = _expected(NO_EVIDENCE)
    opened = v2.episode_opening_state(record["exit"], record["release"], record["idMap"])
    assert opened["release"] == "all"
    part = rs.released_opening("no_verified_continuity", predecessor=POINTER, decision=opened["decision"],
                               exit_digest=record["release"]["exitDigest"], released_count=len(opened["released"]))
    assert job.doc["stateValidationSummary"]["opening"] == part and part["releasedCount"] == 1
    assert part["decision"] is not None and part["exitDigest"] == record["release"]["exitDigest"]
    assert rs.OPENING_KEY not in job.doc and _opening_of_v4(job) is None  # P-4
    assert job.staged[0]["v4"] == baseline.staged[0]["v4"] and job.doc["sceneGraphs"] == baseline.doc["sceneGraphs"]
    assert rs.opening_of(job.doc) == (None, part)


# --- verified openings (U-1, U-7, U-8, U-9) -----------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("first", "characters", "mode"), [
    (SAME_PLACE_NOW, None, "episode_none"),
    (ELSEWHERE_NOW, [_host(zone="z_door"), _visitor(zone="z_bed")], "episode_positions"),
])
async def test_the_first_scene_opens_on_the_verified_opening(env, monkeypatch, first, characters, mode):
    reply = _reply(characters=characters)
    job = await _run(env, monkeypatch, scenes=(first,), replies={"S01_NEXT": [reply, reply]})
    record = _expected(first)
    part = _part(record)
    assert job.result["status"] == "completed" and job.runs.reads == TIMELINE_OFF_READS
    assert job.doc[rs.OPENING_KEY] == record and set(record) == {"exit", "release", "idMap"}
    assert job.staged[0]["v4"] == rc3_staging.V4Staging(rooms=ROOMS, unavailable=frozenset(), enforcement={},
                                                        opening=record)
    assert job.doc["stateValidationSummary"]["opening"] == part and part["predecessor"] == POINTER
    assert _release(job) == mode and f"episode_{part['release']}" == mode
    assert rs.opening_of(job.doc) == (record, part)
    chain = rs.state_chain(job.script, job.doc["sceneGraphs"], None)
    assert job.doc["stateChain"] == chain
    assert rs.self_check(job.doc["sceneGraphs"], chain, rs.script_beats(job.script), {}, record) == []
    assert rs.self_check(job.doc["sceneGraphs"], chain, rs.script_beats(job.script), {}) != []  # it needs the record


@pytest.mark.asyncio
async def test_every_opening_read_comes_before_the_first_paid_call(env, monkeypatch):
    job = await _run(env, monkeypatch)
    assert job.runs.events[:6] == [*TIMELINE_OFF_READS, "03"]
    assert job.queue.statuses[0] == JobStatus.GENERATING


@pytest.mark.asyncio
async def test_the_opening_stays_out_of_derived_inputs(env, monkeypatch):
    opened = await _run(env, monkeypatch)
    released = await _run(env, monkeypatch, arrange=lambda r: r.projects.__setitem__(CURRENT, {}))
    assert rs.OPENING_KEY in opened.doc and rs.OPENING_KEY not in released.doc
    assert opened.doc["derivedInputs"] == released.doc["derivedInputs"]  # U-1
    assert not {"stateOpening", "exitDigest", "idMap"} & set(json.dumps(opened.doc["derivedInputs"]).split('"'))


# --- dropped IDs (U-10, Q-A) ---------------------------------------------------------------------------------------------


def _without(*names):
    return [g for g in GLOSSARY if g["name"] not in names]


DROPPED = {
    "unmapped": (index_of(current=_without("visitor", "phone")),
                 [{"kind": "character", "id": VISITOR, "reason": "unmapped"},
                  {"kind": "prop", "id": PHONE, "reason": "unmapped"}]),
    "ambiguous by the identity map (two current IDs), unmapped by the engine": (
        index_of(current=[*_without("visitor"), ent("visitor", "CHARACTER", VISITOR, "C_VISITOR_OTHER")]),
        [{"kind": "character", "id": VISITOR, "reason": "ambiguous"}]),
    "an engine many-to-one collision": (
        index_of(previous=[ent("host", "CHARACTER", HOST, VISITOR), *GLOSSARY[2:]],
                 current=[ent("host", "CHARACTER", HOST), *GLOSSARY[2:]]),
        [{"kind": "character", "id": HOST, "reason": "ambiguous"},
         {"kind": "character", "id": VISITOR, "reason": "ambiguous"}]),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(DROPPED))
async def test_dropped_ids_are_the_engine_s_in_its_order_with_the_identity_map_s_ambiguity(env, monkeypatch, case):
    index, dropped = DROPPED[case]
    job = await _run(env, monkeypatch, arrange=lambda r: setattr(r, "index", copy.deepcopy(index)))
    built = se.episode_id_map(index, PRED, CURRENT, [BAG, HOST, PHONE, VISITOR])
    record = _expected(id_map=built["idMap"])
    assert job.doc[rs.OPENING_KEY] == record
    part = job.doc["stateValidationSummary"]["opening"]
    assert part == _part(record, dropped=dropped) and part["dropped"] == dropped
    assert rs.opening_of(job.doc) == (record, part)  # C-7c-3 accepts it as stored


@pytest.mark.asyncio
async def test_unresolved_ids_the_engine_never_touches_are_not_dropped(env, monkeypatch):
    s02, s03, _ = _ref()
    pred = _doc(("S02_MEETING", s02), ("S03_WARNING", s03))  # ends at S03: the phone in hand, the bag worn

    def arrange(r):
        r.pred_doc = copy.deepcopy(pred)
        r.index = index_of(current=_without("bag", "phone"))

    job = await _run(env, monkeypatch, arrange=arrange)
    built = se.episode_id_map(index_of(current=_without("bag", "phone")), PRED, CURRENT, [BAG, HOST, PHONE, VISITOR])
    assert {u["id"] for u in built["unresolved"]} == {BAG, PHONE}  # the identity map could not map them
    record = _expected(pred=pred, id_map=built["idMap"])
    assert job.doc[rs.OPENING_KEY] == record and BAG not in record["idMap"] and PHONE not in record["idMap"]
    part = job.doc["stateValidationSummary"]["opening"]
    assert part["dropped"] == [] and part == _part(record)  # held and worn are never carried (QFC-13): never looked up
    assert rs.opening_of(job.doc) == (record, part)


# --- timelines (U-7, D6, D7) ---------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_flashback_first_scene_leaves_the_opening_to_the_first_main_timeline_scene(env, monkeypatch):
    flags = {"rc3_story_timeline_enabled": True, "rc3_timeline_state_enabled": True}
    job = await _run(env, monkeypatch, scenes=(FLASH, SAME_PLACE_NOW), overrides={"F01_FLASH": "flashback"}, **flags)
    record = _expected()
    assert job.runs.reads == TIMELINE_ON_READS and job.doc[rs.OPENING_KEY] == record
    assert record["release"]["firstSceneId"] == "S01_NEXT" and _release(job) == "episode_none"
    assert _release(job, "F01_FLASH") == "all"  # a side timeline starts empty, as ever
    chain = rs.state_chain(job.script, job.doc["sceneGraphs"], job.timelines)
    assert job.doc["stateChain"] == chain
    assert rs.self_check(job.doc["sceneGraphs"], chain, rs.script_beats(job.script), {}, record) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("timeline", "last", "mode"), [(True, "S02_MEETING", "episode_none"),
                                                        (False, "S04_DREAM", "episode_positions")])
async def test_a_previous_episode_that_ends_in_a_dream_exits_where_it_woke_up(env, monkeypatch, timeline, last, mode):
    s02, _s03, episode = _ref()
    dream = v2.scene_record(s.ref_s02(), episode["scenes"][0])["graph"]
    pred = _doc(("S02_MEETING", s02), ("S04_DREAM", dream))
    job = await _run(env, monkeypatch, arrange=lambda r: setattr(r, "pred_doc", copy.deepcopy(pred)),
                     rc3_story_timeline_enabled=timeline)
    skip = frozenset({"S04_DREAM"}) if timeline else frozenset()  # W1, the cut worker's rule (D7)
    record = _expected(pred=pred, skip=skip)
    assert job.doc[rs.OPENING_KEY] == record and record["exit"]["lastScene"]["sceneId"] == last
    assert _release(job) == mode
    assert job.runs.reads == (TIMELINE_ON_READS if timeline else TIMELINE_OFF_READS)  # D6


SHAPES = {
    "one main scene": ([SAME_PLACE_NOW], None, None, "S01_NEXT"),
    "a flashback first": ([FLASH, SAME_PLACE_NOW], {"F01_FLASH": {"timeline": "flashback"}}, None, "S01_NEXT"),
    "a dream first": ([FLASH, SAME_PLACE_NOW], {"F01_FLASH": {"timeline": "dream"}}, None, "S01_NEXT"),
    "two main scenes": ([EARLIER, SAME_PLACE_NOW], None, None, "S00_EARLIER"),
    "a first scene with no shots": ([SAME_PLACE_NOW, SECOND], None, ["S02_NEXT"], "S02_NEXT"),
    "only a flashback": ([FLASH], {"F01_FLASH": {"timeline": "flashback"}}, None, None),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("shape", sorted(SHAPES))
async def test_the_job_and_staging_choose_the_same_first_scene(shape):
    scenes, timelines, shot_scenes, chosen = SHAPES[shape]
    script = _script(*scenes)
    graphs = {x["scene_id"]: _reply(x["scene_id"]) for x in scenes if shot_scenes is None or x["scene_id"] in shot_scenes}
    direction = _direction(**graphs)
    first = rs.opening_scene(script, direction, timelines)
    assert (first or {}).get("scene_id") == chosen
    exit_v2 = _expected()["exit"]
    calls = Calls({sid: [g, g] for sid, g in graphs.items()})
    if first is None:  # a record that carries something, so staging gets as far as choosing its scene
        record = {"exit": exit_v2, "release": v2.episode_release(exit_v2, SAME_PLACE_NOW), "idMap": dict(IDENTITY)}
        with pytest.raises(ValueError, match="needs a main-timeline scene with shots"):
            await _stage(script, direction, calls, timelines, opening=record)
        return
    record = {"exit": exit_v2, "release": v2.episode_release(exit_v2, first), "idMap": dict(IDENTITY)}
    assert v2.episode_opening_state(exit_v2, record["release"], IDENTITY)["release"] != "all"
    staged = await _stage(script, direction, calls, timelines, opening=record)  # staging agrees: no refusal
    assert staged[chosen]["graph"]["stamp"]["reader"]["release"] in v2.EPISODE_MODES
    for other in (x for x in scenes if x["scene_id"] != chosen):
        wrong = {**record, "release": v2.episode_release(exit_v2, other)}
        if v2.episode_opening_state(exit_v2, wrong["release"], IDENTITY)["release"] == "all":
            continue  # staging refuses an all opening before it looks at the scene
        with pytest.raises(ValueError, match=f"not {chosen!r}"):
            await _stage(script, direction, Calls({sid: [g, g] for sid, g in graphs.items()}), timelines, opening=wrong)


# --- failures: before any paid call, the failure record only (D1, P-3) ----------------------------------------------------


def _assert_failed_before_paid_work(env, job, message):
    assert job.result["status"] == "failed"
    assert env.provider.calls == [] and env.uploads == {} and "03" not in job.runs.events  # nothing paid, nothing kept
    assert job.runs.writes == [{"status": "failed", "error": {"stage": "opening", "message": message}}]
    assert "calls" not in job.doc and job.staged == []
    assert not {"stateValidationSummary", rs.OPENING_KEY, "sceneGraphs", "checkErrors", "stateChain",
                rs.ENFORCEMENT_KEY, "model"} & set(job.doc)
    assert job.queue.failures == [(STATE_UNAVAILABLE, message, False)]
    assert job.queue.statuses == [JobStatus.GENERATING]
    assert not rc3_workflow.is_v4(job.doc)


async def _failing_run(env, mp, arrange, **flags):
    """A job whose opening fails: the real call_stage and a provider with no reply, so any paid call would show."""
    _settings(mp, **flags)
    env.runs, env.queue = Runs(), Queue(env.job)
    arrange(env.runs)
    result = await handler.process_rc3_direction("dir-1")
    return SimpleNamespace(result=result, doc=env.runs.doc, runs=env.runs, queue=env.queue, staged=[])


@pytest.mark.asyncio
@pytest.mark.parametrize(("read", "timeline"), [("previous_episode", True), ("get_project:current", False),
                                                ("get_project:previous", False), ("get_direction", False),
                                                ("get_run", False), ("entity_index", False)])
async def test_a_failed_read_fails_the_job_before_any_paid_call(env, monkeypatch, caplog, read, timeline):
    caplog.set_level(logging.ERROR, logger=handler.logger.name)
    job = await _failing_run(env, monkeypatch, lambda r: setattr(r, "fail", read), rc3_story_timeline_enabled=timeline)
    _assert_failed_before_paid_work(env, job, READ_FAILED)
    assert job.runs.reads[-1] == read
    logged = [r for r in caplog.records if r.levelno == logging.ERROR and r.exc_info]
    assert logged and SECRET in caplog.text  # the detail is in the log only
    assert SECRET not in json.dumps(job.runs.writes) and SECRET not in json.dumps(job.queue.failures)


def _corrupt(name):
    def arrange(r):
        s02, _s03, _ = _ref()
        broken = copy.deepcopy(s02)
        CORRUPTIONS[name](broken)
        r.pred_doc = _doc(("S02_MEETING", broken))
    return arrange


def _empty_current_id(r):
    index = index_of()
    key = index["keys"][CURRENT].pop(HOST)
    index["keys"][CURRENT][""] = key  # the identity map maps the host to "": the engine refuses the map
    r.index = index


INVALID_CASES = {
    "a tampered stamp (unknown state model)": (_corrupt("unknown state model"), sg.StampedGraphError),
    "a tampered stamp (no reader context)": (_corrupt("no reader context"), sg.StampedGraphError),
    "a malformed entry": (_corrupt("malformed entry character"), sg.StampedGraphError),
    "a malformed identity index": (lambda r: setattr(r, "index", {"projects": [PRED, CURRENT], "keys": "x",
                                                                   "entities": {}}), ValueError),
    "an identity index that lists no projects": (lambda r: setattr(r, "index", {"keys": {}, "entities": {}}),
                                                 ValueError),
    "a map the engine refuses": (_empty_current_id, ValueError),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(INVALID_CASES))
async def test_an_unreadable_exit_index_or_map_fails_the_job_as_invalid_before_any_paid_call(env, monkeypatch, caplog,
                                                                                            case):
    arrange, raised = INVALID_CASES[case]
    caplog.set_level(logging.ERROR, logger=handler.logger.name)
    job = await _failing_run(env, monkeypatch, arrange)
    _assert_failed_before_paid_work(env, job, INVALID)
    logged = [r for r in caplog.records if r.levelno == logging.ERROR and r.exc_info and isinstance(r.exc_info[1], raised)]
    assert logged  # the detail is in the log
    detail = str(logged[0].exc_info[1])
    assert detail and detail not in json.dumps(job.runs.writes) and detail not in json.dumps(job.queue.failures)


@pytest.mark.asyncio
async def test_a_failed_direction_is_not_v4_and_the_answer_route_refuses_it(env, monkeypatch, app_env):  # noqa: F811
    job = await _failing_run(env, monkeypatch, lambda r: setattr(r, "fail", "entity_index"))
    assert not rc3_workflow.is_v4(job.doc)
    app_env.db.docs[answers.RUN] = {"script": copy.deepcopy(job.runs.run["script"]), "views": job.runs.run["views"]}
    app_env.db.docs[answers.DIRECTION] = {**copy.deepcopy(job.doc), "createdAt": answers.T0}
    request = route.Rc3StateReviewAnswerRequest(project_id="p", run_id="r", direction_id="d", direction_digest="dd",
                                                scene_id="S01_NEXT", item_id="x", answer="keep_inherited",
                                                reason=answers.REASON, supersedes=None)
    with pytest.raises(HTTPException) as refused:
        await route.answer_rc3_state_review(request, answers.OWNER)
    assert refused.value.status_code == 409 and refused.value.detail["code"] == "not_v4"
    assert answers._stored_answers(app_env.db) == []


# --- the answer path and E3d-3 on a direction this job wrote (C-7c-3) --------------------------------------------------


async def _zone_item_job(env, mp):
    """An opened direction whose opening scene has an open zone item: staging moved the host off her carried zone."""
    reply = _reply(characters=[_host(zone="z_bed"), _visitor(zone="z_bed")])
    job = await _run(env, mp, replies={"S01_NEXT": [reply, reply]})
    item = next(i for i in job.doc["sceneGraphs"]["S01_NEXT"]["stateValidation"]["reviewItems"]
                if i.get("open") and i.get("attribute") == "zone")
    return job, item


def _answer(job, item, answer, derived=None, doc=None, stored=()):
    return rs.answer_item(doc or job.doc, scene_id="S01_NEXT", item_id=item["id"], answer=answer, reason=REASON,
                          supersedes=None, direction_digest=job.doc["directionDigest"],
                          beats=rs.script_beats(job.script), script_current=True, replaced=False,
                          stored_answers=list(stored), by={"uid": "owner-1", "role": "owner"}, at=AT,
                          ids={"projectId": CURRENT, "runId": "run-1", "directionId": "dir-1"}, derived=derived)


def _replays(job, fields, records):
    after = {**job.doc, **fields}
    opening, _part = rs.opening_of(after)
    replayed = rs.replay(after["sceneGraphs"], after["stateChain"], rs.script_beats(job.script), answers=records,
                         digest=after["directionDigest"], enforcement=rs.enforcement_of(after)[1], opening=opening)
    return rs.changed_scenes(after["sceneGraphs"], replayed["records"]) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
async def test_an_owner_answer_on_a_job_opened_direction_replays_with_its_opening(env, monkeypatch, answer):
    job, item = await _zone_item_job(env, monkeypatch)
    record, fields = _answer(job, item, answer)
    assert record["answer"] == answer
    assert fields["stateValidationSummary"]["opening"] == job.doc["stateValidationSummary"]["opening"]
    assert _replays(job, fields, [record])


@pytest.mark.asyncio
async def test_accepting_the_staged_value_on_a_job_opened_direction_takes_the_full_path(env, monkeypatch):
    job, item = await _zone_item_job(env, monkeypatch)
    assert "accept_staged" in item["answers"]
    flags = rc3_derived.flags_from(handler.settings)
    fresh = await inputs_.read_for_answer(lambda: job.runs, lambda: None, CURRENT, "run-1", flags)
    derived = rs.Derivation(*inputs_.derivation_for(fresh, run=job.runs.run, doc=job.doc, flags=flags))
    record, fields = _answer(job, item, "accept_staged", derived=derived)
    assert record["answer"] == "accept_staged"
    taken = {i["id"]: i for i in fields["sceneGraphs"]["S01_NEXT"]["stateValidation"]["reviewItems"]}[item["id"]]
    assert taken["answer"]["answerId"] == record["answerId"] and not taken["open"]
    assert fields["sceneGraphs"]["S01_NEXT"]["graph"]["stamp"]["reader"]["entry"]["characters"][HOST]["zone"] == "z_bed"
    assert fields["stateValidationSummary"]["opening"] == job.doc["stateValidationSummary"]["opening"]
    assert _replays(job, fields, [record])


@pytest.mark.asyncio
async def test_e3d3_verifies_a_job_opened_direction_before_and_after_an_answer(env, monkeypatch):
    job, item = await _zone_item_job(env, monkeypatch)
    assert cli.verify(job.doc, job.runs.run, []) is None
    record, fields = _answer(job, item, "keep_inherited")
    assert cli.verify({**job.doc, **fields}, job.runs.run, [record]) is None


# --- determinism ---------------------------------------------------------------------------------------------------------


def _digest() -> str:
    """The whole stored direction of an opened episode (episode_none), hashed."""
    with pytest.MonkeyPatch.context() as mp:
        env = _make_env(mp)
        job = asyncio.run(_run(env, mp))
        doc = copy.deepcopy(job.doc)
    assert rs.OPENING_KEY in doc
    # R0's runConfig records the process's own configuration (the test process and a fresh one differ by design).
    doc.pop("runConfig", None)
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def test_the_opened_direction_does_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_direction_opening import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
