"""RC4 SA-P4 P4-C-7b-2: the direction job on the verified v4 staging path (``rc3_constrained_staging_v4_enabled``).

Owner decisions: B1 (v4 replaces constrained staging's v1 path), B3 (the package's status is kept; codes block), B4
(``STATE_REVIEW`` stayed re-run only until P4-D; P4-D-2 registers it, K-2), B5 (``STAGING_FAILED:<sceneId>``), B6 (``stateValidationSummary``),
B7 (the S0 monitor is skipped), B9 (no ledger facts), B10 (no opening; the v1 episode summary is never read), B13 (a
rejected repair is listed, with no review code of its own), P-05 (a failed Bible read makes every place
ROOM_UNAVAILABLE). P4-D-1: the verified ``stateChain`` (K-1) and ``STATE_UNVERIFIED:<sceneId>`` for a scene the engine
did not walk (K-2). The whole job runs: 03 and every staging call are fakes; ``stage_scenes`` and the engine are real."""

import copy
import logging

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.core import rc3_workflow
from app.models.job import JobStatus
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, ev, graph, shot
from tests.test_rc3_direction_handler import direction_reply, env  # noqa: F401 - env is a fixture

ROOMS = s.load("bible_rooms.json")
SCENES = {x["scene_id"]: x for x in s.load("script_scenes.json")}
PLACE = "L_HOST_STUDIO_APARTMENT"
S04 = {"scene_id": "S04_AFTER", "location_ref": PLACE, "time_context": "직후", "beats": []}
ON = ("rc3_scene_graph_enabled", "rc3_constrained_staging_enabled", "rc3_constrained_staging_v4_enabled",
      "rc3_workflow_contract_enabled", "rc3_state_v2_readers_enabled")
SUMMARY_KEYS = {"status", "reviewScenes", "unstagedScenes", "rejectedRepairs", "staleAnswers"}


def _s04():
    return graph("S04_AFTER", [], [shot("SH040")])


def _bad_s03():
    bad = s.ref_s03()
    bad["scene"]["shots"][0]["events"].append(ev("move", HOST, to="z_nowhere", refs=["P0074"]))
    return bad


def _unasked():
    out = s.ref_s03()
    out["scene"]["shots"][1]["events"].insert(0, ev("put_down", HOST, target="p_host_bag", refs=["P0084"]))
    return out


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return lambda: v2.register_readers()


class Job:
    """Arranges the direction job: the script and direction, the settings, the Bible read, and fake staging calls."""

    def __init__(self, env, monkeypatch, replies, *, scenes=("S02_MEETING", "S03_WARNING", "S04_AFTER"),  # noqa: F811
                 v4=True, read_fails=False, gates=()):
        self.env, self.calls, self.opening_reads, self.stage_kwargs = env, [], [], []
        graphs = {"S02_MEETING": s.ref_s02(), "S03_WARNING": s.ref_s03(), "S04_AFTER": _s04()}
        script = {"scenes": [S04 if sid == "S04_AFTER" else SCENES[sid] for sid in scenes]}
        direction = {"shots": [{**x, "scene_id": sid} for sid in scenes for x in sg._scene(graphs[sid])["shots"]]}
        env.runs.run["script"] = script
        for name in ON:
            monkeypatch.setattr(handler.settings, name, name != "rc3_constrained_staging_v4_enabled" or v4)
        for name in gates:
            monkeypatch.setattr(handler.settings, name, True)
        monkeypatch.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
        monkeypatch.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
        monkeypatch.setattr(handler.rc3_direction, "direction_payload", lambda run: {})

        async def bible(project_id):
            return ({}, True) if read_fails else (copy.deepcopy(ROOMS), False)

        async def opening(project_id):
            self.opening_reads.append(project_id)
            return None

        async def call_stage(recorder, **kwargs):
            if kwargs["stage"] == "rc3_direction":
                return self.direction_reply
            scene_id, attempt = kwargs["file_name"][len("03s_staging_"):-len(".json")].rsplit("_a", 1)
            self.calls.append((scene_id, int(attempt), kwargs["template"].id, copy.deepcopy(kwargs["payload"])))
            value = replies[scene_id][int(attempt) - 1]
            if isinstance(value, Exception):
                raise value
            return copy.deepcopy(value)

        real_stage = handler.rc3_staging.stage_scenes

        async def stage_scenes(**kwargs):
            self.stage_kwargs.append(kwargs)
            return await real_stage(**kwargs)

        self.direction_reply = direction_reply()
        monkeypatch.setattr(handler, "_bible_room_read", bible)
        monkeypatch.setattr(handler, "_opening_state", opening)
        monkeypatch.setattr(handler, "call_stage", call_stage)
        monkeypatch.setattr(handler.rc3_staging, "stage_scenes", stage_scenes)

    async def run(self):
        self.env.provider = None  # every call is the fake call_stage: no provider is ever asked
        return await handler.process_rc3_direction("dir-1")

    @property
    def doc(self):
        return self.env.runs.doc

    def attempts(self):
        return [(sid, a) for sid, a, _t, _p in self.calls]


def _strict(doc):
    with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
        rc3_workflow.approve_direction(doc, doc["directionDigest"], {"id": "u"}, strict=True, script_current=True,
                                       reason="a long enough reason")
    return refused.value


# --- off: the v1 constrained path is untouched -----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_v4_off_constrained_staging_keeps_its_v1_path(env, monkeypatch):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02(), s.ref_s02()], "S03_WARNING": [s.ref_s03(), s.ref_s03()],
                                 "S04_AFTER": [_s04(), _s04()]}, v4=False)
    result = await job.run()
    assert result["status"] == "completed" and job.opening_reads == ["proj-1"]  # the v1 path reads the W0 summary
    assert not any(t.endswith("_constrained_v4") for _s, _a, t, _p in job.calls)
    assert all(t.endswith("_constrained") for _s, _a, t, _p in job.calls)
    assert "stateValidationSummary" not in job.doc and "stateChain" not in job.doc
    assert not any("stateModel" in r for r in job.doc["sceneGraphs"].values())
    assert not any(c.startswith(("STATE_REVIEW:", "STAGING_FAILED:")) for c in job.doc["checkErrors"])
    assert "v4" not in job.stage_kwargs[0] and "constrained_for" in job.stage_kwargs[0]


# --- on: stamped, coded, summarised ----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_v4_direction_is_stamped_and_summarised_and_never_reads_the_v1_opening(env, monkeypatch):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"))
    result = await job.run()
    assert result["status"] == "completed" and env.queue.statuses[-1] == JobStatus.COMPLETED
    assert job.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1)]  # the engine accepts both: no repair
    assert all(t.endswith("_constrained_v4") for _s, _a, t, _p in job.calls)
    assert job.calls[1][3]["initial_state"] == v2.initial_state_v2(s.ref_episode()["scenes"][0]["effectiveExit"],
                                                                   "none", s.bible_room())
    assert job.opening_reads == []  # B10
    kwargs = job.stage_kwargs[0]
    assert kwargs["opening_state"] is None and "constrained_for" not in kwargs
    assert kwargs["v4"].rooms == ROOMS and kwargs["v4"].unavailable == frozenset() and kwargs["v4"].facts is None  # B9
    doc = job.doc
    assert all(r["stateModel"] == "rc4.1" and sg._stamped(r["graph"]) for r in doc["sceneGraphs"].values())
    assert doc["checkErrors"] == [] and doc["status"] == "ready"
    # P4-E E3c (C-12a): with the enforcement snapshot the job stored (no record: "ok", nothing at S1).
    assert doc["stateValidationSummary"] == {"status": "accepted", "reviewScenes": [], "unstagedScenes": [],
                                             "rejectedRepairs": [], "staleAnswers": [], "enforcement": {
                                                 "status": "ok", "digest": rs.snapshot_digest(doc["stateEnforcement"]),
                                                 "rules": [], "demotedItems": []}}
    # P4-D-1 (K-1): the chain staging used, verified against every staged record.
    assert doc["stateChain"] == [{"sceneId": "S02_MEETING", "timeline": "main", "inheritsFrom": None},
                                 {"sceneId": "S03_WARNING", "timeline": "main", "inheritsFrom": "S02_MEETING"}]
    assert rs.self_check(doc["sceneGraphs"], doc["stateChain"], rs.script_beats(env.runs.run["script"])) == []


@pytest.mark.parametrize("package", ["ready", "review"])
@pytest.mark.asyncio
async def test_review_codes_block_approval_and_keep_the_package_status(env, monkeypatch, package):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()],
                                 "S04_AFTER": [_s04(), _s04()]})
    job.direction_reply = direction_reply(package)
    await job.run()
    doc = job.doc
    codes = [c for c in doc["checkErrors"] if c.startswith("STATE_REVIEW:")]
    expected = v2.check_error_codes([{"sceneId": "S04_AFTER", **doc["sceneGraphs"]["S04_AFTER"]["stateValidation"]}])
    assert codes == expected and codes and all(c.startswith("STATE_REVIEW:S04_AFTER:") for c in codes)  # M87
    assert doc["status"] == package  # B3: never changed by the codes
    assert doc["stateValidationSummary"]["status"] == "review"
    assert doc["stateValidationSummary"]["reviewScenes"] == ["S04_AFTER"]
    # B4 held these re-run only until P4-D; P4-D-2 (K-2) registers them: "accept as is" needs a reason.
    assert all(rc3_workflow.overridable(c) for c in codes)
    if package == "ready":
        for strict in (True, False):  # K-7: strict for a v4 direction, whatever the setting
            with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
                rc3_workflow.approve_direction(doc, doc["directionDigest"], {"id": "u"}, strict=strict,
                                               script_current=True)
            assert refused.value.code == "override_reason_required" and set(codes) <= set(refused.value.errors)
        assert not rc3_workflow.approval_is_clean(doc)
        approval = rc3_workflow.approve_direction(doc, doc["directionDigest"], {"id": "u"}, strict=False,
                                                  script_current=True, reason="a long enough reason")
        assert approval["override"]["codes"] == doc["checkErrors"]
        assert rc3_workflow.approval_is_clean({**doc, "approval": approval})


@pytest.mark.asyncio
async def test_a_failed_staging_call_blocks_as_staging_failed(env, monkeypatch):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [RuntimeError("timeout")]},
              scenes=("S02_MEETING", "S03_WARNING"))
    await job.run()
    doc = job.doc
    assert doc["sceneGraphs"]["S03_WARNING"]["graph"] is None and doc["sceneGraphs"]["S03_WARNING"]["error"]
    assert doc["checkErrors"] == ["STAGING_FAILED:S03_WARNING"]  # B5
    assert doc["stateValidationSummary"]["unstagedScenes"] == ["S03_WARNING"]
    assert doc["stateValidationSummary"]["status"] == "review" and doc["status"] == "ready"
    assert rc3_workflow.repairs_for("STAGING_FAILED:S03_WARNING") == (rc3_workflow.RERUN,)
    assert _strict(doc).code == "check_errors"


@pytest.mark.asyncio
async def test_a_failed_bible_read_makes_every_scene_room_unavailable(env, monkeypatch):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"), read_fails=True)
    await job.run()
    doc = job.doc
    assert job.stage_kwargs[0]["v4"].unavailable == frozenset({PLACE})  # P-05 (P5-2)
    assert job.attempts() == [("S02_MEETING", 1), ("S03_WARNING", 1)]  # Q17: never repaired
    # P4-D-1 (K-2): a scene the engine did not walk also blocks as STATE_UNVERIFIED, re-run only.
    assert doc["checkErrors"] == ["STATE_REVIEW:S02_MEETING:ROOM_UNAVAILABLE",
                                  "STATE_REVIEW:S03_WARNING:ROOM_UNAVAILABLE",
                                  "STATE_UNVERIFIED:S02_MEETING", "STATE_UNVERIFIED:S03_WARNING"]
    assert rc3_workflow.repairs_for("STATE_UNVERIFIED:S02_MEETING") == (rc3_workflow.RERUN,)
    assert doc["stateValidationSummary"]["reviewScenes"] == ["S02_MEETING", "S03_WARNING"]
    assert doc["stateChain"] is not None  # carried as stored: the chain still reproduces every record


@pytest.mark.asyncio
async def test_a_rejected_repair_is_listed_and_blocks_only_through_the_first_reply(env, monkeypatch):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), _unasked()]},
              scenes=("S02_MEETING", "S03_WARNING"))
    await job.run()
    doc = job.doc
    findings = [f["rule"] for f in doc["sceneGraphs"]["S03_WARNING"]["stateValidation"]["findings"]]
    assert "REPAIR_UNSUPPORTED_CHANGE" in findings
    assert doc["stateValidationSummary"]["rejectedRepairs"] == ["S03_WARNING"]  # B13
    assert doc["checkErrors"] == ["STATE_REVIEW:S03_WARNING:ZONE_UNMAPPED"]
    assert not any("REPAIR_UNSUPPORTED_CHANGE" in c for c in doc["checkErrors"])  # no review code of its own


@pytest.mark.asyncio
async def test_the_s0_monitor_is_skipped_on_v4(env, monkeypatch):  # noqa: F811
    def never(*args, **kwargs):
        raise AssertionError("the S0 monitor ran on a stamped v4 direction")

    monkeypatch.setattr(handler, "_scene_state", never)
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"), gates=("rc3_scene_state_enabled",))
    result = await job.run()
    assert result["status"] == "completed"
    assert job.doc["sceneStateSummary"] == {"stage": "S0", "skipped": "v4"}  # B7


@pytest.mark.asyncio
async def test_derived_fields_on_v4_and_an_unwalked_scene_in_review(env, monkeypatch, registry):  # noqa: F811
    registry()

    async def no_world(project_id):
        return []

    monkeypatch.setattr(handler, "_world_state", no_world)
    gates = ("rc3_state_refs_enabled", "rc3_world_state_enabled", "rc3_sound_bed_enabled")
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"), gates=gates)
    await job.run()
    assert "shotStates" in job.doc and "soundPlan" in job.doc and job.doc["status"] == "ready"
    assert job.doc["checkErrors"] == []

    broken = s.ref_s03()
    broken["scene"]["entry"]["characters"] = "x"
    env.runs.doc = {"assets": [], "status": "running"}
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [broken]},
              scenes=("S02_MEETING", "S03_WARNING"), gates=gates)
    await job.run()
    doc = job.doc
    assert "STATE_REVIEW:S03_WARNING:ENGINE_ERROR" in doc["checkErrors"]
    assert "STATE_UNVERIFIED:S03_WARNING" in doc["checkErrors"]  # P4-D-1 (K-2)
    assert {"state_unavailable:shotStates", "state_unavailable:soundPlan"} <= set(doc["checkErrors"])  # P4-C-6
    assert doc["status"] == "review" and "shotStates" not in doc
    assert set(doc["stateValidationSummary"]) == SUMMARY_KEYS | {"enforcement"}  # P4-E E3c (C-12a)
    assert doc["stateChain"] is not None  # the unwalked scene is carried as stored (P4-D-1)


# --- P4-D-1: the verified state chain (owner decision K-1) -----------------------------------------------------------


@pytest.mark.asyncio
async def test_the_chain_follows_the_timelines_staging_used(env, monkeypatch):  # noqa: F811
    timelines = {"S02_MEETING": {"timeline": "main"}, "S03_WARNING": {"timeline": "dream"},
                 "S04_AFTER": {"timeline": "main"}}

    async def timeline_state(project_id, run, world):
        return copy.deepcopy(timelines), None

    monkeypatch.setattr(handler, "_timeline_state", timeline_state)
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03(), s.ref_s03()],
                                 "S04_AFTER": [_s04(), _s04()]})
    await job.run()
    doc = job.doc
    assert job.stage_kwargs[0]["timelines"] == timelines
    # The dream starts afresh; main resumes on S02, never on the dream.
    assert doc["stateChain"] == [{"sceneId": "S02_MEETING", "timeline": "main", "inheritsFrom": None},
                                 {"sceneId": "S03_WARNING", "timeline": "dream", "inheritsFrom": None},
                                 {"sceneId": "S04_AFTER", "timeline": "main", "inheritsFrom": "S02_MEETING"}]
    assert rs.self_check(doc["sceneGraphs"], doc["stateChain"], rs.script_beats(env.runs.run["script"])) == []


@pytest.mark.parametrize("failure", ["mismatch", "exception"])
@pytest.mark.asyncio
async def test_a_chain_that_does_not_reproduce_the_staging_is_not_kept(env, monkeypatch, caplog, failure):  # noqa: F811
    def broken(records, chain, beats):
        if failure == "exception":
            raise KeyError("broken")
        return ["S03_WARNING"]

    monkeypatch.setattr(handler.rc3_state_review, "self_check", broken)
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [s.ref_s03()]},
              scenes=("S02_MEETING", "S03_WARNING"))
    with caplog.at_level(logging.ERROR):
        result = await job.run()
    doc = job.doc
    assert result["status"] == "completed" and doc["stateChain"] is None  # the answer path is closed
    assert doc["checkErrors"] == [] and doc["status"] == "ready"  # the staged codes and summary stand
    assert doc["stateValidationSummary"]["status"] == "accepted"
    assert any("state chain" in r.getMessage() and r.levelno == logging.ERROR for r in caplog.records)


@pytest.mark.asyncio
async def test_the_job_s_codes_and_summary_are_what_a_replay_of_the_stored_direction_gives(env, monkeypatch):  # noqa: F811
    job = Job(env, monkeypatch, {"S02_MEETING": [s.ref_s02()], "S03_WARNING": [_bad_s03(), _unasked()],
                                 "S04_AFTER": [_s04(), _s04()]})
    await job.run()
    doc = copy.deepcopy(job.doc)
    beats = rs.script_beats(env.runs.run["script"])
    replayed = rs.replay(doc["sceneGraphs"], doc["stateChain"], beats)["records"]
    assert replayed == doc["sceneGraphs"]  # the rejected repair included (D-5)
    assert rs.check_errors(doc["checkErrors"], replayed) == doc["checkErrors"]
    assert rs.summary(replayed, [], doc["stateEnforcement"]) == doc["stateValidationSummary"]  # P4-E E3c (C-12a)
    assert doc["stateValidationSummary"]["rejectedRepairs"] == ["S03_WARNING"]
