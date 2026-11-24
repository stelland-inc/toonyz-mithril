"""RC4 SA-P4 P4-C-3: the clip worker and lipsync fail a stamped scene state they cannot read with ``state_unavailable``.

A missing v2 reader, a scene the engine did not walk (``ROOM_UNAVAILABLE``, ``ENGINE_ERROR``) or a tampered stamp raises
``StampedGraphError``. ``line_delivery`` lets it through instead of voicing the line without its verified state. The
clip reads every stamped state it needs before the identity crops, the line's TTS and Seedance, and stops with the
runtime's code, never retried; a chained clip stops its chain and fails the queued clips no job holds. After the render
the job's other lines stay fail-open; ``measure_lines`` leaves the line out; a re-voice records the same code. Every
other failure behaves as before (owner decisions QPC3-1..QPC3-8). Offline and free.
"""

from __future__ import annotations

import asyncio

import copy
import logging
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.routes import rc3_clip_jobs as clip_route
from app.core import rc3_dialogue
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.models.job import JobStatus, JobType
from app.runtime import errors as runtime_errors
from app.runtime import lease as runtime_lease
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import LineAudio
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST
from tests.test_audio_v5 import done_clip
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough

APPROVED = "The verified scene state of this shot could not be read, so nothing was rendered: "
FLAGS = ("rc3_identity_assets_enabled", "rc3_scene_graph_enabled", "rc3_performance_enabled",
         "rc3_voice_performance_enabled", "rc3_voice_delivery_enabled", "rc3_dialogue_lipsync_enabled",
         "rc3_mouth_rules_enabled", "rc3_dialogue_director_enabled", "rc3_visual_qa_enabled",
         "rc3_relationships_enabled", "rc3_voice_identity_enabled", "rc3_provider_readiness_enabled",
         "rc3_first_frame_mode_enabled", "rc3_throughput_enabled", "rc3_clip_reuse_enabled", "rc3_audio_qa_enabled",
         "rc3_clip_checks_enabled", "rc3_transitions_enabled")
CASES = {
    "missing reader": "a stamped (v2) graph needs its v2 reader, which is registered in P4",
    "ROOM_UNAVAILABLE": "a ROOM_UNAVAILABLE scene",
    "ENGINE_ERROR": "a ENGINE_ERROR scene",
    "unknown state model": "not an rc4.1 stamp: no v2 reader applies",
    "incomplete reader context": "the stamp has no complete reader context (missing release)",
    "unknown release": "the stamp's release 'rc9' is not one the engine knows",
    "malformed entry": "malformed",
}
# Each read: the settings that reach it first, and the reader a missing registry names there.
SITES = {
    "identity build": (("rc3_identity_assets_enabled",), "shot_spec"),
    "identity names": (("rc3_identity_assets_enabled",), "names_for_shot"),
    "early staging": (("rc3_scene_graph_enabled",), "compile_staging"),
    "early performance": (("rc3_scene_graph_enabled", "rc3_performance_enabled"), "compile_performance"),
    "early names": (("rc3_dialogue_lipsync_enabled", "rc3_mouth_rules_enabled"), "names_for_shot"),
    "line_delivery in prepare": (("rc3_dialogue_lipsync_enabled", "rc3_scene_graph_enabled", "rc3_performance_enabled",
                                  "rc3_voice_performance_enabled"), "condition_of"),
}
DELIVERY = ("rc3_scene_graph_enabled", "rc3_performance_enabled", "rc3_voice_performance_enabled")
SHOTS = {"SH1": "SH010", "SH2": "SH011", "SH3": "SH012"}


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


def _remap(value):
    """The clip fixture's SH1..SH3 as REF S03's SH010..SH012."""
    if isinstance(value, dict):
        return {SHOTS.get(k, k): _remap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_remap(v) for v in value]
    if isinstance(value, str):
        for old, new in SHOTS.items():
            value = value.replace(f"VJ-{old}", f"VJ-{new}").replace(f"k-{old}", f"k-{new}")
            value = value.replace(f"/{old}.png", f"/{new}.png").replace(f"Prompt {old}.", f"Prompt {new}.")
            if value == old:
                value = new
        return value
    return value


def _on(monkeypatch, *flags):
    for flag in flags:
        monkeypatch.setattr(handler.settings, flag, True)


def _voice_stubs(monkeypatch, tts: list, lines: dict | None = None):
    """The real ``prepare``, ``voice_layer`` and ``measure_lines``, with the voice and the paid TTS replaced: every TTS
    call is recorded in ``tts`` (and booked through ``on_tts``)."""
    lines = lines or {}

    def find_line(plan_job, direction_doc, script):
        shot = (plan_job.get("shot_ids") or [None])[0]
        return dict(lines.get(shot) or {"text": "Hello.", "speaker": HOST, "beats": [{"id": "B1", "text": "Hello."}]}), None

    async def gender(*a):
        return None

    async def choose(project_id, speaker, gender_, hashed, **k):
        if speaker == "C_BROKEN":
            raise RuntimeError("voice bible down")
        return "voice-1", None

    async def plan(project_id, text, voice_id, profile):
        return voice_id, None, None, None

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **k):
        tts.append(text)
        if on_tts is not None:
            await on_tts(len(text))
        return LineAudio(audio=b"v3", words=[{"text": text, "start": 0.0, "end": 1.0}])

    async def reference(*a, **k):
        tts.append("reference")
        return "https://cdn/ref.mp3"

    monkeypatch.setattr(rc3_lipsync, "find_line", find_line)
    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, "voice-1"))
    monkeypatch.setattr(rc3_lipsync, "choose_voice", choose)
    monkeypatch.setattr(rc3_lipsync, "voice_plan", plan)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    monkeypatch.setattr(rc3_lipsync, "reference_url", reference)
    monkeypatch.setattr(rc3_lipsync, "take_reference_url", reference)
    monkeypatch.setattr(rc3_lipsync.get_settings(), "elevenlabs_api_key", "el")


@pytest.fixture
def stamped(env, monkeypatch):  # noqa: F811
    """The clip fixture on REF S03's shots: every setting off but the durable runtime; every stamped read, TTS call,
    identity crop, stored retry and job failure recorded. ``use(case)`` points the direction at ``case``'s graphs."""
    for flag in FLAGS:
        monkeypatch.setattr(handler.settings, flag, False)
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_clip_lanes", 1)
    monkeypatch.setattr(sg, "_V2_READERS", {})
    runs = env.runs
    runs.storyboard, runs.frames, runs.plan = _remap(runs.storyboard), _remap(runs.frames), _remap(runs.plan)
    runs.clips = _remap(runs.clips)
    env.job.id, env.job.rc3_shot_id = "clip-SH010", "SH010"
    env.queue.jobs = {env.job.id: env.job}
    env.crops, env.tts, env.retries, env.failed = [], [], [], []

    async def identity_references(runs_, job_, project_id, references, **k):
        env.crops.append(project_id)
        return references, {}
    monkeypatch.setattr(handler.rc3_identity_assets, "identity_references", identity_references)

    async def schedule_retry(job_id, attempt, reason):
        env.retries.append(reason)
        return True
    monkeypatch.setattr(runtime_lease, "schedule_retry", schedule_retry)

    async def fail_job(job_id, code, message, retryable=False):
        env.failed.append((job_id, code, message, retryable))
        env.queue.failures.append((code, message))
    env.queue.fail_job = fail_job
    _voice_stubs(monkeypatch, env.tts)

    def use(case: str, performances: bool = False) -> dict:
        if case != "missing reader":
            v2.register_readers()
        doc = _stamped_doc(case, monkeypatch)
        if performances:
            # REF's shots have no performances, and a shot without them is None before its stamp is read (Q-B2-4a):
            # SH010 gets one, so the PERFORMANCE read reaches the stamp.
            shot = doc["sceneGraphs"]["S03_WARNING"]["graph"]["scene"]["shots"][0]
            shot["performances"] = [{"entity_id": HOST, "nuance": "calm", "intensity": "low"}]
        env.runs.direction = {**env.runs.direction, **doc}
        return doc

    env.use = use
    return env


def _assert_state_unavailable(state, detail: str, shot: str = "SH010") -> str:
    """The clip doc and the job carry the runtime's code, not retryable, nothing stored for a retry; the reader's
    detail is kept; no TTS, STT, identity crop or Seedance call was paid, and nothing was booked."""
    clip = state.runs.clips[shot]
    assert clip["status"] == "failed"
    code, message = clip["error"]["code"], clip["error"]["message"]
    assert code == runtime_errors.STATE_UNAVAILABLE == "state_unavailable"
    assert message.startswith(APPROVED) and detail in message[len(APPROVED):]
    assert "StampedGraphError" not in message
    assert state.failed == [(f"clip-{shot}", "state_unavailable", message, False)] and state.retries == []
    assert state.tts == [] and state.crops == [] and state.credits.rows == []
    assert all(not seedance.submits for seedance in FakeSeedance.instances)
    assert JobStatus.COMPLETED not in state.queue.statuses
    return message


# --- every scenario at every read the clip makes before it pays ---------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("site", sorted(SITES))
@pytest.mark.parametrize("case", sorted(CASES))
@pytest.mark.rc4_audio
async def test_a_stamped_state_the_clip_cannot_read_stops_it_before_anything_is_paid(stamped, monkeypatch, case, site):
    flags, reader = SITES[site]
    _on(monkeypatch, *flags)
    if site == "identity names":
        monkeypatch.setattr(handler.rc3_shot_spec, "build", lambda *a, **k: {"visibleCast": []})
    if site in ("early performance", "line_delivery in prepare"):
        # Each earlier read is stubbed so the read under test is the first stamped one.
        monkeypatch.setattr(sg, "staging_for_shot", lambda *a, **k: "STAGING (stub)")
    if site == "line_delivery in prepare":
        monkeypatch.setattr(sg, "performance_for_shot", lambda *a, **k: None)
    stamped.use(case, performances=site == "early performance")

    result = await handler.process_rc3_clip("clip-SH010")

    assert result["status"] == "failed"
    message = _assert_state_unavailable(stamped, CASES[case])
    if case == "missing reader":
        assert message == f"{APPROVED}{reader}: {CASES[case]}"  # the read site's own reader, word for word


@pytest.mark.asyncio
@pytest.mark.parametrize("site", ["early staging", "early performance"])
@pytest.mark.parametrize("case", ["missing reader", "ROOM_UNAVAILABLE", "unknown state model", "malformed entry"])
async def test_the_stamped_reads_come_before_the_identity_crops_and_the_lines_tts(stamped, monkeypatch, case, site):
    """QPC3-5: with lipsync and identity on and the identity reads passing, the STAGING or PERFORMANCE read fails before
    the identity crops and the line's TTS. Read where it used to be, after ``prepare``, both would be paid first."""
    _on(monkeypatch, "rc3_dialogue_lipsync_enabled", "rc3_identity_assets_enabled", *SITES[site][0])
    monkeypatch.setattr(handler.rc3_shot_spec, "build", lambda *a, **k: {"visibleCast": []})
    monkeypatch.setattr(sg, "names_for_shot", lambda *a, **k: {})
    if site == "early performance":
        monkeypatch.setattr(sg, "staging_for_shot", lambda *a, **k: "STAGING (stub)")
    stamped.use(case, performances=site == "early performance")

    await handler.process_rc3_clip("clip-SH010")

    _assert_state_unavailable(stamped, CASES[case])


@pytest.mark.asyncio
async def test_the_message_keeps_the_reader_detail_word_for_word(stamped, monkeypatch):
    _on(monkeypatch, "rc3_scene_graph_enabled")
    stamped.use("missing reader")
    await handler.process_rc3_clip("clip-SH010")
    assert stamped.runs.clips["SH010"]["error"] == {
        "code": "state_unavailable",
        "message": "The verified scene state of this shot could not be read, so nothing was rendered: "
                   "compile_staging: a stamped (v2) graph needs its v2 reader, which is registered in P4"}


@pytest.mark.asyncio
async def test_without_the_durable_runtime_it_is_not_retried_either(stamped, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", False)
    _on(monkeypatch, "rc3_scene_graph_enabled")
    stamped.use("ROOM_UNAVAILABLE")
    await handler.process_rc3_clip("clip-SH010")
    _assert_state_unavailable(stamped, CASES["ROOM_UNAVAILABLE"])


@pytest.mark.asyncio
async def test_a_subclass_is_the_same_failure_and_it_is_logged_at_error(stamped, monkeypatch, caplog):
    class Narrower(sg.StampedGraphError):
        pass

    def raises(*a, **k):
        raise Narrower("compile_staging: a narrower stamped failure")
    _on(monkeypatch, "rc3_scene_graph_enabled")
    monkeypatch.setattr(sg, "staging_for_shot", raises)
    with caplog.at_level(logging.ERROR, logger=handler.__name__):
        await handler.process_rc3_clip("clip-SH010")
    _assert_state_unavailable(stamped, "compile_staging: a narrower stamped failure")
    errors = [r for r in caplog.records if r.name == handler.__name__ and r.levelno == logging.ERROR]
    assert len(errors) == 1 and APPROVED.strip() in errors[0].getMessage() and errors[0].exc_info


@pytest.mark.asyncio
async def test_the_early_names_read_waits_for_lipsync_and_mouth_rules(stamped, monkeypatch):
    """QPC3-6: with only one of the two settings, the names are not read before the clip (the stub would raise)."""
    def boom(*a, **k):
        raise AssertionError("names read without lipsync and mouth rules")

    async def no_dialogue(**kwargs):
        return None
    monkeypatch.setattr(sg, "names_for_shot", boom)
    monkeypatch.setattr(handler.rc3_lipsync, "prepare", no_dialogue)
    for flag in ("rc3_dialogue_lipsync_enabled", "rc3_mouth_rules_enabled"):
        monkeypatch.setattr(handler.settings, flag, True)
        monkeypatch.setattr(handler.settings, {"rc3_dialogue_lipsync_enabled": "rc3_mouth_rules_enabled",
                                               "rc3_mouth_rules_enabled": "rc3_dialogue_lipsync_enabled"}[flag], False)
        stamped.runs.clips["SH010"] = {"shotId": "SH010", "order": 0, "status": "queued"}
        result = await handler.process_rc3_clip("clip-SH010")
        assert result["status"] == "completed", stamped.runs.clips["SH010"].get("error")


# --- lipsync: line_delivery and its three callers ---------------------------------------------------------------


@pytest.fixture
def delivery(monkeypatch):
    for flag in DELIVERY:
        monkeypatch.setattr(rc3_lipsync.get_settings(), flag, True)
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return monkeypatch


def _docs(case, monkeypatch):
    if case != "missing reader":
        v2.register_readers()
    return _stamped_doc(case, monkeypatch)


@pytest.mark.parametrize("case", sorted(CASES))
def test_line_delivery_lets_a_stamped_failure_through(delivery, case):
    doc = _docs(case, delivery)
    with pytest.raises(sg.StampedGraphError, match=CASES[case].replace("(", r"\(").replace(")", r"\)")):
        rc3_lipsync.line_delivery(doc, {"shot_ids": ["SH010"]}, HOST, "Hello.", "voice-1", None, perf2=True)


def test_line_delivery_lets_a_subclass_through(delivery):
    class Narrower(sg.StampedGraphError):
        pass

    def raises(*a, **k):
        raise Narrower("condition_of: narrower")
    delivery.setattr(sg, "condition_of", raises)
    with pytest.raises(Narrower):
        rc3_lipsync.line_delivery({}, {"shot_ids": ["SH1"]}, HOST, "Hello.", "voice-1", None)


def test_line_delivery_still_gives_none_for_any_other_failure(delivery, caplog):
    def raises(*a, **k):
        raise RuntimeError("compile failed")
    delivery.setattr(sg, "condition_of", raises)
    with caplog.at_level(logging.WARNING, logger=rc3_lipsync.__name__):
        assert rc3_lipsync.line_delivery({}, {"job_id": "VJ", "shot_ids": ["SH1"]}, HOST, "Hello.", "voice-1",
                                         None) is None
    assert any("could not compile the delivery of VJ" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("off", DELIVERY)
def test_line_delivery_gates_and_a_missing_shot_still_give_none_without_reading(delivery, off):
    def boom(*a, **k):
        raise AssertionError("read with the gate off or no shot")
    delivery.setattr(sg, "condition_of", boom)
    delivery.setattr(sg, "performance_of", boom)
    assert rc3_lipsync.line_delivery({}, {"shot_ids": []}, HOST, "Hello.", "voice-1", None) is None
    delivery.setattr(rc3_lipsync.get_settings(), off, False)
    assert rc3_lipsync.line_delivery({}, {"shot_ids": ["SH1"]}, HOST, "Hello.", "voice-1", None) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["missing reader", "ROOM_UNAVAILABLE", "unknown state model"])
@pytest.mark.rc4_audio
async def test_prepare_fails_before_any_tts(delivery, case):
    doc, tts, booked = _docs(case, delivery), [], []
    _voice_stubs(delivery, tts)

    async def on_tts(characters):
        booked.append(characters)
    with pytest.raises(sg.StampedGraphError):
        await rc3_lipsync.prepare(project_id="p", plan_doc={}, plan_job={"job_id": "VJ", "shot_ids": ["SH010"]},
                                  direction_doc=doc, script={}, duration_sec=8.0, tmpdir="/tmp", media=None,
                                  on_tts=on_tts)
    assert tts == [] and booked == []


@pytest.mark.asyncio
async def test_voice_layer_fails_before_any_tts(delivery):
    doc, tts = _docs("ENGINE_ERROR", delivery), []
    _voice_stubs(delivery, tts)
    with pytest.raises(sg.StampedGraphError):
        await rc3_lipsync.voice_layer("p", {"speaker": HOST, "text": "Hello.", "shotId": "SH010"}, doc,
                                      {"shot_ids": ["SH010"]})
    assert tts == []


@pytest.mark.asyncio
async def test_measure_lines_skips_a_stamped_line_without_tts_and_measures_the_others(delivery, caplog):
    """QPC3-3 (A): S03 is unwalked, S02 is walked. SH010's line is left out with no TTS and an error logged; SH004's line
    is measured; a line that fails for another reason is skipped as before."""
    doc, tts = _docs("ROOM_UNAVAILABLE", delivery), []
    lines = {"SH004": {"text": "Line SH004.", "speaker": HOST, "beats": []},
             "SH010": {"text": "Line SH010.", "speaker": HOST, "beats": []},
             "SH005": {"text": "Line SH005.", "speaker": "C_BROKEN", "beats": []}}
    _voice_stubs(delivery, tts, lines)
    jobs = [{"job_id": f"VJ-{shot}", "shot_ids": [shot]} for shot in ("SH004", "SH010", "SH005")]
    with caplog.at_level(logging.WARNING, logger=rc3_lipsync.__name__):
        out = await rc3_lipsync.measure_lines(project_id="p", plan_jobs=jobs, direction_doc=doc, script={})
    assert out == {"SH004": {"lineSec": 1.0, "speaker": HOST, "voiceId": "voice-1", "text": "Line SH004."}}
    assert tts == ["Line SH004."]
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert errors == ["[RC3-LIPSYNC] the verified scene state of VJ-SH010 could not be read; its line is not measured"]
    assert any("could not measure the line of VJ-SH005" in r.getMessage() for r in caplog.records
               if r.levelno == logging.WARNING)


# --- the chain (QPC3-2) ------------------------------------------------------------------------------------------

QUEUED = {"status": "queued"}


def _plans(state, plan1: dict, plan2: dict | None = None):
    """Clips per plan (the fixture's runs ignore the plan id). ``plan1``: shot -> clip fields."""
    store = {"plan-1": {shot: {"shotId": shot, "order": i, **fields} for i, (shot, fields) in enumerate(plan1.items())},
             "plan-2": {"SH010": {"shotId": "SH010", "order": 0, "status": "queued"}, **(plan2 or {})}}
    state.runs.clips = store["plan-1"]
    state.plans = store

    async def list_clips(*args):
        return sorted(store[args[4]].values(), key=lambda c: c["order"])

    async def upsert_clip(project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, fields):
        store[plan_id].setdefault(shot_id, {"shotId": shot_id, "order": 0}).update(fields)

    async def claim_clips(project_id, run_id, direction_id, storyboard_id, plan_id, pick, claimer):
        shots = list(pick(list(store[plan_id].values())))
        for shot in shots:
            store[plan_id][shot]["jobId"] = f"claim:{claimer}"
        return shots

    real_create = state.queue.create_rc3_clip_job

    async def create(request, user_id):
        job = await real_create(request, user_id)
        store[request.plan_id][request.shot_id].update({"status": "queued", "jobId": job.id})  # as the service does
        return job

    state.runs.list_clips, state.runs.upsert_clip, state.runs.claim_clips = list_clips, upsert_clip, claim_clips
    state.queue.create_rc3_clip_job = create
    return store


def _failed_with(message):
    return {"status": "failed", "error": {"code": "state_unavailable", "message": message}}


@pytest.mark.asyncio
async def test_a_stamped_failure_stops_the_chain_and_fails_the_queued_clips(stamped, monkeypatch):
    _on(monkeypatch, "rc3_scene_graph_enabled")
    stamped.use("missing reader")
    stamped.job.rc3_chain = True
    store = _plans(stamped, {"SH010": {**QUEUED, "jobId": "clip-SH010"}, "SH011": QUEUED, "SH012": QUEUED})

    await handler.process_rc3_clip("clip-SH010")

    message = _assert_state_unavailable(stamped, CASES["missing reader"])
    for shot in ("SH011", "SH012"):
        assert {k: store["plan-1"][shot][k] for k in ("status", "error")} == _failed_with(message)
    assert stamped.queue.created == [] and stamped.enqueued == []
    assert store["plan-2"] == {"SH010": {"shotId": "SH010", "order": 0, "status": "queued"}}  # another plan


@pytest.mark.asyncio
@pytest.mark.parametrize("kept", [
    {"status": "done", "videoKey": "v.mp4", "costUsd": 0.5},
    {"status": "generating", "jobId": "clip-SH011", "seedanceTaskId": "t"},
    {"status": "submitting", "jobId": "clip-SH011"},
    {"status": "queued", "jobId": "clip-SH011"},  # a job holds it, about to run
    {"status": "queued", "jobId": "claim:clip-SH000"},  # a lane claimed it
])
async def test_clips_drawn_running_or_held_by_a_job_are_left_alone(stamped, monkeypatch, kept):
    _on(monkeypatch, "rc3_scene_graph_enabled")
    stamped.use("unknown state model")
    stamped.job.rc3_chain = True
    store = _plans(stamped, {"SH010": {**QUEUED, "jobId": "clip-SH010"}, "SH011": kept, "SH012": QUEUED})

    await handler.process_rc3_clip("clip-SH010")

    message = _assert_state_unavailable(stamped, CASES["unknown state model"])
    assert {k: v for k, v in store["plan-1"]["SH011"].items() if k not in ("shotId", "order")} == kept
    assert {k: store["plan-1"]["SH012"][k] for k in ("status", "error")} == _failed_with(message)
    assert stamped.queue.created == []


@pytest.mark.asyncio
async def test_with_two_lanes_the_lane_already_started_runs_on_and_nothing_else_is_scheduled(stamped, monkeypatch):
    """The lane filler runs before this clip renders: SH011 is claimed and its job created once. The stamped stop
    leaves that held clip to its job, fails the free one, and starts nothing more: no duplicate, no orphan."""
    _on(monkeypatch, "rc3_scene_graph_enabled")
    monkeypatch.setattr(handler.settings, "rc3_clip_lanes", 2)
    stamped.use("missing reader")
    stamped.job.rc3_chain = True
    store = _plans(stamped, {"SH010": {**QUEUED, "jobId": "clip-SH010"}, "SH011": QUEUED, "SH012": QUEUED})

    await handler.process_rc3_clip("clip-SH010")

    message = _assert_state_unavailable(stamped, CASES["missing reader"])
    assert [r.shot_id for r in stamped.queue.created] == ["SH011"] and stamped.enqueued == ["clip-SH011"]
    assert store["plan-1"]["SH011"]["status"] == "queued" and store["plan-1"]["SH011"]["jobId"] == "clip-SH011"
    assert "error" not in store["plan-1"]["SH011"]
    assert {k: store["plan-1"]["SH012"][k] for k in ("status", "error")} == _failed_with(message)


@pytest.mark.asyncio
async def test_a_redo_touches_no_other_clip(stamped, monkeypatch):
    _on(monkeypatch, "rc3_scene_graph_enabled")
    stamped.use("ENGINE_ERROR")
    stamped.job.rc3_chain = False
    store = _plans(stamped, {"SH010": {**QUEUED, "jobId": "clip-SH010"}, "SH011": QUEUED, "SH012": QUEUED})

    await handler.process_rc3_clip("clip-SH010")

    _assert_state_unavailable(stamped, CASES["ENGINE_ERROR"])
    assert store["plan-1"]["SH011"] == {"shotId": "SH011", "order": 1, "status": "queued"}
    assert store["plan-1"]["SH012"] == {"shotId": "SH012", "order": 2, "status": "queued"}
    assert stamped.queue.created == []


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["seedance", "crash", "looks stamped"])
async def test_every_other_failure_keeps_its_code_and_the_chain_goes_on(stamped, monkeypatch, failure):
    """An unstamped direction: a Seedance failure, a crash, or a RuntimeError quoting a reader keep their old code, and
    the chain still starts the next shot. The type decides, never the text."""
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", False)
    stamped.job.rc3_chain = True
    store = _plans(stamped, {"SH010": {**QUEUED, "jobId": "clip-SH010"}, "SH011": QUEUED, "SH012": QUEUED})
    if failure == "seedance":
        FakeSeedance.statuses = ["failed"]
    else:
        text = "list index out of range" if failure == "crash" else "StampedGraphError: not an rc4.1 stamp"

        def boom(*a, **k):
            raise RuntimeError(text)
        monkeypatch.setattr(handler.rc3_video, "clip_request", boom)

    await handler.process_rc3_clip("clip-SH010")

    clip = store["plan-1"]["SH010"]
    assert clip["status"] == "failed" and clip["error"]["code"] == "provider_error"
    assert [f[1] for f in stamped.failed] == ["provider_error"]
    assert [r.shot_id for r in stamped.queue.created] == ["SH011"]
    assert store["plan-1"]["SH012"] == {"shotId": "SH012", "order": 2, "status": "queued"}


# --- re-voice (QPC3-7) -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_stamped_failure_in_a_re_voice_records_the_code_and_keeps_the_video(stamped, monkeypatch):
    _on(monkeypatch, *DELIVERY)
    stamped.use("ROOM_UNAVAILABLE")
    stamped.runs.clips = {"SH010": done_clip(shotId="SH010")}
    stamped.job.rc3_revoice, stamped.job.rc3_revoice_reason = True, "new voice"

    result = await handler.process_rc3_clip("clip-SH010")

    clip = stamped.runs.clips["SH010"]
    error = clip["revoice"]["error"]
    assert result["status"] == "failed" and clip["revoice"]["status"] == "failed"
    assert error["code"] == "state_unavailable" and error["message"].startswith(APPROVED)
    assert CASES["ROOM_UNAVAILABLE"] in error["message"] and "StampedGraphError" not in error["message"]
    assert stamped.failed == [("clip-SH010", "state_unavailable", error["message"], False)]
    assert stamped.tts == [] and stamped.credits.rows == []
    assert clip["videoKey"] == "old.mp4" and clip["status"] == "done"  # the clip keeps its video


@pytest.mark.asyncio
async def test_any_other_re_voice_failure_keeps_its_code(stamped, monkeypatch):
    async def prepare(**kwargs):
        raise RuntimeError("tts down")
    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)
    stamped.runs.clips = {"SH010": done_clip(shotId="SH010")}
    stamped.job.rc3_revoice = True

    await handler.process_rc3_clip("clip-SH010")

    assert stamped.runs.clips["SH010"]["revoice"]["error"] == {"code": "revoice_failed", "message": "tts down"}
    assert stamped.failed == [("clip-SH010", "provider_error", "tts down", False)]


# --- after the render: the job's other lines (QPC3-4) ------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_stamped_failure_while_laying_lines_keeps_the_rendered_clip(stamped, monkeypatch):
    """An unstamped direction whose laid line's delivery read fails as a stamped state would: the render is kept, the
    layers are left out with the standard message, no layer TTS is paid and Seedance is booked once."""
    _on(monkeypatch, "rc3_dialogue_lipsync_enabled", "rc3_dialogue_director_enabled", *DELIVERY)
    layer = {"lineId": "L2", "speaker": HOST, "text": "Again.", "shotId": "SH010", "interrupts": False}

    async def prepare(**kwargs):
        return rc3_lipsync.Skipped(rc3_dialogue.LAYERED, layers=[layer])
    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)

    def raises(*a, **k):
        raise sg.StampedGraphError("condition_of: a ROOM_UNAVAILABLE scene has no verified shot states")
    monkeypatch.setattr(sg, "condition_of", raises)

    result = await handler.process_rc3_clip("clip-SH010")

    clip = stamped.runs.clips["SH010"]
    assert result["status"] == "completed" and clip["status"] == "done"
    assert clip["dialogueLayers"] == {
        "mode": "closed_mouth", "placed": [], "overflow": [],
        "error": f"{APPROVED}condition_of: a ROOM_UNAVAILABLE scene has no verified shot states"}
    assert stamped.tts == [] and stamped.failed == []
    assert [r["provider_id"] for r in stamped.credits.rows] == ["seedance"]
    assert sum(len(seedance.submits) for seedance in FakeSeedance.instances) == 1
    assert stamped.queue.statuses[-1] == JobStatus.COMPLETED


# --- the clip status endpoint -------------------------------------------------------------------------------------


@pytest.mark.parametrize("code", ["state_unavailable", "provider_error", "invalid_request"])
def test_the_clip_status_endpoint_returns_200_for_the_code(monkeypatch, code):
    now = datetime(2026, 11, 16, tzinfo=UTC)
    job = SimpleNamespace(id="job-1", type=JobType.RC3_CLIP, user_id="u1", status=JobStatus.FAILED, progress=0.0,
                          rc3_run_id="r", rc3_direction_id="d", rc3_storyboard_id="s", rc3_plan_id="p",
                          rc3_shot_id="SH010", error_code=code, error_message=f"{APPROVED}detail",
                          error_retryable=False, created_at=now, updated_at=now, completed_at=now)

    class Queue:
        async def get_job(self, job_id):
            return job if job_id == job.id else None

    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: Queue())
    app = FastAPI()
    app.include_router(clip_route.router, prefix="/api/v1")
    app.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="u1")
    response = TestClient(app).get("/api/v1/rc3-clip-jobs/job-1/status")
    assert response.status_code == 200, response.text
    assert response.json()["error"]["code"] == code and response.json()["error"]["retryable"] is False
