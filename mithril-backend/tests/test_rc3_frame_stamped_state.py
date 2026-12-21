"""RC4 SA-P4 P4-C-2: the frame worker fails a stamped scene state it cannot read with ``state_unavailable``.

A missing v2 reader, a scene the engine did not walk (``ROOM_UNAVAILABLE``, ``ENGINE_ERROR``) or a tampered stamp
raises ``StampedGraphError`` at the frame's first stamped read, always before the image call. The job fails with the
runtime's code (``app.runtime.errors.STATE_UNAVAILABLE``), never retried; the frame doc keeps its shape (``status``,
``error``) and the reader's own detail; a chained frame stops its chain and fails the scene's frames that were waiting
for it (owner decisions QPC2-1..QPC2-6). Every other failure behaves as before. Offline and free.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.routes import rc3_frame_jobs as frame_route
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.models.job import ErrorCode, JobError, JobStatus, JobType
from app.runtime import errors as runtime_errors
from app.runtime import lease as runtime_lease
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST
from tests.test_rc3_frame_handler import env  # noqa: F401
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough

APPROVED = "The verified scene state of this shot could not be read, so nothing was drawn: "
FLAGS = ("rc3_shot_spec_enabled", "rc3_zone_views_enabled", "rc3_place_sets_enabled", "rc3_identity_assets_enabled",
         "rc3_keyframe_consistency_enabled", "rc3_scene_graph_enabled", "rc3_performance_enabled",
         "rc3_sheet_look_enabled", "rc3_visual_qa_enabled", "rc3_sequential_keyframes_enabled")
# The reader detail each scenario raises (the reader's own text, kept after the colon).
CASES = {
    "missing reader": "a stamped (v2) graph needs its v2 reader, which is registered in P4",
    "ROOM_UNAVAILABLE": "a ROOM_UNAVAILABLE scene",
    "ENGINE_ERROR": "a ENGINE_ERROR scene",
    "unknown state model": "not an rc4.1 stamp: no v2 reader applies",
    "incomplete reader context": "the stamp has no complete reader context (missing release)",
    "unknown release": "the stamp's release 'rc9' is not one the engine knows",
    "malformed entry": "malformed",
}
# Each read site: the settings that reach it first, and the reader a missing registry names there.
SITES = {
    "default": ((), "names_for_shot"),
    "zone views": (("rc3_zone_views_enabled",), "places_for_shot"),
    "spec gate": (("rc3_shot_spec_enabled",), "shot_spec"),
    "place sets": (("rc3_place_sets_enabled",), "shot_spec"),
    "identity": (("rc3_identity_assets_enabled",), "shot_spec"),
    "consistency": (("rc3_keyframe_consistency_enabled",), "names_for_shot"),
    "scene graph": (("rc3_scene_graph_enabled",), "compile_staging"),
    "performance": (("rc3_scene_graph_enabled", "rc3_performance_enabled"), "compile_performance"),
    "look": (("rc3_scene_graph_enabled", "rc3_sheet_look_enabled"), "look_for_shot"),
}
VISION = {"card_for": (frame_handler.rc3_sheet_cards_service, "card_for"),
          "identity_references": (frame_handler.rc3_identity_assets, "identity_references"),
          "style_anchor": (frame_handler.rc3_identity_assets, "style_anchor"),
          "place_sources": (frame_handler.rc3_places_service, "place_sources"),
          "run_check": (frame_handler.rc3_visual_qa_check, "run_check")}


def _stamped_doc(case: str, monkeypatch) -> dict:
    """REF S02 and S03 stamped on the verified chain, with S03 unwalked or both stamps tampered for ``case``."""
    s02, s03, episode = _ref()
    if case in ("ROOM_UNAVAILABLE", "ENGINE_ERROR"):
        s03 = v2.scene_record(s.ref_s03(), _passthrough(case, episode["scenes"][0]["effectiveExit"],
                                                        monkeypatch))["graph"]
    s02, s03 = copy.deepcopy(s02), copy.deepcopy(s03)
    for g in (s02, s03):
        reader = g["stamp"]["reader"]
        if case == "unknown state model":
            g["stamp"]["stateModel"] = "rc9"
        elif case == "incomplete reader context":
            del reader["release"]
        elif case == "unknown release":
            reader["release"] = "rc9"
        elif case == "malformed entry":
            reader["entry"]["characters"][HOST] = "x"
    return _doc(("S02_MEETING", s02), ("S03_WARNING", s03))


@pytest.fixture
def stamped(env, monkeypatch):  # noqa: F811
    """The frame fixture on a stamped direction: every setting off, the durable runtime on, every vision call, stored
    retry and job failure recorded. ``use(case, shot)`` points the job at ``shot`` of ``case``'s direction."""
    for flag in FLAGS:
        monkeypatch.setattr(frame_handler.settings, flag, False)
    monkeypatch.setattr(frame_handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(sg, "_V2_READERS", {})
    env.vision, env.retries, env.failed = [], [], []
    for name, (module, attr) in VISION.items():
        async def called(*a, _name=name, **k):
            env.vision.append(_name)
            raise AssertionError(f"{_name}: a vision call was made")
        monkeypatch.setattr(module, attr, called)

    async def schedule_retry(job_id, attempt, reason):
        env.retries.append(reason)
        return True
    monkeypatch.setattr(runtime_lease, "schedule_retry", schedule_retry)

    async def fail_job(job_id, code, message, retryable=False):
        env.failed.append((code, message, retryable))
        env.queue.failures.append((code, message))
    env.queue.fail_job = fail_job

    def use(case: str, shot: str = "SH010") -> dict:
        if case != "missing reader":
            v2.register_readers()
        doc = _stamped_doc(case, monkeypatch)
        env.job.rc3_shot_id = shot
        env.runs.direction = {**env.runs.direction, **doc}
        env.runs.storyboard["storyboard"]["frames"][0]["shot_id"] = shot
        return doc

    env.use = use
    return env


def _on(monkeypatch, *flags):
    for flag in flags:
        monkeypatch.setattr(frame_handler.settings, flag, True)


def _assert_state_unavailable(state, detail: str) -> str:
    """The job failed with the runtime's code, not retryable, nothing stored for a retry; the frame doc has the existing
    shape and the reader's detail; no image call and no vision call."""
    assert len(state.failed) == 1
    code, message, retryable = state.failed[0]
    assert code == runtime_errors.STATE_UNAVAILABLE == ErrorCode.STATE_UNAVAILABLE.value == "state_unavailable"
    assert retryable is False and state.retries == []
    assert message.startswith(APPROVED) and detail in message[len(APPROVED):]
    assert "StampedGraphError" not in message  # the reader's text, not the exception's type name
    assert state.runs.writes[-1] == {"status": "failed", "error": message}
    assert state.runs.frame["status"] == "failed" and state.runs.frame["error"] == message
    assert not any("errorCode" in w for w in state.runs.writes)  # QPC2-3: the frame doc keeps its shape
    assert state.provider.requests == [] and state.vision == []
    assert JobStatus.COMPLETED not in state.queue.statuses
    return message


# --- every scenario at every read site -----------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("site", sorted(SITES))
@pytest.mark.parametrize("case", sorted(CASES))
async def test_a_stamped_state_the_frame_cannot_read_fails_with_state_unavailable(stamped, monkeypatch, case, site):
    flags, reader = SITES[site]
    _on(monkeypatch, *flags)
    if site in ("performance", "look"):
        # STAGING reads first; it is stubbed so the PERFORMANCE or LOOK read is the first stamped one.
        monkeypatch.setattr(sg, "staging_for_shot", lambda *a, **k: "STAGING (stub)")
    stamped.use(case)

    result = await frame_handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed"
    message = _assert_state_unavailable(stamped, CASES[case])
    if case == "missing reader":
        assert message == f"{APPROVED}{reader}: {CASES[case]}"  # the read site's own reader, word for word


@pytest.mark.asyncio
async def test_the_reader_detail_is_kept_word_for_word(stamped):
    stamped.use("missing reader")
    await frame_handler.process_rc3_frame("frame-1")
    assert stamped.failed[0][1] == ("The verified scene state of this shot could not be read, so nothing was drawn: "
                                    "names_for_shot: a stamped (v2) graph needs its v2 reader, which is registered in P4")


@pytest.mark.asyncio
async def test_without_the_durable_runtime_it_is_not_retried_either(stamped, monkeypatch):
    monkeypatch.setattr(frame_handler.settings, "rc3_durable_runtime_enabled", False)
    stamped.use("ROOM_UNAVAILABLE")
    await frame_handler.process_rc3_frame("frame-1")
    _assert_state_unavailable(stamped, CASES["ROOM_UNAVAILABLE"])


@pytest.mark.asyncio
async def test_a_subclass_of_the_stamped_error_is_the_same_failure(stamped, monkeypatch):
    class Narrower(sg.StampedGraphError):
        pass

    def raises(*a, **k):
        raise Narrower("names_for_shot: a narrower stamped failure")
    monkeypatch.setattr(sg, "names_for_shot", raises)
    await frame_handler.process_rc3_frame("frame-1")
    _assert_state_unavailable(stamped, "names_for_shot: a narrower stamped failure")


@pytest.mark.asyncio
async def test_it_is_logged_at_error_level(stamped, caplog):
    stamped.use("missing reader")
    with caplog.at_level("ERROR", logger=frame_handler.__name__):
        await frame_handler.process_rc3_frame("frame-1")
    errors = [r for r in caplog.records if r.name == frame_handler.__name__ and r.levelname == "ERROR"]
    assert len(errors) == 1 and APPROVED.strip() in errors[0].getMessage() and errors[0].exc_info


# --- other failures are unchanged ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_text_that_only_looks_stamped_is_an_ordinary_crash(stamped, monkeypatch):
    """The type decides, never the text: a RuntimeError quoting a reader's message stays ``internal_error``."""
    def boom(*a, **k):
        raise RuntimeError("StampedGraphError: names_for_shot: a stamped (v2) graph needs its v2 reader")
    monkeypatch.setattr(frame_handler.rc3_storyboard, "frame_request", boom)

    await frame_handler.process_rc3_frame("frame-1")

    assert stamped.failed == [("internal_error",
                               "RuntimeError: StampedGraphError: names_for_shot: a stamped (v2) graph needs its v2 reader",
                               False)]


@pytest.mark.asyncio
async def test_a_provider_failure_keeps_its_code_and_its_retry(stamped):
    stamped.provider.error = RuntimeError("504 Gateway Timeout")
    result = await frame_handler.process_rc3_frame("frame-1")  # an unstamped direction
    assert result["status"] == "retrying" and len(stamped.retries) == 1 and stamped.failed == []
    assert len(stamped.provider.requests) == 1


# --- the chain (QPC2-2) -----------------------------------------------------------------------------------------

WAITING = {"status": "queued", "waitingFor": "previous_shot", "error": None}


def _chain(state, monkeypatch, frames: dict, redraw=False, chain=True):
    """The job draws SH005 of REF S02 (SH004 before it; SH006..SH009 after it; S03 is another scene). ``frames``: the
    other frames' docs. Returns (frames, writes per other shot, created jobs, enqueued jobs)."""
    _on(monkeypatch, "rc3_sequential_keyframes_enabled")
    frames = {k: dict(v) for k, v in frames.items()}
    writes: list[tuple[str, dict]] = []
    real_get, real_upsert = state.runs.get_frame, state.runs.upsert_frame

    async def get_frame(project_id, run_id, direction_id, storyboard_id, shot_id):
        if shot_id in frames:
            return frames[shot_id]
        return await real_get(project_id, run_id, direction_id, storyboard_id, shot_id)

    async def upsert_frame(project_id, run_id, direction_id, storyboard_id, shot_id, fields):
        if shot_id in frames:
            writes.append((shot_id, dict(fields)))
            frames[shot_id].update(fields)
            return
        await real_upsert(project_id, run_id, direction_id, storyboard_id, shot_id, fields)

    state.runs.get_frame, state.runs.upsert_frame = get_frame, upsert_frame
    created, enqueued = [], []

    async def create(request, user_id):
        created.append(request.shot_id)
        return SimpleNamespace(id=f"job-{request.shot_id}")

    async def enqueue(job_id):
        enqueued.append(job_id)

    jobs = {"job-live": SimpleNamespace(status=JobStatus.GENERATING),
            "job-pending": SimpleNamespace(status=JobStatus.PENDING),
            "job-finished": SimpleNamespace(status=JobStatus.COMPLETED),
            "job-failed": SimpleNamespace(status=JobStatus.FAILED)}

    async def get_job(job_id):
        return state.job if job_id == state.job.id else jobs.get(job_id)

    state.queue.create_rc3_frame_job, state.queue.get_job = create, get_job
    monkeypatch.setattr(frame_handler, "enqueue_frame", enqueue)
    state.job.rc3_chain, state.job.rc3_chain_redraw = chain, redraw
    return frames, writes, created, enqueued


def _failed_with(message):
    return {"status": "failed", "error": message}


@pytest.mark.asyncio
async def test_a_stamped_failure_queues_nothing_and_fails_the_frames_waiting_for_it(stamped, monkeypatch):
    stamped.use("missing reader", "SH005")
    frames, writes, created, enqueued = _chain(stamped, monkeypatch, {
        "SH004": {"status": "done", "imageUrl": "u4"},
        "SH006": WAITING,
        "SH007": {**WAITING, "jobId": "job-finished"},  # held by a finished job: free
        "SH008": {**WAITING, "jobId": "job-gone"},  # held by a job that no longer exists: free
        "SH009": WAITING,
        "SH010": WAITING,  # S03: another scene
    })

    await frame_handler.process_rc3_frame("frame-1")

    message = _assert_state_unavailable(stamped, CASES["missing reader"])
    assert created == [] and enqueued == []
    assert writes == [(shot, _failed_with(message)) for shot in ("SH006", "SH007", "SH008", "SH009")]
    assert frames["SH004"] == {"status": "done", "imageUrl": "u4"} and frames["SH010"] == WAITING


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", [{"status": "drawing", "jobId": "job-live"},
                                  {**WAITING, "jobId": "job-live"},
                                  {**WAITING, "jobId": "job-pending"}])
async def test_the_walk_stops_at_a_frame_being_drawn_or_held_by_a_live_job(stamped, monkeypatch, stop):
    stamped.use("unknown state model", "SH005")
    frames, writes, created, _ = _chain(stamped, monkeypatch, {"SH006": WAITING, "SH007": stop, "SH008": WAITING})

    await frame_handler.process_rc3_frame("frame-1")

    message = stamped.failed[0][1]
    assert writes == [("SH006", _failed_with(message))] and created == []
    assert frames["SH007"] == stop and frames["SH008"] == WAITING


@pytest.mark.asyncio
@pytest.mark.parametrize("passed", [{"status": "done", "imageUrl": "u7", "imageKey": "k7"},
                                    {"status": "queued", "waitingFor": "facts", "jobId": None}])
async def test_the_walk_goes_past_a_drawn_or_held_frame_as_the_chain_does(stamped, monkeypatch, passed):
    # 2026-12-17: the walk ended at a drawn frame because the chain did. A start can skip shots that are drawn or held
    # by their facts, and the chain passes over them, so the ones waiting behind them are failed too, not left waiting.
    stamped.use("unknown state model", "SH005")
    frames, writes, created, _ = _chain(stamped, monkeypatch, {"SH006": WAITING, "SH007": passed, "SH008": WAITING})

    await frame_handler.process_rc3_frame("frame-1")

    failed = _failed_with(stamped.failed[0][1])
    assert writes == [("SH006", failed), ("SH008", failed)] and created == []
    assert frames["SH007"] == passed


@pytest.mark.asyncio
async def test_a_redraw_chain_leaves_drawn_frames_drawn(stamped, monkeypatch):
    stamped.use("missing reader", "SH005")
    done = {"status": "done", "imageUrl": "u", "imageKey": "k"}
    frames, writes, created, _ = _chain(stamped, monkeypatch, {"SH006": done, "SH007": done, "SH008": WAITING},
                                        redraw=True)

    await frame_handler.process_rc3_frame("frame-1")

    assert frames["SH006"] == done and frames["SH007"] == done and created == []
    assert writes == [("SH008", _failed_with(stamped.failed[0][1]))]


@pytest.mark.asyncio
@pytest.mark.parametrize("chain,sequential", [(False, True), (True, False)])
async def test_a_job_outside_a_chain_touches_no_other_frame(stamped, monkeypatch, chain, sequential):
    stamped.use("ENGINE_ERROR", "SH010")
    frames, writes, created, _ = _chain(stamped, monkeypatch, {"SH011": WAITING, "SH012": WAITING}, chain=chain)
    monkeypatch.setattr(frame_handler.settings, "rc3_sequential_keyframes_enabled", sequential)

    await frame_handler.process_rc3_frame("frame-1")

    _assert_state_unavailable(stamped, CASES["ENGINE_ERROR"])
    assert writes == [] and created == [] and frames["SH011"] == WAITING


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["provider", "crash", "looks stamped"])
async def test_every_other_failure_still_starts_the_next_shot(stamped, monkeypatch, failure):
    """An unstamped direction with REF's shot list: the chain goes on after a provider failure or any other crash."""
    monkeypatch.setattr(frame_handler.settings, "rc3_durable_runtime_enabled", False)
    stamped.runs.direction["direction"] = _doc(("S02_MEETING", s.ref_s02()))["direction"]
    stamped.job.rc3_shot_id = "SH005"
    stamped.runs.storyboard["storyboard"]["frames"][0]["shot_id"] = "SH005"
    frames, writes, created, enqueued = _chain(stamped, monkeypatch, {"SH006": WAITING})
    if failure == "provider":
        stamped.provider.error = RuntimeError("image model down")
    else:
        text = "list index out of range" if failure == "crash" else "StampedGraphError: not an rc4.1 stamp"

        def boom(*a, **k):
            raise RuntimeError(text)
        monkeypatch.setattr(frame_handler.rc3_storyboard, "frame_request", boom)

    result = await frame_handler.process_rc3_frame("frame-1")

    assert result["status"] == "failed" and stamped.failed[0][0] in ("provider_error", "internal_error")
    assert created == ["SH006"] and enqueued == ["job-SH006"] and writes == []


# --- a picture that tells another story stops the shots drawn after it (2026-12-19) ---------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("on,finding,stops", [
    (True, {"kind": "cast", "severity": "hard"}, True),
    (True, {"kind": "opening", "severity": "hard"}, True),
    (True, {"kind": "opening", "severity": "hard", "unsure": True}, False),
    (True, {"kind": "text", "severity": "hard"}, False),
    (True, None, False),
    (False, {"kind": "cast", "severity": "hard"}, False),
])
async def test_a_wrong_picture_stops_its_chain_and_says_which_picture_and_why(stamped, monkeypatch, on, finding, stops):
    stamped.runs.direction["direction"] = _doc(("S02_MEETING", s.ref_s02()))["direction"]
    stamped.job.rc3_shot_id = "SH005"
    stamped.runs.storyboard["storyboard"]["frames"][0]["shot_id"] = "SH005"
    frames, writes, created, _ = _chain(stamped, monkeypatch, {"SH006": WAITING, "SH007": {"status": "done", "imageUrl": "u"},
                                                               "SH008": WAITING, "SH010": WAITING})
    monkeypatch.setattr(frame_handler.settings, "rc4_shot_agreement_enabled", on)
    monkeypatch.setattr(frame_handler.settings, "rc3_place_plan_enabled", on)
    monkeypatch.setattr(frame_handler.settings, "rc3_durable_runtime_enabled", False)

    async def stored(runs, ids):
        return {"findings": [{"question": "Is the visitor in the picture?", **finding}] if finding else []}
    monkeypatch.setattr(frame_handler, "_stored_check", stored)

    result = await frame_handler.process_rc3_frame("frame-1")

    assert result["status"] == "completed"  # the picture itself is kept
    if not stops:
        assert created == ["SH006"] and writes == []
        return
    assert created == [] and [shot for shot, _ in writes] == ["SH006", "SH008"] and frames["SH010"] == WAITING
    assert all(w["errorCode"] == "previous_shot_wrong" and "SH005" in w["error"] and "Is the visitor in the picture?" in w["error"]
               for _, w in writes)


@pytest.mark.asyncio
async def test_a_check_that_cannot_be_read_never_stops_the_chain():
    class Down:
        async def get_frame(self, *ids):
            raise RuntimeError("down")
    assert await frame_handler._stored_check(Down(), ("p", "SH1")) is None


# --- the job error code and the status endpoint (QPC2-1) ---------------------------------------------------------


def test_the_job_error_code_is_the_runtimes_one_definition():
    assert ErrorCode.STATE_UNAVAILABLE.value == runtime_errors.STATE_UNAVAILABLE
    assert ErrorCode("state_unavailable") is ErrorCode.STATE_UNAVAILABLE
    assert JobError(code="state_unavailable", message="m").code is ErrorCode.STATE_UNAVAILABLE
    # P0C-SW-2 (P0CSW2-R-M1): every code the app stores on a job is a member (``test_p0c_sw2_job_error_codes.py``).
    assert {c.value for c in ErrorCode} == {"rate_limit", "quota_exceeded", "invalid_request", "provider_error",
                                            "timeout", "internal_error", "cancelled", "state_unavailable",
                                            "series_forbidden", "step3_gate", "lost_worker", "glossary_unavailable",
                                            "source_text_unavailable", "queue_failed", "not_found", "style_drift",
                                            "validation_error", "content_policy",
                                            # #1077 (2026-12-05 sandbox sync): the script worker's candidate codes.
                                            "candidate_unavailable", "unknown_candidate",
                                            # S-1 (CD-88): a saved result whose job or record write failed.
                                            "output_saved_job_write_failed", "output_saved_record_write_failed"}


def _status_client(monkeypatch, code: str):
    now = datetime(2026, 11, 16, tzinfo=UTC)
    job = SimpleNamespace(id="job-1", type=JobType.RC3_FRAME, user_id="u1", status=JobStatus.FAILED, progress=0.0,
                          rc3_run_id="r", rc3_direction_id="d", rc3_storyboard_id="s", rc3_shot_id="SH010",
                          error_code=code, error_message=f"{APPROVED}names_for_shot: detail", error_retryable=False,
                          created_at=now, updated_at=now, completed_at=now)

    class Queue:
        async def get_job(self, job_id):
            return job if job_id == job.id else None

    monkeypatch.setattr(frame_route, "get_job_queue_service", lambda: Queue())
    app = FastAPI()
    app.include_router(frame_route.router, prefix="/api/v1")
    app.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1")
    return TestClient(app)


@pytest.mark.parametrize("code", ["state_unavailable", "internal_error", "provider_error", "invalid_request"])
def test_the_frame_status_endpoint_returns_200_for_the_code(monkeypatch, code):
    response = _status_client(monkeypatch, code).get("/api/v1/rc3-frame-jobs/job-1/status")
    assert response.status_code == 200, response.text
    error = response.json()["error"]
    assert error["code"] == code and error["retryable"] is False
