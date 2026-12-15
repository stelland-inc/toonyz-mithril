"""RC4 SA-P4 P4-C-4: a cut whose verified scene state cannot be read is kept, but never handed over as the final video.

A missing v2 reader, a scene the engine did not walk (``ROOM_UNAVAILABLE``, ``ENGINE_ERROR``) or a tampered stamp raises
``StampedGraphError`` in the sound plan, which ``_lay_sound`` reads before any ElevenLabs call. Nothing is paid and
nothing is mixed (the J/L overlaps neither, QPC4-5); the cut and its job complete. Without the export contract the cut
doc's existing ``error`` field carries ``{code: state_unavailable, message}`` in the completion write and the project's
final video is left as it was (QPC4-1 b, QPC4-2 as amended). With the contract the manifest records the blocking code
and alone decides; ``/accept`` can promote the cut with a reason (QPC4-1 c). Every other failure, the 401 among them,
behaves as before. Offline and free.
"""

from __future__ import annotations

import copy
import logging
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_cut_jobs as cut_route
from app.core import rc3_export_check as ec
from app.core import rc3_scene_graph as sg
from app.core import rc3_sound_plan, video_cut
from app.core import rc3_state_v2 as v2
from app.models.job import JobStatus, JobType, Rc3CutAcceptRequest
from app.runtime import errors as runtime_errors
from app.workers.handlers import rc3_cut_generation as handler
from tests import rc4_e1_support as s
from tests import test_rc3_cut_handler as cut_tests
from tests.rc4_e1_support import HOST
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

APPROVED = "The verified scene state of this episode could not be read, so the sound was not mixed: "
MARK = "_stateUnavailable"
FLAGS = ("rc3_sound_bed_enabled", "rc3_scene_graph_enabled", "rc3_vocal_layer_enabled", "rc3_jl_cuts_enabled",
         "rc3_transitions_enabled", "rc3_export_contract_enabled", "rc3_carry_forward_enabled", "rc3_foley_enabled",
         "rc3_master_loudness_enabled", "rc3_audio_qa_enabled", "rc3_dialogue_director_enabled", "rc3_assembly_enabled")
CASES = {
    "missing reader": "a stamped (v2) graph needs its v2 reader, which is registered in P4",
    "ROOM_UNAVAILABLE": "a ROOM_UNAVAILABLE scene",
    "ENGINE_ERROR": "a ENGINE_ERROR scene",
    "unknown state model": "not an rc4.1 stamp: no v2 reader applies",
    "incomplete reader context": "the stamp has no complete reader context (missing release)",
    "unknown release": "the stamp's release 'rc9' is not one the engine knows",
    "malformed entry": "malformed",
}
# The layers that read the sound plan: the bed, the vocal layer, or both.
MODES = {
    "bed": ("rc3_sound_bed_enabled", "rc3_scene_graph_enabled"),
    "vocal": ("rc3_vocal_layer_enabled", "rc3_scene_graph_enabled"),
    "bed+vocal": ("rc3_sound_bed_enabled", "rc3_vocal_layer_enabled", "rc3_scene_graph_enabled"),
}
SHOTS = ["SH010", "SH011"]


def _stamped_doc(case: str | None, monkeypatch) -> dict:
    """REF S02 and S03 stamped on the verified chain; ``case`` makes S03 unwalked or tampers both stamps (None: healthy)."""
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


def _cut_env(monkeypatch, doc: dict, *flags: str, contract: bool = False, audio_mode: str | None = None):
    """The cut fixture on REF S03's shots, every setting off but ``flags``; the paid sound calls recorded in ``paid``.
    With ``contract``, the export is measured as a clean 10 s cut with no dialogue (verdict pass unless blocked)."""
    env = cut_tests.env.__wrapped__(monkeypatch)
    settings = handler.get_settings()
    for flag in FLAGS:
        monkeypatch.setattr(settings, flag, flag in flags)
    monkeypatch.setattr(settings, "rc3_export_contract_enabled", contract)
    env.runs.clips = [cut_tests.clip_doc(x) for x in SHOTS]
    env.runs.plan = {"status": "ready", "plan": {"jobs": [{"job_id": f"VJ-{x}", "shot_ids": [x]} for x in SHOTS]},
                     "audioMode": audio_mode}

    async def get_direction(*ids):
        return doc

    async def get_run(*ids):
        return {"script": {}}

    env.runs.get_direction = get_direction
    env.runs.get_run = get_run
    env.paid = []

    async def lay_sound(**kwargs):
        env.paid.append("sound")
        return [video_cut.SoundLayer("/tmp/bed.mp3", 0.0, 10.0, video_cut.BED_VOLUME, loop=True)], {"beds": 1}

    async def lay_vocals(**kwargs):
        env.paid.append("vocals")
        return [], {"cues": 0, "laid": [], "errors": []}

    async def measure(path):
        return {"durationSec": 10.0, "fps": 24.0, "hasAudio": True, "source": "ffprobe"}

    async def span(path, start, end):
        return -20.0

    monkeypatch.setattr(handler.rc3_sound, "lay_sound", lay_sound)
    monkeypatch.setattr(handler.rc3_sound, "lay_vocals", lay_vocals)
    monkeypatch.setattr(handler, "_measure_export", measure)
    monkeypatch.setattr(handler, "_span_volume", span)
    env.install(cut_tests.make_job([cut_tests.item(x) for x in SHOTS]))
    return env


@pytest.fixture
def registry(monkeypatch):
    """An empty v2 registry for this test; ``registry()`` registers every reader (as the worker-startup hook would)."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return lambda: v2.register_readers()


def _stamped(case: str, monkeypatch, registry) -> dict:
    if case != "missing reader":
        registry()
    return _stamped_doc(None if case == "missing reader" else case, monkeypatch)


def _completion(env) -> dict:
    """The one write that completes the cut."""
    writes = [w for w in env.runs.cut_writes if w.get("status") == "completed"]
    assert len(writes) == 1
    return writes[0]


def _stored(env) -> str:
    return repr(env.runs.cut_writes)


# --- contract off: kept, not final, the cut's own error says why ------------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("case", CASES)
@pytest.mark.asyncio
async def test_without_the_contract_the_cut_completes_with_the_code_and_is_not_the_final_video(
        monkeypatch, registry, caplog, case, mode):
    env = _cut_env(monkeypatch, _stamped(case, monkeypatch, registry), *MODES[mode])
    with caplog.at_level(logging.ERROR, logger=handler.__name__):
        result = await handler.process_rc3_cut("cut-1234567890")

    assert result["status"] == "completed" and env.queue.statuses[-1] == JobStatus.COMPLETED
    assert env.queue.failures == []
    done = _completion(env)
    assert set(done["error"]) == {"code", "message"}
    assert done["error"]["code"] == "state_unavailable" == runtime_errors.STATE_UNAVAILABLE
    assert done["error"]["message"].startswith(APPROVED) and CASES[case] in done["error"]["message"]
    assert "manifest" not in done
    assert env.runs.final == []  # QPC4-1 b: the project's final video is left as it was
    assert env.paid == []  # the plan is read before any ElevenLabs call
    for layer in ("soundBed", "vocalLayer"):
        if layer in done:
            assert done[layer]["mixed"] is False
            assert done[layer]["error"] == done["error"]["message"][:300]
    assert ("soundBed" in done) == ("rc3_sound_bed_enabled" in MODES[mode])
    assert ("vocalLayer" in done) == ("rc3_vocal_layer_enabled" in MODES[mode])
    assert MARK not in _stored(env)  # the internal marker is never a field of the cut doc
    assert any(r.levelno == logging.ERROR and APPROVED in r.getMessage() for r in caplog.records)


@pytest.mark.asyncio
async def test_the_code_rides_on_the_completion_write_and_no_later_write_changes_it(monkeypatch, registry):
    env = _cut_env(monkeypatch, _stamped("ROOM_UNAVAILABLE", monkeypatch, registry), *MODES["bed"])
    await handler.process_rc3_cut("cut-1234567890")
    writes = env.runs.cut_writes
    at = next(i for i, w in enumerate(writes) if w.get("status") == "completed")
    assert writes[at]["error"]["code"] == "state_unavailable"
    assert all("error" not in w for w in writes[at + 1:])
    assert env.runs.cut()["error"]["code"] == "state_unavailable"


@pytest.mark.asyncio
async def test_the_message_is_cut_to_the_job_error_length(monkeypatch):
    env = _cut_env(monkeypatch, {"direction": {}}, *MODES["bed"])

    def unreadable(direction_doc):
        raise sg.StampedGraphError("x" * 900)

    monkeypatch.setattr(handler.rc3_sound_plan, "sound_plan", unreadable)
    await handler.process_rc3_cut("cut-1234567890")
    done = _completion(env)
    assert done["error"]["message"] == (APPROVED + "x" * 900)[:500]
    assert done["soundBed"]["error"] == (APPROVED + "x" * 900)[:300]


@pytest.mark.parametrize("case", CASES)
def test_the_sound_plan_still_fails_closed(monkeypatch, registry, case):
    """F.d-2 unchanged: the reader raises; only the cut worker decides what a failure means."""
    doc = _stamped(case, monkeypatch, registry)
    with pytest.raises(sg.StampedGraphError):
        rc3_sound_plan.sound_plan(doc)


# --- QPC4-5: the J/L overlaps are not mixed either --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_dialogue_overlaps_are_not_mixed_when_the_state_cannot_be_read(monkeypatch, registry):
    env = _cut_env(monkeypatch, _stamped("missing reader", monkeypatch, registry), *MODES["bed"],
                   "rc3_jl_cuts_enabled", "rc3_transitions_enabled")
    overlap = {"kind": "J", "after": "SH010", "before": "SH011", "sec": 0.5, "captionCarried": False}

    async def jl_cuts(runs, ids, requested, clips_by_shot, cut_clips):
        layer = video_cut.SoundLayer("/tmp/jl.wav", 4.5, 0.5, 1.0)
        return cut_clips, [layer], {"overlaps": [overlap]}

    monkeypatch.setattr(handler, "_jl_cuts", jl_cuts)
    renders = []
    real_mix = video_cut.sound_mix_args
    monkeypatch.setattr(handler.video_cut, "sound_mix_args", lambda *a, **k: renders.append(a) or real_mix(*a, **k))
    await handler.process_rc3_cut("cut-1234567890")
    done = _completion(env)
    assert done["jlCuts"]["overlaps"] == [overlap]
    assert done["jlCuts"]["mixed"] is False and done["jlCuts"]["error"].startswith(APPROVED)
    assert renders == []  # nothing mixed: all or nothing
    assert done["error"]["code"] == "state_unavailable" and env.runs.final == []


# --- contract on: the manifest records the code and alone decides -----------------------------------------------------


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("case", CASES)
@pytest.mark.asyncio
async def test_with_the_contract_the_manifest_blocks_the_cut_and_the_cut_error_stays_empty(
        monkeypatch, registry, case, mode):
    env = _cut_env(monkeypatch, _stamped(case, monkeypatch, registry), *MODES[mode], contract=True)
    result = await handler.process_rc3_cut("cut-1234567890")
    assert result["status"] == "completed" and env.queue.statuses[-1] == JobStatus.COMPLETED
    done = _completion(env)
    assert done["error"] is None
    m = done["manifest"]
    assert "state_unavailable" in m["codes"] and m["blocking"] == ["state_unavailable"]
    assert m["verdict"] == "blocked" and m["override"] is None
    assert not ec.is_deliverable(m)
    assert env.runs.final == [] and env.paid == []
    assert MARK not in _stored(env)


@pytest.mark.asyncio
async def test_a_silent_draft_stays_a_draft_and_records_the_code(monkeypatch, registry):
    env = _cut_env(monkeypatch, _stamped("ROOM_UNAVAILABLE", monkeypatch, registry), *MODES["bed"], contract=True,
                   audio_mode="silent_draft")
    await handler.process_rc3_cut("cut-1234567890")
    m = _completion(env)["manifest"]
    assert m["verdict"] == "draft" and "state_unavailable" in m["blocking"]
    assert _completion(env)["error"] is None and env.runs.final == []


class _AcceptRuns:
    def __init__(self, cut):
        self.cut, self.writes, self.final = cut, [], []

    async def get_cut(self, *ids):
        return self.cut

    async def update_cut(self, *args):
        self.writes.append(args[-1])

    async def set_project_final_video(self, project_id, url):
        self.final.append(url)


async def _owned_by_u1(project_id):
    return {"ownerId": "u1"}  # the decider check is always on (the workflow contract)


@pytest.mark.asyncio
async def test_the_pd_can_accept_the_blocked_cut_with_a_reason(monkeypatch, registry):
    env = _cut_env(monkeypatch, _stamped("missing reader", monkeypatch, registry), *MODES["bed"], contract=True)
    await handler.process_rc3_cut("cut-1234567890")
    runs = _AcceptRuns(env.runs.cut())
    job = SimpleNamespace(id="cut-1", type=JobType.RC3_CUT, user_id="u1", project_id="p", rc3_run_id="r",
                          rc3_direction_id="d", rc3_storyboard_id="s", rc3_plan_id="v")

    async def get_job(job_id):
        return job

    monkeypatch.setattr(cut_route, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))
    monkeypatch.setattr(cut_route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=_owned_by_u1))
    out = await cut_route.accept_rc3_cut("cut-1", Rc3CutAcceptRequest(reason="Sound-free review cut for the client"),
                                         SimpleNamespace(uid="u1"))
    assert out["accepted"] and out["override"]["codes"] == ["state_unavailable"]
    assert runs.final == []  # #1105 R2: accept records the override only


@pytest.mark.asyncio
async def test_without_the_contract_accept_still_refuses_the_cut(monkeypatch, registry):
    env = _cut_env(monkeypatch, _stamped("missing reader", monkeypatch, registry), *MODES["bed"])
    await handler.process_rc3_cut("cut-1234567890")
    runs = _AcceptRuns(env.runs.cut())
    job = SimpleNamespace(id="cut-1", type=JobType.RC3_CUT, user_id="u1", project_id="p", rc3_run_id="r",
                          rc3_direction_id="d", rc3_storyboard_id="s", rc3_plan_id="v")

    async def get_job(job_id):
        return job

    monkeypatch.setattr(cut_route, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))
    monkeypatch.setattr(cut_route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=_owned_by_u1))
    with pytest.raises(HTTPException) as refused:
        await cut_route.accept_rc3_cut("cut-1", Rc3CutAcceptRequest(reason="Sound-free review cut for the client"),
                                       SimpleNamespace(uid="u1"))
    assert refused.value.status_code == 409 and "no export check" in refused.value.detail
    assert runs.final == [] and runs.writes == []


# --- everything else as before ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("contract", [False, True])
@pytest.mark.parametrize("text", ["ElevenLabs /sound-generation answered 401",
                                  "StampedGraphError: ROOM_UNAVAILABLE (a text, not the type)"])
@pytest.mark.asyncio
async def test_a_paid_sound_failure_still_ships_the_cut_as_final(monkeypatch, registry, contract, text):
    """The 401 case: fail-open, no code, the final video set (or decided by a clean manifest) as before."""
    registry()
    env = _cut_env(monkeypatch, _stamped_doc(None, monkeypatch), *MODES["bed"], contract=contract)

    async def broken(**kwargs):
        raise RuntimeError(text)

    monkeypatch.setattr(handler.rc3_sound, "lay_sound", broken)
    await handler.process_rc3_cut("cut-1234567890")
    done = _completion(env)
    assert done["error"] is None
    assert done["soundBed"] == {"mixed": False, "error": f"RuntimeError: {text}"}
    assert env.runs.final == []  # #1105 R2
    if contract:
        assert done["manifest"]["verdict"] == "pass" and "state_unavailable" not in done["manifest"]["codes"]


@pytest.mark.parametrize("contract", [False, True])
@pytest.mark.asyncio
async def test_a_readable_stamped_state_mixes_and_ships_as_before(monkeypatch, registry, contract):
    registry()
    env = _cut_env(monkeypatch, _stamped_doc(None, monkeypatch), *MODES["bed+vocal"], contract=contract)
    await handler.process_rc3_cut("cut-1234567890")
    done = _completion(env)
    assert done["error"] is None and done["soundBed"]["mixed"] is True and done["soundBed"]["error"] is None
    assert env.paid == ["vocals", "sound"] and env.runs.final == []
    assert MARK not in _stored(env)
    if contract:
        assert done["manifest"]["verdict"] == "pass" and done["manifest"]["codes"] == []


@pytest.mark.parametrize("flags", [(), MODES["bed"], ("rc3_scene_graph_enabled",)])
@pytest.mark.asyncio
async def test_without_a_sound_layer_the_stamped_state_is_not_read_and_the_cut_is_final(monkeypatch, registry, flags):
    env = _cut_env(monkeypatch, _stamped("missing reader", monkeypatch, registry), *flags)
    if flags == MODES["bed"]:
        monkeypatch.setattr(handler.get_settings(), "rc3_scene_graph_enabled", False)
    await handler.process_rc3_cut("cut-1234567890")
    done = _completion(env)
    assert done["error"] is None and "soundBed" not in done and env.runs.final == []


@pytest.mark.asyncio
async def test_an_unstamped_direction_is_unchanged(monkeypatch):
    env = _cut_env(monkeypatch, {"direction": {"shots": []}}, *MODES["bed"])
    await handler.process_rc3_cut("cut-1234567890")
    done = _completion(env)
    assert done["error"] is None and done["soundBed"] == {"mixed": False, "error": "no current scene graphs"}
    assert env.runs.final == []


@pytest.mark.asyncio
async def test_a_failed_cut_is_unchanged(monkeypatch, registry):
    env = _cut_env(monkeypatch, _stamped("missing reader", monkeypatch, registry), *MODES["bed"])
    env.ffmpeg_error = RuntimeError("ffmpeg exploded")
    result = await handler.process_rc3_cut("cut-1234567890")
    assert result["status"] == "failed" and env.runs.cut()["status"] == "failed"
    assert env.runs.cut()["error"]["code"] != "state_unavailable" and env.runs.final == []


# --- _lay_sound on its own --------------------------------------------------------------------------------------------


@pytest.mark.parametrize("error,marked", [(sg.StampedGraphError("no v2 reader"), True),
                                          (RuntimeError("ElevenLabs answered 401"), False),
                                          (KeyError("plan"), False)])
@pytest.mark.asyncio
async def test_lay_sound_marks_only_a_stamped_failure(monkeypatch, error, marked):
    async def get_direction(*ids):
        return {}

    def plan(direction_doc):
        raise error

    monkeypatch.setattr(handler.rc3_sound_plan, "sound_plan", plan)
    out = await handler._lay_sound(SimpleNamespace(id="cut-1", project_id="p"), ("p", "r", "d"),
                                   SimpleNamespace(get_direction=get_direction), [], [], "/tmp/x.mp4", "/tmp", 1.0)
    assert out["mixed"] is False
    assert (MARK in out) is marked
    if marked:
        assert out[MARK] == APPROVED + "no v2 reader" and out["error"] == out[MARK][:300]
    else:
        assert out == {"mixed": False, "error": f"{type(error).__name__}: {error}"[:300]}


# --- the export check -------------------------------------------------------------------------------------------------


def _manifest(**kw):
    args = dict(script={}, script_hash=None, shot_ids=["SH1"], cut_clips=[
        video_cut.CutClip(path="x.mp4", source_duration=5.0, has_audio=True)], timings=[[]], beat_shots={},
        clip_audio={"SH1": "voice"}, span_volumes={}, measured={"durationSec": 5.0, "hasAudio": True},
        target_sec=None, audio_mode=None)
    args.update(kw)
    return ec.manifest(**args)


def test_the_code_is_the_runtime_constant_and_blocks():
    assert ec.STATE_UNAVAILABLE is runtime_errors.STATE_UNAVAILABLE
    assert ec.BLOCKING[-1] == "state_unavailable"
    assert ec.BLOCKING[:-1] == (ec.DIALOGUE_NOT_AUDIBLE, ec.DIALOGUE_LEFT_OUT, ec.LENGTH_OUT_OF_TOLERANCE,
                                *ec.BLOCKING_FINAL)


def test_the_manifest_records_the_code_only_when_asked():
    assert _manifest() == _manifest(state_unavailable=False)
    assert _manifest()["verdict"] == "pass"
    m = _manifest(state_unavailable=True)
    assert m["codes"] == m["blocking"] == ["state_unavailable"] and m["verdict"] == "blocked"
    assert {k: v for k, v in m.items() if k not in ("codes", "blocking", "verdict")} == {
        k: v for k, v in _manifest().items() if k not in ("codes", "blocking", "verdict")}
    assert _manifest(state_unavailable=True, audio_mode="silent_draft")["verdict"] == "draft"


def test_is_deliverable_is_unchanged():
    m = _manifest(state_unavailable=True)
    assert not ec.is_deliverable(m)
    assert ec.is_deliverable({**m, "override": {"reason": "Sound-free review cut for the client"}})
    assert ec.is_deliverable(_manifest()) and not ec.is_deliverable(None)
