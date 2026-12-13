"""Phase B review M-4 (CC-3, ``rc4_step3_staleness_enabled``): a storyboard, frame, video-plan or clip job (re-voice too)
checks its Direction's approved Step 3 records again when it runs, before anything is paid for, against the job's own
build; with L-2 (the voice drafts read the job's build) and L-6 (06 writes its cast context with ``videoPlanLook``).

Invented data only. Offline and $0.
"""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.core import rc4_cast_context as C  # noqa: N812 - the memo under test
from app.services import rc3_direction_step3, rc4_render_pins
from app.services import rc4_step3_staleness as stale
from tests import test_rc3_clip_handler as _clip_harness
from tests import test_rc3_frame_handler as _frame_harness
from tests import test_rc3_frame_stamped_state as _stamped_harness
from tests import test_rc3_video_request_handler as _video_harness
from tests import test_rc4_fact_gate_step6 as _step6

# The shared fixtures, bound by name (offline handlers; the frame, stamped-frame, clip and 06 harnesses).
registered = _step6.registered
env = _frame_harness.env  # the frame harness, which ``stamped`` uses
stamped = _stamped_harness.stamped
clip_env = _clip_harness.env
video_env = _video_harness.env
SWITCH = "rc4_step3_staleness_enabled"
TEXT = stale.message(["C_MINA"])


# --- the service ------------------------------------------------------------------------------------------------------------


def _gate(monkeypatch, *, on=True, opted=True):
    from app.core import rc3_step3_access as access

    monkeypatch.setattr(get_settings(), SWITCH, on)
    monkeypatch.setattr(access, "enabled", lambda s=None: opted is not None)
    monkeypatch.setattr(access, "opted_in", lambda project_id, s=None: bool(opted))


@pytest.fixture
def reads(monkeypatch):
    """The stored package and the builds, counted; the stored one has digest ``old``, a build compares as ``built``."""
    seen = {"stored": 0, "builds": 0, "compared": []}

    async def get_package(project_id, run_id, direction_id):
        seen["stored"] += 1
        return {"status": "STORED", "digest": "old"}

    async def build(runs, project_id, run_id):
        seen["builds"] += 1
        return {"n": seen["builds"]}, None

    def compare(stored, built, run, direction_doc, any_stored=False):
        seen["compared"].append(built)
        changed = seen.get("changed", True)
        return ({"status": rc4_render_pins.CHANGED, "changed": ["chr_mina"], "ids": ["C_MINA"], "more": 0} if changed
                else {"status": rc4_render_pins.CURRENT, "changed": [], "ids": [], "more": 0})

    class Runs:
        async def get_run(self, project_id, run_id):
            return {}

    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package)
    monkeypatch.setattr(rc4_render_pins, "_package_for", build)
    monkeypatch.setattr(rc4_render_pins, "compare_direction_package", compare)
    monkeypatch.setattr(stale, "_VERDICTS", {})
    seen["runs"] = Runs()
    return seen


@pytest.mark.asyncio
async def test_off_or_with_the_package_gate_closed_nothing_is_read(monkeypatch, reads):
    _gate(monkeypatch, on=False)
    assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) is None
    _gate(monkeypatch, on=True, opted=False)
    assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) is None
    _gate(monkeypatch, on=True, opted=None)  # the records switch off
    assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) is None
    assert reads["stored"] == 0 and reads["builds"] == 0


@pytest.mark.asyncio
async def test_a_changed_direction_is_refused_with_cc3s_message(monkeypatch, reads):
    _gate(monkeypatch)
    assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) == TEXT
    reads["changed"] = False
    assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) is None


@pytest.mark.asyncio
async def test_the_worker_never_uses_a_kept_verdict(monkeypatch, reads):
    """A creator's verdict is kept 20 s; a job asks with a fresh build (a re-approval inside the window is seen)."""
    _gate(monkeypatch)
    reads["changed"] = False
    assert await stale.refusal(reads["runs"], "p", "r", "d", {}) is None  # the creator: kept as current
    reads["changed"] = True
    assert await stale.refusal(reads["runs"], "p", "r", "d", {}) is None  # the creator again: the kept verdict
    assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) == TEXT  # the job: a fresh comparison
    assert reads["builds"] == 2


@pytest.mark.asyncio
async def test_inside_a_job_the_check_and_the_readers_share_one_build(monkeypatch, reads):
    _gate(monkeypatch)
    reads["changed"] = False
    with C.one_package():
        assert await stale.worker_refusal(reads["runs"], "p", "r", "d", {}) is None
        later = await rc4_render_pins.package_for(None, "p", "r")
    assert reads["builds"] == 1 and later == ({"n": 1}, None) and reads["compared"] == [{"n": 1}]


@pytest.mark.asyncio
async def test_the_job_scope_opens_the_memo_with_cc3(monkeypatch):
    from app.services import rc4_cast_context as svc

    for name in ("rc4_cast_context_enabled", "rc4_video_plan_look_enabled", "rc4_record_voices_enabled",
                 "rc4_record_names_enabled", SWITCH):
        monkeypatch.setattr(get_settings(), name, False)
    with svc.job_scope():
        assert C.memo() is None
    monkeypatch.setattr(get_settings(), SWITCH, True)
    with svc.job_scope():
        assert C.memo() == {}


# --- the jobs ---------------------------------------------------------------------------------------------------------------


def _refuse(monkeypatch, asked, answer=TEXT):
    async def worker_refusal(runs, project_id, run_id, direction_id, direction_doc):
        asked.append((project_id, run_id, direction_id, bool(direction_doc)))
        return answer

    monkeypatch.setattr(stale, "worker_refusal", worker_refusal)


@pytest.mark.asyncio
@pytest.mark.parametrize("refused", [True, False])
async def test_a_frame_job_is_refused_before_anything_is_paid(monkeypatch, registered, refused):
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    asked: list = []

    def prepare(state):
        monkeypatch.setattr(get_settings(), SWITCH, True)
        _refuse(monkeypatch, asked, TEXT if refused else None)

    state, _a, result, _r, paid = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
    assert asked and asked[0][3] is True  # asked with the job's Direction
    if not refused:
        assert result["status"] == "completed", state.queue.failures
        return
    assert result["status"] == "failed" and result["error"] == TEXT
    assert state.provider.requests == [] and paid == []  # nothing drawn, nothing paid
    assert state.runs.frame["errorCode"] == stale.STEP3_CHANGED and state.runs.frame["error"] == TEXT
    assert state.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_another_failure_clears_the_code_with_cc3_on_and_writes_none_with_it_off(monkeypatch, registered):
    from app.workers.handlers import rc3_frame_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    for on in (True, False):
        def prepare(state, on=on):
            monkeypatch.setattr(get_settings(), SWITCH, on)
            _refuse(monkeypatch, [], None)
            monkeypatch.setattr(handler.settings, "gemini_api_key", "")  # a failure of another kind
            state.runs.frame["errorCode"] = stale.STEP3_CHANGED  # left by an earlier refusal

        state, *_ = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
        assert state.runs.frame["status"] == "failed"
        assert state.runs.frame["errorCode"] == (None if on else stale.STEP3_CHANGED)  # off: not written at all


@pytest.mark.asyncio
async def test_a_storyboard_job_is_refused_before_05(monkeypatch):
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from app.workers.handlers import rc3_storyboard_generation as handler
    from tests import test_cd106_shot_facts_off_baseline as cd106

    state = cd106.storyboard_job(monkeypatch, ())
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    monkeypatch.setattr(get_settings(), SWITCH, True)
    asked: list = []
    _refuse(monkeypatch, asked)
    called: list = []

    async def call_stage(recorder, **kwargs):
        called.append(1)
        raise AssertionError("05 may not be called")

    monkeypatch.setattr(handler, "call_stage", call_stage)
    result = await handler.process_rc3_storyboard("sb-1")
    assert result["status"] == "failed" and result["error"] == TEXT and called == [] and asked
    written = [w for w in state.runs.writes if w.get("status") == "failed"]
    assert written[-1]["errorCode"] == stale.STEP3_CHANGED and written[-1]["error"]["message"] == TEXT


@pytest.mark.asyncio
async def test_a_plan_job_is_refused_before_the_voices_or_06(monkeypatch, registered):
    from app.workers.handlers import rc3_video_request_generation as handler
    from tests.test_cd106_shot_facts_off_baseline import video_job

    state = video_job(monkeypatch, True, False)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    asked: list = []
    _refuse(monkeypatch, asked)
    result = await handler.process_rc3_video_request("plan-1")
    assert result["status"] == "failed" and result["error"] == TEXT and asked
    assert state.sent == []  # 06 never called; nothing measured or voiced
    failed = [w for w in state.runs.writes if w.get("status") == "failed"]
    assert failed[-1]["errorCode"] == stale.STEP3_CHANGED


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("revoice", [False, True])
async def test_a_clip_or_a_revoice_is_refused_before_a_voice_or_a_render(monkeypatch, registered, revoice):
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE

    state = _step6._clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True)
    if revoice:
        state.runs.clips["S02_SH02"].update(status="done", videoKey="v1", rawVideoKey="raw1")
        state.job.rc3_revoice = True
    monkeypatch.setattr(get_settings(), SWITCH, True)
    asked: list = []
    _refuse(monkeypatch, asked)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and TEXT in result["error"] and asked
    _step6._nothing_paid(state)
    clip = state.runs.clips["S02_SH02"]
    error = clip["revoice"]["error"] if revoice else clip["error"]
    assert error["code"] == stale.STEP3_CHANGED
    assert state.queue.failures[-1][0] == "invalid_request"  # stopped before anything was paid
    if revoice:
        assert clip["videoKey"] == "v1"  # the clip keeps its video


# --- L-2 and L-6 --------------------------------------------------------------------------------------------------------------


def test_l2_the_memo_answers_with_the_jobs_build_only():
    assert C.memo_built("p") is None  # outside a job
    with C.one_package():
        assert C.memo_built("p") is None  # before the job's first build
        C.memo()[("p", "r")] = ({"lookup": {}}, None)
        C.memo()[("q", "r")] = (None, "NOT_OPTED_IN")
        assert C.memo_built("p") == {"lookup": {}} and C.memo_built("q") is None and C.memo_built("x") is None
        C.memo()[("p", "r2")] = ({"lookup": {"other": 1}}, None)
        assert C.memo_built("p") is None  # two runs: not one build to answer with


@pytest.mark.asyncio
async def test_l2_the_voice_drafts_read_the_jobs_build_when_there_is_one(monkeypatch):
    from app.core import rc3_step3_package as package
    from app.workers.handlers import rc3_voices

    monkeypatch.setattr(rc3_voices.step3_access, "enabled", lambda s=None: True)
    monkeypatch.setattr(rc3_voices.step3_access, "opted_in", lambda p, s=None: True)
    builds = []
    own = {"lookup": {"C_A": {"recordKey": "k1", "stateKey": "s"}, "C_B": {"recordKey": "k1", "stateKey": "s"}}}

    async def build_for_episode(store, path, script=None, paragraphs=None):
        builds.append(path)
        return own

    monkeypatch.setattr(package, "build_for_episode", build_for_episode)
    monkeypatch.setattr(rc3_voices, "_step3_store", lambda: object())
    held = await rc3_voices._step3_held("p", {})
    assert builds == ["projects/p"] and held["C_A"]["others"] == ["C_B"]  # outside a job: its own build, as before
    job = {"lookup": {"C_A": {"recordKey": "k1", "stateKey": "s"}, "C_C": {"recordKey": "k2", "stateKey": "s"}}}
    with C.one_package():
        C.memo()[("p", "r")] = (job, None)
        held = await rc3_voices._step3_held("p", {})
    assert builds == ["projects/p"] and held["C_A"]["others"] == []  # the job's build, no second one


@pytest.mark.asyncio
async def test_l6_06_writes_its_cast_context_with_videoplanlook(video_env, monkeypatch):
    from app.services import rc4_cast_context as svc
    from tests import test_rc4_cc6_video_plan_look as cc6
    from tests.test_rc3_video_request_handler import _process, generation_reply

    cc6._wire(monkeypatch, video_env, on=True, reply=cc6.answer({"C_NARIN": cc6.look("female; hair black.")}))
    monkeypatch.setattr(get_settings(), "rc4_cast_context_enabled", True)

    async def for_sent(runs, project_id, run_id, profile, ids, sent, scenes=None):
        return {"schema": C.SCHEMA, "profile": profile, "digest": "d"}

    monkeypatch.setattr(svc, "for_sent", for_sent)
    await _process(video_env, [generation_reply()])
    with_cast = [w for w in video_env.runs.writes if "castContext" in w]
    assert len(with_cast) == 1 and "videoPlanLook" in with_cast[0]




# --- M-4 review: chains, an in-flight retry, the cleared code ------------------------------------------------------------


@pytest.mark.asyncio
async def test_review_ma_a_refused_frame_stops_its_chain_and_fails_the_waiting_frames(stamped, monkeypatch):
    from app.workers.handlers import rc3_frame_generation as frame_handler
    from tests.test_rc3_frame_stamped_state import WAITING, _chain

    stamped.use("missing reader", "SH005")
    monkeypatch.setattr(get_settings(), SWITCH, True)
    _refuse(monkeypatch, [])
    frames, writes, created, enqueued = _chain(stamped, monkeypatch, {
        "SH006": WAITING, "SH007": {**WAITING, "jobId": "job-finished"}, "SH008": WAITING, "SH009": WAITING,
        "SH010": WAITING})  # SH010: another scene
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "failed" and result["error"] == TEXT
    assert created == [] and enqueued == []  # nothing more queued
    failed = {"status": "failed", "error": TEXT, "errorCode": stale.STEP3_CHANGED}
    assert writes == [(shot, failed) for shot in ("SH006", "SH007", "SH008", "SH009")]
    assert frames["SH010"] == WAITING


@pytest.mark.asyncio
async def test_review_ma_without_a_refusal_the_chain_goes_on(stamped, monkeypatch):
    from app.workers.handlers import rc3_frame_generation as frame_handler
    from tests.test_rc3_frame_stamped_state import WAITING, _chain

    stamped.use("unknown state model", "SH005")
    _refuse(monkeypatch, [], None)
    frames, writes, created, _ = _chain(stamped, monkeypatch, {"SH006": WAITING, "SH007": WAITING})
    await frame_handler.process_rc3_frame("frame-1")
    assert all("errorCode" not in fields for _shot, fields in writes)  # the stamped stop writes no code


@pytest.mark.asyncio
async def test_review_mb_a_refused_clip_chain_fails_its_queued_clips(clip_env, monkeypatch):
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from tests.test_rc3_clip_handler import FakeSeedance

    monkeypatch.setattr(get_settings(), SWITCH, True)
    _refuse(monkeypatch, [])
    clip_env.job.rc3_chain = True
    result = await clip_handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and FakeSeedance.instances == []
    for shot in ("SH1", "SH2", "SH3"):
        assert clip_env.runs.clips[shot]["status"] == "failed"
        assert clip_env.runs.clips[shot]["error"]["code"] == stale.STEP3_CHANGED
    assert clip_env.queue.created == [] and clip_env.enqueued == []


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["in_flight", "another_job", "not_generating", "no_task"])
async def test_review_mc_a_durable_retry_with_its_render_in_flight_is_not_refused(clip_env, monkeypatch, case):
    """Only this job's own render, still generating on Seedance, is let through (it was paid for); anything else is
    refused before a render is paid for."""
    from app.workers.handlers import rc3_clip_generation as clip_handler
    from tests.test_rc3_clip_handler import FakeSeedance

    monkeypatch.setattr(clip_handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    asked: list = []
    _refuse(monkeypatch, asked)
    clip_env.runs.plan = {**clip_env.runs.plan, "audioMode": "silent_draft"}
    clip_env.runs.clips["SH1"].update({
        "status": "failed" if case == "not_generating" else "generating",
        "seedanceTaskId": None if case == "no_task" else "task-old",
        "jobId": "another-job" if case == "another_job" else clip_env.job.id})
    await clip_handler.process_rc3_clip(clip_env.job.id)
    if case == "in_flight":  # the paid render is polled and booked as before
        assert asked == [] and FakeSeedance.instances[0].submits == []
        assert clip_env.runs.clips["SH1"]["status"] == "done"
    else:
        assert asked and clip_env.runs.clips["SH1"]["error"]["code"] == stale.STEP3_CHANGED
        assert FakeSeedance.instances == []


@pytest.mark.asyncio
async def test_review_la_a_frame_job_clears_an_earlier_refusals_code_when_it_starts(monkeypatch, registered):
    from tests.test_rc4_fact_gate import SCENE_PACKAGE, _keyframe

    for on in (True, False):
        def prepare(state, on=on):
            monkeypatch.setattr(get_settings(), SWITCH, on)
            _refuse(monkeypatch, [], None)
            state.runs.frame["errorCode"] = stale.STEP3_CHANGED

        state, _a, result, _r, _p = await _keyframe(monkeypatch, "S02_SH01", (SCENE_PACKAGE, None), prepare)
        assert result["status"] == "completed", state.queue.failures
        assert state.runs.frame["errorCode"] == (None if on else stale.STEP3_CHANGED)  # off: never written


