"""Audit P0.4 (VOX-03/04/05, DUR-04; intent rc3-a-silent-overlong-cut-is-delivered).

The 2026-11-13 final cut ran 80 s for a 60 s target and carried a silent track under burned-in
dialogue captions; it became the project's final video with nothing checked. With
RC3_EXPORT_CONTRACT_ENABLED every cut gets a manifest from the measured export and the package's
check_final, and only a cut that passes, or that the PD accepts with a reason, becomes final.
"""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_cut_jobs as cut_route
from app.core import rc3_export_check as ec
from app.core.video_cut import CutClip
from app.models.job import JobType, Rc3CutAcceptRequest
from app.prompts.rc3 import contracts
from app.workers.handlers import rc3_cut_generation as handler
from tests.test_rc3_cut_handler import env, item, make_job  # noqa: F401  (fixture)

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")


def _script(*dialogue_beats):
    beats = [{"beat_id": b, "kind": "dialogue", "text": "대사"} for b in dialogue_beats]
    return {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B0", "kind": "action", "text": "x"}, *beats]}]}


def _clip(duration=5.0, **kw):
    return CutClip(path="x.mp4", source_duration=duration, has_audio=True, **kw)


def _manifest(**kw):
    args = dict(
        script=_script("B1", "B2"), script_hash=None, shot_ids=["SH1", "SH2"],
        cut_clips=[_clip(), _clip()],
        timings=[[{"beatId": "B1", "startSec": 0.5, "endSec": 2.5}], [{"beatId": "B2", "startSec": 1.0, "endSec": 3.0}]],
        beat_shots={"B1": "SH1", "B2": "SH2"}, clip_audio={"SH1": "voice", "SH2": "voice"},
        span_volumes={"B1": -22.0, "B2": -24.0},
        measured={"durationSec": 10.0, "hasAudio": True}, target_sec=10.0, audio_mode=None,
    )
    args.update(kw)
    if "script_hash" not in kw and args["script"]:
        args["script_hash"] = contracts.digest(args["script"])
    return ec.manifest(**args)


def test_a_clean_cut_passes():
    m = _manifest()
    assert m["verdict"] == "pass" and m["blocking"] == [] and m["checkFinal"] == []
    assert [(x["beatId"], x["startSec"], x["endSec"], x["audible"]) for x in m["lines"]] == [
        ("B1", 0.5, 2.5, True), ("B2", 6.0, 8.0, True)]
    assert ec.is_deliverable(m)


def test_the_client_cut_of_2026_11_13_is_blocked():
    """80 s for 60 s, every line silent (-91 dB)."""
    m = _manifest(span_volumes={"B1": -91.0, "B2": -91.0}, measured={"durationSec": 80.0, "hasAudio": True},
                  target_sec=60.0)
    assert m["verdict"] == "blocked"
    assert set(m["blocking"]) == {ec.DIALOGUE_NOT_AUDIBLE, ec.LENGTH_OUT_OF_TOLERANCE}
    assert m["silentLines"] == ["B1", "B2"] and m["length"]["deltaSec"] == 20.0
    assert not ec.is_deliverable(m)
    m["override"] = {"by": "u1", "reason": "captions-only test cut"}
    assert ec.is_deliverable(m)


def test_a_silent_clip_has_no_line_timing_and_check_final_reports_the_missing_dialogue():
    """VOX-T05: clip 2 spoke nothing (dialogueAudio none, no timing)."""
    m = _manifest(timings=[[{"beatId": "B1", "startSec": 0.5, "endSec": 2.5}], []],
                  clip_audio={"SH1": "voice", "SH2": "none"}, span_volumes={"B1": -22.0})
    assert m["verdict"] == "blocked"
    assert "FINAL_DIALOGUE_ORDER" in m["checkFinal"] and ec.DIALOGUE_NOT_AUDIBLE in m["blocking"]
    assert m["silentLines"] == ["B2"]
    assert next(x for x in m["lines"] if x["beatId"] == "B2")["clipAudio"] == "none"


def test_a_voiced_clip_without_line_timing_is_measured_over_its_span():
    """Voice laid without lip-sync has no line timing: the clip's span is measured instead, and the
    order check (which cannot see the line) does not block."""
    m = _manifest(timings=[[{"beatId": "B1", "startSec": 0.5, "endSec": 2.5}], []],
                  clip_audio={"SH1": "voice", "SH2": "voice"}, span_volumes={"B1": -22.0, "B2": -25.0})
    assert "FINAL_DIALOGUE_ORDER" in m["checkFinal"] and m["blocking"] == [] and m["verdict"] == "pass"
    assert next(x for x in m["lines"] if x["beatId"] == "B2")["audible"] is True


def test_a_line_cut_off_by_a_trim_is_speech_truncation():
    m = _manifest(cut_clips=[_clip(trim_out=2.0), _clip()])
    assert "SPEECH_TRUNCATION" in m["checkFinal"] and m["verdict"] == "blocked"
    assert next(x for x in m["lines"] if x["beatId"] == "B1")["truncated"] is True


def test_a_faster_clip_is_not_mistaken_for_truncation():
    m = _manifest(cut_clips=[_clip(playback_rate=1.25), _clip()], measured={"durationSec": 9.0, "hasAudio": True})
    assert "SPEECH_TRUNCATION" not in m["checkFinal"]


def test_a_shot_left_out_of_the_cut_loses_its_line():
    m = _manifest(shot_ids=["SH1"], cut_clips=[_clip()], timings=[[{"beatId": "B1", "startSec": 0.5, "endSec": 2.5}]],
                  beat_shots={"B1": "SH1"}, measured={"durationSec": 5.0, "hasAudio": True}, target_sec=5.0)
    assert m["leftOutLines"] == ["B2"] and ec.DIALOGUE_LEFT_OUT in m["blocking"]


def test_length_tolerance_is_three_seconds_or_ten_percent():
    assert ec.tolerance_sec(20) == 3.0 and ec.tolerance_sec(60) == 6.0
    assert _manifest(measured={"durationSec": 12.9, "hasAudio": True})["verdict"] == "pass"  # +2.9 s
    assert _manifest(measured={"durationSec": 13.1, "hasAudio": True})["verdict"] == "blocked"


def test_a_silent_draft_is_never_deliverable():
    m = _manifest(audio_mode="silent_draft", span_volumes={"B1": -91.0, "B2": -91.0})
    assert m["verdict"] == "draft" and m["audioMode"] == "silent_draft"
    m["override"] = {"reason": "please"}
    assert not ec.is_deliverable(m)


def test_a_cut_from_an_older_script_is_reported_stale():
    assert "STALE_FINAL" in _manifest(script_hash="old")["checkFinal"]


def test_a_cut_without_a_script_is_only_measured():
    m = _manifest(script=None)
    assert m["lines"] == [] and m["checkFinal"] == [] and m["verdict"] == "pass"


# --- the handler -------------------------------------------------------------------------------

def _wire(env, monkeypatch, *, volume, duration, target=None):  # noqa: F811
    monkeypatch.setattr(handler.get_settings(), "rc3_export_contract_enabled", True)
    env.runs.plan["targetSec"] = target
    env.runs.plan["plan"]["script_hash"] = None

    async def get_run(*ids):
        return {"script": _script("B1")}

    async def get_direction(*ids):
        return {"direction": {"shots": [{"shot_id": "SH1", "primary_beat_ids": ["B1"]}]}}

    env.runs.get_run = get_run
    env.runs.get_direction = get_direction
    env.runs.clips[0]["dialogueTiming"] = [{"beatId": "B1", "startSec": 0.5, "endSec": 2.5}]
    env.runs.clips[0]["dialogueAudio"] = "voice"

    async def measure(path):
        return {"durationSec": duration, "fps": 24.0, "hasAudio": True, "source": "ffprobe"}

    async def span(path, start, end):
        return volume

    monkeypatch.setattr(handler, "_measure_export", measure)
    monkeypatch.setattr(handler, "_span_volume", span)
    env.install(make_job([item("SH1"), item("SH2"), item("SH3")]))


@pytest.mark.asyncio
async def test_a_blocked_cut_is_kept_but_never_becomes_the_final_video(env, monkeypatch):  # noqa: F811
    _wire(env, monkeypatch, volume=-91.0, duration=15.0, target=15.0)
    await handler.process_rc3_cut("cut-1234567890")
    cut = env.runs.cut()
    assert cut["status"] == "completed" and cut["manifest"]["verdict"] == "blocked"
    assert cut["manifest"]["silentLines"] == ["B1"] and cut["durationSec"] == 15.0
    assert env.runs.final == []


@pytest.mark.asyncio
async def test_a_cut_that_passes_is_still_not_the_final_video_until_approved(env, monkeypatch):  # noqa: F811
    _wire(env, monkeypatch, volume=-20.0, duration=15.0, target=15.0)
    await handler.process_rc3_cut("cut-1234567890")
    assert env.runs.cut()["manifest"]["verdict"] == "pass"
    assert env.runs.final == []  # #1105 R2


@pytest.mark.asyncio
async def test_without_the_gate_a_cut_does_not_write_the_final_video_either(env):  # noqa: F811
    env.install(make_job([item("SH1"), item("SH2"), item("SH3")]))
    await handler.process_rc3_cut("cut-1234567890")
    assert "manifest" not in env.runs.cut() and env.runs.final == []


# --- accepting a blocked cut -------------------------------------------------------------------

class _AcceptRuns:
    def __init__(self, cut):
        self.cut, self.writes, self.final = cut, [], []

    async def get_cut(self, *ids):
        return self.cut

    async def update_cut(self, *args):
        self.writes.append(args[-1])

    async def set_project_final_video(self, project_id, url):
        self.final.append(url)


@pytest.fixture
def accept(monkeypatch):
    job = SimpleNamespace(id="cut-1", type=JobType.RC3_CUT, user_id="u1", project_id="p", rc3_run_id="r",
                          rc3_direction_id="d", rc3_storyboard_id="s", rc3_plan_id="v")

    async def get_job(job_id):
        return job

    monkeypatch.setattr(cut_route, "get_job_queue_service", lambda: SimpleNamespace(get_job=get_job))

    async def get_project(project_id):
        return {"ownerId": "u1"}  # the decider check is always on (the workflow contract)

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    state = SimpleNamespace(runs=None)

    def use(cut):
        state.runs = _AcceptRuns(cut)
        monkeypatch.setattr(cut_route, "get_rc3_run_service", lambda: state.runs)
        return state.runs

    return use


USER = SimpleNamespace(uid="u1")
REASON = Rc3CutAcceptRequest(reason="Captions-only review cut for the client")


@pytest.mark.asyncio
async def test_the_pd_accepts_a_blocked_cut_with_a_reason(accept):
    runs = accept({"status": "completed", "videoUrl": "https://cdn/cut.mp4",
                   "manifest": {"verdict": "blocked", "blocking": ["DIALOGUE_NOT_AUDIBLE"]}})
    out = await cut_route.accept_rc3_cut("cut-1", REASON, USER)
    assert out["accepted"] and runs.final == []  # #1105 R2
    assert runs.writes[0]["manifest"]["override"]["codes"] == ["DIALOGUE_NOT_AUDIBLE"]
    assert runs.writes[0]["manifest"]["override"]["by"] == "u1"


@pytest.mark.asyncio
@pytest.mark.parametrize("cut,why", [
    ({"status": "completed", "videoUrl": "u", "manifest": {"verdict": "draft"}}, "silent draft"),
    ({"status": "completed", "videoUrl": "u", "manifest": {"verdict": "pass"}}, "passed"),
    ({"status": "completed", "videoUrl": "u"}, "no export check"),
    ({"status": "running"}, "not finished"),
])
async def test_what_cannot_be_accepted(accept, cut, why):
    runs = accept(cut)
    with pytest.raises(HTTPException) as refused:
        await cut_route.accept_rc3_cut("cut-1", REASON, USER)
    assert refused.value.status_code == 409 and why in refused.value.detail
    assert runs.final == [] and runs.writes == []


def test_a_reason_is_required():
    with pytest.raises(ValueError):
        Rc3CutAcceptRequest(reason="ok")
